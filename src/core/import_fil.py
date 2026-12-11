"""Le fil de l'import « Apportez votre copie » (1.6) : analyser ce que le joueur apporte, puis importer.

Deux passes du MÊME fil (`start` puis, après confirmation, `importer`) : l'inventaire garde la source du joueur ouverte
entre les deux, parce que la pose relit les fichiers retenus (`import_copie.Inventaire`).

1. Analyse : `Inventaire` → `import_preparation.analyser` (reconnaître, planifier, choisir les paquets) ;
   `analyse_finished(Analyse)`.
2. Import : chaque paquet choisi par le `Downloader` du launcher (reprise, HTTPS, poids plafonné), appelé DANS ce fil
   (`run` direct, jamais `start`), extrait par `extract_7z` dans un dossier provisoire du cache, puis
   `import_copie.poser(…, DepuisPaquets(…))` : le jeu est bâti à côté, revérifié à l'octet, et seulement alors mis
   en place sous `install_path/<dossier du jeu>` ; `import_finished(chemin)`.

Signaux : `progress(étape, fait, total)`, `error(message)`, et les deux signaux de fin NOMMÉS (jamais `finished`,
règle 7). Annulable (`cancel`) ; un fil qui ne répond pas se gare (`GameOperations._zombies`, côté interface).
Les paquets téléchargés restent dans le cache sur un échec (le téléchargeur reprendra) ; leurs extractions, jamais.
"""

import logging
import math
import shutil
import threading
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Protocol

from PyQt6.QtCore import QObject, QThread, pyqtBoundSignal, pyqtSignal

from src.core.downloader import Downloader
from src.core.extractors import extract_7z
from src.core.import_copie import MORCEAU, ImportAnnule, ImportRefuse, Inventaire, poser
from src.core.import_paquets import DepuisPaquets, Paquet
from src.core.import_preparation import Analyse, Preparation, analyser, avec_langues

log = logging.getLogger(__name__)

INVENTAIRE, TELECHARGEMENT, EXTRACTION = "inventaire", "telechargement", "extraction"
POSE, VERIFICATION = "pose", "verification"
# Un signal tous les 4 Mio lus ou copiés, pas tous les Mio : un DVD en compte sept mille.
_PAS = 4 * MORCEAU


class _Telechargeur(Protocol):
    """Ce que le fil attend d'un `Downloader` (un faux dans les tests)."""

    progress: pyqtBoundSignal
    download_finished: pyqtBoundSignal
    error: pyqtBoundSignal

    def run(self) -> None: ...
    def cancel(self) -> None: ...


Fabrique = Callable[[Paquet, Path], _Telechargeur]
Extraire = Callable[[Path, Path, Callable[[int], None], Callable[[], bool]], None]


def _telechargeur(paquet: Paquet, destination: Path) -> _Telechargeur:
    """Le `Downloader` du paquet, plafonné à sa taille et vérifié volume par volume quand ses empreintes sont
    connues : un volume corrompu ou démesuré s'arrête au téléchargement, pas à la pose."""
    plafond = math.ceil(paquet.taille / (1024 * 1024))
    volumes = list(paquet.sha256_volumes)
    if len(paquet.urls) > 1:
        return Downloader(None, destination, parts=list(paquet.urls), expected_size_mb=plafond,
                          expected_sha256_parts=volumes or None)
    return Downloader(paquet.urls[0], destination, expected_size_mb=plafond,
                      expected_sha256=volumes[0] if volumes else None)


def _extraire(archive: Path, dossier: Path, progression: Callable[[int], None], annule: Callable[[], bool]) -> None:
    extract_7z(archive, dossier, progression, annule)


class ImportCopie(QThread):
    progress = pyqtSignal(str, "qlonglong", "qlonglong")    # étape, fait, total (octets ; % pour l'extraction)
    lecture = pyqtSignal(str)                                # le fichier de la copie en train d'être lu
    error = pyqtSignal(str)
    analyse_finished = pyqtSignal(object)                    # import_preparation.Analyse
    import_finished = pyqtSignal(str)                        # le dossier du jeu posé

    def __init__(self, preparation: Preparation, source: Path, install_path: Path, travail: Path,
                 fabrique: Fabrique = _telechargeur, extraire: Extraire = _extraire,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.preparation, self.source = preparation, source
        self.install_path, self.travail = Path(install_path), Path(travail)
        self._fabrique, self._extraire = fabrique, extraire
        self._annule = threading.Event()
        self._inventaire: Inventaire | None = None
        self._analyse: Analyse | None = None
        self._importer = False
        self._en_cours: _Telechargeur | None = None
        self._lecture = ""
        self._vu = ("", 0)

    @property
    def destination(self) -> Path:
        return self.install_path / self.preparation.dossier_jeu

    def cancel(self) -> None:
        self._annule.set()
        if (dl := self._en_cours) is not None:
            dl.cancel()

    def importer(self, langues: Iterable[str] = ()) -> None:
        """La seconde passe, après confirmation de l'analyse, avec ces langues en plus de celles de la copie. Rejouable
        après un échec : la copie reste ouverte, la vérification n'est pas à refaire."""
        if self._analyse is None or self._analyse.refus or self.isRunning():
            return
        self._analyse = avec_langues(self.preparation, self._analyse, langues)
        self._importer = True
        self.start()

    def fermer(self) -> None:
        """Relâche la source du joueur (à la fermeture du dialogue, ou après l'import)."""
        if self._inventaire is not None:
            self._inventaire.fermer()
            self._inventaire = None

    def run(self) -> None:
        try:
            if self._importer:
                self._importer_tout()
            else:
                self._analyser()
        except ImportAnnule:
            self.fermer()
        except (ImportRefuse, OSError, ValueError) as exc:
            log.warning("Import de %s : %s", self.preparation.jeu, exc)
            if not self._importer:
                self.fermer()
            if not self._annule.is_set():
                self.error.emit(str(exc))

    def _analyser(self) -> None:
        self._inventaire = Inventaire(self.source, self._lu, self._annule.is_set)
        self._analyse = analyser(self.preparation, self._inventaire)
        self.analyse_finished.emit(self._analyse)

    def _lu(self, origine: str, fait: int, total: int) -> None:
        if origine != self._lecture:
            self._lecture = origine
            self.lecture.emit(origine)
        self._avance(INVENTAIRE, fait, total)

    def _avance(self, etape: str, fait: int, total: int) -> None:
        if etape != self._vu[0] or fait - self._vu[1] >= _PAS or fait >= total:
            self._vu = (etape, fait)
            self.progress.emit(etape, fait, total)

    def _importer_tout(self) -> None:
        analyse = self._analyse
        if analyse is None or self._inventaire is None:
            return
        if self.destination.exists():
            raise ImportRefuse(f"{self.destination} existe déjà")
        dossiers: list[Path] = []
        try:
            for paquet in analyse.paquets:
                archive = self._telecharger(paquet)
                if archive is None:
                    return
                dossier = self.travail / f"{paquet.nom}.extrait"
                shutil.rmtree(dossier, ignore_errors=True)
                self._extraire(archive, dossier, lambda pc: self.progress.emit(EXTRACTION, pc, 100),
                               self._annule.is_set)
                dossiers.append(dossier)
                if self._annule.is_set():
                    return
            depuis = DepuisPaquets(dossiers, analyse.plan.a_telecharger)
            poser(analyse.plan, self.destination, depuis, lambda fait, total: self._avance(POSE, fait, total),
                  self._annule.is_set, lambda fait, total: self._avance(VERIFICATION, fait, total))
        finally:
            for dossier in dossiers:
                shutil.rmtree(dossier, ignore_errors=True)
        self.fermer()
        # Le jeu est posé : les paquets du cache ne serviront plus.
        shutil.rmtree(self.travail, ignore_errors=True)
        self.import_finished.emit(str(self.destination))

    def _telecharger(self, paquet: Paquet) -> Path | None:
        """Le chemin de l'archive (premier volume), None si annulé ; ImportRefuse sur un échec."""
        self.travail.mkdir(parents=True, exist_ok=True)
        dl = self._fabrique(paquet, self.travail / f"{paquet.nom}.7z")
        recu: list[str] = []
        echec: list[str] = []
        dl.progress.connect(lambda fait, total: self.progress.emit(TELECHARGEMENT, fait, total))
        dl.download_finished.connect(recu.append)
        dl.error.connect(lambda message, *_: echec.append(str(message)))
        self._en_cours = dl
        try:
            dl.run()        # dans CE fil : ses signaux arrivent ici, en direct
        finally:
            self._en_cours = None
        if self._annule.is_set():
            return None
        if echec or not recu:
            raise ImportRefuse(echec[0] if echec else f"{paquet.nom} : téléchargement interrompu")
        return Path(recu[0])
