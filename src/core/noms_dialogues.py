"""Le nom de celui qui parle, devant ses sous-titres (HP1 à HP3, issue #67).

Les textes des dialogues sont dans des fichiers à part, un par langue (`HpDialog.*`, et `BumpDialog.*`
pour les élèves croisés dans les couloirs), une réplique par ligne. Le nom de la réplique dit déjà qui
la prononce : « 124Hagrid5 », « snape_new_2 » dans HP1, `PC_Ron_…` dans HP2 et HP3. Le launcher pose
donc « Ron : » au début du texte, après l'humeur que HP2 et HP3 mettent entre crochets.

Rien n'est gardé de côté : la même règle sait retirer ce qu'elle a posé. Une réplique dont on ne sait pas
qui la dit (narrateur, cartes de sorciers, conseils du jeu) garde son texte. `sous_titres` lit et écrit
les fichiers.

Français, anglais et espagnol, les langues dont les noms sont sûrs. Les autres gardent leurs sous-titres.
"""

import re

_LANGUES = ("fr", "en", "es")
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

# Le ton que HP2 et HP3 notent devant la réplique ; neutre (« Normal », « _Calm ») : rien à dire. En français et en
# espagnol, un nom : un adjectif s'accorderait avec le personnage.
_JOIE = ("joie", "happy", "alegría")
_COLERE = ("colère", "angry", "enfado")
_TONS: dict[str, tuple[str, str, str]] = {
    "happy": _JOIE, "joy": _JOIE, "mad": _COLERE, "angry": _COLERE, "sad": ("tristesse", "sad", "tristeza"),
    "sarcastic": ("ironie", "sarcastic", "ironía"), "whisper": ("tout bas", "whispering", "en voz baja"),
    "fear": ("peur", "scared", "miedo"), "surprise": ("surprise", "surprised", "sorpresa"),
    "disgust": ("dégoût", "disgusted", "asco"), "smirk": ("malice", "smirking", "malicia"),
}

_LIGNE = re.compile(r'(?m)^(?P<nom>[^=\r\n;\[]+)=(?P<avant>"?(?:\[[^\]\r\n]*\])?)(?P<texte>[^\r\n]*)')


def qui_parle(game_id: str, replique: str, langue: str) -> str:
    """Le nom à montrer pour cette réplique ; vide si on ne le sait pas."""
    if game_id == "hp1":
        debut = re.sub(r"^\d+(?:blank)?|^blank", "", replique.strip().lower())
        nom = next((n for cle, n in _HP1 if debut.startswith(cle)), "")
    else:
        morceaux = replique.strip().lower().split("_")
        nom = _CODES[game_id].get(morceaux[1], "") if len(morceaux) > 2 and morceaux[0] == "pc" else ""
    return nom if isinstance(nom, str) else nom[_LANGUES.index(langue)]


def transformer(game_id: str, texte: str, langue: str, oui: bool, ton: bool = False) -> str:
    """Le fichier avec les noms (et le ton : « Ron (peur) : »), ou sans : partir de l'un ou de l'autre donne le
    même résultat."""
    def ligne(m: re.Match[str]) -> str:
        nom = qui_parle(game_id, m["nom"], langue)
        if not nom or not m["texte"].strip(' "'):
            return m[0]
        note = _TONS.get(m["avant"].strip('"[]').lower())
        avec_ton = f"{nom} ({note[_LANGUES.index(langue)]})" if note else nom
        nu = m["texte"].removeprefix(nom + _SEPARATEUR[langue]).removeprefix(avec_ton + _SEPARATEUR[langue])
        pose = (avec_ton if ton else nom) + _SEPARATEUR[langue]
        return f"{m['nom']}={m['avant']}{pose if oui else ''}{nu}"
    return _LIGNE.sub(ligne, texte)
