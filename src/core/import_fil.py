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

import hashlib
import logging
import math
import re
import shutil
import sys
import threading
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Protocol

from PyQt6.QtCore import QObject, QThread, pyqtBoundSignal, pyqtSignal

from src.core.diagnostic_plantage import quarantaine
from src.core.downloader import Downloader
from src.core.extractors import extract_7z
from src.core.echecs import Echec, cause_installation, explication, explication_installation
from src.core.i18n import tr
from src.core.import_copie import (
    IMAGES, MORCEAU, FichierCible, ImportAnnule, ImportRefuse, Inventaire, Piece, RefusDit, poser)
from src.core.import_abd import reconstruire
from src.core.import_paquets import ABD, DepuisPaquets, Paquet
from src.core.import_preparation import Analyse, Preparation, analyser, jeu_porte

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


def telechargeur(paquet: Paquet, destination: Path) -> _Telechargeur:
    """Le `Downloader` du paquet, plafonné à sa taille et vérifié volume par volume quand ses empreintes sont
    connues : un volume corrompu ou démesuré s'arrête au téléchargement, pas à la pose."""
    plafond = math.ceil(paquet.taille / (1024 * 1024))
    volumes = list(paquet.sha256_volumes)
    if len(paquet.urls) > 1:
        return Downloader(None, destination, parts=list(paquet.urls), expected_size_mb=plafond,
                          expected_sha256_parts=volumes or None)
    return Downloader(paquet.urls[0], destination, expected_size_mb=plafond,
                      expected_sha256=volumes[0] if volumes else None)


def extraire_7z(archive: Path, dossier: Path, progression: Callable[[int], None], annule: Callable[[], bool]) -> None:
    extract_7z(archive, dossier, progression, annule)


# Une archive du jeu (une des nôtres gardée, ou la copie d'un joueur) : `.7z`, `.zip`, ou en volumes `.7z.001`, `.002`…
# Elle s'extrait d'abord dans le dossier de travail, puis se relit comme un dossier (Ludo, 2026-12-11).
ARCHIVES = (".7z", ".zip")
_VOLUME = re.compile(r"^(?P<base>.+\.7z)\.(?P<rang>\d{3})$", re.IGNORECASE)
EXTRAIT = "copie.extrait"


def archive_de(source: Path) -> Path | None:
    """L'archive à extraire pour `source` (le premier volume si le joueur en a choisi un autre), None si `source`
    n'est pas une archive."""
    volume = _VOLUME.match(source.name)
    if volume is not None:
        premier = source.with_name(f"{volume['base']}.001")
        if not premier.is_file():
            raise RefusDit(tr("{} : le premier volume de l'archive est introuvable à côté de {}.").format(
                premier.name, source.name))
        return premier
    return source if source.is_file() and source.suffix.lower() in ARCHIVES else None


def archive_dans(dossier: Path, dossier_jeu: str) -> Path | None:
    """L'archive du jeu dans un dossier qui ne sert qu'à la ranger ; None pour tout autre dossier.

    Le sélecteur de dossiers de Windows ne montre aucun fichier : le dossier d'une archive y paraît vide, et choisi
    quand même, il était refusé (Ludo, 2026-12-29). Un sous-dossier, un exe ou une image de disque : un jeu ou un
    disque, à lire tel quel (les CD de HP3 portent des zips). Plusieurs archives : celle qui porte le nom du jeu."""
    archives: list[Path] = []
    try:
        for p in sorted(dossier.iterdir()):
            volume = _VOLUME.match(p.name)
            if p.is_dir() or p.suffix.lower() in (".exe", *IMAGES):
                return None
            if p.suffix.lower() in ARCHIVES or (volume is not None and int(volume["rang"]) == 1):
                archives.append(p)
    except OSError:
        return None
    if len(archives) > 1:
        archives = [p for p in archives if p.name.lower().startswith(dossier_jeu.lower())]
    return archives[0] if len(archives) == 1 else None


class BloqueParAntivirus(RefusDit):
    """L'antivirus a retiré un fichier de la copie : réessayer sans protéger le dossier des jeux échouerait pareil."""


def bloque_par_l_antivirus() -> str:
    return tr("Votre antivirus a bloqué un fichier du jeu.\nProtégez le dossier des jeux, puis réessayez.")


def pour_le_joueur(exc: BaseException, install_path: Path, repli: str = "") -> str:
    """La phrase que la page montre pour un échec : la cause et le remède, traduits ; `repli`, la cause inconnue. Le détail technique part au
    journal (`ImportCopie.run`)."""
    if isinstance(exc, RefusDit):
        return str(exc)
    if isinstance(exc, ImportRefuse):
        return tr("Un fichier n'est pas celui attendu.\nRéessayez ; si ça recommence, le Discord peut vous aider.")
    dossier = next((d for d in (install_path, *install_path.parents) if d.exists()), None)
    try:
        libres = shutil.disk_usage(dossier).free if dossier is not None else None
    except OSError:
        libres = None
    cause = cause_installation(exc, libres)
    if cause == "archive":
        return tr("Cette archive est abîmée ou incomplète.\nVérifiez-la, ou choisissez une autre copie.")
    if cause == "disque_plein":
        return tr("Le disque est plein.\nLibérez de la place, puis réessayez.")
    if cause == "antivirus":
        return bloque_par_l_antivirus()
    if cause in ("acces_refuse", "chemin_long", "outil"):
        return explication_installation(cause)
    return repli or tr("L'import a échoué.\nRéessayez ; si ça recommence, le Discord peut vous aider.")


class ImportCopie(QThread):
    progress = pyqtSignal(str, "qlonglong", "qlonglong")    # étape, fait, total (octets ; % pour l'extraction)
    lecture = pyqtSignal(str)                                # le fichier de la copie en train d'être lu
    error = pyqtSignal(str)
    analyse_finished = pyqtSignal(object)                    # import_preparation.Analyse
    import_finished = pyqtSignal(str)                        # le dossier du jeu posé

    def __init__(self, preparation: Preparation, source: Path, install_path: Path, travail: Path,
                 fabrique: Fabrique = telechargeur, extraire: Extraire = extraire_7z,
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
        self.detail = ""      # la cause technique du dernier échec, pour le rapport
        self.antivirus = False      # le dernier échec vient de l'antivirus : la page ouvre l'aide
        self._lecture = ""
        self._vu = ("", 0)

    @property
    def destination(self) -> Path:
        return self.install_path / self.preparation.dossier_jeu

    def cancel(self) -> None:
        self._annule.set()
        if (dl := self._en_cours) is not None:
            dl.cancel()

    def importer(self) -> None:
        """La seconde passe, après confirmation de l'analyse. Rejouable après un échec : la copie reste ouverte, la
        vérification n'est pas à refaire."""
        if self._analyse is None or self._analyse.refus or self.isRunning():
            return
        self._importer = True
        self.start()

    def jeu_porte(self, tables: Mapping[str, dict[str, Any]]) -> str | None:
        """Après un refus « autre jeu », fil arrêté : le jeu de la série que porte la copie lue (sans la relire)."""
        if self._inventaire is None or self.isRunning():
            return None
        return jeu_porte(tables, self._inventaire)

    def pieces_lues(self) -> list[Piece]:
        """Les fichiers de la copie, pour le rapport ; vide si elle n'a pas pu être lue."""
        return list(self._inventaire.pieces) if self._inventaire is not None else []

    def fermer(self) -> None:
        """Relâche la source du joueur (à la fermeture du dialogue, ou après l'import) ; une archive extraite pour la
        lire s'efface."""
        if self._inventaire is not None:
            self._inventaire.fermer()
            self._inventaire = None
        shutil.rmtree(self.travail / EXTRAIT, ignore_errors=True)

    def run(self) -> None:
        try:
            if self._importer:
                self._importer_tout()
            else:
                self._analyser()
        except ImportAnnule:
            self.fermer()
        except (ImportRefuse, OSError, ValueError, RuntimeError) as exc:     # RuntimeError : 7-Zip a échoué
            log.warning("Import de %s : %s (%r)", self.preparation.jeu, exc, exc.__cause__)
            self.detail = f"{exc!r}, {exc.__cause__!r}"
            self.antivirus = isinstance(exc, BloqueParAntivirus) or cause_installation(exc) == "antivirus"
            if not self._importer:
                self.fermer()
            if not self._annule.is_set():
                self.error.emit(self._phrase(exc))

    def _phrase(self, exc: BaseException) -> str:
        return pour_le_joueur(exc, self.install_path)

    def _analyser(self) -> None:
        self._inventaire = self._ouvrir(self.source)
        self._analyse = analyser(self.preparation, self._inventaire)
        if archive_de(self.source) is not None:
            self._verifier_la_quarantaine(self._analyse)
        self.analyse_finished.emit(self._analyse)

    def _verifier_la_quarantaine(self, analyse: Analyse) -> None:
        """Un fichier retiré aussitôt extrait ne lève rien : la copie paraît seulement incomplète. Seuls comptent les
        fichiers qui manquent au jeu : le journal garde aussi les détections des essais d'avant."""
        manquants = {PurePosixPath(f.chemin).name.lower() for f in analyse.plan.a_telecharger}
        if not manquants or sys.platform != "win32":
            return
        retires = [r for r in quarantaine(self.travail / EXTRAIT) if PureWindowsPath(r).name.lower() in manquants]
        if retires:
            log.warning("Retirés de la copie par l'antivirus : %s", retires)
            raise BloqueParAntivirus(bloque_par_l_antivirus())

    def _ouvrir(self, source: Path) -> Inventaire:
        """Lit la copie du joueur ; une archive s'extrait d'abord dans le dossier de travail."""
        archive = archive_de(source)
        if archive is not None:
            source = self.travail / EXTRAIT
            shutil.rmtree(source, ignore_errors=True)
            self.lecture.emit(archive.name)
            self._extraire(archive, source, lambda pc: self.progress.emit(EXTRACTION, pc, 100), self._annule.is_set)
            if self._annule.is_set():
                raise ImportAnnule
        return Inventaire(source, self._lu, self._annule.is_set, a_nous=archive is not None)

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
            raise RefusDit(tr("Le dossier {} existe déjà : un import ne remplace jamais un jeu présent.").format(
                self.destination))
        with self._paquets(analyse.paquets, analyse.plan.a_telecharger) as depuis:
            poser(analyse.plan, self.destination, depuis, lambda fait, total: self._avance(POSE, fait, total),
                  self._annule.is_set, lambda fait, total: self._avance(VERIFICATION, fait, total))
        self._finir()

    def _finir(self) -> None:
        self.fermer()
        # Le jeu est posé : les paquets du cache ne serviront plus.
        shutil.rmtree(self.travail, ignore_errors=True)
        self.import_finished.emit(str(self.destination))

    @contextmanager
    def _paquets(self, paquets: Iterable[Paquet], voulus: Iterable[FichierCible]) -> Iterator[DepuisPaquets]:
        """Les paquets téléchargés et extraits, le temps de poser ce qu'ils portent. ImportAnnule si annulé."""
        dossiers: list[Path] = []
        try:
            for paquet in paquets:
                archive = self._telecharger(paquet)
                dossier = self.travail / f"{paquet.nom}.extrait"
                shutil.rmtree(dossier, ignore_errors=True)
                dossiers.append(dossier)
                if paquet.sorte == ABD:
                    self._refaire(paquet, archive, dossier)
                else:
                    self._extraire(archive, dossier, lambda pc: self.progress.emit(EXTRACTION, pc, 100),
                                   self._annule.is_set)
                if self._annule.is_set():
                    raise ImportAnnule
            yield DepuisPaquets(dossiers, voulus)
        finally:
            for dossier in dossiers:
                shutil.rmtree(dossier, ignore_errors=True)

    def _pieces(self) -> list[Piece]:
        """Les fichiers d'où un paquet de différences peut tirer ses sources."""
        return self._inventaire.pieces if self._inventaire is not None else []

    def _refaire(self, paquet: Paquet, abd: Path, dossier: Path) -> None:
        """Refait le fichier d'un paquet de différences dans `dossier`, où `DepuisPaquets` le trouvera par son contenu.

        Ses sources sont des fichiers de la copie du joueur. Un fichier d'un dossier (ou de l'archive extraite) se lit
        sur place : `reconstruire` revérifie sa taille et son SHA-256. Un fichier lu en flux (une image, un zip dans
        une image), où le paquet ne peut pas sauter d'une position à l'autre, est d'abord recopié dans le cache,
        SHA-256 vérifié au fil de la copie, puis effacé une fois le fichier refait."""
        par_sha = {p.sha256: p for p in self._pieces()}
        copies = self.travail / f"{paquet.nom}.sources"
        shutil.rmtree(copies, ignore_errors=True)
        copies.mkdir(parents=True)
        try:
            chemins: list[Path] = []
            for rang, sha in enumerate(paquet.sources):
                piece = par_sha.get(sha)
                if piece is None:
                    raise RefusDit(tr("Un fichier de votre copie a changé ou disparu depuis sa lecture.\n"
                                      "Choisissez à nouveau votre copie."))
                if piece.chemin is not None:
                    chemins.append(piece.chemin)
                    continue
                chemin = copies / str(rang)
                h = hashlib.sha256()
                with chemin.open("wb") as sortie:
                    for morceau in piece.lire():
                        if self._annule.is_set():
                            raise ImportAnnule
                        h.update(morceau)
                        sortie.write(morceau)
                if h.hexdigest() != sha:
                    raise RefusDit(tr("Un fichier de votre copie a changé ou disparu depuis sa lecture.\n"
                                      "Choisissez à nouveau votre copie."))
                chemins.append(chemin)
            vu = [-1]

            def pourcent(fait: int, total: int) -> None:
                pc = fait * 100 // max(total, 1)
                if pc != vu[0]:
                    vu[0] = pc
                    self.progress.emit(EXTRACTION, pc, 100)

            reconstruire(abd, dossier / paquet.nom, chemins, pourcent, self._annule.is_set)
        finally:
            shutil.rmtree(copies, ignore_errors=True)

    def _telecharger(self, paquet: Paquet) -> Path:
        """Le chemin de l'archive (premier volume) ; ImportAnnule ou ImportRefuse sinon."""
        self.travail.mkdir(parents=True, exist_ok=True)
        dl = self._fabrique(paquet, self.travail / f"{paquet.nom}.{paquet.sorte}")
        recu: list[str] = []
        echec: list[tuple[str, object]] = []
        dl.progress.connect(lambda fait, total: self.progress.emit(TELECHARGEMENT, fait, total))
        dl.download_finished.connect(recu.append)
        dl.error.connect(lambda message, detail=None, *_: echec.append((str(message), detail)))
        self._en_cours = dl
        try:
            dl.run()        # dans CE fil : ses signaux arrivent ici, en direct
        finally:
            self._en_cours = None
        if self._annule.is_set():
            raise ImportAnnule
        if echec or not recu:
            log.warning("Téléchargement de %s : %s", paquet.nom, echec[0][0] if echec else "interrompu")
            detail = echec[0][1] if echec and isinstance(echec[0][1], Echec) else Echec()
            raise RefusDit(explication(detail, avec_reste=False))
        return Path(recu[0])
