"""Lire une texture dans un paquet Unreal du jeu INSTALLÉ (HP1 à HP3), et les
objets que lisent les modèles 3D (`maillages_ue1`, `maillages_ue2`).

Et les propriétés d'un objet de sauvegarde (`proprietes`) : l'acteur Harry de
HP1, les gestionnaires de HP3 (paquet Unreal 2, version 129). Dans un paquet
Unreal 2, les structures et les tableaux de structures sont eux-mêmes des
propriétés étiquetées, imbriquées : `Paquet.lues` les rend en valeurs Python
(relevé sur les sauvegardes HP3 de Ludo).

Premier usage : les cartes de sorciers du folio HP1 (`folio.py`), qui vivent
dans `System/HPMenu.u` sous les noms `WizCard<Nom>BigTexture` (256 × 256) et
`WizCard<Nom>SmallTexture` (128 × 128), en 256 couleurs avec palette. Relevé
 sur le HP1 de Ludo : paquet de version 76.

Lecture SEULE et bornée : aucun octet n'est écrit, un paquet de plus de 64 Mo
n'est pas lu, et tout ce qui ne ressemble pas à ce qui a été relevé (autre
format que la palette, taille absurde, table tronquée) rend None au lieu
d'une image fausse. Aucune image du jeu n'est recopiée dans le launcher : elle
est lue chez la personne, dans SA copie.

Le format se lit en Rust (`accio_lecteurs.PaquetUe`), décrit dans le dépôt public accio-lecteurs.
"""

import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import accio_lecteurs

log = logging.getLogger(__name__)

Paquet = accio_lecteurs.PaquetUe

_TAILLE_MAX = 64 * 1024 * 1024
# Le genre d'une propriété étiquetée (`Paquet.proprietes_dans`).
ENTIER, OBJET, CHAINE = 2, 5, 13

# nom, indice, valeur décodée : int, float, str, bool, liste de propriétés
# (structure), liste de listes (tableau de structures), ou bytes si inconnue.
ProprieteLue = tuple[str, int, object]


@dataclass(frozen=True)
class TexturePaletee:
    largeur: int
    hauteur: int
    indices: bytes                                  # un octet par pixel
    palette: tuple[tuple[int, int, int, int], ...]  # (r, v, b, a)
    masquee: bool                                   # l'indice 0 est transparent


def palettee(p: Paquet, nom: str) -> TexturePaletee | None:
    """La texture en 256 couleurs `nom` d'un paquet ouvert ; None pour un autre format."""
    lue = p.texture(nom)
    if lue is None:
        return None
    largeur, hauteur, indices, palette, masquee = lue
    return TexturePaletee(largeur, hauteur, indices, tuple(palette), masquee)


# Quatre : le folio de HP2 lit TROIS paquets à chaque page (hgame.u, 25 Mo ; HP2_Menu.utx ; SpellShapes.utx).
# À deux, chacun chassait le suivant : 65 % des 136 ms d'un changement de partie. Mais ces paquets pèsent
# jusqu'à 59 Mo chacun (+263 Mo après les Collections) : les paquets entiers se rendent à la fermeture d'une page
# et au lancement d'un jeu (`liberer`). Ce qui sert vraiment est petit : les TEXTURES extraites (64 Ko pour une
# carte 256 × 256), gardées à part (`_texture_gardee`).
@lru_cache(maxsize=4)
def _ouvrir(chemin: str, _mtime: float, _taille: int) -> Paquet | None:
    try:
        return Paquet(Path(chemin).read_bytes())
    except (OSError, ValueError):
        log.warning("Paquet Unreal illisible : %s", chemin, exc_info=True)
        return None


def paquet(chemin: Path) -> Paquet | None:
    """Le paquet lu une fois (gardé tant que le fichier ne change pas)."""
    try:
        infos = chemin.stat()
    except OSError:
        return None
    if infos.st_size > _TAILLE_MAX:
        return None
    return _ouvrir(str(chemin), infos.st_mtime, infos.st_size)


def liberer() -> None:
    """Rend la mémoire des paquets entiers (page fermée, jeu lancé). Les textures
    déjà extraites restent : rouvrir la page ne relit aucun paquet."""
    _ouvrir.cache_clear()


# 512 textures : les 101 cartes de HP1 en deux tailles, celles de HP2 et HP3, et les modèles
# des Collections, de 16 à 256 Ko chacune (une carte 256 × 256 en palette : 64 Ko).
@lru_cache(maxsize=512)
def _texture_gardee(chemin: str, _mtime: float, _taille: int, nom: str,
                    trente_deux: bool) -> TexturePaletee | tuple[int, int, bytes] | None:
    p = paquet(Path(chemin))
    if p is None:
        return None
    try:
        return p.texture_32(nom) if trente_deux else palettee(p, nom)
    except ValueError:
        log.warning("Texture %s illisible dans %s", nom, chemin, exc_info=True)
        return None


def _extraire(chemin: Path, nom: str, trente_deux: bool) -> TexturePaletee | tuple[int, int, bytes] | None:
    try:
        infos = chemin.stat()
    except OSError:
        return None
    return _texture_gardee(str(chemin), infos.st_mtime, infos.st_size, nom, trente_deux)


def texture(chemin: Path, nom: str) -> TexturePaletee | None:
    """La texture `nom` du paquet ; None si absente ou pas comme relevé."""
    tex = _extraire(chemin, nom, False)
    return tex if isinstance(tex, TexturePaletee) else None


def texture_32(chemin: Path, nom: str) -> tuple[int, int, bytes] | None:
    """La texture 32 bits `nom` du paquet (B V R A) ; None si absente ou autre."""
    tex = _extraire(chemin, nom, True)
    return tex if isinstance(tex, tuple) else None
