"""Le folio de la Coupe du Monde de Quidditch : les 104 cartes, les records et les six défis.

Le format est lu en Rust (`accio_lecteurs.partie_qwc`, relevé dans `notes/QUIDDITCH.md` de l'atelier), en
LECTURE seule. Le jeu tient un fichier par langue jouée. Les temps à battre sont les mêmes pour les quatre maisons.

Les cartes viennent du jeu installé, rien n'en est livré : leur nom et la façon de les gagner de `language/*.ccd`, leur
illustration de `frontend/TeamTent/VCPC*.ccd`. L'ordre est celui de la table du jeu (`g_AllocationMap`, dans les scripts
de ses menus) : la carte n° n est la carte `rang` du groupe `groupe` de la partie.
"""

import logging
import math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import accio_lecteurs

from src.core import folio, octets_gardes
from src.core.formatting import date_locale

log = logging.getLogger(__name__)

CARTES = 104
_TAILLE_MAX = 1024 * 1024        # 15 908 octets chez Ludo

# Les groupes de cartes, dans l'ordre du jeu : quatre maisons, Poudlard, neuf équipes nationales, la Coupe du Monde.
MAISONS, POUDLARD, MONDE = range(4), 4, 14
MAISONS_A_L_ECRAN = (2, 3, 0, 1)         # Gryffondor d'abord, comme les menus du jeu
# Par carte, du n° 1 au n° 104 : groupe, rang, empreinte de son nom, empreinte de la façon de la gagner (en hexadécimal).
_TABLE = (
    "002c21aa54ab7422f9 10b528fbee327d7343 20c22fcb78457a43d5 305c4b5edbdb1ed676 012b4c6e4dac19e6e0 "
    "11b2453ff73510b75a 21c5420f61421787cc 3155fd12f0d2a89a5d 0222fa2266a5afaacb 124af384ebe2130e36 "
    "223df4b47d95143ea0 32a4fde5c70c1d6f1a 03d3fad5517b1a5f8c 134d9e40f2e57eca2f 233a9970649279fab9 "
    "33a39021de0b70ab03 04d49711487c779b95 1444280cd9ecc88604 24332f3c4f9bcfb692 3461ded728c93e5df5 "
    "4016d9e7bebe396d63 058fd0b60427303cd9 15f8d7869250370c4f 4166b31331ce5399ec 2511b423a7b954a97a "
    "3588bd721d205df8c0 42ffba428b575ac856 066f055f1afc6c5e0b 0718026f8c65650fb1 0878c5e66912623f27 "
    "160fc2d6ff1387fc81 1796cb87458a8ead3b 18e1ccb7d3fd899dad 267fa82270ae74c9f3 2708af12e6377d9849 "
    "2891a6435c407aa8df 36e6a173cabf99607f 37761e6e5b269031c5 3801195ecd51970153 09378470ae9f64fa73 "
    "1940834038e863cae5 29d98a1182716a9b5f 39ae8d2114066dabc9 5130e9b4b798093e6a 5047ee8421ef0e0efc "
    "52dee7d59bea970352 53a9e0e50d739e52e8 54395ff89c0499627e 614e58c80ae6b842d7 602e9f41ef867fcb32 "
    "62599871796666958a 63c09120c3ff6fc430 64b79610558868f4a6 7129f285f681120f2b 705ef5b560f6153fbd "
    "72c7fce4da59feb267 73b0fbd44cc0f7e3dd 742044c9ddb7f0d34b 815743f94bffa37396 8005b2122cad5298f1 "
    "8272b522bae25b3c8c 83ebbc73007b526d36 849cbb43960c555da0 9102dfd635aa3f5ce8 9075d8e6a3dd386c7e "
    "92ecd1b719f9a394df 939bd6878f60aac565 940b699a1e17adf5f3 a17c6eaa88d48e2055 a01ca9236db449a9b0 "
    "a26bae13fb0bbb0761 a3f2a7424192b256db a485a072d7e5b5664d b11bc4e774b3246da9 b06cc3d7e2c4235d3f "
    "b2f5ca86586639419e b382cdb6ceff301024 b41272ab5f883720b2 c165759bc9cd951114 c09b313fa233d1b57f "
    "c2ec360f34b5ff633e c3753f5e8e2cf63284 c402386e185bf10212 d19c5cfbbb34bc7166 d0eb5bcb2d43bb41f0 "
    "d272529a9717fbe045 d30555aa018ef2b1ff d495eab790f9f58169 e0e2ed87064a0d0ddb e1822a0ee32aca843e "
    "e2f52d3e755dcdb4a8 e36c246fcfc4c4e512 e41b235f59b3c3d584 558547cafa2da74027 65f240fa6c5aa070b1 "
    "756b49abd6c3a9210b 851c4e9b40b4ae119d 958cf186d124110c0c a5fbf6b64753163c9a b5114bf8d8e981b63b "
    "c5664cc84e9e8686ad d5ff4599f4078fd717 e58842a9627088e781 4316263cc1eeec7222 "
)
# L'empreinte du nom de l'équipe de chaque groupe ; 0 : Poudlard et la Coupe du Monde, nommés par le launcher.
_EQUIPES = (0xdf7ff469, 0x411b61ca, 0x31719545, 0xa878c4ff, 0, 0xd3c0355b, 0xa4c705cd, 0x3aa3906e,
            0x4da4a0f8, 0xa3aac1d4, 0xad7149e6, 0x3dce5477, 0x4ac964e1, 0xda767970, 0)
# Ce que contient le nom de l'illustration de chaque rang (« gry_chasers », « rav_sheild », « GER_stadium »…). Les trois
# combinaisons d'une équipe partagent la leur.
_COMBINAISONS = ("teammove",) * 3
_IMAGES_MAISON = ("chasers", "keeper", "beaters", "seeker", "_sh", "teamphoto", *_COMBINAISONS, "quidcup")
_IMAGES_PAYS = ("stadium", "teamphoto", *_COMBINAISONS, "worldcup")
_IMAGES_POUDLARD = ("hog_summer", "hog_winter", "hooch", "cloggs")
_IMAGES_MONDE = ("comet", "nimbus2000", "nimbus2001", "firebolt", "ludo_bagman", "queerditch")
_LANGUES = {"fr": "FRENCH", "en": "ENGLISH", "es": "SPANISH"}

type Image = tuple[int, int, bytes]      # largeur, hauteur, B V R A


@dataclass(frozen=True)
class Carte:
    numero: int                              # 1 à 104, l'ordre du jeu
    groupe: int
    rang: int
    nom: str
    comment: str                             # la façon de la gagner, dite par le jeu


@dataclass(frozen=True)
class Catalogue:
    cartes: tuple[Carte, ...]                # vide : le jeu n'est pas installé
    equipes: tuple[str, ...]                 # le nom de chaque groupe ; "" pour ceux que le launcher nomme


@dataclass(frozen=True)
class Defi:
    numero: int                              # 1 à 6
    temps: float | None                      # le meilleur des quatre maisons, en secondes
    a_battre: tuple[float, float, float]     # du plus rapide au plus lent


@dataclass(frozen=True)
class Partie:
    chemin: Path
    ecrite: datetime
    emplacement: int
    lu: bool = False
    cartes: int = 0
    records: int = 0
    possedees: frozenset[tuple[int, int]] = frozenset()     # (groupe, rang)
    defis: tuple[Defi, ...] = ()


def catalogue(jeu: Path, langue: str) -> Catalogue:
    """Les cartes telles que le jeu installé dans `jeu` les nomme, dans la langue du launcher (sinon en anglais)."""
    lignes = "".join(_TABLE).split()
    demandes = [int(x[i:i + 8], 16) for x in lignes for i in (2, 10)] + list(_EQUIPES)
    for nom in dict.fromkeys((_LANGUES.get(langue, "ENGLISH"), "ENGLISH")):
        try:
            textes = accio_lecteurs.textes_ccd((jeu / "language" / f"{nom}.ccd").read_bytes(), demandes)
        except (OSError, ValueError) as exc:
            log.info("Folio Quidditch : textes %s illisibles : %s", nom, exc)
            continue
        dits = [(t or "").strip() for t in textes]
        return Catalogue(tuple(Carte(n + 1, int(x[0], 16), int(x[1], 16), dits[2 * n], dits[2 * n + 1])
                               for n, x in enumerate(lignes)), tuple(dits[2 * len(lignes):]))
    return Catalogue((), ())


def images(jeu: Path, groupe: int, reduction: int) -> dict[int, Image]:
    """Les illustrations d'un groupe, par rang, réduites `reduction` fois (512 px au départ) ; vide sans le jeu."""
    motifs = (_IMAGES_MAISON if groupe in MAISONS else _IMAGES_POUDLARD if groupe == POUDLARD
              else _IMAGES_MONDE if groupe == MONDE else _IMAGES_PAYS)
    try:
        lues = accio_lecteurs.images_ccd(
            (jeu / "frontend" / "TeamTent" / f"VCPC{groupe:02}.ccd").read_bytes(), reduction)
    except (OSError, ValueError) as exc:
        log.info("Folio Quidditch : images du groupe %d illisibles : %s", groupe, exc)
        return {}
    return {rang: (largeur, hauteur, pixels) for rang, motif in enumerate(motifs)
            for nom, largeur, hauteur, pixels in lues if motif in nom.lower()}


def _defis(lus: list[tuple[int, int, int, float, tuple[float, float, float]]]) -> tuple[Defi, ...]:
    par_rang: dict[int, Defi] = {}
    for _maison, rang, _etat, resultat, a_battre in lus:
        temps = resultat if math.isfinite(resultat) and resultat > 0 else None
        garde = par_rang.get(rang)
        if garde is None or (temps is not None and (garde.temps is None or temps < garde.temps)):
            par_rang[rang] = Defi(rang + 1, temps, a_battre)
    return tuple(par_rang[r] for r in sorted(par_rang) if all(map(math.isfinite, par_rang[r].a_battre)))


def releve(chemin: Path, emplacement: int = 1) -> Partie | None:
    """La partie de ce fichier ; None s'il ne s'ouvre pas, `lu` à False s'il ne se comprend pas."""
    try:
        infos = chemin.stat()
        if infos.st_size > _TAILLE_MAX:
            return None
        contenu = octets_gardes.lire(chemin)
    except OSError:
        log.warning("Folio Quidditch : %s illisible", chemin, exc_info=True)
        return None
    ecrite = date_locale(infos.st_mtime)
    try:
        possedees, gagnees, records, defis = accio_lecteurs.partie_qwc(contenu)
    except ValueError as exc:
        log.warning("Folio Quidditch : %s : %s", chemin, exc)
        return Partie(chemin, ecrite, emplacement)
    return Partie(chemin, ecrite, emplacement, True, min(gagnees or 0, CARTES), records or 0,
                  frozenset(possedees), _defis(defis))


def resume(fichiers: dict[str, Path]) -> folio.Resume | None:
    """La partie écrite en dernier, toutes langues : ses cartes sur 104, pour la fiche du jeu."""
    lues = [p for chemin in fichiers.values() if (p := releve(chemin)) is not None and p.lu]
    partie = max(lues, key=lambda p: p.ecrite, default=None)
    return folio.Resume(partie, "", partie.cartes, CARTES, partie.ecrite) if partie is not None else None


def premieres_cartes(jeu: Path, partie: Partie, combien: int, reduction: int) -> list[Image]:
    """Les illustrations des premières cartes gagnées, dans l'ordre du jeu."""
    gagnees = [cle for x in "".join(_TABLE).split() if (cle := (int(x[0], 16), int(x[1], 16))) in partie.possedees]
    par_groupe = {groupe: images(jeu, groupe, reduction) for groupe in dict.fromkeys(g for g, _ in gagnees[:combien])}
    return [par_groupe[groupe][rang] for groupe, rang in gagnees[:combien] if rang in par_groupe[groupe]]


def chrono(secondes: float) -> str:
    """1'29"8, comme le jeu l'écrit (sans arrondir vers le haut)."""
    dixiemes = int(secondes * 10 + 1e-3)
    return f"{dixiemes // 600}'{dixiemes // 10 % 60:02d}\"{dixiemes % 10}"
