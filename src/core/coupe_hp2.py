"""HP2 : la Coupe des Quatre Maisons revient à la maison qui a le plus de points.

Le jeu compte les points des quatre maisons, mais sa cérémonie de fin est une seule scène, sans condition :
Gryffondor y gagne toujours. Les voix de tous les autres classements sont pourtant enregistrées, dans chaque
langue, et jamais jouées. Le launcher réécrit donc la scène (`18040HouseCup.int`, un ordre par ligne) avec les
vrais points de la dernière sauvegarde : au lancement, puis chaque fois que le joueur sauvegarde. Les bannières
de la Grande Salle (`GreatHall_G.unr`) prennent les couleurs du vainqueur.

Rien n'est gardé de côté. Dans la scène, une ligne ne change que si elle porte l'ordre d'origine ou l'un des
nôtres : un fichier modifié par quelqu'un d'autre reste tel quel. Dans la carte, seule la table des noms est
refaite, à la fin du fichier : l'ancienne reste dedans, avec sa place notée tout au bout.
Éteint, pendant une course, ou si Gryffondor gagne dans l'ordre du jeu, les deux fichiers sont ceux d'origine.
"""

import logging
import re
import struct
from collections.abc import Callable
from itertools import permutations
from pathlib import Path

import accio_lecteurs

from src.core import folio_hp2, mode_course
from src.core.catalogue_blocs import Sauvegardes
from src.core.config import Config
from src.core.ecriture_atomique import ecrire_octets_atomique
from src.core.folio import GRYFFONDOR, POUFSOUFFLE, SERDAIGLE, SERPENTARD, la_derniere_jouee
from src.core.game_data import GameData
from src.core.sans_casse import trouver

log = logging.getLogger(__name__)

type Classement = tuple[str, str, str, str]   # de la première à la quatrième

ORIGINE: Classement = (GRYFFONDOR, SERPENTARD, POUFSOUFFLE, SERDAIGLE)   # aussi l'ordre des ex æquo
_SCENE, _CARTE = "18040HouseCup.int", "GreatHall_G.unr"

_RIEN = "sleep .01"
_APPLAUDIR = {GRYFFONDOR: "GryffAppl", SERPENTARD: "SlythAppl", POUFSOUFFLE: "HuffAppl", SERDAIGLE: "RavAppl"}
_VOIX = (   # Dumbledore, une réplique par place et par maison
    {GRYFFONDOR: 19, SERPENTARD: 32, SERDAIGLE: 33, POUFSOUFFLE: 34},
    {SERPENTARD: 15, GRYFFONDOR: 29, POUFSOUFFLE: 30, SERDAIGLE: 31},
    {POUFSOUFFLE: 11, GRYFFONDOR: 26, SERPENTARD: 27, SERDAIGLE: 28},
    {SERDAIGLE: 9, GRYFFONDOR: 23, SERPENTARD: 24, POUFSOUFFLE: 25},
)
_VUES = {   # la caméra et ce qu'elle regarde, pour montrer une maison
    GRYFFONDOR: ("RonCam1", "Harry z=20"), SERPENTARD: ("DracoCam", "DracoTarget"),
    POUFSOUFFLE: ("HufCam", "HufTarget"), SERDAIGLE: ("RavCam1", "RK13 z=20"),
}
_COMMENT = "Draco Talk PC_Drc_HouseCup_17 startanim=talk_flustered"

_LIGNE = re.compile(r"(?m)^line_(\d+)=([^\r\n]*)")
_FIL_SUIVANT = "[Thread_1]"

_BANNIERES = {GRYFFONDOR: b"Griffindor", SERPENTARD: b"Slytherin", POUFSOUFFLE: b"Hufflepuff", SERDAIGLE: b"Ravenclaw"}
_ETENDARDS = (b"Banner", b"HorizBanner")
_FIN = b"AccioCoupe"


def gere(game: GameData) -> bool:
    return game.id == "hp2"


def concerne(game_id: str, chemin: Path) -> bool:
    """Un fichier que le launcher peut réécrire : une réparation ne doit pas le croire abîmé."""
    return game_id == "hp2" and chemin.name.lower() in (_SCENE.lower(), _CARTE.lower())


def classement(points: dict[str, int]) -> Classement:
    """Les maisons, de la plus riche à la plus pauvre ; ex æquo, l'ordre de la scène d'origine."""
    un, deux, trois, quatre = sorted(ORIGINE, key=lambda m: -points.get(m, 0))
    return un, deux, trois, quatre


def appliquer(game: GameData, config: Config, sauvegardes: Sauvegardes | None) -> bool:
    """Met la cérémonie au classement de la dernière partie. True si un fichier a changé."""
    if not gere(game):
        return False
    rang = ORIGINE
    if config.coupe_vrais_points and not mode_course.en_cours(game.id):
        partie = la_derniere_jouee([r for r in folio_hp2.emplacements(sauvegardes) if r.lu])
        if partie is not None:
            rang = classement(partie.points)
    systeme = (config.install_path / game.executable).parent
    scene = _reecrire(systeme / "cutscenes", _SCENE, lambda octets: ceremonie(octets, rang))
    carte = _reecrire(systeme.parent / "maps", _CARTE, lambda octets: bannieres(octets, rang[0]))
    return scene or carte


def _reecrire(dossier: Path, nom: str, changer: Callable[[bytes], bytes]) -> bool:
    try:
        fichier = trouver(dossier, nom)
        if fichier is None:
            return False
        octets = fichier.read_bytes()
        neuf = changer(octets)
        if neuf == octets:
            return False
        ecrire_octets_atomique(fichier, neuf)
    except (OSError, ValueError, struct.error):
        log.warning("Coupe de HP2 : %s inchangé", nom, exc_info=True)
        return False
    return True


# ── La scène ──

def _ordres(rang: Classement) -> dict[int, str]:
    """Les lignes de la scène qui dépendent du classement."""
    un, deux, trois, quatre = rang

    def dumbledore(place: int) -> str:
        return f"Dumbledore Talk PC_Dum_HouseCup_{_VOIX[place][rang[place]]:02}"

    def cadrer(ligne: int, maison: str) -> dict[int, str]:
        camera, cible = _VUES[maison]
        return {ligne: f"BaseCam FlyTo {camera}", ligne + 1: f"BaseCam Target FlyTo {cible}"}

    def reaction(maison: str, sienne: str, replique: str) -> str:
        """Ce que dit la maison nommée ; un silence si le jeu n'a rien pour elle à cette place."""
        return replique if maison == sienne else _COMMENT if maison == SERPENTARD else "sleep 2.5"

    duel = {un, deux} == {GRYFFONDOR, SERPENTARD}   # Drago nargue Gryffondor : les deux sont encore en course
    gagne, serpentard = un == GRYFFONDOR, un == SERPENTARD
    pouf = trois == POUFSOUFFLE
    camera, cible = _VUES[quatre]
    return {
        75: dumbledore(3), 76: f"trigger {_APPLAUDIR[quatre]}", 77: f"BaseCam FlyTo {camera}",
        78: "BaseCam FlyTo RavCam2 easeto time=10 *" if quatre == SERDAIGLE else _RIEN,
        79: f"BaseCam Target FlyTo {cible}",
        80: reaction(quatre, SERDAIGLE, "RK13 Talk PC_Gfr_HouseCup_10 startanim=talk_lhand"),
        81: f"{dumbledore(2)} *DumbTalk2", **cadrer(83, trois), 86: f"trigger {_APPLAUDIR[trois]}",
        87: reaction(trois, POUFSOUFFLE, "HK13 Say PC_Gmh_HouseCup_12 *HufTalk"),
        **{n: ordre if pouf else _RIEN for n, ordre in (
            (88, "HK13 animate wave *"), (89, "George TurnTo HK13"), (90, "HK13 TurnTo Dumbledore"),
            (91, "WaitFor HufTalk"))},
        # « Et maintenant, la maison en deuxième position… » : les autres répliques le redisent elles-mêmes.
        95: "Dumbledore Talk PC_Dum_HouseCup_13" if duel or deux == SERPENTARD else _RIEN,
        **{n: ordre if duel else _RIEN for n, ordre in (
            (97, "Draco Say PC_Drc_HouseCup_14 *DracoTalk"), (99, "BaseCam FlyTo DracoCam"),
            (100, "BaseCam Target FlyTo DracoTarget"), (101, "BaseCam FlyTo DracoCamPush easeto time=8 *DracoPush"),
            (102, "Draco TurnTo Hermione"), (104, "Goyle TurnTo Hermione"), (106, "Hermione TurnTo Draco"),
            (107, "Harry TurnTo Draco"), (108, "Ron TurnTo Draco"), (109, "WaitFor DracoPush"),
            (113, "WaitFor DracoTalk"))},
        114: f"{dumbledore(1)} *Slytherin",
        **({116: "BaseCam FlyTo Draco x=35 y=-25 z=20", 117: "BaseCam Target FlyTo Draco x=10 z=20"}
           if deux == SERPENTARD else cadrer(116, deux)),
        120: f"trigger {_APPLAUDIR[deux]}", 122: _COMMENT if deux == SERPENTARD else "sleep 2",
        123: _RIEN if serpentard else "Draco TurnTo Goyle *",
        124: _RIEN if serpentard else "Draco animate negative loop *",
        135: "Cue GryffWins" if gagne else _RIEN, 153: dumbledore(0), 155: f"trigger {_APPLAUDIR[un]}",
        161: "Ron Say PC_Ron_HouseCup_20 *RonTalk" if gagne else f"Draco Say PC_Drc_HouseCup_{35 if serpentard else 36} *RonTalk",
        165: "Harry Talk PC_Hry_HouseCup_21 startanim=celebrate" if gagne
             else "Harry Talk PC_Hry_HouseCup_37" if serpentard else "Hagrid Talk PC_Hdw_HouseCup_38",
        **{n: ordre if gagne else _RIEN for n, ordre in (
            (162, "Ron animate winner *"), (163, "Hermione animate winner *"), (166, "Hermione animate clap loop *"),
            (167, "Ron animate clap loop *"), (168, "George animate positive loop *"),
            (170, "Fred animate talk_remember loop *"), (171, "Percy animate wave loop *"),
            (173, "Ginny animate clap loop *"))},
        174: _RIEN if serpentard else "Draco animate disgust",
    }


def ceremonie(octets: bytes, rang: Classement) -> bytes:
    """La scène pour ce classement, depuis l'original ou depuis l'une des nôtres. Lève ValueError si elle ne
    ressemble pas à celle du jeu."""
    texte, fil, suite = octets.decode("latin-1").partition(_FIL_SUIVANT)
    neuves = _ordres(rang)
    connus: dict[int, set[str]] = {n: set() for n in neuves}
    for a, b, c, d in permutations(ORIGINE):
        for n, ordre in _ordres((a, b, c, d)).items():
            connus[n].add(ordre)
    trouvees: set[int] = set()

    def ligne(m: re.Match[str]) -> str:
        n = int(m[1])
        if n not in neuves:
            return m[0]
        if m[2].rstrip() not in connus[n]:
            raise ValueError(f"ligne {n} inconnue : {m[2]}")
        trouvees.add(n)
        return m[0] if m[2].rstrip() == neuves[n] else f"line_{n}={neuves[n]}"
    texte = _LIGNE.sub(ligne, texte)
    if trouvees != neuves.keys():
        raise ValueError("la scène n'a pas toutes ses lignes")
    return (texte + fil + suite).encode("latin-1")


# ── Les bannières ──

def _origine_carte(octets: bytes) -> bytes:
    """La carte telle que le jeu l'a livrée : notre table retirée, l'ancienne place des noms remise."""
    if not octets.endswith(_FIN):
        return octets
    ancienne = struct.unpack_from("<I", octets, len(octets) - len(_FIN) - 4)[0]
    neuve = struct.unpack_from("<I", octets, 16)[0]
    return octets[:16] + struct.pack("<I", ancienne) + octets[20:neuve]


def bannieres(octets: bytes, vainqueur: str) -> bytes:
    """La carte avec les bannières du vainqueur à la place de celles de Gryffondor : les noms d'images changent, et
    un nom plus long ne tient pas à sa place, donc la table des noms est refaite à la fin."""
    carte = _origine_carte(octets)
    if vainqueur == GRYFFONDOR:
        return carte
    nombre, place = struct.unpack_from("<II", carte, 12)
    echanges = {_BANNIERES[GRYFFONDOR] + e: _BANNIERES[vainqueur] + e for e in _ETENDARDS}
    table, i, faits = bytearray(), place, 0
    for _ in range(nombre):
        avant = i
        longueur, debut = accio_lecteurs.index_compact_ue(carte, i)
        nom, i = carte[debut:debut + longueur - 1], debut + longueur + 4   # un zéro final, puis quatre octets de drapeaux
        neuf = echanges.get(nom)
        table += carte[avant:i] if neuf is None else bytes([len(neuf) + 1]) + neuf + b"\0" + carte[i - 4:i]
        faits += neuf is not None
    if faits != len(echanges):
        raise ValueError("les bannières de Gryffondor n'y sont pas")
    return carte[:16] + struct.pack("<I", len(carte)) + carte[20:] + bytes(table) + struct.pack("<I", place) + _FIN
