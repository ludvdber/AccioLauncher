"""Les téléchargements d'archives restés en plan avant la 1.6.3, qui ne se finiront plus.

Jusqu'à la 1.6.2, un jeu complet se téléchargeait dans le cache (`hp5_v1.12.7z.001.part`, jusqu'à plusieurs Go) et une
coupure se reprenait plus tard. Les archives n'existent plus : ces morceaux ne servent à rien. Une archive ENTIÈRE
gardée là reste : elle s'importe comme n'importe quelle copie du jeu.
"""

import logging
import re
from collections.abc import Container
from pathlib import Path

log = logging.getLogger(__name__)

_MORCEAU = re.compile(r"(?P<archive>(?P<jeu>[^_]+)_v[A-Za-z0-9.-]+\.7z)(?:\.\d{3})?\.part")


def nettoyer(cache: Path, jeux: Container[str]) -> int:
    """Efface les morceaux des jeux connus, et les volumes déjà reçus de la même archive. Rend les octets libérés."""
    libere = 0
    for morceau in cache.glob("*.7z*.part"):
        nom = _MORCEAU.fullmatch(morceau.name)
        if nom is None or nom["jeu"] not in jeux:
            continue
        for fichier in (morceau, *cache.glob(nom["archive"] + ".[0-9][0-9][0-9]")):
            try:
                octets = fichier.stat().st_size
                fichier.unlink()
                libere += octets
            except OSError as exc:
                log.warning("Reste de téléchargement non effacé (%s) : %s", fichier, exc)
    if libere:
        log.info("Téléchargements inachevés effacés : %d Mo libérés", libere // 1_048_576)
    return libere
