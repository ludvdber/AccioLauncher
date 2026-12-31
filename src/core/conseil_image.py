"""Le préréglage d'image conseillé pour ce PC, d'après sa carte graphique et la taille de son écran.

Une règle simple, pas une mesure : la mémoire d'une carte dédiée suit sa génération d'assez près pour des jeux
de 2001 à 2011, et une puce intégrée ne tient que le préréglage léger. Devant une carte inconnue, aucun conseil
plutôt qu'un mauvais.
"""

import functools
import re

from src.core import diagnostic

LEGERE, EQUILIBREE, MAXIMALE = "legere", "equilibree", "maximale"

_PUCE_INTEGREE = re.compile(r"\bintel\b(?!.*\barc\b)|\bradeon(\(tm\))? (rx )?(vega \d+ |r\d )?(mobile )?graphics\b"
                            r"|\bradeon(\(tm\))? \d{3}m\b", re.IGNORECASE)
_MEMOIRE = re.compile(r" · (\d+) Go\b")
_GO_EQUILIBREE, _GO_MAXIMALE = 3, 8
# Au-delà du 2560×1440, chaque effet coûte plus cher : il faut une carte de plus de mémoire pour tout garder.
_PIXELS_1440P = 2560 * 1440
_GO_MAXIMALE_4K = 12


def prereglage(cartes: list[str], ecran: tuple[int, int] | None) -> str:
    """L'identifiant du préréglage conseillé, ou « » sans carte reconnue (pure).

    `cartes` : les lignes de `diagnostic.cartes_graphiques`. La plus dotée compte : c'est elle que prend le jeu
    sur un portable à deux puces."""
    reelles = [c for c in cartes if not c.endswith(" · virtuel") and not diagnostic.carte_virtuelle(c)]
    dediees = [int(m.group(1)) for c in reelles
               if not _PUCE_INTEGREE.search(c) and (m := _MEMOIRE.search(c)) is not None]
    if not dediees:
        return LEGERE if reelles and all(_PUCE_INTEGREE.search(c) for c in reelles) else ""
    go = max(dediees)
    if go < _GO_EQUILIBREE:
        return LEGERE
    grand = ecran is not None and ecran[0] * ecran[1] > _PIXELS_1440P
    return MAXIMALE if go >= (_GO_MAXIMALE_4K if grand else _GO_MAXIMALE) else EQUILIBREE


@functools.cache
def _cartes() -> tuple[str, ...]:
    """Lues une fois par session : les cartes ne changent pas."""
    return tuple(diagnostic.cartes_graphiques())


def pour_ce_pc(ecran: tuple[int, int] | None) -> str:
    return prereglage(list(_cartes()), ecran)
