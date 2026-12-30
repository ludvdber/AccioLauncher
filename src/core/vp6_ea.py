"""Sauter dans une cinématique `.vp6` d'EA (HP4 à HP8) sans la casser.

Le conteneur d'EA est une suite de blocs : `MVhd` (l'en-tête), puis une image
par bloc, `MV0K` pour une image complète, `MV0F` pour une image qui ne dit que
ce qui change depuis la précédente. Il n'a pas d'index : le lecteur (FFmpeg)
qui saute au milieu tombe sur une image partielle et décode du bruit, des
pavés verts et roses jusqu'à la fin. Les images complètes sont espacées de 4 s chez HP5,
HP6 et HP8, de 0,4 s chez HP4 ; chez HP7, irrégulièrement (de 10 à 49 s).

Le remède : une copie qui commence à l'image complète la plus proche AVANT le
point voulu, jouée depuis son début. Le lecteur rattrape le reste en avance
rapide sans rien montrer (`VideoPlayer`). La lecture est en Rust (`accio_lecteurs`) ; ici, la copie.
"""

import struct
from dataclasses import dataclass
from pathlib import Path

import accio_lecteurs


@dataclass(frozen=True)
class Index:
    entete: bytes                         # le bloc MVhd tel quel
    images_par_seconde: float
    nombre: int                           # images du fichier
    # (numéro d'image, position du bloc) ; vide pour un en-tête seul (`lire_entete`).
    completes: tuple[tuple[int, int], ...] = ()

    def ms(self, image: int) -> int:
        return round(image * 1000 / self.images_par_seconde)

    @property
    def duree_ms(self) -> int:
        return self.ms(self.nombre)


def lire_entete(chemin: str | Path) -> Index | None:
    """L'en-tête seul (durée comprise : nombre d'images à l'octet 16, cadence à
    24 et 28), sans les images complètes ; None si ce n'est pas un `.vp6` d'EA.

    De quoi lancer la lecture : parcourir les blocs (`indexer`) prenait 0,45 s
    à froid pour une cinématique de HP8, et ne sert qu'aux sauts.
    """
    try:
        lu = accio_lecteurs.entete_vp6(chemin)
    except OSError:
        return None
    if lu is None:
        return None
    entete, num, den, nombre = lu
    return Index(entete, num / den, nombre)


def indexer(chemin: str | Path) -> Index | None:
    """Les images complètes et leur place ; None si ce n'est pas un `.vp6` d'EA.

    En-têtes de blocs seulement, lus en sautant : une cinématique de HP8 pèse
    jusqu'à 330 Mo pour 5 500 blocs.
    """
    try:
        lu = accio_lecteurs.index_vp6(chemin)
    except OSError:
        return None
    if lu is None:
        return None
    (entete, num, den, _), (nombre, completes) = lu
    return Index(entete, num / den, nombre, tuple(completes)) if completes else None


def complete_avant(index: Index, ms: int) -> tuple[int, int]:
    """L'image complète qui précède `ms` : (numéro d'image, position du bloc)."""
    image, position = index.completes[0]
    for numero, pos in index.completes:
        if index.ms(numero) > ms:
            break
        image, position = numero, pos
    return image, position


def sans_copie(index: Index, ms: int) -> bool:
    """Vrai si la copie serait le fichier lui-même : `ms` tombe avant la
    deuxième image complète, et la première ouvre la vidéo."""
    return complete_avant(index, ms) == index.completes[0] and index.completes[0][0] == 0


def copie_depuis(chemin: str | Path, index: Index, ms: int, cible: Path) -> int:
    """Écrit dans `cible` la cinématique à partir de l'image complète qui
    précède `ms` ; rend l'instant de cette image, en millisecondes."""
    image, position = complete_avant(index, ms)
    entete = bytearray(index.entete)
    struct.pack_into("<I", entete, 16, index.nombre - image)
    with open(chemin, "rb") as source, open(cible, "wb") as sortie:
        sortie.write(entete)
        source.seek(position)
        while morceau := source.read(1 << 20):
            sortie.write(morceau)
    return index.ms(image)
