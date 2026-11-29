"""Le module natif du launcher : les lecteurs Rust des formats des jeux (rust/lecteurs)."""

Point = tuple[float, float, float]
UV = tuple[float, float]

def lire_fpm(donnees: bytes, decalage: int = 0, hausse: float = 0.0, exclure: str = "",
             ) -> tuple[list[Point], list[tuple[tuple[int, int, int], tuple[UV, UV, UV], str]]]:
    """Points et triangles (sommets, UV, texture) du niveau de détail 0 d'un FPM4 ou FPM8 ;
    ValueError si le fichier ne se lit pas comme relevé."""

def decoder_dxt(donnees: bytes, largeur: int, hauteur: int, dxt1: bool) -> bytes:
    """Pixels B V R A d'une image DXT1 ou DXT5 (côtés multiples de 4) ; ValueError si tronquée."""

def a_de_la_transparence(pixels: bytes) -> bool:
    """Vrai si un pixel B V R A au moins a un alpha sous 128."""

Tableau = tuple[int, int]   # (position dans le paquet, nombre d'éléments)

def animation_ue1(donnees: bytes, debut: int, fin: int, noms: int) -> tuple[
        list[int],
        list[tuple[int, int, float, int, list[int], list[tuple[int, int, int, int, int, float, float]]]],
        Tableau, Tableau, Tableau]:
    """En-têtes d'un `Animation` d'Unreal 1 (HP1, HP2), bornes vérifiées : indices des noms des os,
    mouvements (nom, groupe, durée, images, rangs des os, pistes (iq, ip, it, nq, npos, échelle,
    pas)), puis les tableaux des rotations, des positions et des temps ; ValueError hors format."""

def animation_ue2(donnees: bytes, debut: int, fin: int, noms: int) -> tuple[
        list[int],
        list[tuple[int, int | None, int, float, list[int], list[tuple[int, int, int, int, int, int]]]]]:
    """En-têtes d'un `MeshAnimation` d'Unreal 2 (HP3) : indices des noms des os, mouvements (nom,
    groupe ou None, images, cadence, rangs des os, pistes à plat : position et nombre des rotations,
    des positions et des temps) ;
    ValueError hors format."""
