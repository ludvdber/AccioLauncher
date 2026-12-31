"""Lire un modèle 3D (`SkeletalMesh`) dans un paquet Unreal 1 du jeu INSTALLÉ.

Premier usage : la visionneuse des Personnages et du Bestiaire, qui fait
tourner les vrais modèles des jeux. Relevé sur le HP1 de Ludo :
les personnages vivent dans `System/HarryPotter.u` (`skharryMesh`,
`skhermioneMesh`…), les créatures et objets dans `HPModels.u` et `HProps.u`.
La lecture de `skharryMesh` tombe pile sur la fin de l'objet (41 218 octets) :
509 points, 774 coins texturés, 988 faces, 4 matériaux, 92 os.

La pose de référence (les `Points`, déjà placés) se rend telle quelle ; les
mouvements du jeu (`Animation`, l'objet nommé par `DefaultAnimation` du
maillage) se rejouent par les os : `pose(modele, mouvement, t)`.

Format (`USkeletalMesh` d'Unreal 1, paquets version 76 pour HP1, 79 pour HP2) : propriétés, puis les données
de `UMesh` (boîtes, tableaux « paresseux » vides précédés de leur position de
fin, liste des textures, échelle et origine), celles de `ULodMesh` (faces,
coins avec UV sur un octet, matériaux) et enfin celles du squelette.

Format d'un `Animation` (relevé sur HP1 et HP2, 54 + 368
objets lus jusqu'au dernier octet) : os de référence (nom, drapeaux, parent),
mouvements (vitesse racine, durée, os de départ, drapeaux, indices d'os, puis
PAR PISTE seulement des en-têtes : drapeaux, nombre de rotations, de positions
et de temps, échelle des positions, pas de 1/30 s), séquences (nom, groupe,
première image, nombre d'images, notifications, cadence), puis TROIS tableaux
plats que les pistes consomment dans l'ordre : rotations en 3 × int16 (chaque
composante = sin(entier × π/2/32767), w = √(1 − x² − y² − z²) ≥ 0, c'est
`FAnimVec::Quat` d'Engine.dll), positions en 3 × int16 × échelle/32767, temps
en un octet = images depuis la clé d'avant. Les temps sont toujours aussi
nombreux que les rotations ; une piste a une position (fixe) ou autant que de
rotations.

Lecture SEULE et bornée, comme `textures_ue1` : un compte absurde, un indice
hors tableau ou une lecture qui ne finit pas sur la fin de l'objet rend None.
"""

import bisect
import logging
import math
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import cached_property, lru_cache, partial
from pathlib import Path

import accio_lecteurs

from src.core import encyclopedie, textures_ue1
from src.core.textures_ue1 import Paquet

log = logging.getLogger(__name__)

_BRAS_BAISSE = 60.0   # degrés sous l'horizontale au-delà desquels un bras est laissé tel quel
# L'os du haut du bras (fin de son nom) et le mot de l'os du coude, son enfant.
_BRAS_PAR_JEU = ((("l upperarm", "r upperarm"), "forearm"), (("lshoulder", "rshoulder"), "elbow"))
# Drapeaux de polygone d'un matériau (`EPolyFlags` d'Unreal 1).
PF_DEUX_FACES, PF_TRANSLUCIDE, PF_MASQUE = 0x100, 0x4, 0x2

Point = tuple[float, float, float]
UV = tuple[float, float]
Quat = tuple[float, float, float, float]   # x, y, z, w


@dataclass(frozen=True)
class Face:
    sommets: tuple[int, int, int]   # indices dans `Maillage.points`
    uv: tuple[UV, UV, UV]           # de 0 à 1 sur la texture
    materiau: int                   # indice dans `Maillage.materiaux`


@dataclass(frozen=True)
class Materiau:
    texture: str      # nom de l'objet texture, vide s'il n'y en a pas
    drapeaux: int     # `PF_*`


@dataclass(frozen=True)
class Os:
    nom: str
    rotation: Quat         # par rapport au parent, telle qu'écrite (voir `poser`)
    position: Point        # dans le repère du parent
    parent: int            # lui-même pour la racine


@dataclass(frozen=True)
class Influence:
    point: int
    os: int
    poids: float           # de 0 à 1 ; la somme par point vaut 1
    local: Point           # le point dans le repère de l'os


@dataclass(frozen=True)
class Maillage:
    points: tuple[Point, ...]       # repère du modèle, Z vers le haut, origine retirée
    faces: tuple[Face, ...]
    materiaux: tuple[Materiau, ...]
    squelette: tuple[Os, ...] = ()
    influences: tuple[Influence, ...] = ()
    origine: Point = (0.0, 0.0, 0.0)
    echelle: Point = (1.0, 1.0, 1.0)
    animation: str = ""             # l'objet `Animation` par défaut du maillage, vide sans
    cadre: tuple[Point, Point] | None = None   # les deux coins que la visionneuse cadre ; None : tout le modèle

    @cached_property
    def peau(self) -> accio_lecteurs.Peau:
        """Les os et la peau en Rust, bâtis au premier usage : recalculer les points d'une image
        prenait de 1,7 à 3,6 ms de GIL en Python, à chaque image de la visionneuse."""
        return accio_lecteurs.Peau([(o.rotation, o.position, o.parent) for o in self.squelette],
                                   [(i.point, i.os, i.poids, i.local) for i in self.influences],
                                   self.points, self.origine, self.echelle)


@dataclass(frozen=True)
class Piste:
    """Les clés d'un os dans un mouvement, dans le repère du parent et la
    convention du squelette de référence (rotations prises conjuguées)."""
    rotations: tuple[Quat, ...]
    positions: tuple[Point, ...]    # une seule (fixe) ou autant que de rotations
    temps: tuple[float, ...]        # secondes depuis le début, croissants, une par rotation


@dataclass(frozen=True)
class Mouvement:
    nom: str                        # tel que le jeu le nomme (« walk », « breath »)
    groupe: str
    duree: float                    # secondes
    images: int
    os: tuple[str, ...]             # le nom de l'os de chaque piste, dans l'ordre de l'animation
    # Les pistes, ou de quoi les décoder au PREMIER usage : décoder les 59
    # mouvements de chacun des 27 modèles de HP2 prenait 3 s de GIL au fil de
    # l'onglet Personnages, et la fenêtre se figeait jusqu'à 1,5 s.
    # On n'en joue qu'un à la fois.
    source: tuple[Piste, ...] | Callable[[], tuple[Piste, ...]] = field(default=(), repr=False, compare=False)

    @cached_property
    def pistes(self) -> tuple[Piste, ...]:
        return self.source() if callable(self.source) else self.source

    def piste(self, nom_os: str) -> Piste | None:
        """La première piste de l'os `nom_os` (noms sans casse, comme le moteur)."""
        voulu = nom_os.lower()
        return next((p for n, p in zip(self.os, self.pistes, strict=True) if n.lower() == voulu), None)


@dataclass(frozen=True)
class Animation:
    nom: str
    mouvements: tuple[Mouvement, ...]


def lire(p: Paquet, nom: str) -> Maillage | None:
    """Le `SkeletalMesh` `nom` du paquet, en pose de référence. Tout l'objet se lit et se vérifie
    en Rust (`accio_lecteurs.maillage_ue1`) ; les noms se résolvent ici."""
    objet = p.objet(nom, "SkeletalMesh")
    if objet is None:
        return None
    debut, fin = objet
    textures, materiaux, points, faces, os_, influences, origine, echelle, animation = (
        accio_lecteurs.maillage_ue1(p.donnees, debut, fin, len(p.noms)))
    noms = [p.nom_objet(r) for r in textures]
    return Maillage(
        tuple(points), tuple(Face(*f) for f in faces),
        tuple(Materiau(_sans_none(noms[rang] if 0 <= rang < len(noms) else ""), drapeaux)
              for drapeaux, rang in materiaux),
        tuple(Os(p.noms[n], q, v, parent) for n, q, v, parent in os_),
        tuple(Influence(*i) for i in influences), origine, echelle,
        _sans_none(p.nom_objet(animation) if animation else ""))


def _sans_none(nom: str) -> str:
    """Le nom d'un objet, vide pour la référence nulle du paquet (« None »)."""
    return "" if nom == "None" else nom


def lire_animation(p: Paquet, nom: str) -> Animation | None:
    """L'objet `Animation` `nom` du paquet, toutes clés décodées ; None s'il
    n'y est pas. Lecture bornée : tout écart au format relevé lève ValueError.

    Les en-têtes (os, mouvements, pistes, séquences) et toutes les bornes se
    lisent en Rust (`accio_lecteurs.animation_ue1`) ; les clés se
    décodent en Rust aussi (`cles_ue1`), quand on joue le mouvement."""
    objet = p.objet(nom, "Animation")
    if objet is None:
        return None
    debut, fin = objet
    noms_os, lus, (dq, _), (dp, _), (dt, _) = accio_lecteurs.animation_ue1(p.donnees, debut, fin, len(p.noms))
    os_ = [p.noms[i] for i in noms_os]
    return Animation(nom, tuple(
        Mouvement(p.noms[nom_seq], p.noms[groupe], duree, images, tuple(os_[r] for r in rangs),
                  partial(_pistes, p.donnees, dq, dp, dt, plan))
        for nom_seq, groupe, duree, images, rangs, plan in lus))


def _pistes(d: bytes, dq: int, dp: int, dt: int,
            plan: list[tuple[int, int, int, int, int, float, float]]) -> tuple[Piste, ...]:
    """Les clés d'un mouvement, décodées à la demande en Rust (bornes déjà vérifiées)."""
    return tuple(Piste(*cles) for cles in accio_lecteurs.cles_ue1(d, dq, dp, dt, plan))


def _lerp(a: Point, b: Point, k: float) -> Point:
    return a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k


def _nlerp(a: Quat, b: Quat, k: float) -> Quat:
    """Entre deux rotations proches : le mélange normalisé, par le chemin court."""
    if a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3] < 0:
        b = (-b[0], -b[1], -b[2], -b[3])
    x, y, z, w = (a[i] + (b[i] - a[i]) * k for i in range(4))
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    return x / n, y / n, z / n, w / n


def _cle(piste: Piste, t: float) -> tuple[Quat, Point]:
    """La rotation et la position de la piste à l'instant `t` (interpolées)."""
    temps = piste.temps
    if t <= temps[0] or len(temps) == 1:
        rang, k = 0, 0.0
    elif t >= temps[-1]:
        rang, k = len(temps) - 1, 0.0
    else:
        rang = bisect.bisect_right(temps, t) - 1
        ecart = temps[rang + 1] - temps[rang]
        k = (t - temps[rang]) / ecart if ecart > 0 else 0.0
    suivant = min(rang + 1, len(temps) - 1)
    q = _nlerp(piste.rotations[rang], piste.rotations[suivant], k) if k else piste.rotations[rang]
    if len(piste.positions) == 1:
        v = piste.positions[0]
    else:
        v = _lerp(piste.positions[rang], piste.positions[suivant], k) if k else piste.positions[rang]
    return q, v


def pose(modele: Maillage, mouvement: Mouvement, t: float) -> tuple[Point, ...]:
    """Les points du modèle à l'instant `t` du mouvement, rejoué en boucle ;
    un os sans piste garde sa pose de référence."""
    if not modele.influences or not mouvement.pistes:
        return modele.points
    if mouvement.duree > 0:
        t %= mouvement.duree
    # Les os se nomment sans casse et un squelette peut porter deux fois le même
    # nom (le Rogue de HP2 : 121 os, 111 pistes) : chaque piste va au premier os
    # de son nom encore libre, dans l'ordre, comme le moteur apparie les siens.
    libres: dict[str, list[int]] = {}
    for rang, o in enumerate(modele.squelette):
        libres.setdefault(o.nom.lower(), []).append(rang)
    locaux: dict[int, tuple[Quat, Point]] = {}
    for nom_os, piste in zip(mouvement.os, mouvement.pistes, strict=True):
        rangs = libres.get(nom_os.lower())
        if rangs and piste.rotations:
            locaux[rangs.pop(0)] = _cle(piste, t)
    return modele.peau.points(locaux=locaux)


def rotation_entre(de: Point, vers: Point) -> Quat:
    """La rotation la plus courte qui tourne la direction `de` vers `vers`."""
    def unite(v: Point) -> Point:
        n = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2) or 1.0
        return v[0] / n, v[1] / n, v[2] / n
    a, b = unite(de), unite(vers)
    c = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
    w = 1.0 + a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
    if w < 1e-6:
        return 0.0, 0.0, 1.0, 0.0   # demi-tour autour de Z
    n = math.sqrt(c[0] ** 2 + c[1] ** 2 + c[2] ** 2 + w * w)
    return c[0] / n, c[1] / n, c[2] / n, w / n


def os_monde(modele: Maillage, retouches: dict[int, Quat] | None = None,
             locaux: dict[int, tuple[Quat, Point]] | None = None) -> list[tuple[Quat, Point]]:
    """(rotation, position) de chaque os dans le repère du modèle. Une retouche
    tourne l'os sur place, ses enfants avec lui ; `locaux` remplace la rotation
    et la position d'un os par rapport à son parent (les clés d'un mouvement).

    Toutes les rotations se prennent conjuguées, racine comprise : ainsi
    recalculés, les points des 79 modèles des fiches de HP1 et HP2 retombent
    sur leur pose de référence à 0,05 unité près (relevé ; la
    racine de Harry vaut l'identité et ne tranchait pas, celle de McGonagall
    si). Le calcul est en Rust (`Maillage.peau`)."""
    return modele.peau.monde(retouches, locaux)


def poser(modele: Maillage, retouches: dict[int, Quat] | None = None,
          tourner: Quat | None = None) -> tuple[Point, ...]:
    """Les points recalculés par les os retouchés, dans le repère de `points`, puis tournés par
    `tourner` s'il est donné.

    Un point qu'aucun os ne porte garde sa place de repos : sans poids, la
    somme nulle le jetait en `-origine × échelle`, une pointe hors du modèle.
    """
    if not modele.influences:
        return tourner_points(tourner, modele.points) if tourner is not None else modele.points
    return modele.peau.points(retouches, tourner=tourner)


def tourner_points(q: Quat, points: tuple[Point, ...]) -> tuple[Point, ...]:
    """Les points tournés par `q` (en Rust : une image de la visionneuse en tourne des milliers)."""
    return accio_lecteurs.tourner(q, points)


def _os_lateraux(modele: Maillage, suffixe: str) -> tuple[int, int] | None:
    noms = [o.nom.lower() for o in modele.squelette]
    gauche = next((k for k, n in enumerate(noms) if n.endswith("l " + suffixe)), None)
    droite = next((k for k, n in enumerate(noms) if n.endswith("r " + suffixe)), None)
    return (gauche, droite) if gauche is not None and droite is not None else None


def face(modele: Maillage) -> Quat | None:
    """La rotation autour de Z qui tourne le modèle face à la caméra : sa
    gauche vers +Y, comme Harry. Une dizaine de personnages de HP1 (Rogue,
    Malefoy, Vernon…) ont leur squelette tourné d'un quart de tour. None sans
    cuisses ni bras nommés `L …` / `R …`, ou déjà de face."""
    paire = _os_lateraux(modele, "thigh") or _os_lateraux(modele, "upperarm")
    if paire is None:
        return None
    monde = os_monde(modele)
    (gx, gy, _), (dx, dy, _) = monde[paire[0]][1], monde[paire[1]][1]
    lateral = (gx - dx, gy - dy, 0.0)
    if math.hypot(lateral[0], lateral[1]) < 1e-6 or abs(math.atan2(-lateral[0], lateral[1])) < 0.05:
        return None
    return rotation_entre(lateral, (0.0, 1.0, 0.0))


def bras_baisses(modele: Maillage, angle: float = 72.0) -> dict[int, Quat]:
    """Les retouches qui baissent les bras d'un modèle posé en croix,
    `angle` degrés sous l'horizontale ; rien pour un bras déjà baissé de plus
    de 60° (les bras de Dumbledore, Quirrell et Voldemort dans HP1 partent à
    50°, écartés par leurs manches : ils sont baissés eux aussi). Les os du
    bras se nomment `L UpperArm` / `L Forearm` dans HP1 et HP2,
    `Body_lShoulder` / `Body_lElbow` dans HP3."""
    monde = os_monde(modele)
    retouches: dict[int, Quat] = {}
    noms = [o.nom.lower() for o in modele.squelette]
    for rang, nom in enumerate(noms):
        coude = next((c for fins, c in _BRAS_PAR_JEU if nom.endswith(fins)), None)
        if coude is None:
            continue
        enfant = next((k for k, o in enumerate(modele.squelette)
                       if o.parent == rang and k != rang and coude in noms[k]), None)
        if enfant is None:
            continue
        d = tuple(monde[enfant][1][i] - monde[rang][1][i] for i in range(3))
        horizontale = math.hypot(d[0], d[1])
        if horizontale < 1e-6 or math.degrees(math.atan2(-d[2], horizontale)) > _BRAS_BAISSE:
            continue
        a = math.radians(angle)
        cible = (d[0] / horizontale * math.cos(a), d[1] / horizontale * math.cos(a), -math.sin(a))
        retouches[rang] = rotation_entre((d[0], d[1], d[2]), cible)
    return retouches


def textures(chemin: Path, modele: Maillage) -> dict[str, tuple[int, int, bytes]]:
    """Les textures de ses matériaux rangées dans le même paquet, en
    (largeur, hauteur, pixels B V R A) ; un matériau « masqué » rend son
    indice 0 transparent (les lunettes, les cheveux de Harry)."""
    images: dict[str, tuple[int, int, bytes]] = {}
    for m in modele.materiaux:
        if not m.texture or m.texture in images:
            continue
        tex = textures_ue1.texture(chemin, m.texture)
        if tex is not None:
            masquee = tex.masquee or bool(m.drapeaux & PF_MASQUE)
            images[m.texture] = encyclopedie.bgra_de_palette(replace(tex, masquee=masquee))
    return images


def de_la_fiche(dossier_exe: Path, fiche: encyclopedie.Fiche, cote: int = 512
                ) -> tuple[Maillage, dict[str, tuple[int, int, bytes]], Animation | None] | None:
    """Le modèle d'une fiche des Personnages ou du Bestiaire, ses textures et
    ses mouvements, lus dans le jeu installé ; None sans modèle ou sans le jeu.
    `cote` borne les textures de HP5-HP6 (les vignettes : 128) ; celles de
    HP1-HP3, petites, se lisent entières."""
    if fiche.modele is None:
        return None
    chemin = encyclopedie.chemin_image(dossier_exe, fiche.modele)
    if chemin is None:
        return None
    if chemin.suffix.lower() == ".big":   # HP5, HP6 : FPM d'EA
        from src.core import maillages_fpm
        flux = (fiche.modele.nom, fiche.modele.tete) if fiche.modele.tete else (fiche.modele.nom,)
        return maillages_fpm.de_la_fiche(chemin, flux, cote)
    if chemin.suffix.lower() == ".ukx":   # HP3, Unreal 2
        from src.core import maillages_ue2
        return maillages_ue2.de_la_fiche(chemin, fiche.modele.nom)
    if chemin.suffix.lower() == ".ccd":   # Quidditch
        from src.core import maillages_qwc
        return maillages_qwc.de_la_fiche(chemin, fiche.modele.nom)
    try:
        infos = chemin.stat()
    except OSError:
        return None
    return _modele_garde(str(chemin), infos.st_mtime, infos.st_size, fiche.modele.nom)


# Revenir sur HP2 dans Personnages relisait HPModels.u entier (37 Mo) pour chaque retour :
# les quatre paquets du cache de `textures_ue1` ne suffisent pas à la page (audit UI f23).
# Ce qu'elle en tire est petit (maillage, textures de HP1-HP2, mouvements) : gardé ici, rendu
# au lancement d'un jeu (`liberer`). Clé : le fichier tel qu'il est (date et taille).
@lru_cache(maxsize=96)
def _modele_garde(chemin: str, _mtime: float, _taille: int, nom: str
                  ) -> tuple[Maillage, dict[str, tuple[int, int, bytes]], Animation | None] | None:
    modele = maillage(Path(chemin), nom)
    if modele is None:
        return None
    return modele, textures(Path(chemin), modele), animation(Path(chemin), modele.animation)


def liberer() -> None:
    """Rend les modèles gardés : un jeu démarre."""
    _modele_garde.cache_clear()


def animation(chemin: Path, nom: str) -> Animation | None:
    """Les mouvements `nom` du paquet du jeu ; None sans nom, s'ils sont
    absents ou pas comme relevé."""
    if not nom:
        return None
    p = textures_ue1.paquet(chemin)
    if p is None:
        return None
    try:
        return lire_animation(p, nom)
    except (ValueError, IndexError):
        log.warning("Animation %s illisible dans %s", nom, chemin, exc_info=True)
        return None


def maillage(chemin: Path, nom: str) -> Maillage | None:
    """Le modèle `nom` du paquet du jeu ; None s'il est absent ou pas comme relevé."""
    p = textures_ue1.paquet(chemin)
    if p is None:
        return None
    try:
        return lire(p, nom)
    except (ValueError, IndexError):
        log.warning("Modèle %s illisible dans %s", nom, chemin, exc_info=True)
        return None
