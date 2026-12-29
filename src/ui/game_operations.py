"""Contrôleur des opérations de jeu : mise à jour et réparation par les paquets, et l'import en cours."""

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from PyQt6.QtCore import QObject, pyqtSignal

from src.core import reglages_conserves, stats
from src.core.config import cache_pour
from src.core.game_data import GameData
from src.core.game_manager import GameManager, GameState
from src.core.i18n import tr
from src.core.thread_utils import arreter_a_la_fermeture, liberer_apres_fin
from src.core.speed_tracker import SpeedTracker

if TYPE_CHECKING:
    from src.core.import_remise import Prevision, RemiseAuPropre

log = logging.getLogger(__name__)


class GameOperations(QObject):
    """Orchestre la mise à jour et la réparation d'un jeu installé, et sait qu'un import est en cours.

    Une opération compare d'abord les fichiers du jeu, puis télécharge et pose ce qui manque (`import_remise`).
    Communique avec la vue via des signaux Qt.
    """

    # Progression téléchargement : (octets téléchargés, octets total, vitesse bytes/s, eta secondes)
    download_progress = pyqtSignal("qlonglong", "qlonglong", float, float)
    # Progression installation : pourcentage 0-100
    install_progress = pyqtSignal(int)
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
    # Phase de l'opération en cours : "controle" | "download" | "install"
    phase_changed = pyqtSignal(str)

    def __init__(self, manager: GameManager, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._manager = manager
        self._speed_tracker = SpeedTracker()
        self._active_game: GameData | None = None
        # Les réglages rangés à côté de l'exe, lus avant que l'opération ne les
        # efface (changement de version) ou ne les réécrive (réparation).
        self._reglages_gardes: dict[Path, bytes] = {}
        # Opérations annulées dont le thread n'a pas fini dans le délai
        # (read réseau bloquant) — gardées vivantes jusqu'à leur fin réelle.
        self._zombies: list[RemiseAuPropre] = []
        # Mise à jour ou réparation par les paquets (1.6), et les octets de ses paquets déjà finis.
        self._remise: RemiseAuPropre | None = None
        self._recus = (0, 0)
        self._phase = ""  # phase courante (dédupliquée avant émission)
        # Les derniers chiffres émis de l'opération en cours : la carte de la
        # fiche, rebâtie en route (retour sur ce jeu), repartait à 0 % pendant
        # que la barre du bas disait 57 %.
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
        """True si une mise à jour, une réparation ou un import est en cours."""
        return self._remise is not None or self.importe is not None

    @property
    def active_game(self) -> GameData | None:
        return self.importe or self._active_game

    @property
    def phase(self) -> str:
        """Phase en cours : "controle" | "download" | "install" | "".

        Publiée parce qu'un appelant a besoin de savoir CE QUI serait perdu, et
        pas seulement qu'il y a quelque chose en cours : un téléchargement
        interrompu reprend où il s'est arrêté, une pose interrompue est
        à refaire. Deux avertissements différents, une seule source.
        """
        return self._phase

    # ──────────────────── Annulation ────────────────────

    def cancel_download(self) -> None:
        """Annule l'opération en cours."""
        if self._remise is not None:
            self.abandonner_la_remise()
            self.status_message.emit(tr("Opération annulée."))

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
        if self._remise is not None:
            self._remise.cancel()
            arreter_a_la_fermeture(self._remise, "Mise à jour par paquets")
        for z in self._zombies:
            arreter_a_la_fermeture(z, "Opération annulée")
        self._zombies.clear()

    def _reap_zombie(self, fil: RemiseAuPropre) -> None:
        """Détruit un fil annulé une fois son thread réellement terminé."""
        if fil in self._zombies:
            self._zombies.remove(fil)
        fil.deleteLater()

    # ──────────────────── Mise à jour et réparation ────────────────────

    def mettre_a_jour(self, game: GameData) -> None:
        """Ne télécharge que ce qui change ; un échec ou une annulation laisse le jeu tel qu'il était (règle 96)."""
        self._comparer(game, maj=True)

    def repair(self, game: GameData) -> None:
        """Compare chaque fichier à l'original et remplace ceux qui diffèrent."""
        self._comparer(game, maj=False)

    @property
    def prevision(self) -> Prevision | None:
        return self._remise.prevision if self._remise is not None else None

    def _comparer(self, game: GameData, *, maj: bool) -> None:
        """La première passe : ce qui diffère. Une mise à jour s'enchaîne, une réparation attend une réponse."""
        from src.core import import_maj, import_preparation
        from src.core.import_copie import ImportRefuse
        from src.core.import_remise import RemiseAuPropre
        if self.is_busy:
            self.status_message.emit(tr("Un téléchargement ou une installation est déjà en cours."))
            return
        titre = tr("Échec de la mise à jour") if maj else tr("Échec de la réparation")
        table = import_preparation.table_du_jeu(game)
        if table is None:       # le catalogue l'épingle, elle n'a pas pu être téléchargée au démarrage
            log.warning("%s : table d'empreintes absente", game.id)
            self.operation_error.emit(titre, tr("La liste des fichiers de ce jeu n'a pas encore pu être téléchargée.\n"
                                                "Vérifiez votre connexion, puis relancez le launcher."),
                                      self._ce_qui_reste(game))
            return
        install = self._manager.config.install_path
        try:
            preparation = import_preparation.preparer(game, table)
        except ImportRefuse as exc:
            log.warning("%s par les paquets impossible : %s", game.id, exc)
            self.operation_error.emit(
                titre,
                tr("Cette version du launcher ne sait pas lire les fichiers publiés pour ce jeu. Mettez le launcher "
                   "à jour."), self._ce_qui_reste(game))
            return
        # Un fil annulé mais sourd tient encore le dossier de travail de ce jeu.
        if any(z.game.id == game.id for z in self._zombies):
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
        # APRÈS l'existence du fil : `is_busy` doit déjà être vrai pour qui écoute. Émis avant, la barre du bas lisait
        # « rien en cours » et restait cachée pendant toute l'opération (parcours du 2026-09-30).
        self.state_changed.emit()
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
        game = self._relacher_operation()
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
        from src.core.post_install import apply_config_files
        fil = self._liberer_remise()
        if fil is None:
            return
        manquants, maj = fil.manquants(), fil.maj
        stats.enregistrer_telechargement(sum(self._recus))
        liberer_apres_fin(fil)
        reglages = self._reglages_gardes
        game = self._relacher_operation()
        if game is None:
            return
        apply_config_files(self._manager.config.install_path, fil.preparation.dossier_jeu,
                           [(cf.source, cf.destination) for cf in game.post_install.config_files],
                           garder_existants=True)
        log.info("%s : %s par les paquets, %d fichier(s) manquant(s)", game.id,
                 "mise à jour" if maj else "réparation", manquants)
        if self._conclure(game, game.version_importee, reglages) and manquants:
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

    # ──────────────────── Progression ────────────────────

    def _on_download_progress(self, downloaded: int, total: int) -> None:
        if total <= 0:
            return
        self._set_phase("download")
        self._speed_tracker.update(downloaded)
        if not self._speed_tracker.should_update_ui():
            return
        chiffres = (downloaded, total, self._speed_tracker.speed,
                    self._speed_tracker.eta(downloaded, total))
        self.derniere_progression["telechargement"] = chiffres
        self.download_progress.emit(*chiffres)

    def _relacher_operation(self) -> GameData | None:
        """Rend le jeu de l'opération qui s'achève et remet TOUT à zéro : un seul ménage pour tous les chemins de
        sortie (fin, échec, annulation), sinon un champ ajouté demain sera oublié sur l'un d'eux."""
        game, self._active_game = self._active_game, None
        self._reglages_gardes = {}
        self._phase = ""
        self.derniere_progression = {}
        return game

    def _on_install_progress(self, pct: int) -> None:
        self.derniere_progression["installation"] = (pct,)
        self.install_progress.emit(pct)

    def _conclure(self, game: GameData, version: str, reglages: dict[Path, bytes]) -> bool:
        """Les fichiers sont posés : réglages, état et version. Faux si le programme du jeu n'est pas là."""
        exe_path = self._manager.config.install_path / game.executable
        if not exe_path.exists():
            log.warning("Exécutable introuvable après la pose : %s", exe_path)
            self._manager.set_game_state(game.id, GameState.NOT_INSTALLED)
            self.state_changed.emit()
            self.status_message.emit(tr("Installation incomplète."))
            self.operation_error.emit(
                tr("Installation incomplète"),
                # Tout a été posé et vérifié : un exécutable qui manque juste
                # après, c'est le plus souvent un antivirus qui l'a retiré (ACT-003).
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

    def _ce_qui_reste(self, game: GameData | None) -> str:
        """La ligne verte de la boîte d'échec : ce qui n'a PAS été perdu (règle 112)."""
        phrases = []
        if game is not None and self._manager.is_installed(game.id):
            phrases.append(tr("La version déjà installée reste en place."))
        phrases.append(tr("Vos sauvegardes ne sont pas touchées."))
        return " ".join(phrases)
