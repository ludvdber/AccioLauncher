"""Les joueurs de la Coupe du Monde de Quidditch en 3D, sur leur balai.

`teams/<équipe>.ccd` porte un modèle par joueur, dans l'ordre : deux batteurs, trois poursuiveurs, le
gardien, l'attrapeur (Madame Bibine et Edgar Cloggs sont seuls dans le leur) ; `root/Anims.ccd`, le
squelette et les mouvements communs. Dans une fiche, `modele.nom` est le rang du joueur. La lecture est
en Rust (`accio_lecteurs`), le format décrit dans le dépôt accio-lecteurs (`docs/formats/modeles_qwc.md`).

Un joueur n'a pas de pose de référence : chaque point est écrit dans le repère de son os, et sans
mouvement le modèle est en morceaux. Sa pose de repos est donc la première image de son premier mouvement.
"""

import logging
from pathlib import Path

import accio_lecteurs

from src.core import sans_casse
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
    poser,
)

log = logging.getLogger(__name__)

_OS = 39                # le squelette des joueurs ; `Anims.ccd` porte aussi ceux du Vif d'or et du Vivet doré
_ANIMATIONS = "root/Anims.ccd"
_BALAI = ("BroomControl", "TailMesh")
_AIR = 1.4               # la part du cadre laissée autour du joueur

# Les mouvements montrés pour chaque poste, le premier pour le repos (celui de l'attrapeur, d'une seule
# image, ne se joue pas). `Anims.ccd` en a 150 : restent dehors ceux qui en répètent un autre (la reprise
# à 7, 15, 22 ou 27 images) et ceux qui tournent le dos à la caméra (« flylook »).
_VOL = ("med_na_na_fly_c", "med_na_na_fly_bst_c", "med_na_na_flyleft_c", "med_na_na_flyright_c",
        "med_na_na_flyroll_c")
_BATTEUR = ("med_na_bt_hover_c", "med_na_bt_fly_c", "med_na_bt_fly_bst", "med_na_bt_flyleft_c",
            "med_na_bt_flyright_c", "med_na_bt_swishbat_na", "med_na_bt_hitbg_l1", "med_na_bt_hitbg_r1",
            "med_na_bt_gethit_f")
_POURSUIVEUR = ("med_na_na_hover_c", *_VOL, "med_na_kpch_throw_fh_qf", "med_na_kpch_catch_fh_qf",
                "med_na_kpch_underlegcatch_ls_qf", "med_na_ch_shoot_xfh_qf", "med_na_ch_volley_kick_hit15fr",
                "med_na_ch_volley_header_hit15fr", "med_na_ch_tackle_l_qf", "med_na_kpch_gethit_f")
_GARDIEN = ("med_na_na_hover_c", *_VOL, "med_na_kpch_lookleft_na", "med_na_kp_save_l_qf", "med_na_kp_save_r_qf",
            "med_na_kpch_throw_fh_qf", "med_na_kpch_gethit_f")
_ATTRAPEUR = ("sml_na_sk_flypose_c", "sml_na_na_flyleft_c", "sml_na_na_flyright_c", "sml_na_sk_flyroll_lc",
              "sml_na_sk_catchsnitch_na", "sml_na_sk_bargeLeft_c", "sml_na_sk_kickleft_c", "sml_na_sk_pch_l",
              "sml_na_sk_gethit_l")
_SEUL = ("med_na_na_hover_c", *_VOL, "med_na_kpch_lookleft_na")
_PAR_RANG = (_BATTEUR, _BATTEUR, _POURSUIVEUR, _POURSUIVEUR, _POURSUIVEUR, _GARDIEN, _ATTRAPEUR)
_SEULS = ("hooch.ccd", "edgarclo.ccd")

Textures = dict[str, tuple[int, int, bytes]]


def mouvements_du_poste(equipe: str, rang: int) -> tuple[str, ...]:
    return _SEUL if equipe.lower() in _SEULS else _PAR_RANG[rang]


def _cadre_du_joueur(points: tuple[Point, ...], modele: Maillage) -> tuple[Point, Point] | None:
    """Le joueur et un peu d'air : cadré sur son balai, presque trois fois plus long que lui n'est haut, il
    n'occupait qu'un tiers de l'image."""
    balai = {i for i, o in enumerate(modele.squelette) if o.nom in _BALAI}
    axes = list(zip(*(points[i.point] for i in modele.influences if i.os not in balai), strict=True))
    if not axes:
        return None
    milieux = [(min(a) + max(a)) / 2 for a in axes]
    demi = _AIR * max(max(a) - min(a) for a in axes) / 2
    x, y, z = milieux
    return (x - demi, y - demi, z - demi), (x + demi, y + demi, z + demi)


def assembler(equipe: bytes, rang: int, animations: bytes,
              noms: tuple[str, ...]) -> tuple[Maillage, Textures, Animation] | None:
    """Le joueur, ses textures et ses mouvements ; None si l'équipe n'a pas ce rang. ValueError hors format."""
    lu = accio_lecteurs.modele_qwc(equipe, rang)
    if lu is None:
        return None
    textures_lues, faces, influences, images = lu
    squelette, lus = accio_lecteurs.mouvements_qwc(animations, _OS, list(noms))
    if not lus:
        raise ValueError("aucun mouvement du joueur")
    mouvements = tuple(
        Mouvement(nom, "", images_du / cadence, images_du, tuple(squelette[os_][0] for os_, _ in pistes),
                  tuple(Piste(*cles) for _, cles in pistes))
        for nom, images_du, cadence, pistes in lus if images_du > 1)
    repos = {os_: (cles[0][0], cles[1][0]) for os_, cles in lus[0][3] if cles[0]}
    neutre = (0.0, 0.0, 0.0, 1.0), (0.0, 0.0, 0.0)
    os_ = tuple(Os(nom, *repos.get(i, neutre), parent) for i, (nom, parent) in enumerate(squelette))
    textures: Textures = {nom: (largeur, hauteur, px) for nom, largeur, hauteur, px in images}
    # Deux faces partout, comme HP5 et HP6 ; une texture à trous (cheveux, cils) se découpe.
    materiaux = tuple(Materiau(n, PF_DEUX_FACES | (
        PF_MASQUE if n in textures and accio_lecteurs.a_de_la_transparence(textures[n][2]) else 0)) for n in textures_lues)
    brut = Maillage(tuple((0.0, 0.0, 0.0) for _ in influences), tuple(Face(*f) for f in faces), materiaux, os_,
                    tuple(Influence(*i) for i in influences))
    points = poser(brut)
    pose = Maillage(points, brut.faces, materiaux, os_, brut.influences, cadre=_cadre_du_joueur(points, brut))
    return pose, textures, Animation("Anims", mouvements)


def de_la_fiche(chemin: Path, nom: str) -> tuple[Maillage, Textures, Animation] | None:
    """Le joueur de rang `nom` de l'équipe `chemin`, lu dans le jeu installé ; None s'il manque ou ne se lit pas."""
    animations = sans_casse.trouver(chemin.parent.parent, _ANIMATIONS)
    if animations is None:
        log.warning("Mouvements des joueurs absents : %s", _ANIMATIONS)
        return None
    try:
        rang = int(nom)
        return assembler(chemin.read_bytes(), rang, animations.read_bytes(), mouvements_du_poste(chemin.name, rang))
    except (OSError, ValueError, IndexError):
        log.warning("Joueur %s illisible dans %s", nom, chemin, exc_info=True)
        return None
