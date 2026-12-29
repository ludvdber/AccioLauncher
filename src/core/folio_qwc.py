"""Le folio de la Coupe du Monde de Quidditch : cartes, records et défis des maisons.

Le format est lu en Rust (`accio_lecteurs.partie_qwc`, relevé dans `notes/QUIDDITCH.md` de l'atelier), en LECTURE
seule. Le jeu tient un fichier par langue jouée. Seul l'établi est montré : ni le nom des cartes ni celui des maisons
des défis, dont l'ordre dans le fichier n'est pas encore sûr. Les temps à battre sont les mêmes pour les quatre maisons.
"""

import logging
import math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import accio_lecteurs

from src.core import octets_gardes

log = logging.getLogger(__name__)

CARTES = 104
_TAILLE_MAX = 1024 * 1024        # 15 908 octets chez Ludo


@dataclass(frozen=True)
class Defi:
    numero: int                              # 1 à 6
    temps: float | None                      # le meilleur des quatre maisons, en secondes
    a_battre: tuple[float, float, float]     # du plus rapide au plus lent


@dataclass(frozen=True)
class Partie:
    chemin: Path
    ecrite: datetime
    emplacement: int
    lu: bool = False
    cartes: int = 0
    records: int = 0
    defis: tuple[Defi, ...] = ()


def _defis(lus: list[tuple[int, int, int, float, tuple[float, float, float]]]) -> tuple[Defi, ...]:
    par_rang: dict[int, Defi] = {}
    for _maison, rang, _etat, resultat, a_battre in lus:
        temps = resultat if math.isfinite(resultat) and resultat > 0 else None
        garde = par_rang.get(rang)
        if garde is None or (temps is not None and (garde.temps is None or temps < garde.temps)):
            par_rang[rang] = Defi(rang + 1, temps, a_battre)
    return tuple(par_rang[r] for r in sorted(par_rang) if all(map(math.isfinite, par_rang[r].a_battre)))


def releve(chemin: Path, emplacement: int = 1) -> Partie | None:
    """La partie de ce fichier ; None s'il ne s'ouvre pas, `lu` à False s'il ne se comprend pas."""
    try:
        infos = chemin.stat()
        if infos.st_size > _TAILLE_MAX:
            return None
        contenu = octets_gardes.lire(chemin)
    except OSError:
        log.warning("Folio Quidditch : %s illisible", chemin, exc_info=True)
        return None
    ecrite = datetime.fromtimestamp(infos.st_mtime)
    try:
        _possedees, gagnees, records, defis = accio_lecteurs.partie_qwc(contenu)
    except ValueError as exc:
        log.warning("Folio Quidditch : %s : %s", chemin, exc)
        return Partie(chemin, ecrite, emplacement)
    return Partie(chemin, ecrite, emplacement, True, min(gagnees or 0, CARTES), records or 0, _defis(defis))


def chrono(secondes: float) -> str:
    """1'29"8, comme le jeu l'écrit (sans arrondir vers le haut)."""
    dixiemes = int(secondes * 10 + 1e-3)
    return f"{dixiemes // 600}'{dixiemes // 10 % 60:02d}\"{dixiemes % 10}"
