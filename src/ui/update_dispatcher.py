"""Cycle de vie des vérifications de mise à jour, et téléchargement de l'exe.

Extrait de `main_window.py`, qui portait la création des `UpdateChecker`, leur
arrêt propre, la re-tentative hors ligne, l'état de la mise à jour du launcher
et le téléchargement de son exe — soit deux cents lignes qui ne touchaient aucun
widget.

Le partage avec la fenêtre suit une règle simple : **ici, rien qui se voie**.
Le dispatcher fait tourner des threads et émet des signaux ; c'est `MainWindow`
qui décide ce que ça affiche (bandeau, toast, statut, dialogue). Un
`QMessageBox` posé depuis ce module aurait ramené la fenêtre dans le fichier
qu'on vient d'en sortir.

Trois précautions non négociables sont conservées telles quelles :

- **Aucun `QThread` n'est remplacé pendant qu'il tourne** — il resterait enfant
  de la fenêtre et mourrait avec elle (« QThread: Destroyed while thread is
  still running », abandon du process, « le launcher plante quand on le ferme »).
- **Un checker encore bloqué sur un read réseau est déparenté**, pas détruit :
  il survit à la fenêtre et se nettoie sur son `finished` natif.
- **La re-tentative hors ligne est ré-armée à CHAQUE échec**, pas seulement à la
  transition — sinon un seul essai serait fait, et rebrancher son câble
  laisserait « Télécharger » grisé jusqu'au prochain démarrage.
"""

import logging
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from src.core import liens
from src.core.downloader import Downloader
from src.core.formatting import format_progress_line
from src.core.game_manager import GameManager
from src.core.i18n import tr
from src.core.self_update import (
    apply_update_and_restart, can_self_update, nom_du_telechargement,
)
from src.core.thread_utils import arreter_a_la_fermeture, liberer_apres_fin
from src.core.updater import UpdateChecker
from src.core.speed_tracker import SpeedTracker
from src.ui.utils import open_url

log = logging.getLogger(__name__)

# Délai avant de re-tester le réseau quand plus rien ne répond. Assez court pour
# qu'un câble rebranché se voie tout de suite, assez long pour ne pas marteler
# l'API GitHub — et de toute façon sans coût quand on est réellement hors ligne
# (les requêtes échouent au premier DNS).
OFFLINE_RETRY_MS = 45_000

# Taille maximale de l'exe téléchargé (Mo, avant la marge du Downloader). Les
# builds pèsent 56 Mo (Windows) et 71 Mo (AppImage), plafonds tenus par les tests
# du build : quatre fois plus laisse grandir le launcher sans remplir un disque.
PLAFOND_MISE_A_JOUR_MO = 300

# Checkers encore actifs à la fermeture : déparentés de la fenêtre et gardés
# vivants ici jusqu'à leur fin réelle. Même contrat que GameOperations._zombies.
_orphaned_checkers: list[UpdateChecker] = []


def _reap_checker(checker: UpdateChecker) -> None:
    """Libère un checker orphelin une fois son thread réellement terminé."""
    if checker in _orphaned_checkers:
        _orphaned_checkers.remove(checker)
    checker.deleteLater()


class UpdateDispatcher(QObject):
    """Possède les `UpdateChecker` et le téléchargement de la mise à jour."""

    # ── Résultats des vérifications ──
    catalog_updated = pyqtSignal(object)          # Catalog distant plus récent
    launcher_update = pyqtSignal(str, str, str, str, str)  # version, url, asset, sha256, notes
    update_counts = pyqtSignal(int)               # nb de jeux à mettre à jour
    tables_recues = pyqtSignal()                  # tables d'import neuves
    download_counts = pyqtSignal(dict)            # compteurs ⬇ de GitHub
    asset_sizes = pyqtSignal(dict)                # tailles réelles des archives
    network_status = pyqtSignal(bool)

    # ── Téléchargement de l'exe de mise à jour ──
    launcher_message = pyqtSignal(str)   # texte prêt à poser dans le bandeau
    launcher_busy = pyqtSignal(bool)     # bouton du bandeau à griser
    launcher_ready = pyqtSignal()        # exe en place : la fenêtre doit fermer

    def __init__(self, manager: GameManager, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._manager = manager
        self._checker: UpdateChecker | None = None
        self._extra_checkers: list[UpdateChecker] = []

        # État de la mise à jour du launcher, tel que l'a annoncé GitHub.
        self.version: str = ""
        self.url: str = ""
        self.asset_url: str = ""
        self.asset_sha256: str = ""
        self.notes: str = ""

        self._download: Downloader | None = None
        self._speed = SpeedTracker()

        self._offline_retry = QTimer(self)
        self._offline_retry.setSingleShot(True)
        self._offline_retry.timeout.connect(self.start)

    # ──────────────────── Vérifications ────────────────────

    def _games_asset_urls(self) -> dict[str, list[list[str]]]:
        """Snapshot game_id → versions → URLs d'assets (compteur ⬇, thread-safe)."""
        return {
            entry.game.id: [
                [v.download_url or ""] + list(v.download_parts or [])
                for v in entry.game.versions
            ]
            for entry in self._manager.get_games()
        }

    def _new_checker(self, *, forced: bool) -> UpdateChecker:
        catalog = self._manager.catalog
        return UpdateChecker(
            # L'adresse du catalogue est une constante, jamais celle que porte
            # le catalogue lui-même (audit du 2026-10-29, `liens.CATALOGUE_URL`).
            catalog_url=liens.CATALOGUE_URL,
            # Forcé : la même version se recharge, une plus ancienne jamais. Le
            # « 0 » d'avant acceptait tout, et rétrogradait le catalogue.
            current_catalog_version=catalog.catalog_version,
            installed_versions=self._manager.config.installed_versions,
            games_asset_urls=self._games_asset_urls(),
            parent=self,
            force=forced,
        )

    def start(self) -> None:
        """Lance la vérification de fond.

        Toujours lancée : sans réseau, ou si GitHub répond mal, chaque étape
        échoue proprement et le launcher garde ce qu'il a déjà — le catalogue
        embarqué ou le dernier téléchargé (`load_catalog` prend le plus récent
        des deux). Il n'y a donc rien à gagner à ne pas essayer, et un réglage
        « ne pas vérifier » ne faisait que priver l'utilisateur des empreintes
        SHA-256 qui vérifient ses téléchargements.
        """
        if self._checker is not None:
            self._retirer(self._checker)
        self._checker = self._new_checker(forced=False)
        self._checker.catalog_updated.connect(self.catalog_updated)
        self._checker.launcher_update.connect(self.launcher_update)
        self._checker.update_counts.connect(self.update_counts)
        self._checker.tables_recues.connect(self.tables_recues)
        self._checker.download_counts.connect(self._on_download_counts)
        self._checker.asset_digests.connect(self._on_asset_digests)
        self._checker.asset_sizes.connect(self._on_asset_sizes)
        self._checker.network_status.connect(self.network_status)
        self._checker.start()

    def forced_checker(self) -> UpdateChecker:
        """Crée et câble un checker forcé, puis le RETOURNE — sans le démarrer.

        L'appelant y branche ses propres slots (`catalog_updated`,
        `launcher_update`, retour dans le dialogue des Paramètres) avant de le
        lancer : la durée de vie de ce dialogue ne regarde pas ce module. Le
        retrait de la liste des checkers en cours est déjà branché ici.
        """
        checker = self._new_checker(forced=True)
        self._extra_checkers.append(checker)
        checker.update_counts.connect(self.update_counts)
        checker.tables_recues.connect(self.tables_recues)
        checker.download_counts.connect(self._on_download_counts)
        checker.asset_digests.connect(self._on_asset_digests)
        checker.asset_sizes.connect(self._on_asset_sizes)
        checker.network_status.connect(self.network_status)
        checker.finished.connect(lambda: self._forget(checker))
        return checker

    def _on_asset_digests(self, digests: dict) -> None:
        """Empreintes SHA-256 publiées par GitHub, pour vérifier les archives.

        Reçues dans la même réponse que les compteurs ⬇ : aucune requête
        supplémentaire. Voir `GameManager.expected_hashes`.

        Ce détour par une méthode du dispatcher n'est pas décoratif : brancher
        `checker.asset_digests` directement sur `manager.set_asset_digests`
        lève `SystemError` à la connexion. PyQt garde une référence FAIBLE vers
        le receveur d'une méthode liée, et `GameManager` déclare `__slots__`
        sans `__weakref__` — il n'est donc pas référençable faiblement. Le
        symptôme n'apparaît qu'au premier vrai câblage, jamais à l'import.
        """
        self._manager.set_asset_digests(digests)

    def _on_asset_sizes(self, sizes: dict) -> None:
        """Tailles réelles des archives, reçues dans la même réponse que le reste.

        Le manager d'abord, la fenêtre ensuite : le bouton « TÉLÉCHARGER » porte
        le poids et doit se refaire une fois le vrai chiffre connu. Même détour
        obligatoire que pour les empreintes — `GameManager` n'est pas
        référençable faiblement, une connexion directe lèverait `SystemError`.
        """
        self._manager.set_asset_sizes(sizes)
        self.asset_sizes.emit(sizes)

    def _on_download_counts(self, counts: dict) -> None:
        """Le manager d'abord, la fenêtre ensuite : elle rafraîchit la fiche.

        Même raison que ci-dessus pour ne pas viser le manager directement.
        """
        self._manager.set_download_counts(counts)
        self.download_counts.emit(counts)

    def _forget(self, checker: UpdateChecker) -> None:
        if checker in self._extra_checkers:
            self._extra_checkers.remove(checker)
            # Retiré de la liste, il restait enfant du dispatcher jusqu'à la
            # fermeture : un par clic sur « Vérifier » (audit du 2026-10-29).
            # Appelé depuis son `finished` : il vit peut-être encore (règle 133).
            liberer_apres_fin(checker)

    def _retirer(self, checker: UpdateChecker) -> None:
        """Remplace le checker de fond : l'ancien est arrêté, débranché, détruit.

        Hors ligne, `_offline_retry` relance `start()` toutes les 45 s, et
        chaque ancien checker restait enfant du dispatcher, branché, jusqu'à la
        fermeture : 25 après 20 relances (audit du 2026-10-29).
        """
        self.shutdown_checker(checker)
        for signal, slot in ((checker.catalog_updated, self.catalog_updated),
                             (checker.launcher_update, self.launcher_update),
                             (checker.update_counts, self.update_counts),
                             (checker.tables_recues, self.tables_recues),
                             (checker.download_counts, self._on_download_counts),
                             (checker.asset_digests, self._on_asset_digests),
                             (checker.asset_sizes, self._on_asset_sizes),
                             (checker.network_status, self.network_status)):
            try:
                signal.disconnect(slot)
            except TypeError:
                pass
        # Déparenté par `shutdown_checker` s'il tourne encore : son `finished`
        # natif s'en charge. Sinon, il a fini et part tout de suite.
        if not checker.isRunning():
            checker.deleteLater()

    def schedule_retry(self, online: bool) -> None:
        """Re-teste le réseau tant que rien ne répond. Voir le module."""
        if online:
            self._offline_retry.stop()
        else:
            self._offline_retry.start(OFFLINE_RETRY_MS)

    # ──────────────────── Mise à jour du launcher ────────────────────

    def remember(self, version: str, url: str, asset_url: str,
                 asset_sha256: str, notes: str = "") -> None:
        """Retient ce que GitHub a annoncé, pour le clic qui viendra peut-être."""
        self.version = version
        self.url = url
        self.asset_url = asset_url
        self.asset_sha256 = asset_sha256
        # Ce que la version APPORTE. Proposer de remplacer son propre
        # exécutable sans dire ce qui change, c'est demander une confiance
        # qu'on n'a pas justifiée — et le launcher affiche pourtant le
        # changelog de chaque version de JEU. Il se tenait à une exigence
        # plus basse que ce qu'il distribue.
        self.notes = notes

    @property
    def can_install_itself(self) -> bool:
        """La mise à jour peut-elle s'installer sans passer par le navigateur ?"""
        return bool(self.asset_url) and bool(self.asset_sha256) and can_self_update()

    def download(self) -> None:
        """Auto-update en un clic si possible, sinon ouverture de la page release."""
        if self._download is not None:
            return
        if not self.can_install_itself:
            if self.asset_url and not self.asset_sha256:
                log.warning("Mise à jour v%s : GitHub n'a pas publié d'empreinte pour l'exécutable, "
                            "pas d'installation automatique ; page de release.", self.version)
            if self.url:
                open_url(self.url)
            return
        dest = self._manager.config.cache_path / nom_du_telechargement(self.version)
        dest.unlink(missing_ok=True)
        self.launcher_busy.emit(True)
        self._speed.reset()
        self.launcher_message.emit(tr("Téléchargement de la mise à jour…"))
        # L'empreinte vient de l'API GitHub (cf. UpdateChecker._check_launcher).
        # Sans elle, `can_install_itself` est faux et on n'arrive pas ici : la
        # page de release existe déjà comme repli, donc refuser ne coûte rien
        # (ACT-008). On remplace un exécutable : on ne le fait pas à l'aveugle.
        # Plafonné : l'empreinte ne se vérifie qu'à la fin, et un asset démesuré
        # aurait rempli le disque avant (audit du 2026-11-16).
        self._download = Downloader(
            url=self.asset_url, destination=dest,
            expected_size_mb=PLAFOND_MISE_A_JOUR_MO,
            expected_sha256=self.asset_sha256,
            parent=self,
        )
        self._download.progress.connect(self._on_progress)
        self._download.download_finished.connect(self._on_finished)
        self._download.error.connect(self._on_error)
        self._download.start()

    def _on_progress(self, downloaded: int, total: int) -> None:
        """Pourcentage, volume, VITESSE et temps restant — même ligne que les jeux.

        Un simple pourcentage ne dit pas si le téléchargement avance ou s'il est
        bloqué. `format_progress_line` est la source unique de cette ligne dans
        tout le projet ; la réécrire ici la ferait diverger.
        """
        if total <= 0:
            return
        self._speed.update(downloaded)
        if not self._speed.should_update_ui() and downloaded < total:
            return
        ligne = format_progress_line(downloaded, total, self._speed.speed,
                                     self._speed.eta(downloaded, total))
        self.launcher_message.emit(f"{tr('Téléchargement de la mise à jour…')} {ligne}")

    def _on_finished(self, path_str: str) -> None:
        self._liberer_download()
        self.launcher_busy.emit(False)
        if apply_update_and_restart(Path(path_str)):
            self.launcher_message.emit(tr("Redémarrage…"))
            log.info("Fermeture pour mise à jour vers v%s", self.version)
            self.launcher_ready.emit()
        elif self.url:
            # Mode dev / échec du script : retomber sur la page release.
            open_url(self.url)

    def _on_error(self, message: str, echec=None) -> None:
        # La cause part dans le journal : la page de release s'ouvre de toute
        # façon, mais « disque plein » et « connexion » ne se dépannent pas pareil.
        log.warning("Échec du téléchargement de la mise à jour (%s) : %s",
                    echec.cause if echec is not None else "?", message)
        self._liberer_download()
        self.launcher_busy.emit(False)
        self.launcher_message.emit(
            tr("Le téléchargement a échoué : la page de téléchargement s'ouvre pour l'installer à "
               "la main."))
        if self.url:
            open_url(self.url)

    def _liberer_download(self) -> None:
        """Relâche le downloader depuis le slot de SON signal de fin.

        Oublier la référence ne le détruisait pas : il restait enfant du
        dispatcher, donc mourait avec lui — or `download_finished` précède de
        peu la fermeture (`launcher_ready`), et ce signal part de `run()` juste
        avant son retour. Cf. `liberer_apres_fin`.
        """
        dl, self._download = self._download, None
        if dl is not None:
            for signal, slot in ((dl.progress, self._on_progress),
                                 (dl.download_finished, self._on_finished),
                                 (dl.error, self._on_error)):
                try:
                    signal.disconnect(slot)
                except TypeError:
                    pass
            liberer_apres_fin(dl)

    # ──────────────────── Extinction ────────────────────

    @staticmethod
    def shutdown_checker(checker: UpdateChecker) -> None:
        """Arrête un `UpdateChecker` sans jamais le détruire pendant qu'il tourne.

        Demande l'interruption (honorée entre les étapes réseau de `run()`),
        attend, et si le thread est encore bloqué sur une requête en vol, le
        déparente pour qu'il survive à la destruction de la fenêtre — son
        `finished` natif s'occupe du nettoyage.
        """
        if not checker.isRunning():
            return
        checker.requestInterruption()
        if checker.wait(3000):
            return
        log.warning("UpdateChecker encore actif à la fermeture — nettoyage différé")
        checker.setParent(None)
        _orphaned_checkers.append(checker)
        checker.finished.connect(lambda: _reap_checker(checker))

    def shutdown(self) -> None:
        """À appeler au `closeEvent` : arrête tout, dans le bon ordre.

        Le timer d'abord, sinon il ressusciterait un checker pendant qu'on
        attend justement la fin des threads.
        """
        self._offline_retry.stop()
        if self._checker is not None:
            self.shutdown_checker(self._checker)
        for checker in list(self._extra_checkers):
            self.shutdown_checker(checker)
        self._extra_checkers.clear()
        if self._download is not None:
            # Le résultat de l'attente n'est PAS jetable : ce downloader est
            # enfant du dispatcher, donc un thread encore vivant serait détruit
            # avec la fenêtre — abandon du processus, sans message. Les checkers
            # au-dessus s'en sortent par le déparentage parce qu'ils peuvent
            # survivre à la fenêtre ; un téléchargement en cours, non.
            self._download.cancel()
            arreter_a_la_fermeture(self._download, "Mise à jour du launcher")
            self._download = None
