"""Cycle de vie des vérifications de mise à jour, et téléchargement de l'exe.

**Ici, rien qui se voie** : le dispatcher fait tourner des threads et émet des
signaux, `MainWindow` décide ce que ça affiche (bandeau, toast, statut, dialogue).

Trois précautions non négociables :

- **Aucun `QThread` n'est remplacé pendant qu'il tourne** : enfant de la fenêtre,
  il mourrait avec elle (« QThread: Destroyed while thread is still running »,
  abandon du process).
- **Un checker encore bloqué sur un read réseau est déparenté**, pas détruit :
  il survit à la fenêtre et se nettoie sur son `finished` natif.
- **La re-tentative hors ligne est ré-armée à CHAQUE échec**, pas seulement à la
  transition : sinon un câble rebranché après le premier essai ne se verrait
  qu'au prochain démarrage.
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

# Délai avant de re-tester le réseau quand plus rien ne répond : assez court pour
# qu'un câble rebranché se voie vite, assez long pour ne pas marteler l'API GitHub.
OFFLINE_RETRY_MS = 45_000

# Taille maximale de l'exe téléchargé (Mo, avant la marge du Downloader) : environ
# quatre fois les builds actuels (56 Mo sous Windows, 71 Mo pour l'AppImage).
PLAFOND_MISE_A_JOUR_MO = 300

# Checkers encore actifs à la fermeture, gardés vivants jusqu'à leur fin réelle.
# Même contrat que `GameOperations._zombies`.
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
    launcher_update = pyqtSignal(str, str, str, str, str)  # version, url, asset, sha256, nouveautes.json
    update_counts = pyqtSignal(int)               # nb de jeux à mettre à jour
    tables_recues = pyqtSignal()                  # tables d'import neuves
    download_counts = pyqtSignal(dict)            # compteurs ⬇ de GitHub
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
        self.gazette: str = ""

        self._download: Downloader | None = None
        self._speed = SpeedTracker()

        self._offline_retry = QTimer(self)
        self._offline_retry.setSingleShot(True)
        self._offline_retry.timeout.connect(self.start)

    # ──────────────────── Vérifications ────────────────────

    def _new_checker(self, *, forced: bool) -> UpdateChecker:
        catalog = self._manager.catalog
        return UpdateChecker(
            # Une constante, jamais l'adresse que porte le catalogue lui-même.
            catalog_url=liens.CATALOGUE_URL,
            # Forcé : la même version se recharge, une plus ancienne jamais.
            current_catalog_version=catalog.catalog_version,
            installed_versions=self._manager.config.installed_versions,
            parent=self,
            force=forced,
        )

    def start(self) -> None:
        """Lance la vérification de fond. Sans réseau, chaque étape échoue
        proprement et le launcher garde le catalogue qu'il a déjà."""
        if self._checker is not None:
            self._retirer(self._checker)
        self._checker = self._new_checker(forced=False)
        self._checker.catalog_updated.connect(self.catalog_updated)
        self._checker.launcher_update.connect(self.launcher_update)
        self._checker.update_counts.connect(self.update_counts)
        self._checker.tables_recues.connect(self.tables_recues)
        self._checker.download_counts.connect(self._on_download_counts)
        self._checker.network_status.connect(self.network_status)
        self._checker.start()

    def forced_checker(self) -> UpdateChecker:
        """Crée et câble un checker forcé, puis le RETOURNE — sans le démarrer.

        L'appelant y branche ses propres slots avant de le lancer : la durée de
        vie du dialogue des Paramètres ne regarde pas ce module.
        """
        checker = self._new_checker(forced=True)
        self._extra_checkers.append(checker)
        checker.update_counts.connect(self.update_counts)
        checker.tables_recues.connect(self.tables_recues)
        checker.download_counts.connect(self._on_download_counts)
        checker.network_status.connect(self.network_status)
        checker.finished.connect(lambda: self._forget(checker))
        return checker

    def _on_download_counts(self, counts: dict) -> None:
        """Le manager d'abord, la fenêtre ensuite : elle rafraîchit la fiche.

        Brancher le signal directement sur le manager lèverait `SystemError` :
        PyQt garde une référence FAIBLE vers le receveur d'une méthode liée, et
        `GameManager` déclare `__slots__` sans `__weakref__`.
        """
        self._manager.set_download_counts(counts)
        self.download_counts.emit(counts)

    def _forget(self, checker: UpdateChecker) -> None:
        if checker in self._extra_checkers:
            self._extra_checkers.remove(checker)
            # Sans ça, il resterait enfant du dispatcher jusqu'à la fermeture.
            # Appelé depuis son `finished` : il vit peut-être encore (règle 133).
            liberer_apres_fin(checker)

    def _retirer(self, checker: UpdateChecker) -> None:
        """Remplace le checker de fond : l'ancien est arrêté, débranché, détruit.

        Hors ligne, `start()` repart toutes les 45 s : sans ce nettoyage, chaque
        ancien checker resterait enfant du dispatcher, et branché.
        """
        self.shutdown_checker(checker)
        for signal, slot in ((checker.catalog_updated, self.catalog_updated),
                             (checker.launcher_update, self.launcher_update),
                             (checker.update_counts, self.update_counts),
                             (checker.tables_recues, self.tables_recues),
                             (checker.download_counts, self._on_download_counts),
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
                 asset_sha256: str, gazette: str = "") -> None:
        """Retient ce que GitHub a annoncé, pour le clic qui viendra peut-être."""
        self.version = version
        self.url = url
        self.asset_url = asset_url
        self.asset_sha256 = asset_sha256
        # Ce que la version APPORTE : dit avant de proposer de l'installer.
        self.gazette = gazette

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
        # L'empreinte vient de l'API GitHub (`UpdateChecker._check_launcher`) ; sans
        # elle, `can_install_itself` est faux et on n'arrive pas ici. Plafonné :
        # elle ne se vérifie qu'à la fin, un asset démesuré remplirait le disque avant.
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
        """Volume, vitesse et temps restant, par `format_progress_line` comme partout."""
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

        Oublié sans être détruit, il resterait enfant du dispatcher et
        mourrait avec lui, or `download_finished` part de `run()` juste avant
        son retour et précède de peu la fermeture. Cf. `liberer_apres_fin`.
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
            # Enfant du dispatcher : un thread encore vivant serait détruit avec
            # la fenêtre (abandon du processus). On l'attend donc vraiment.
            self._download.cancel()
            arreter_a_la_fermeture(self._download, "Mise à jour du launcher")
            self._download = None
