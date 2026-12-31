"""« Pack de textures », sous « Textures HD » : installer celui qu'on a (zip ou dossier), le remplacer, le retirer.

La pose tourne dans son propre fil, gardé par le module : fermer la page ne l'arrête pas, la rouvrir la
retrouve (`_EN_COURS`). Un pack posé allume le réglage, sinon rien ne changerait dans le jeu.
"""

import logging
import threading
from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QFileDialog, QHBoxLayout, QMenu, QWidget

from src.core import pack_textures
from src.core.config import Config
from src.core.game_data import GameData
from src.core.i18n import tr, trn
from src.ui.composants import bouton

log = logging.getLogger(__name__)


class _Pose(QObject):
    """Une installation en cours, et ce qu'elle dit au fil de l'interface."""

    avance = pyqtSignal(int)          # pour mille
    finie = pyqtSignal(int, str)      # textures posées, message d'échec

    def __init__(self, source: Path, ou: Path) -> None:
        super().__init__()
        self._source, self._ou = source, ou
        self._arret = threading.Event()
        self._dit = -1

    def lancer(self) -> None:
        threading.Thread(target=self._poser, name="pack de textures", daemon=True).start()

    def annuler(self) -> None:
        self._arret.set()

    def _avancer(self, pour_mille: int) -> None:
        if pour_mille // 10 != self._dit:
            self._dit = pour_mille // 10
            self.avance.emit(pour_mille)

    def _poser(self) -> None:
        posees, echec = 0, ""
        try:
            posees = pack_textures.installer(self._source, self._ou, self._avancer, self._arret.is_set)
        except pack_textures.SansTexture:
            echec = tr("Aucune texture reconnue dans ce pack : ses fichiers .dds doivent garder le nom que leur "
                       "donne le jeu.")
        except pack_textures.SourceIllisible as exc:
            log.warning("Pack de textures illisible : %s", exc)
            echec = tr("Ce pack ne se lit pas : le fichier est abîmé, ou protégé par un mot de passe.")
        except OSError as exc:
            log.warning("Pack de textures non posé", exc_info=True)
            echec = tr("Pack non installé : {}").format(exc.strerror or exc)
        self.finie.emit(posees, echec)


_EN_COURS: dict[str, _Pose] = {}


class PackTextures(QWidget):
    """Le bouton de la ligne : installer, l'avancement (un clic annule), ou le pack posé."""

    def __init__(self, game: GameData, config: Config, allumer: Callable[[], None], dire: Callable[[str], None],
                 partie_en_cours: Callable[[], str]) -> None:
        super().__init__()
        self._game, self._ou = game, pack_textures.dossier(game, config)
        self._allumer, self._dire, self._partie_en_cours = allumer, dire, partie_en_cours
        ligne = QHBoxLayout(self)
        ligne.setContentsMargins(0, 0, 0, 0)
        self.bouton = bouton("")
        self.bouton.setAutoDefault(False)
        self.bouton.clicked.connect(self._clic)
        ligne.addWidget(self.bouton)
        self.setFocusProxy(self.bouton)
        if (pose := _EN_COURS.get(game.id)) is not None:
            self._suivre(pose)
        else:
            self._montrer()

    def setAccessibleName(self, nom: str | None) -> None:  # noqa: N802 (Qt)
        super().setAccessibleName(nom)
        self.bouton.setAccessibleDescription(nom)

    def _montrer(self) -> None:
        posees = pack_textures.compter(self._ou)
        self.bouton.setText(trn(posees, "{} texture installée", "{} textures installées").format(posees)
                            if posees else tr("Installer un pack…"))

    def menu(self) -> QMenu:
        menu = QMenu(self)
        for libelle, source in ((tr("Depuis un fichier zip…"), self._zip), (tr("Depuis un dossier…"), self._dossier)):
            menu.addAction(libelle).triggered.connect(lambda _c=False, s=source: self._choisir(s))
        if pack_textures.compter(self._ou):
            menu.addSeparator()
            menu.addAction(tr("Retirer le pack")).triggered.connect(self._retirer)
        menu.aboutToHide.connect(menu.deleteLater)
        return menu

    def _clic(self) -> None:
        if (pose := _EN_COURS.get(self._game.id)) is not None:
            pose.annuler()
            return
        if en_cours := self._partie_en_cours():
            self._dire(tr("Fermez {} avant de changer son pack de textures.").format(en_cours))
            return
        self.menu().popup(self.bouton.mapToGlobal(self.bouton.rect().bottomLeft()))

    def _zip(self) -> str:
        return QFileDialog.getOpenFileName(self, tr("Choisir un pack de textures"), str(_telechargements()),
                                           tr("Pack de textures (*.zip)"))[0]

    def _dossier(self) -> str:
        return QFileDialog.getExistingDirectory(self, tr("Choisir le dossier du pack"), str(_telechargements()))

    def _choisir(self, demander: Callable[[], str]) -> None:
        if source := demander():
            self.installer(Path(source))

    def installer(self, source: Path) -> None:
        pose = _EN_COURS[self._game.id] = _Pose(source, self._ou)
        pose.finie.connect(lambda _n, _e, i=self._game.id: _EN_COURS.pop(i, None))
        self._suivre(pose)
        pose.lancer()

    def _suivre(self, pose: _Pose) -> None:
        self._avancer(0)
        pose.avance.connect(self._avancer)
        pose.finie.connect(self._finir)

    def _avancer(self, pour_mille: int) -> None:
        self.bouton.setText(tr("{} %, annuler").format(pour_mille // 10))

    def _finir(self, posees: int, echec: str) -> None:
        self._montrer()
        self._dire(echec)
        if posees:
            self._allumer()

    def _retirer(self) -> None:
        try:
            pack_textures.retirer(self._ou)
        except OSError as exc:
            log.warning("Pack de textures non retiré", exc_info=True)
            self._dire(tr("Pack non retiré : {}").format(exc.strerror or exc))
        self._montrer()


def _telechargements() -> Path:
    dossier = Path.home() / "Downloads"
    return dossier if dossier.is_dir() else Path.home()
