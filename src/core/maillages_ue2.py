"""Lire un modèle 3D (`SkeletalMesh`) dans un paquet Unreal 2 du jeu INSTALLÉ (HP3).

La suite de `maillages_ue1` pour la visionneuse des Personnages et du
Bestiaire : mêmes `Maillage`, `Face`, `Os`, rendus et posés par le même code.
Relevé le 2026-10-29 sur le HP3 de Ludo (paquets version 129) : les élèves et
les professeurs vivent dans `Animations/HPCharacters_32.ukx` (`harry`, `Ron`,
`Mcgonagall`…), les créatures dans `HPCharacters.ukx` (`Buckbeak`, `Imp`…),
les objets animés dans `HProps.ukx`. Les 167 `SkeletalMesh` des cinq `.ukx`
se lisent jusqu'au dernier octet.

Format (`USkeletalMesh` d'Unreal 2, `Version` 4) : boîte et sphère, puis
`ULodMesh` (matériaux, échelle, origine, rotation d'origine, tableaux de
l'ancien format, tous vides, réglages de niveaux de détail et d'imposteur sur
86 octets), le squelette (nom, drapeaux, rotation, position, longueur, taille,
enfants, parent), l'animation par défaut, cinq tableaux d'attaches vides, puis
les niveaux de détail. Le PREMIER est le modèle entier : influences (poids,
point, os), coins (point et UV en réels), faces (trois coins, matériau,
auxiliaire) et points, chacun dans un tableau « paresseux ». Suivent les mêmes
tableaux dans l'ancien format, et 8 octets nuls.

Le fichier range le haut en −Y. La rotation d'origine du modèle
(`RotOrigin`, appliquée comme le moteur : vecteur ligne × matrice du
`FRotator`) le remet debout et face à la caméra, comme ceux de HP1 et HP2.
L'échelle et l'origine
sont appliquées d'avance : le `Maillage` rendu a l'origine nulle et
l'échelle 1.

Les matériaux sont des imports : `HPCharTextures.HP3Harry_CoakS` (paquet, puis
nom). Un `Shader` renvoie à son image par `Diffuse`, un `FinalBlend` par
`Material` ; `TwoSided` donne une face à deux côtés, `AlphaTest` ou
`OutputBlending` 1 (`OB_Masked`) une image découpée par sa transparence (les
mèches des cheveux, au seuil `AlphaRef` s'il est donné). Tout autre matériau
est opaque, même si son image a une transparence.

Format d'un `MeshAnimation` (relevé le 2026-10-29, les 140 des cinq `.ukx`
lus jusqu'au dernier octet ; même nom que son modèle) : version 4, os de
référence (nom, drapeaux, parent), mouvements (vitesse racine, durée en
images, os de départ, drapeaux, indices d'os, pistes, piste racine, un tableau
vide), puis séquences (4 octets, nom, groupes, première image, nombre
d'images, notifications : temps, fonction, objet ; cadence). Une piste :
drapeaux, rotations en `FQuat` réels, positions, temps en IMAGES. Les clés
sont en clair, contrairement à HP1 et HP2 ; elles suivent la convention du
squelette (conjuguées, voir `os_monde`), et la piste de l'os 0 reçoit le même
redressement que la racine du modèle.

Lecture SEULE et bornée, comme `maillages_ue1`.
"""

import logging
import struct
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path

import accio_lecteurs

from src.core import encyclopedie, textures_ue1
from src.core.maillages_ue1 import (
    PF_DEUX_FACES,
    PF_MASQUE,
    Animation,
    Face,
    Influence,
    Maillage,
    Materiau,
    Mouvement,
    Os,
    Piste,
    Point,
    Quat,
)
from src.core.textures_ue1 import Paquet, _Lecteur

log = logging.getLogger(__name__)

_SAUTS_MATERIAU = 4          # Shader → FinalBlend → … avant l'image
_OB_MASQUE = 1               # `EOutputBlending` d'un `Shader`
_SEUIL = 128                 # transparence d'un matériau masqué sans `AlphaRef`


@dataclass(frozen=True)
class Repere:
    """Ce qui passe du fichier au `Maillage` : redressement, échelle, origine ;
    la piste de la racine d'un mouvement le reçoit aussi (`accio_lecteurs.cles_ue2`)."""
    rotation: Quat
    echelle: float
    origine: Point


def lire(p: Paquet, nom: str) -> Maillage | None:
    """Le `SkeletalMesh` `nom` du paquet, debout, en pose de référence."""
    lu = _lire(p, nom)
    return lu[0] if lu is not None else None


def _lire(p: Paquet, nom: str) -> tuple[Maillage, Repere] | None:
    """Le modèle et le repère qui l'a placé. Tout l'objet se lit, se vérifie et se place en Rust
    (`accio_lecteurs.maillage_ue2`, 2026-12-02) : redressement, échelle, faces, squelette, et
    les influences dans le repère de leur os ; les noms se résolvent ici."""
    objet = p.objet(nom, "SkeletalMesh")
    if objet is None:
        return None
    lec, fin = objet
    refs, materiaux, points, faces, os_, influences, (rotation, echelle, origine), animation = (
        accio_lecteurs.maillage_ue2(lec.d, lec.p, fin, len(p.noms)))
    noms_materiaux = [f"{p.paquet_de(r)}.{p.nom_objet(r)}" if r < 0 else "" for r in refs]
    nom_animation = p.nom_objet(animation) if animation else ""
    modele = Maillage(
        tuple(points), tuple(Face(*f) for f in faces),
        tuple(Materiau(noms_materiaux[rang] if 0 <= rang < len(refs) else "", drapeaux) for drapeaux, rang in materiaux),
        tuple(Os(p.noms[n], q, v, parent) for n, q, v, parent in os_),
        tuple(Influence(*i) for i in influences),
        animation="" if nom_animation == "None" else nom_animation)
    return modele, Repere(rotation, echelle, origine)


# Une piste : (position, nombre) des rotations, des positions et des temps.
_Piste = tuple[int, int, int, int, int, int]


def lire_animation(p: Paquet, nom: str, repere: Repere) -> Animation | None:
    """Le `MeshAnimation` `nom` du paquet ; None s'il n'y est pas. Tout écart
    au format relevé lève ValueError ; les clés se décodent au premier usage.
    Les en-têtes et leurs bornes se lisent en Rust (`accio_lecteurs.animation_ue2`,
    2026-11-29)."""
    objet = p.objet(nom, "MeshAnimation")
    if objet is None:
        return None
    lec, fin = objet
    noms_os, lus = accio_lecteurs.animation_ue2(lec.d, lec.p, fin, len(p.noms))
    os_ = [p.noms[i] for i in noms_os]
    mouvements = []
    for nom_seq, groupe, images, cadence, rangs, pistes in lus:
        mouvements.append(Mouvement(p.noms[nom_seq], "None" if groupe is None else p.noms[groupe],
                                    images / cadence, images, tuple(os_[r] for r in rangs),
                                    partial(_pistes, lec.d, tuple(pistes), tuple(r == 0 for r in rangs),
                                            cadence, repere)))
    return Animation(nom, tuple(mouvements))


def _pistes(d: bytes, pistes: tuple[_Piste, ...], racines: tuple[bool, ...], cadence: float,
            repere: Repere) -> tuple[Piste, ...]:
    """Les clés d'un mouvement, décodées à la demande en Rust (bornes déjà vérifiées)."""
    return tuple(Piste(*cles) for cles in accio_lecteurs.cles_ue2(
        d, list(pistes), list(racines), cadence, (repere.rotation, repere.echelle, repere.origine)))


def _image_du_materiau(q: Paquet, nom: str) -> tuple[str, int, int] | None:
    """(texture, drapeaux, seuil de transparence) d'un matériau du paquet de
    textures, en suivant `Diffuse` / `Material` ; None s'il ne mène à aucune
    image de ce paquet."""
    drapeaux, seuil = 0, _SEUIL
    for _ in range(_SAUTS_MATERIAU):
        lu = q.proprietes_de(nom)
        if lu is None:
            return None
        classe, props = lu
        if classe == "Texture":
            return nom, drapeaux, seuil
        if props.get("TwoSided") is True:
            drapeaux |= PF_DEUX_FACES
        blending, alpha_ref = props.get("OutputBlending"), props.get("AlphaRef")
        if props.get("AlphaTest") is True or (isinstance(blending, bytes) and blending[:1] == bytes([_OB_MASQUE])):
            drapeaux |= PF_MASQUE
        if isinstance(alpha_ref, bytes) and alpha_ref:
            seuil = alpha_ref[0]
        suivant = next((props[c] for c in ("Diffuse", "Material", "Material1", "FallbackMaterial")
                        if isinstance(props.get(c), bytes)), None)
        if not isinstance(suivant, bytes) or not suivant:
            return None
        ref = _Lecteur(suivant).index()
        if ref <= 0:
            return None
        nom = q.nom_objet(ref)
    return None


def _transparence(image: tuple[int, int, bytes], seuil: int) -> tuple[int, int, bytes]:
    """L'image avec un alpha tout ou rien : opaque sous `seuil` 0, sinon
    transparent sous le seuil (le test d'alpha du moteur)."""
    largeur, hauteur, pixels = image
    table = bytes(255 if a >= seuil else 0 for a in range(256))
    sortie = bytearray(pixels)
    sortie[3::4] = pixels[3::4].translate(table)
    return largeur, hauteur, bytes(sortie)


def textures(racine: Path, modele: Maillage) -> tuple[Maillage, dict[str, tuple[int, int, bytes]]]:
    """Les images des matériaux (B V R A), lues dans les paquets de textures
    du jeu (`textures/<paquet>.utx`), et le modèle avec les drapeaux de ses
    matériaux (deux côtés, masque)."""
    images: dict[str, tuple[int, int, bytes]] = {}
    materiaux = list(modele.materiaux)
    for k, m in enumerate(materiaux):
        paquet, _, nom = m.texture.partition(".")
        chemin = encyclopedie.trouver(racine, f"textures/{paquet}.utx") if paquet and nom else None
        q = textures_ue1.paquet(chemin) if chemin is not None else None
        if q is None:
            continue
        try:
            trouve = _image_du_materiau(q, nom)
            if trouve is None:
                continue
            texture, drapeaux, seuil = trouve
            materiaux[k] = replace(m, drapeaux=m.drapeaux | drapeaux)
            if m.texture in images:
                continue
            tex = q.texture(texture)
            if tex is not None:
                masquee = tex.masquee or bool(materiaux[k].drapeaux & PF_MASQUE)
                images[m.texture] = encyclopedie.bgra_de_palette(replace(tex, masquee=masquee))
                continue
            image = q.texture_32(texture)
            if image is not None:
                # Les drapeaux du MATÉRIAU aussi, comme le chemin à palette :
                # seuls ceux du shader étaient lus (audit du 2026-11-16).
                masque = materiaux[k].drapeaux & PF_MASQUE
                images[m.texture] = _transparence(image, seuil if masque else 0)
        except (ValueError, IndexError, struct.error):
            log.warning("Matériau %s illisible", m.texture, exc_info=True)
    return replace(modele, materiaux=tuple(materiaux)), images


def de_la_fiche(chemin: Path, nom: str
                ) -> tuple[Maillage, dict[str, tuple[int, int, bytes]], Animation | None] | None:
    """Le modèle `nom` du `.ukx` `chemin` et ses images ; le dossier du jeu
    est le parent de `Animations`. None s'il n'est pas comme relevé."""
    p = textures_ue1.paquet(chemin)
    if p is None:
        return None
    try:
        lu = _lire(p, nom)
    except (ValueError, IndexError, struct.error):
        log.warning("Modèle %s illisible dans %s", nom, chemin, exc_info=True)
        return None
    if lu is None:
        return None
    modele, repere = lu
    animation = None
    if modele.animation:
        try:
            animation = lire_animation(p, modele.animation, repere)
        except (ValueError, IndexError, struct.error):
            log.warning("Animation %s illisible dans %s", modele.animation, chemin, exc_info=True)
    modele, images = textures(chemin.parent.parent, modele)
    return modele, images, animation
