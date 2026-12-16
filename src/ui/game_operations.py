"""Contrôleur des opérations de jeu — téléchargement, installation, mise à jour."""

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from PyQt6.QtCore import QObject, pyqtSignal

from src.core import reglages_conserves, stats
from src.core.config import cache_pour
from src.core.downloader import Downloader
from src.core.echecs import Echec, explication, explication_installation, reste
from src.core.game_data import GameData, GameVersion, dossier_de
from src.core.game_manager import GameManager, GameState
from src.core.i18n import tr
from src.core.installer import Installer, supprimer_archive
from src.core.system_checks import needed_space_mb
from src.core.thread_utils import arreter_a_la_fermeture, liberer_apres_fin
from src.core.speed_tracker import SpeedTracker

if TYPE_CHECKING:
    from src.core.import_remise import Prevision, RemiseAuPropre

log = logging.getLogger(__name__)


def _supprimer_residus(dest: Path) -> int:
    """Efface les fichiers de travail d'un téléchargement abandonné. Retourne le nombre.

    Tout ce qui commence par le nom de la destination SUIVI D'UN POINT lui
    appartient : « .part » pour un fichier unique, « .001 » / « .002 » et leurs
    « .part » pour un multi-volumes. L'archive complète elle-même (`dest`,
    sans point ajouté) n'est pas visée : elle n'existe qu'après un
    téléchargement réussi, et l'installateur a sa propre règle pour la retirer.
    """
    efface = 0
    for residu in dest.parent.glob(dest.name + ".*"):
        try:
            residu.unlink()
            efface += 1
        except OSError:
            # Encore verrouillé par un thread zombie sous Windows. Sans gravité :
            # le prochain téléchargement de cette version le réécrira.
            log.debug("Résidu encore verrouillé, laissé en place : %s", residu)
    if efface:
        log.info("%d fichier(s) de travail supprimé(s) pour %s", efface, dest.name)
    return efface


class GameOperations(QObject):
    """Orchestre le téléchargement et l'installation des jeux.

    Gère le cycle : download → install → post-install patches.
    Communique avec la vue via des signaux Qt.
    """

    # Progression téléchargement : (octets téléchargés, octets total, vitesse bytes/s, eta secondes)
    download_progress = pyqtSignal("qlonglong", "qlonglong", float, float)
    # Progression installation : pourcentage 0-100
    install_progress = pyqtSignal(int)
    # Info multi-parts : (part courante, total)
    part_info = pyqtSignal(int, int)
    # Opération terminée avec succès
    operation_finished = pyqtSignal(object)  # GameData
    # Erreur pendant l'opération
    operation_error = pyqtSignal(str, str, str)  # (titre, message, ce qui est conservé)
    # État d'un jeu a changé (pour rafraîchir l'UI)
    state_changed = pyqtSignal()
    # Message de statut
    status_message = pyqtSignal(str)
    # Réparation par les paquets : le jeu est comparé, l'interface répond par `poser_la_remise`,
    # `remettre_avec_copie` ou `abandonner_la_remise`
    remise_prevue = pyqtSignal(object, object)     # GameData, import_remise.Prevision
    remise_partielle = pyqtSignal(object, int)     # GameData, fichiers qui manquent encore
    # Phase de l'opération en cours : "controle" | "download" | "verify" | "install"
    phase_changed = pyqtSignal(str)

    def __init__(self, manager: GameManager, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._manager = manager
        self._downloader: Downloader | None = None
        self._installer: Installer | None = None
        self._speed_tracker = SpeedTracker()
        self._target_version: GameVersion | None = None
        self._active_game: GameData | None = None
        # True si la version installée doit être désinstallée APRÈS le téléchargement
        # (jamais avant : un échec réseau ne doit pas laisser l'utilisateur sans jeu).
        self._uninstall_first = False
        # Les réglages rangés à côté de l'exe, lus avant que l'opération ne les
        # efface (changement de version) ou ne les réécrive (réparation).
        self._reglages_gardes: dict[Path, bytes] = {}
        # Downloaders annulés dont le thread n'a pas fini dans le délai
        # (read réseau bloquant) — gardés vivants jusqu'à leur fin réelle.
        self._zombies: list[Downloader | RemiseAuPropre] = []
        # Mise à jour ou réparation par les paquets (1.6), et les octets de ses paquets déjà finis.
        self._remise: RemiseAuPropre | None = None
        self._recus = (0, 0)
        self._phase = ""  # phase courante (dédupliquée avant émission)
        # Les derniers chiffres émis de l'opération en cours : la carte de la
        # fiche, rebâtie en route (retour sur ce jeu), repartait à 0 % pendant
        # que la barre du bas disait 57 %, et perdait « partie 2 sur 3 ».
        self.derniere_progression: dict[str, tuple] = {}
        # Le jeu qu'un import « Apportez votre copie » est en train de poser (`import_copie_ui`) : une opération
        # comme une autre, une seule à la fois.
        self.importe: GameData | None = None

    def _set_phase(self, phase: str) -> None:
        if phase != self._phase:
            self._phase = phase
            self.phase_changed.emit(phase)

    @property
    def is_busy(self) -> bool:
        """True si un téléchargement, une installation ou un import est en cours."""
        return (self._downloader is not None or self._installer is not None or self._remise is not None
                or self.importe is not None)

    @property
    def active_game(self) -> GameData | None:
        return self.importe or self._active_game

    @property
    def phase(self) -> str:
        """Phase en cours : "controle" | "download" | "verify" | "install" | "finalize" | "".

        Publiée parce qu'un appelant a besoin de savoir CE QUI serait perdu, et
        pas seulement qu'il y a quelque chose en cours : un téléchargement
        interrompu reprend où il s'est arrêté, une installation interrompue est
        à refaire. Deux avertissements différents, une seule source.
        """
        return self._phase

    # ──────────────────── Téléchargement ────────────────────

    def check_disk_space(self, version: GameVersion) -> int | None:
        """Vérifie l'espace disque. Retourne les Mo libres si insuffisant, None si OK."""
        free_mb = self._manager.free_space_mb()
        if free_mb is None:
            return None  # disque non interrogeable → pas de blocage
        besoin = needed_space_mb(version.size_mb,
                                 self._manager.archive_size_mb(version))
        return free_mb if free_mb < besoin else None

    def download(self, game: GameData, version: GameVersion, *,
                 uninstall_first: bool = False) -> None:
        """Lance le téléchargement d'une version de jeu.

        `uninstall_first=True` (mise à jour) : la version installée n'est
        supprimée qu'une fois le téléchargement terminé et vérifié.
        """
        if self.is_busy:
            self.status_message.emit(tr("Un téléchargement ou une installation est déjà en cours."))
            return
        if not version.is_available:
            # Point de passage unique de download / mettre_a_jour / repair :
            # aucun chemin ne doit lancer un Downloader sans source, sous peine
            # du message d'erreur générique qui accuse la connexion réseau.
            log.warning("Version %s de %s sans source de téléchargement", version.version, game.id)
            self.status_message.emit(
                tr("{} n'est pas encore téléchargeable : les fichiers arrivent bientôt.")
                .format(game.name)
            )
            return

        dest = self._manager.chemin_archive(game.id, version)
        # Un fil annulé mais sourd (garé dans `_zombies`) tient encore ce
        # `.part` : sa réponse peut arriver après la relance, ouvrir le fichier
        # en « wb » et y creuser un trou que l'empreinte, calculée sur le FLUX,
        # ne voit pas. On attend qu'il soit vraiment fini (règle de CLAUDE.md).
        if any(z.destination == dest for z in self._zombies):
            log.warning("Téléchargement annulé de %s encore actif — relance refusée", game.id)
            self.status_message.emit(tr("Un téléchargement ou une installation est déjà en cours."))
            return

        self._target_version = version
        self._active_game = game
        self._uninstall_first = uninstall_first
        self._manager.set_game_state(game.id, GameState.DOWNLOADING)
        self._speed_tracker.reset()
        self.status_message.emit(tr("Téléchargement de {} v{}…").format(game.name, version.version))

        # Empreintes : celles du catalogue si renseignées, sinon celles publiées
        # par GitHub (récupérées sans requête dédiée). Vide → vérification sautée.
        sha256, sha256_parts = self._manager.expected_hashes(version)
        if not sha256 and not sha256_parts:
            log.info("Aucune empreinte disponible pour %s v%s — vérification sautée",
                     game.id, version.version)
        self._downloader = Downloader(
            url=version.download_url, destination=dest,
            parts=version.download_parts,
            # Poids RÉEL de l'archive quand GitHub l'a publié : le garde-fou
            # du téléchargeur (×1,5) vise une archive, or `size_mb` est la
            # taille installée — la tolérance valait donc ×3 dans les faits.
            expected_size_mb=self._manager.archive_size_mb(version) or version.size_mb,
            expected_sha256=sha256,
            expected_sha256_parts=sha256_parts,
            parent=self,
        )
        self._downloader.progress.connect(self._on_download_progress)
        self._downloader.download_finished.connect(self._on_download_finished)
        self._downloader.error.connect(self._on_download_error)
        self._downloader.verifying.connect(self._on_verifying)
        if version.download_parts:
            self._downloader.part_info.connect(self._on_part_info)
        # APRÈS l'existence du fil : `is_busy` doit déjà être vrai pour qui
        # écoute. Émis avant, la barre du bas lisait « rien en cours » et restait
        # cachée pendant tout le téléchargement (parcours du 2026-09-30).
        self.derniere_progression = {}
        self.state_changed.emit()
        self._set_phase("download")
        self._downloader.start()

    def cancel_download(self) -> None:
        """Annule le téléchargement en cours."""
        if self._remise is not None:
            self.abandonner_la_remise()
            self.status_message.emit(tr("Opération annulée."))
            return
        dl = self._downloader
        self._downloader = None
        dest: Path | None = None
        if dl is not None:
            dest = dl.destination
            self._disconnect_downloader(dl)
            dl.cancel()
            # Attendre l'arrêt réel du thread : sans ça, un re-téléchargement
            # immédiat rouvre le même .part pendant que l'ancien thread écrit
            # encore → PermissionError (verrou de fichier Windows).
            if dl.wait(3000):
                dl.deleteLater()
            else:
                # Thread bloqué sur un read réseau (timeout jusqu'à 120 s) :
                # nettoyage différé via le QThread.finished natif.
                log.warning("Downloader encore actif après annulation — nettoyage différé")
                self._zombies.append(dl)
                dl.finished.connect(lambda: self._reap_zombie(dl))
        # Nettoyer TOUT ce que ce téléchargement avait semé : le « .part » d'un
        # fichier unique, mais aussi les volumes d'un multi-parts et leur propre
        # « .part ». L'ancien code ne supprimait que `dest.with_suffix(".part")`,
        # un fichier qui n'existe JAMAIS dans le chemin multi-parts : annuler
        # HP5 après la première part laissait 2 Go dans le cache, définitivement
        # et sans que rien ne les montre.
        if dest is not None:
            _supprimer_residus(dest)
        game, _ = self._relacher_operation()
        if game is not None:
            # Re-détecter plutôt que forcer NOT_INSTALLED : pour une mise à jour /
            # réparation annulée, l'ancienne version est toujours installée.
            self._manager.redetect_state(game.id)
        self.state_changed.emit()
        self.status_message.emit(tr("Téléchargement annulé."))

    def cancel_all(self) -> None:
        """Annule toute opération en cours (appelé à la fermeture).

        L'attente n'est PAS facultative et son résultat n'est PAS jetable : un
        thread encore vivant est détruit avec cet objet, ce qui abandonne le
        processus sans un mot. `arreter_a_la_fermeture` borne l'affaire — voir
        `src.core.thread_utils` pour le pourquoi de `terminate()`.

        Les zombies aussi : ils sont déparentés, donc c'est le vidage de la
        liste qui lâche la dernière référence Python, et le thread mourrait
        alors exactement de la même façon.
        """
        if self._downloader is not None:
            self._downloader.cancel()
            arreter_a_la_fermeture(self._downloader, "Téléchargement")
        if self._installer is not None:
            self._installer.cancel()
            arreter_a_la_fermeture(self._installer, "Installation")
        if self._remise is not None:
            self._remise.cancel()
            arreter_a_la_fermeture(self._remise, "Mise à jour par paquets")
        for z in self._zombies:
            arreter_a_la_fermeture(z, "Téléchargement annulé")
        self._zombies.clear()

    def _reap_zombie(self, dl: Downloader | RemiseAuPropre) -> None:
        """Détruit un fil annulé une fois son thread réellement terminé."""
        if dl in self._zombies:
            self._zombies.remove(dl)
        dl.deleteLater()

    def _liberer_downloader(self) -> None:
        """Relâche le downloader depuis le slot de SON signal de fin.

        Oublier la référence ne le détruit pas — il reste enfant de cet objet —
        mais il mourrait avec lui, et ce signal part de `run()` juste avant son
        retour : cf. `liberer_apres_fin`. Sans ça, en plus, chaque téléchargement
        terminé laissait un `QThread` de plus accroché ici jusqu'à la fermeture.
        """
        dl, self._downloader = self._downloader, None
        if dl is not None:
            self._disconnect_downloader(dl)
            liberer_apres_fin(dl)

    def _liberer_installer(self) -> None:
        """Même chose pour l'installer (`install_finished` / `error`)."""
        inst, self._installer = self._installer, None
        if inst is not None:
            self._disconnect_installer(inst)
            liberer_apres_fin(inst)

    def _disconnect_downloader(self, dl: Downloader) -> None:
        """Disconnect symétrique des signaux du downloader."""
        try:
            dl.progress.disconnect(self._on_download_progress)
            dl.download_finished.disconnect(self._on_download_finished)
            dl.error.disconnect(self._on_download_error)
            dl.verifying.disconnect(self._on_verifying)
        except TypeError:
            pass
        try:
            dl.part_info.disconnect(self._on_part_info)
        except TypeError:
            pass

    def _disconnect_installer(self, inst: Installer) -> None:
        """Disconnect symétrique des signaux de l'installer."""
        try:
            inst.progress.disconnect(self._on_install_progress)
            inst.finalizing.disconnect(self._on_finalizing)
            inst.install_finished.disconnect(self._on_install_finished)
            inst.error.disconnect(self._on_install_error)
        except TypeError:
            pass

    # ──────────────────── Installation ────────────────────

    def install(self, game: GameData, archive_path: Path, *, delete_archive: bool = True,
                reglages: dict[Path, bytes] | None = None) -> None:
        """Lance l'installation d'un jeu depuis une archive.

        `reglages` : ceux qu'un changement de version a lus avant de supprimer
        l'ancienne installation ; sinon, ceux qui sont là (réparation).
        """
        self._active_game = game
        self._manager.set_game_state(game.id, GameState.INSTALLING)

        dest = self._manager.config.install_path
        self._reglages_gardes = (reglages if reglages is not None
                                 else reglages_conserves.mettre_de_cote(game, dest))
        config_files = [
            (cf.source, cf.destination)
            for cf in game.post_install.config_files
        ]
        game_dir = dossier_de(game.executable) if game.executable else None
        self._installer = Installer(
            archive_path, dest,
            config_files=config_files,
            game_dir=game_dir,
            delete_archive=delete_archive,
            sous_dossier=game.post_install.sous_dossier,
            parent=self,
        )
        self._installer.progress.connect(self._on_install_progress)
        self._installer.finalizing.connect(self._on_finalizing)
        self._installer.install_finished.connect(self._on_install_finished)
        self._installer.error.connect(self._on_install_error)
        self.state_changed.emit()     # après le fil, comme dans `download`
        self._set_phase("install")
        self._installer.start()

    # ──────────────────── Mise à jour ────────────────────

    def mettre_a_jour(self, game: GameData) -> None:
        """Télécharge l'archive recommandée, PUIS désinstalle l'actuelle (règle 96).

        L'ordre est volontaire : un téléchargement échoué/annulé ne doit jamais
        laisser l'utilisateur sans aucune version installée. Une seule archive
        par jeu depuis le 2026-10-30 (Ludo) : on ne revient plus à une
        ancienne version, on va toujours vers la recommandée.
        """
        if self.is_busy:
            self.status_message.emit(tr("Un téléchargement ou une installation est déjà en cours."))
            return
        if self._par_paquets(game):
            self._comparer(game, maj=True)
            return
        version = game.current_download
        if version is None or not version.is_available:
            self.status_message.emit(tr("Aucune version disponible."))
            return
        self.download(game, version, uninstall_first=self._manager.is_installed(game.id))

    def repair(self, game: GameData) -> None:
        """Compare chaque fichier à l'original et remplace ceux qui diffèrent ; sans table d'empreintes, l'archive
        est retéléchargée et réinstallée par-dessus."""
        if self.is_busy:
            self.status_message.emit(tr("Un téléchargement ou une installation est déjà en cours."))
            return
        if self._par_paquets(game):
            self._comparer(game, maj=False)
            return
        installed = self._manager.installed_version(game.id)
        ver = (game.get_version(installed) if installed else None) or game.current_download
        if ver is None:
            self.status_message.emit(tr("Aucune version disponible."))
            return
        self.status_message.emit(tr("Vérification de {}…").format(game.name))
        self.download(game, ver)

    # ──────────────────── Par les paquets (1.6) ────────────────────

    @staticmethod
    def _par_paquets(game: GameData) -> bool:
        if game.import_ is None:
            return False
        from src.core import import_preparation     # différé : le lecteur Rust, inutile au démarrage
        return import_preparation.par_paquets(game)

    @property
    def prevision(self) -> Prevision | None:
        return self._remise.prevision if self._remise is not None else None

    def _comparer(self, game: GameData, *, maj: bool) -> None:
        """La première passe : ce qui diffère. Une mise à jour s'enchaîne, une réparation attend une réponse."""
        from src.core import import_maj, import_preparation
        from src.core.import_copie import ImportRefuse
        from src.core.import_remise import RemiseAuPropre
        install = self._manager.config.install_path
        try:
            preparation = import_preparation.preparer(game, import_preparation.table_du_jeu(game) or {})
        except ImportRefuse as exc:
            log.warning("%s par les paquets impossible : %s", game.id, exc)
            self.operation_error.emit(
                tr("Échec de la mise à jour") if maj else tr("Échec de la réparation"),
                tr("Cette version du launcher ne sait pas lire les fichiers publiés pour ce jeu. Mettez le launcher "
                   "à jour."), self._ce_qui_reste(game))
            return
        # Un fil annulé mais sourd tient encore le dossier de travail de ce jeu.
        if any(isinstance(z, RemiseAuPropre) and z.game.id == game.id for z in self._zombies):
            self.status_message.emit(tr("Un téléchargement ou une installation est déjà en cours."))
            return
        ancien = import_maj.releve(game.id, self._manager.installed_version(game.id)) if maj else None
        fil = RemiseAuPropre(game, preparation, install, cache_pour(install) / "import" / game.id,
                             maj=maj, ancien=ancien, parent=self)
        for signal, slot in self._signaux(fil):
            signal.connect(slot)
        self._remise, self._active_game, self._recus = fil, game, (0, 0)
        self._manager.set_game_state(game.id, GameState.DOWNLOADING)
        self._speed_tracker.reset()
        self.derniere_progression = {}
        self.status_message.emit(tr("Vérification de {}…").format(game.name))
        self.state_changed.emit()     # après le fil, comme dans `download`
        self._set_phase("controle")
        fil.start()

    def _signaux(self, fil: RemiseAuPropre) -> tuple:
        return ((fil.progress, self._on_remise_progress), (fil.prevue, self._on_remise_prevue),
                (fil.error, self._on_remise_error), (fil.import_finished, self._on_remise_finie))

    def _on_remise_prevue(self, prevision: Prevision) -> None:
        if prevision.maj:
            self.poser_la_remise()
        elif self._active_game is not None:
            self.remise_prevue.emit(self._active_game, prevision)

    def poser_la_remise(self) -> None:
        fil, game = self._remise, self._active_game
        if fil is None or game is None:
            return
        fil.wait(1000)      # la première passe a émis sa fin juste avant de rendre la main
        self._reglages_gardes = fil.reglages_a_reposer(
            reglages_conserves.mettre_de_cote(game, self._manager.config.install_path))
        fil.importer()

    def remettre_avec_copie(self, copie: Path) -> None:
        """La réparation reprend avec la copie du joueur : `remise_prevue` revient avec le nouveau compte."""
        if self._remise is not None:
            self._remise.wait(1000)
            self._set_phase("controle")
            self._remise.avec_copie(copie)

    def abandonner_la_remise(self) -> None:
        fil = self._liberer_remise()
        if fil is None:
            return
        fil.cancel()
        if fil.wait(3000):
            fil.fermer()
            fil.deleteLater()
        else:
            log.warning("Mise à jour par paquets encore active après annulation — nettoyage différé")
            self._zombies.append(fil)
            fil.finished.connect(lambda: self._reap_zombie(fil))
        self._rendre_le_jeu()

    def _liberer_remise(self) -> RemiseAuPropre | None:
        fil, self._remise = self._remise, None
        if fil is not None:
            for signal, slot in self._signaux(fil):
                try:
                    signal.disconnect(slot)
                except TypeError:
                    pass
        return fil

    def _rendre_le_jeu(self) -> GameData | None:
        game, _ = self._relacher_operation()
        if game is not None:
            self._manager.redetect_state(game.id)
        self.state_changed.emit()
        return game

    def _on_remise_progress(self, etape: str, fait: int, total: int) -> None:
        from src.core.import_fil import INVENTAIRE, TELECHARGEMENT
        if self._remise is None or total <= 0:
            return
        if etape != TELECHARGEMENT:
            self._set_phase("controle" if etape == INVENTAIRE else "install")
            self._on_install_progress(min(100, fait * 100 // total))
            return
        # Un paquet après l'autre : un seul compte pour tous.
        finis, dernier = self._recus
        if fait < dernier:
            finis += dernier
        self._recus = (finis, fait)
        prevision = self._remise.prevision
        somme = max(prevision.remise.octets_a_telecharger if prevision is not None else 0, finis + total)
        self._on_download_progress(finis + fait, somme)

    def _on_remise_finie(self, _chemin: str) -> None:
        from src.core.import_preparation import version_importee
        from src.core.post_install import apply_config_files
        fil = self._liberer_remise()
        if fil is None:
            return
        manquants, maj = fil.manquants(), fil.maj
        stats.enregistrer_telechargement(sum(self._recus))
        liberer_apres_fin(fil)
        reglages = self._reglages_gardes
        game, _ = self._relacher_operation()
        if game is None:
            return
        apply_config_files(self._manager.config.install_path, fil.preparation.dossier_jeu,
                           [(cf.source, cf.destination) for cf in game.post_install.config_files],
                           garder_existants=True)
        log.info("%s : %s par les paquets, %d fichier(s) manquant(s)", game.id,
                 "mise à jour" if maj else "réparation", manquants)
        if self._conclure(game, version_importee(game), reglages) and manquants:
            self.remise_partielle.emit(game, manquants)

    def _on_remise_error(self, texte: str) -> None:
        fil = self._liberer_remise()
        if fil is None:
            return
        maj = fil.maj
        fil.fermer()
        liberer_apres_fin(fil)
        game = self._rendre_le_jeu()
        titre = tr("Échec de la mise à jour") if maj else tr("Échec de la réparation")
        self.status_message.emit(titre)
        self.operation_error.emit(titre, texte, self._ce_qui_reste(game))

    # ──────────────────── Callbacks téléchargement ────────────────────

    def _on_verifying(self) -> None:
        """Le downloader vérifie l'empreinte d'un fichier complet (part en cache)."""
        self._set_phase("verify")
        self.status_message.emit(tr("Vérification de l'archive…"))

    def _on_download_progress(self, downloaded: int, total: int) -> None:
        if total <= 0:
            return
        # Le stream a (re)pris → retour en phase téléchargement après une vérification
        self._set_phase("download")
        self._speed_tracker.update(downloaded)
        if not self._speed_tracker.should_update_ui():
            return
        chiffres = (downloaded, total, self._speed_tracker.speed,
                    self._speed_tracker.eta(downloaded, total))
        self.derniere_progression["telechargement"] = chiffres
        self.download_progress.emit(*chiffres)

    def _on_download_finished(self, archive_path_str: str) -> None:
        self._liberer_downloader()
        game = self._active_game
        if game is None:
            return
        # Ce que le launcher a réellement rapatrié, mesuré au disque comme
        # `octets_deja_telecharges` (le seul décompte qui recouvre les volumes
        # multiples). L'archive est encore là : l'installation n'a pas commencé.
        if self._target_version is not None:
            stats.enregistrer_telechargement(
                self._manager.octets_deja_telecharges(game.id, self._target_version))
        # Switch de version : l'ancienne installation n'est supprimée que maintenant,
        # le téléchargement de la nouvelle étant terminé et vérifié.
        reglages = None
        if self._uninstall_first:
            self._uninstall_first = False
            # Lus AVANT la suppression : ils reviennent dans la nouvelle version.
            reglages = reglages_conserves.mettre_de_cote(game, self._manager.config.install_path)
            self._manager.uninstall_game(game.id)  # install() repasse l'état à INSTALLING juste après
        self.status_message.emit(tr("Installation de {}…").format(game.name))
        self.install(game, Path(archive_path_str),
                     delete_archive=self._manager.config.delete_archives, reglages=reglages)

    def _relacher_operation(self) -> tuple:
        """Rend (jeu, version) de l'opération qui s'achève et remet TOUT à zéro.

        Ce ménage se faisait à la main sur QUATRE chemins de sortie (annulation,
        erreur de téléchargement, fin d'installation, erreur d'installation) —
        et ils ne le faisaient déjà pas pareil : `_on_install_finished`
        n'effaçait pas `_uninstall_first`. Ce n'était pas un défaut vivant, le
        drapeau étant consommé plus tôt, dans `_on_download_finished`. Mais
        c'est exactement la forme que prend le prochain : un champ ajouté
        demain sera remis à zéro sur trois chemins et pas sur le quatrième — et
        le quatrième est celui du SUCCÈS, donc le plus fréquent et le moins
        suspecté.

        Rend la version en plus du jeu parce que la fin d'installation en a
        besoin APRÈS le ménage, pour enregistrer ce qui vient d'être posé.
        """
        game, version = self._active_game, self._target_version
        self._active_game = None
        self._target_version = None
        self._uninstall_first = False
        self._reglages_gardes = {}
        self._phase = ""
        self.derniere_progression = {}
        return game, version

    def _on_download_error(self, message: str, echec: Echec | None = None) -> None:
        self._liberer_downloader()
        game, _ = self._relacher_operation()
        if game is not None:
            # Re-détecter : une mise à jour/réparation échouée laisse l'ancienne
            # version installée (la désinstallation n'a lieu qu'après téléchargement).
            self._manager.redetect_state(game.id)
        self.state_changed.emit()
        self.status_message.emit(tr("Erreur : {}").format(message))
        echec = echec or Echec()
        self.operation_error.emit(
            tr("Échec du téléchargement"),
            # La VRAIE cause ; ce qui est conservé va sur la ligne verte. Le texte
            # d'avant accusait la connexion quoi qu'il arrive, disque plein compris.
            explication(echec, avec_reste=False),
            self._ce_qui_reste(game, reste(echec)),
        )

    def _on_part_info(self, current: int, total: int) -> None:
        self.derniere_progression["parties"] = (current, total)
        self.part_info.emit(current, total)

    # ──────────────────── Callbacks installation ────────────────────

    def _on_install_progress(self, pct: int) -> None:
        self.derniere_progression["installation"] = (pct,)
        self.install_progress.emit(pct)

    def _on_finalizing(self) -> None:
        """Extraction finie, travail post-extraction en cours."""
        self._set_phase("finalize")
        self.status_message.emit(tr("Finalisation de l'installation…"))

    def _on_install_finished(self, _path: str) -> None:
        self._liberer_installer()
        reglages = self._reglages_gardes
        game, target_ver = self._relacher_operation()
        if game is not None:
            self._conclure(game, target_ver.version if target_ver else None, reglages)

    def _conclure(self, game: GameData, version: str | None, reglages: dict[Path, bytes]) -> bool:
        """Les fichiers sont posés : réglages, état et version. Faux si le programme du jeu n'est pas là."""
        exe_path = self._manager.config.install_path / game.executable
        if not exe_path.exists():
            log.warning("Exécutable introuvable après extraction : %s", exe_path)
            self._manager.set_game_state(game.id, GameState.NOT_INSTALLED)
            self.state_changed.emit()
            self.status_message.emit(tr("Installation incomplète."))
            self.operation_error.emit(
                tr("Installation incomplète"),
                # 7-Zip a fini sans erreur : l'archive était lisible. Un
                # exécutable qui manque juste après, c'est le plus souvent
                # un antivirus qui l'a retiré (ACT-003).
                tr("L'installation semble incomplète : l'exécutable du jeu est introuvable.\n"
                   "Un antivirus l'a peut-être retiré : consultez sa quarantaine, puis réessayez."),
                self._ce_qui_reste(None),
            )
            return False

        # NB : pas d'apply_ini_patches ici — les .ini live dans Documents
        # et n'existent souvent pas encore à ce stade. Ils seront patchés au lancement.
        if reglages:
            reglages_conserves.reposer(game, self._manager.config.install_path, reglages)
        reglages_conserves.garder_les_origines(game, self._manager.config.install_path)
        self._manager.set_game_state(game.id, GameState.INSTALLED)
        self._manager.save_installed_version(game.id, version)
        self.state_changed.emit()
        self.operation_finished.emit(game)
        return True

    def _on_install_error(self, message: str, cause: str) -> None:
        inst = self._installer
        archive = inst.archive_path if inst is not None else None
        self._liberer_installer()
        game, _ = self._relacher_operation()
        if game is not None:
            self._manager.redetect_state(game.id)
        # Une archive abîmée du CACHE est retirée : sinon le téléchargeur, qui
        # reprend ce qu'il trouve, la resservirait au prochain essai. Une
        # archive choisie par la personne (« installer depuis un fichier »)
        # n'est jamais touchée.
        du_launcher = archive is not None and self._dans_le_cache(archive)
        if cause == "archive" and du_launcher:
            supprimer_archive(archive)
        self.state_changed.emit()
        # Le message de l'installeur est en français et technique : il va au
        # journal. La barre d'état dit l'échec, la boîte dit la cause.
        log.error("Installation échouée (cause : %s) : %s", cause, message)
        self.status_message.emit(tr("Échec de l'installation"))
        archive_gardee = (du_launcher and cause != "archive" and archive is not None
                          and archive.exists())
        self.operation_error.emit(
            tr("Échec de l'installation"),
            explication_installation(cause, archive_du_launcher=du_launcher),
            self._ce_qui_reste(game, tr(
                "L'archive téléchargée reste en cache : un nouvel essai ne la "
                "retélécharge pas.") if archive_gardee else ""),
        )

    def _ce_qui_reste(self, game: GameData | None, premier: str = "") -> str:
        """La ligne verte de la boîte d'échec : ce qui n'a PAS été perdu (règle 112)."""
        phrases = [premier] if premier else []
        if game is not None and self._manager.is_installed(game.id):
            phrases.append(tr("La version déjà installée reste en place."))
        phrases.append(tr("Vos sauvegardes ne sont pas touchées."))
        return " ".join(phrases)

    def _dans_le_cache(self, archive: Path) -> bool:
        try:
            return archive.resolve().parent == self._manager.config.cache_path.resolve()
        except OSError:
            return False
