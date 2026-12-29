"""Le module natif du launcher : les lecteurs Rust des formats des jeux (rust/lecteurs)."""

import os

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

Quat = tuple[float, float, float, float]
Face = tuple[tuple[int, int, int], tuple[UV, UV, UV], int]
Os = tuple[int, Quat, Point, int]                 # nom, rotation, position, parent
Influence = tuple[int, int, float, Point]          # point, os, poids, point dans le repère de l'os

def maillage_ue1(donnees: bytes, debut: int, fin: int, noms: int) -> tuple[
        list[int], list[tuple[int, int]], list[Point], list[Face], list[Os], list[Influence],
        Point, Point, int]:
    """Un `SkeletalMesh` d'Unreal 1 (HP1, HP2) en pose de référence, bornes vérifiées : textures
    (références d'objets), matériaux (drapeaux, rang de la texture), points placés, faces (sommets,
    UV, matériau), os, influences, origine, échelle, animation (référence) ; ValueError hors format."""

def maillage_ue2(donnees: bytes, debut: int, fin: int, noms: int) -> tuple[
        list[int], list[tuple[int, int]], list[Point], list[Face], list[Os], list[Influence],
        tuple[Quat, float, Point], int]:
    """Un `SkeletalMesh` d'Unreal 2 (HP3), debout, l'origine nulle et l'échelle 1 : références des
    matériaux, matériaux, points, faces, os, influences, repère (rotation, échelle, origine),
    animation ; ValueError hors format."""

def tourner(q: Quat, points: tuple[Point, ...]) -> tuple[Point, ...]:
    """Les points tournés par le quaternion `q`."""

class Peau:
    """Les os et la peau d'un modèle, prêts à recalculer ses points à chaque image."""

    def __init__(self, os: list[tuple[Quat, Point, int]], influences: list[Influence],
                 repos: tuple[Point, ...], origine: Point, echelle: Point) -> None:
        """ValueError si un os vient avant son parent ou si un rang sort de ses tableaux."""

    def monde(self, retouches: dict[int, Quat] | None = None,
              locaux: dict[int, tuple[Quat, Point]] | None = None) -> list[tuple[Quat, Point]]:
        """(rotation, position) de chaque os dans le repère du modèle."""

    def points(self, retouches: dict[int, Quat] | None = None,
               locaux: dict[int, tuple[Quat, Point]] | None = None,
               tourner: Quat | None = None) -> tuple[Point, ...]:
        """Les points pondérés par les os posés, tournés par `tourner` s'il est donné."""

def tables_ue(donnees: bytes) -> tuple[list[str], list[tuple[int, int]],
                                       list[tuple[int, int, int, int, int, int]]]:
    """Les tables d'un paquet Unreal (HP1 à HP3) : noms, imports (objet qui le contient, nom),
    exports (classe, parent, nom, drapeaux, taille, position), noms en indices vérifiés ;
    ValueError si le paquet ne se lit pas."""

def bgra_de_palette(indices: bytes, palette: list[tuple[int, int, int, int]], masquee: bool) -> bytes:
    """Pixels B V R A d'une image à palette : un indice hors de la palette est transparent, l'indice 0
    aussi si `masquee`."""

Cles = tuple[tuple[Quat, ...], tuple[Point, ...], tuple[float, ...]]   # rotations, positions, temps

def cles_ue1(donnees: bytes, rotations: int, positions: int, temps: int,
             pistes: list[tuple[int, int, int, int, int, float, float]]) -> list[Cles]:
    """Les clés décodées des pistes d'un mouvement de HP1-HP2 (pistes et tableaux rendus par
    `animation_ue1`) ; ValueError hors du tampon."""

def cles_ue2(donnees: bytes, pistes: list[tuple[int, int, int, int, int, int]], racines: list[bool],
             cadence: float, repere: tuple[Quat, float, Point]) -> list[Cles]:
    """Les clés décodées des pistes d'un mouvement de HP3 (pistes rendues par `animation_ue2`), la
    piste de la racine redressée par `repere` ; ValueError hors du tampon."""


class Empreintes:
    """Les empreintes SHA-256 de `chemins`, calculées en arrière-plan par `fils` fils (0 : les cœurs de la
    machine, au plus 8). Le travail part à la construction."""

    def __init__(self, chemins: list[str] | list[os.PathLike[str]], fils: int = 0) -> None: ...

    @property
    def total(self) -> int:
        """La somme des tailles des fichiers au départ."""

    def avance(self) -> tuple[int, str]:
        """(octets lus, dernier fichier commencé)."""

    def annuler(self) -> None:
        """Arrête les fils au prochain bloc ; les fichiers pas finis rendent l'erreur « annulé »."""

    def fini(self) -> bool: ...

    def resultats(self) -> list[tuple[str, int, str]]:
        """(sha256 hexadécimal, taille, "") ou ("", 0, erreur) pour chaque fichier, dans l'ordre donné ; attend
        la fin sans tenir le GIL. Une seule fois : ValueError ensuite."""

def partie_qwc(donnees: bytes) -> tuple[
        list[tuple[int, int]], int | None, int | None,
        list[tuple[int, int, int, float, tuple[float, float, float]]]]:
    """Une partie de Coupe du Monde de Quidditch : cartes possédées (groupe, rang ; 104 en 15
    groupes), cartes gagnées, records battus (None s'ils n'y sont pas), et les défis des maisons
    (maison, rang, état, temps du joueur, trois temps à battre) ; ValueError hors format."""

def textes_ccd(donnees: bytes, empreintes: list[int]) -> list[str | None]:
    """Les textes d'une langue de Coupe du Monde de Quidditch (`language/*.ccd`) aux empreintes demandées, dans
    l'ordre ; None pour une empreinte absente, ValueError hors format."""

def images_ccd(donnees: bytes, reduction: int) -> list[tuple[str, int, int, bytes]]:
    """Les illustrations d'un groupe de cartes (`VCPC*.ccd`) : (nom, largeur, hauteur, B V R A opaque), réduites
    `reduction` fois (1 à 16) ; ValueError hors format."""
