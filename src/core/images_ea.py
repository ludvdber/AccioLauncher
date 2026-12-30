"""Les images des jeux EA (HP4 à HP6) : archives « BIGF », blocs « SHPI », DXT.

Qt ne lit pas le DXT (vérifié : rien de tel dans `QImageReader.supportedImageFormats`),
d'où ce décodeur, en Rust comme toute la lecture (`accio_lecteurs`, dépôt public accio-lecteurs).
Il sert aux images du folio (512 px chez HP4), aux textures des modèles 3D
(512 px) et aux textures UE2 (jusqu'à 2048 px), et décode sans tenir le GIL.

Un bloc SHPI (relevé sur HP5 et HP6, notes « Format des images ») :

    0x00  « SHPI », taille, nombre d'images, « G354 »
    0x10  par image : nom court (4 octets), décalage de son en-tête depuis le bloc
    en-tête d'image : code (octet bas, bit 7 ignoré), saut vers le bloc attaché
          suivant (24 bits), largeur, hauteur (16 bits), …, mips (4 bits hauts
          de l'octet 15), puis les pixels, niveau 0 d'abord
    blocs attachés : même chaînage ; 0x70 porte le NOM COMPLET de l'image
          (« PT_BDG_POT_CLUBSTAR_CM »), 0x2A la palette d'une image 0x7B

Codes lus ici : 0x60 = DXT1, 0x62 = DXT5. Les pixels rendus sont en B, V, R, A,
l'ordre de `QImage.Format_ARGB32` en mémoire.
"""

from functools import lru_cache
from pathlib import Path

import accio_lecteurs

from src.core.signature import fiable


def entree_big(chemin: Path, nom: str) -> bytes:
    """Le contenu d'une entrée d'une archive EA « BIGF » ; b"" si absente.

    L'index de l'archive (des milliers d'entrées dans `data.big` de 0,7 à 1,6 Go)
    se lit UNE fois tant que le fichier ne change pas : chaque image du folio de
    HP4 et HP5 le relisait et le réanalysait (data.big ×15, data2/3/4.big ×17 sur
    un parcours, banc de rapidité du 2026-11-13). Ensuite, une entrée = un
    déplacement et une lecture de SES octets.
    """
    signature = fiable(chemin.stat())     # une archive qui vient d'être écrite se relit
    index = _lire_index(str(chemin)) if signature is None else _index_big(str(chemin), *signature)
    place = index.get(nom.lower().encode("latin-1"))
    if place is None:
        return b""
    with open(chemin, "rb") as f:
        f.seek(place[0])
        return f.read(place[1])


@lru_cache(maxsize=8)
def _index_big(chemin: str, _mtime: int, _taille: int) -> dict[bytes, tuple[int, int]]:
    return _lire_index(chemin)


def _lire_index(chemin: str) -> dict[bytes, tuple[int, int]]:
    """Nom en minuscules → (début, taille) de chaque entrée ; vide si ce n'est pas une archive BIG."""
    index: dict[bytes, tuple[int, int]] = {}
    for nom, debut, taille in accio_lecteurs.entrees_big(chemin) or ():
        index.setdefault(nom.encode("latin-1").lower(), (debut, taille))
    return index


def images_nommees(flux: bytes) -> dict[str, int]:
    """Nom complet de chaque image des blocs SHPI du flux → position de son en-tête."""
    return dict(accio_lecteurs.noms_shpi(flux))


def image(flux: bytes, q: int, cote_max: int = 128) -> tuple[int, int, bytes] | None:
    """L'image DXT dont l'en-tête est en q, au premier niveau de mip qui tient
    dans `cote_max` : (largeur, hauteur, pixels B V R A), ou None.

    Les côtés sont des multiples de 4 (blocs DXT), au niveau rendu aussi : un
    côté de 6 faisait lever StopIteration ou IndexError au décodage, que les
    appelants n'attrapent pas.
    """
    return accio_lecteurs.image_shpi(flux, q, cote_max)


def dxt1(donnees: bytes, largeur: int, hauteur: int) -> bytes:
    """Pixels B V R A d'une image DXT1 (largeur et hauteur multiples de 4) ; ValueError si tronquée."""
    return accio_lecteurs.decoder_dxt(donnees, largeur, hauteur, True)


def dxt5(donnees: bytes, largeur: int, hauteur: int) -> bytes:
    """Pixels B V R A d'une image DXT5 (largeur et hauteur multiples de 4) ; ValueError si tronquée."""
    return accio_lecteurs.decoder_dxt(donnees, largeur, hauteur, False)
