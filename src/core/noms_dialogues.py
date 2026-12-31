"""Le nom de celui qui parle, devant ses sous-titres (HP1 à HP3, issue #67).

Les textes des dialogues sont dans des fichiers à part, un par langue (`HpDialog.*`, et `BumpDialog.*`
pour les élèves croisés dans les couloirs), une réplique par ligne. Le nom de la réplique dit déjà qui
la prononce : « 124Hagrid5 », « snape_new_2 » dans HP1, `PC_Ron_…` dans HP2 et HP3. Le launcher pose
donc « Ron : » au début du texte, après l'humeur que HP2 et HP3 mettent entre crochets.

Rien d'autre ne change et rien n'est gardé de côté : la même règle sait retirer ce qu'elle a posé. Un
fichier remis par une réparation est simplement repris au lancement suivant. Une réplique dont on ne sait
pas qui la dit (narrateur, cartes de sorciers, conseils du jeu) garde son texte.

Français, anglais et espagnol, les langues dont les noms sont sûrs. Les autres gardent leurs sous-titres.
"""

import logging
import re
from pathlib import Path

from src.core import boutons_dialogues, manette_lecture
from src.core.config import Config
from src.core.ecriture_atomique import ecrire_octets_atomique
from src.core.game_data import GameData

log = logging.getLogger(__name__)

JEUX = ("hp1", "hp2", "hp3")
_FICHIERS = ("hpdialog", "bumpdialog")
_LANGUES = {".fre": "fr", ".int": "en", ".usa": "en", ".spa": "es"}
_SEPARATEUR = {"fr": " : ", "en": ": ", "es": ": "}

# Un nom qui ne se traduit pas s'écrit seul ; sinon (français, anglais, espagnol).
_ELEVE = ("Élève", "Student", "Estudiante")
_COMMENTAIRES = ("Commentaires", "Commentary", "Comentarios")
_BIBINE = ("Madame Bibine", "Madam Hooch", "Señora Hooch")
_CHOURAVE = ("Chourave", "Sprout", "Sprout")
_DRAGO = ("Drago", "Draco", "Draco")
_NICK = ("Nick Quasi-Sans-Tête", "Nearly Headless Nick", "Nick Casi Decapitado")
_ROGUE = ("Rogue", "Snape", "Snape")
_RUSARD = ("Rusard", "Filch", "Filch")
_JUMEAUX = ("Fred et George", "Fred and George", "Fred y George")
type _Nom = str | tuple[str, str, str]

# HP1 : le début du nom de la réplique, sans son numéro de scène ni « Blank ». Le premier qui convient.
# « Herm_Ron… » manque : Hermione et Ron s'y partagent les répliques.
_HP1: tuple[tuple[str, _Nom], ...] = (
    ("ommentary", "Lee Jordan"), ("commentary", "Lee Jordan"), ("quidcom", "Lee Jordan"),
    ("leejordan", "Lee Jordan"), ("crabbe", "Crabbe"), ("goyle", "Goyle"), ("malfoy", _DRAGO),
    ("dracomalfoy", _DRAGO), ("dumbledore", "Dumbledore"), ("filch", _RUSARD), ("flitwick_", "Flitwick"),
    ("fred", _JUMEAUX), ("weasley", _JUMEAUX), ("hagrid", "Hagrid"), ("hag_", "Hagrid"), ("harry", "Harry"),
    ("hermione", "Hermione"), ("hermchess", "Hermione"), ("hermpotions", "Hermione"),
    ("p111hermione", "Hermione"), ("hooch", _BIBINE), ("hootch", _BIBINE), ("madamehooch", _BIBINE),
    ("mcgon", "McGonagall"), ("neville", "Neville"), ("nearly_nick", _NICK), ("nick", _NICK),
    ("peeves", "Peeves"), ("prefect", ("Préfet", "Prefect", "Prefecto")), ("quirrel", "Quirrell"),
    ("ronandherm", ""), ("ron", "Ron"), ("snape", _ROGUE), ("sprout", _CHOURAVE),
    ("studentboyseamus", "Seamus"), ("student", _ELEVE), ("tudentgirl", _ELEVE), ("voldem", "Voldemort"),
    ("volderm", "Voldemort"),
)

# HP2 et HP3 : les trois lettres après « PC_ ».
_COMMUNS: dict[str, _Nom] = {
    "drc": _DRAGO, "dra": _DRAGO, "dum": "Dumbledore", "fil": _RUSARD, "flt": "Flitwick", "fli": "Flitwick",
    "frd": "Fred", "fre": "Fred", "grg": "George", "geo": "George", "goy": "Goyle", "cra": "Crabbe",
    "hag": "Hagrid", "hdw": "Hagrid", "her": "Hermione", "hry": "Harry", "mcg": "McGonagall",
    "nev": "Neville", "ron": "Ron", "snp": _ROGUE, "sna": _ROGUE, "vol": "Voldemort",
    **dict.fromkeys(("gfg", "gfh", "gfn", "gfo", "gfr", "gfs", "gmg", "gmh", "gmn", "gmo", "gmr", "gms", "omg",
                     "omh", "omr", "oms", "slf", "slm", "som", "gv1", "gv2", "gv3", "gv4", "grf", "asg", "fve",
                     "gfv", "mve", "gmv", "gm1", "gm3", "gm5", "gm7", "gof", "gom", "gyf", "gym", "hm1", "hm3",
                     "hm5", "rm5", "rm7", "sof", "syf", "sym"), _ELEVE),
}
_HP2: dict[str, _Nom] = _COMMUNS | {
    "ara": "Aragog", "bas": ("Basilic", "Basilisk", "Basilisco"), "dob": "Dobby",
    "fat": ("Moine Gras", "Fat Friar", "Fraile Gordo"), "gil": "Lockhart", "gin": "Ginny", "lee": "Lee Jordan",
    "luc": ("Lucius Malefoy", "Lucius Malfoy", "Lucius Malfoy"),
    "myr": ("Mimi Geignarde", "Moaning Myrtle", "Myrtle la Llorona"), "nhn": _NICK,
    "owd": ("Olivier Dubois", "Oliver Wood", "Oliver Wood"), "pcy": "Percy",
    "pom": ("Madame Pomfresh", "Madam Pomfrey", "Señora Pomfrey"), "pvs": "Peeves",
    "soh": ("Choixpeau", "Sorting Hat", "Sombrero Seleccionador"), "spr": _CHOURAVE,
    "tmr": ("Tom Jedusor", "Tom Riddle", "Tom Ryddle"),
    **dict.fromkeys(("qcg", "qch", "qcn", "qco", "qcr", "qcs", "wcg", "wch", "wcn", "wcr", "wcs"), _COMMENTAIRES),
}
_HP3: dict[str, _Nom] = _COMMUNS | {
    "jpo": "James Potter", "lpo": "Lily Potter", "lup": "Lupin", "pet": "Peter Pettigrew", "pev": "Peeves",
    "pnk": ("Grosse Dame", "Fat Lady", "Señora Gorda"), "sir": "Sirius",
}
_CODES = {"hp2": _HP2, "hp3": _HP3}

_LIGNE = re.compile(r'(?m)^(?P<nom>[^=\r\n;\[]+)=(?P<avant>"?(?:\[[^\]\r\n]*\])?)(?P<texte>[^\r\n]*)')


def gere(game: GameData) -> bool:
    return game.id in JEUX


def concerne(game_id: str, chemin: Path) -> bool:
    """Un fichier que ce réglage peut réécrire : une réparation ne doit pas le croire abîmé."""
    return game_id in JEUX and chemin.stem.lower() in _FICHIERS and chemin.suffix.lower() in _LANGUES


def qui_parle(game_id: str, replique: str, langue: str) -> str:
    """Le nom à montrer pour cette réplique ; vide si on ne le sait pas."""
    if game_id == "hp1":
        debut = re.sub(r"^\d+(?:blank)?|^blank", "", replique.strip().lower())
        nom = next((n for cle, n in _HP1 if debut.startswith(cle)), "")
    else:
        morceaux = replique.strip().lower().split("_")
        nom = _CODES[game_id].get(morceaux[1], "") if len(morceaux) > 2 and morceaux[0] == "pc" else ""
    return nom if isinstance(nom, str) else nom[("fr", "en", "es").index(langue)]


def transformer(game_id: str, texte: str, langue: str, oui: bool) -> str:
    """Le fichier avec les noms, ou sans : partir de l'un ou de l'autre donne le même résultat."""
    def ligne(m: re.Match[str]) -> str:
        nom = qui_parle(game_id, m["nom"], langue)
        if not nom or not m["texte"].strip(' "'):
            return m[0]
        pose = nom + _SEPARATEUR[langue]
        nu = m["texte"].removeprefix(pose)
        return f"{m['nom']}={m['avant']}{pose if oui else ''}{nu}"
    return _LIGNE.sub(ligne, texte)


def appliquer(game: GameData, config: Config) -> int:
    """Pose ou retire les noms, et les boutons de la manette (`boutons_dialogues`), juste avant le
    lancement. Les noms suivent le choix du joueur ; les boutons aussi, et sans choix de sa part, ils sont
    là quand une manette est branchée. Rend le nombre de fichiers réécrits."""
    if not gere(game):
        return 0
    boutons = config.boutons_dialogues.get(game.id)
    aides = [(boutons_dialogues.transformer, manette_lecture.manette_branchee() if boutons is None else boutons)]
    if (noms := config.noms_dialogues.get(game.id)) is not None:
        aides.append((transformer, noms))
    ecrits = 0
    dossier = (config.install_path / game.executable).parent
    try:
        fichiers = [f for f in dossier.iterdir() if concerne(game.id, f)]
    except OSError:
        log.warning("Noms des dialogues : %s illisible", dossier, exc_info=True)
        return 0
    for fichier in fichiers:
        try:
            octets = fichier.read_bytes()
            # HP3 écrit les siens en UTF-16 (avec sa marque), HP1 et HP2 dans la page de codes de Windows ;
            # latin-1 rend chaque octet tel quel, et les noms posés n'ont aucun caractère qui y manque.
            code = "utf-16-le" if octets.startswith(b"\xff\xfe") else "latin-1"
            texte = octets.decode(code)
            for faire, oui in aides:
                texte = faire(game.id, texte, _LANGUES[fichier.suffix.lower()], oui)
            neuf = texte.encode(code)
            if neuf != octets:
                ecrire_octets_atomique(fichier, neuf)
                ecrits += 1
        except (OSError, UnicodeError):
            log.warning("Noms des dialogues : %s non réécrit", fichier.name, exc_info=True)
    return ecrits
