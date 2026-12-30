"""La lecture du JSON du launcher : refusé proprement s'il est abîmé, lu UNE fois tant qu'il ne change pas.

`decoder` et `lire_borne` pour tout ce qui vient d'un disque ou d'ailleurs ; `lire` garde les fichiers de données.

Banc de rapidité, 2026-11-13 : `discographie.json` lu cinq fois au démarrage
(les morceaux, les crédits, les jeux qui ont de la musique, le fond sonore),
`cinematiques.json` deux fois. Le contenu rendu est PARTAGÉ : les appelants
le lisent et en bâtissent leurs propres objets, jamais ne le modifient.
Un fichier écrit il y a moins de 2 s est relu sans être gardé (`signature.fiable`).
"""

import json
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from src.core.signature import fiable


def decoder(texte: str) -> Any:
    """Comme `json.loads`, mais TOUT refus est une ValueError : une imbrication sans fin (`[[[[…`) lève
    RecursionError, que les appelants ne rattrapaient pas tous."""
    try:
        return json.loads(texte)
    except RecursionError as exc:
        raise ValueError("JSON trop imbriqué") from exc


def lire_borne(chemin: Path, maximum: int) -> Any:
    """Le JSON d'un fichier venu d'ailleurs, au plus `maximum` octets : au-delà, ValueError sans le lire en entier.
    OSError si le fichier ne se lit pas."""
    with chemin.open("rb") as f:
        brut = f.read(maximum + 1)
    if len(brut) > maximum:
        raise ValueError(f"fichier de plus de {maximum} octets")
    return decoder(brut.decode("utf-8"))


def moment(valeur: object) -> datetime:
    """Une date d'un journal, en heure locale SANS fuseau ; lève ValueError ou TypeError.

    Une date à fuseau (journal retouché, importé) ferait lever le tri contre les autres, et tout le journal
    tomberait."""
    d = datetime.fromisoformat(str(valeur))
    return d.astimezone().replace(tzinfo=None) if d.tzinfo is not None else d


def lire(chemin: Path) -> object:
    """Le contenu décodé. Lève OSError si le fichier ne se lit pas, ValueError s'il est mal formé."""
    signature = fiable(chemin.stat())
    if signature is None:
        return _decoder(str(chemin))
    return _garde(str(chemin), *signature)


def _decoder(chemin: str) -> object:
    return decoder(Path(chemin).read_text(encoding="utf-8"))


@lru_cache(maxsize=8)
def _garde(chemin: str, _date: int, _taille: int) -> object:
    return _decoder(chemin)
