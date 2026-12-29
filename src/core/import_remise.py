"""Le fil qui met à jour ou répare un jeu installé par les paquets (`import_maj`), sur le moteur de l'import.

Deux passes, comme `import_fil.ImportCopie` dont il reprend le téléchargement, l'extraction et les paquets de
différences : `start` constate ce qui diffère et le dit (`prevue`), `importer` le remet en place (`import_finished`).
Le relevé de la version posée suffit à une mise à jour ; sans lui, ou pour réparer, chaque fichier du jeu est lu.
"""

from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from PyQt6.QtCore import QObject, pyqtSignal

from src.core import import_maj, reglages_conserves
from src.core.extractors import extract_7z
from src.core.game_data import GameData
from src.core.i18n import tr
from src.core.import_copie import FichierCible, Piece
from src.core.import_fil import (
    INVENTAIRE, POSE, Extraire, Fabrique, ImportCopie, pour_le_joueur, telechargeur)
from src.core.import_maj import Constat, Remise
from src.core.import_preparation import Preparation


@dataclass(frozen=True)
class Prevision:
    """Ce que dit la première passe, pour l'interface."""

    remise: Remise
    abimes: tuple[FichierCible, ...]     # manquants ou différents sans que le launcher y soit pour rien
    maj: bool                            # une mise à jour, sinon une réparation
    copie: Path | None                   # la copie du joueur déjà donnée


class RemiseAuPropre(ImportCopie):
    prevue = pyqtSignal(object)     # Prevision

    def __init__(self, game: GameData, preparation: Preparation, install_path: Path, travail: Path, *,
                 maj: bool, ancien: dict[str, str] | None = None, copie: Path | None = None,
                 fabrique: Fabrique = telechargeur, extraire: Extraire = extract_7z,
                 parent: QObject | None = None) -> None:
        super().__init__(preparation, copie or Path(), install_path, travail, fabrique, extraire, parent)
        self.game, self.maj, self.ancien, self.copie = game, maj, ancien, copie
        self.prevision: Prevision | None = None
        self._en_place: list[Piece] = []
        self._constat: tuple[Constat, tuple[FichierCible, ...]] | None = None

    @property
    def racine(self) -> Path:
        return import_maj.racine_du_jeu(self.game, self.preparation, self.install_path)

    def importer(self) -> None:
        if self.prevision is None or self.isRunning():
            return
        self._importer = True
        self.start()

    def avec_copie(self, copie: Path) -> None:
        """La première passe, refaite avec la copie du joueur ; le jeu, déjà lu, ne l'est pas une seconde fois."""
        if self.isRunning():
            return
        self.fermer()
        self.copie = copie
        self.start()

    def _phrase(self, exc: BaseException) -> str:
        return pour_le_joueur(exc, self.install_path, tr(
            "L'opération a échoué, le jeu est resté tel qu'il était.\n"
            "Réessayez ; si ça recommence, le Discord peut vous aider."))

    def _pieces(self) -> list[Piece]:
        return [*super()._pieces(), *self._en_place]

    def _analyser(self) -> None:
        import_maj.rattraper(self.racine)
        self._inventaire = self._ouvrir(self.copie) if self.copie is not None else None
        if self._constat is None:
            self._constat = self._constater()
        constat, abimes = self._constat
        self.prevision = Prevision(self._prevoir(constat), abimes, self.maj, self.copie)
        self.prevue.emit(self.prevision)

    def _constater(self) -> tuple[Constat, tuple[FichierCible, ...]]:
        """(ce qui est à poser, ce qui est abîmé)."""
        constat = self._du_releve()
        if constat is not None:
            return constat, ()
        lu = import_maj.depuis_le_dossier(self.game, self.preparation.cible, self.racine, self._annule.is_set,
                                          self._lu_du_jeu)
        constat = lu.avec_les_adaptes()
        self._en_place = import_maj.pieces_en_place(constat, self.racine)
        return constat, lu.a_poser

    def _du_releve(self) -> Constat | None:
        """La différence entre les deux versions, si elle se pose sans autre fichier du joueur."""
        if not self.maj or self.ancien is None:
            return None
        constat = import_maj.depuis_le_releve(self.preparation.cible, self.ancien)
        return constat if not self._prevoir(constat).introuvables else None

    def _prevoir(self, constat: Constat) -> Remise:
        return import_maj.prevoir(constat, self.preparation.paquets, self._pieces())

    def _lu_du_jeu(self, nom: str, fait: int, total: int) -> None:
        self.lecture.emit(nom)
        self._avance(INVENTAIRE, fait, total)

    def _importer_tout(self) -> None:
        prevision = self.prevision
        if prevision is None:
            return
        remise = prevision.remise
        with self._paquets(remise.paquets, remise.des_paquets) as depuis:
            import_maj.poser_par_dessus(remise, self.racine, depuis, self._annule.is_set,
                                        lambda fait, total: self._avance(POSE, fait, total))
        # Même incomplète : tout ce qu'Accio change entre deux versions est posé, la prochaine mise à jour part de là.
        import_maj.garder_le_releve(self.game.id, self.game.version_importee, self.preparation.cible)
        self._finir()

    def reglages_a_reposer(self, gardes: dict[Path, bytes]) -> dict[Path, bytes]:
        """Parmi les réglages mis de côté, ceux dont le fichier va être remplacé. Reposer les autres prendrait le
        fichier du joueur pour celui que livre la version."""
        if self.prevision is None:
            return {}
        poses = {str(self.racine.joinpath(*PurePosixPath(f.chemin).parts)).lower()
                 for f in self.prevision.remise.a_poser}
        voulus: dict[Path, bytes] = {}
        for chemin, origine in reglages_conserves.fichiers(self.game, self.install_path):
            if str(chemin).lower() in poses:
                voulus |= {f: gardes[f] for f in (chemin, origine) if f in gardes}
        return voulus

    def manquants(self) -> int:
        """Après la pose : les fichiers que personne n'a fournis et qui ne sont pas dans le jeu. Un fichier que le
        joueur a remplacé par le sien n'en est pas un."""
        introuvables = self.prevision.remise.introuvables if self.prevision is not None else ()
        return sum(not self.racine.joinpath(*PurePosixPath(f.chemin).parts).is_file() for f in introuvables)
