"""La taille du texte de HP3 : ses sous-titres et son livre à la taille de l'écran.

HP3 dessine ces textes avec une police de Windows dont la hauteur, en pixels, est écrite dans
`system/SAPFont.<langue>` : 20, 15, 11 et 9 en 2004, la même sur tous les écrans. En 1440p ils sont
minuscules. Le launcher réécrit ces quatre nombres avant le jeu, au facteur de HP1 et HP2
(`texte_ue1.facteur`) ; le reste du fichier garde ses octets.

Rien n'est gardé de côté : les tailles d'origine de chaque langue sont dans `_TAILLES`, relevées dans
les fichiers livrés. Un fichier remis par une réparation est simplement repris au lancement suivant.
"""

import logging
import re
from pathlib import Path

from src.core.config import Config
from src.core.ecriture_atomique import ecrire_octets_atomique
from src.core.game_data import GameData

log = logging.getLogger(__name__)

JEU = "hp3"
_FICHIER = "sapfont"
_CLES = (b"BigFontSize", b"MedFontSize", b"SmallFontSize", b"TinyFontSize")
# Vu en jeu : à 50, tout s'affiche ; à 60, HP3 s'arrête au menu sur « Critical Error » (DrawTextJustified).
_MAX = 50
_LATIN = (20, 15, 11, 9)
_TAILLES: dict[str, tuple[int, int, int, int]] = {
    ".cze": (20, 16, 12, 10), ".pol": (20, 16, 12, 10), ".tha": (20, 16, 12, 10),
    ".kor": (20, 15, 12, 10), ".sim": (20, 15, 12, 10), ".tra": (20, 15, 12, 10),
    ".jap": (14, 14, 10, 10),
}


def concerne(game_id: str, chemin: Path) -> bool:
    """Ce fichier du jeu est de ceux que le launcher réécrit : une différence avec l'archive est normale."""
    return game_id == JEU and chemin.stem.lower() == _FICHIER


def agrandir(d: bytes, langue: str, facteur: float) -> bytes:
    """Le fichier `d` aux tailles de 2004 multipliées par `facteur`, au plus `_MAX` ; `langue` est son extension."""
    for cle, taille in zip(_CLES, _TAILLES.get(langue.lower(), _LATIN), strict=True):
        d = re.sub(rb"(?im)^(" + cle + rb"[ \t]*=[ \t]*)\d+", rb"\g<1>%d" % min(_MAX, round(taille * facteur)), d)
    return d


def appliquer(game: GameData, config: Config, facteur: float) -> float | None:
    """Pose le facteur dans chaque langue installée ; le rend, ou None si rien n'a pu l'être. Ne lève jamais."""
    dossier = (config.install_path / game.executable).parent
    pose = None
    try:
        for chemin in dossier.iterdir():
            if not concerne(game.id, chemin):
                continue
            avant = chemin.read_bytes()
            apres = agrandir(avant, chemin.suffix, facteur)
            if apres != avant:
                ecrire_octets_atomique(chemin, apres, suffixe=".accio")
                log.info("Texte : %s posé à %.2f×", chemin.name, facteur)
            pose = facteur
    except OSError as exc:
        log.warning("Texte de %s non agrandi (%s)", game.id, exc)
        return None
    return pose
