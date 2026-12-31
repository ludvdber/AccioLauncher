"""Les sous-titres de HP1 à HP3 : une ou deux langues, qui parle, et le bouton de la manette.

Le jeu prend ses voix et ses textes du même code de langue. Le launcher garde donc ce code pour la voix, et
écrit dans SES fichiers de dialogues (`HpDialog.*`, `BumpDialog.*`) les textes de la langue choisie, suivis
d'une deuxième au besoin : « Suis-moi ! / [EN] Follow me! », sur sa propre ligne dans HP3. Les répliques portent les mêmes noms dans toutes les
langues. Les menus restent dans la langue de la voix.

L'original voyage dans le fichier réécrit, sous une section que le jeu ne lit pas (`_GARDE`) : rien à côté qui
puisse se perdre ou vieillir, et un fichier remis par une réparation est repris tel quel au lancement suivant.
`noms_dialogues` et `boutons_dialogues` retirent d'eux-mêmes ce qu'ils posent.
"""

import logging
import re
from pathlib import Path

from src.core import boutons_dialogues, game_language, manette_lecture, noms_dialogues, reglages_correctif
from src.core.catalogue_blocs import LangueFichiers
from src.core.config import Config
from src.core.ecriture_atomique import ecrire_octets_atomique
from src.core.game_data import GameData

log = logging.getLogger(__name__)

JEUX = ("hp1", "hp2", "hp3")
_FICHIERS = ("hpdialog", "bumpdialog")
# Les langues que les aides (noms, boutons) savent écrire ; `.u` est un paquet du moteur, pas une langue.
_AIDEES = {".fre": "fr", ".int": "en", ".usa": "en", ".spa": "es"}
_SUFFIXE = re.compile(r"\.[a-z]{3}")

_GARDE = "\r\n[AccioOriginal]"
_ENTRE = {"hp3": "|"}   # HP3 y passe à la ligne ; HP1 et HP2 n'ont aucun signe pour ça (vus en jeu)
_LETTRES_MAX = 500   # cinq lignes, ce que tient la bande noire sous l'image ; au-delà, une seule langue
_LIGNE = re.compile(r'(?m)^(?P<nom>[^=\r\n;\[]+)=(?P<avant>"?(?:\[[^\]\r\n]*\])?)(?P<texte>[^"\r\n]*)(?P<apres>[^\r\n]*)')


def gere(game: GameData) -> bool:
    return game.id in JEUX


def concerne(game_id: str, chemin: Path) -> bool:
    """Un fichier que le launcher peut réécrire : une réparation ne doit pas le croire abîmé."""
    return (game_id in JEUX and chemin.stem.lower() in _FICHIERS
            and _SUFFIXE.fullmatch(chemin.suffix.lower()) is not None)


def noms_montres(game: GameData, config: Config) -> bool | None:
    """Le nom de celui qui parle s'affiche-t-il ? Sans choix du joueur : oui avec les sous-titres modernes, qui le
    mettent en couleur, non si on les éteint ; None quand le correctif installé ne les connaît pas."""
    choisi = config.noms_dialogues.get(game.id)
    if choisi is not None or not gere(game):
        return choisi
    ini = reglages_correctif.ini_du_correctif((config.install_path / game.executable).parent)
    moderne = reglages_correctif.valeur_posee(ini, "Accio.Subtitles", "Modern")
    return None if moderne is None else moderne.strip() != "0"


def langues(game: GameData, config: Config) -> tuple[LangueFichiers, ...]:
    """Les langues dont le jeu installé a les dialogues."""
    if not gere(game):
        return ()
    presents = {f.suffix.lower() for f in _fichiers(game, config) if f.stem.lower() == _FICHIERS[0]}
    return tuple(lg for lg in game_language.langues_disponibles(game, config)
                 if isinstance(lg, LangueFichiers) and _suffixe(lg) in presents)


def original(texte: str) -> str:
    """Le fichier tel que le jeu l'a livré, aides retirées comprises dans la partie gardée."""
    tete, garde, corps = texte.partition(_GARDE)
    return tete[:tete.index("]") + 1] + corps if garde else texte


def replique(game_id: str, contenu: str, nom: str) -> str:
    """Le texte d'une réplique tel que le jeu l'a livré, sans le ton entre crochets ; vide si elle manque."""
    ligne = re.search(rf"(?mi)^{re.escape(nom)}=[^\r\n]*", original(contenu))
    if ligne is None:
        return ""
    texte = ligne[0]
    for langue in dict.fromkeys(_AIDEES.values()):
        texte = noms_dialogues.transformer(game_id, texte, langue, False)
    return _repliques(boutons_dialogues.transformer(game_id, texte, "fr", False)).get(nom.strip().lower(), "")


def fondre(voix: str, premier: str, second: str, entre: str) -> str:
    """Le fichier de la voix avec les textes de `premier`, puis `entre` et ceux de `second` ; l'un ou l'autre
    vide : ceux de la voix, ou aucune deuxième langue."""
    un, deux = _repliques(premier), _repliques(second)

    def ligne(m: re.Match[str]) -> str:
        nom = m["nom"].strip().lower()
        if not m["texte"].strip():
            return m[0]
        texte = un.get(nom) or m["texte"].strip()
        suite = deux.get(nom, "")
        if suite and suite != texte and len(texte) + len(entre) + len(suite) <= _LETTRES_MAX:
            texte += entre + suite
        return f"{m['nom']}={m['avant']}{texte}{m['apres']}"
    return _LIGNE.sub(ligne, voix)


def appliquer(game: GameData, config: Config) -> int:
    """Pose ou retire tout ce que le joueur a choisi pour ses sous-titres, juste avant le lancement. Les
    boutons, sans choix de sa part, sont là quand une manette est branchée. Rend le nombre de fichiers réécrits."""
    if not gere(game):
        return 0
    lus: dict[Path, tuple[bytes, str, str]] = {}
    for fichier in _fichiers(game, config):
        try:
            octets = fichier.read_bytes()
            # HP3 écrit les siens en UTF-16 (avec sa marque), HP1 et HP2 dans la page de codes de Windows ;
            # latin-1 rend chaque octet tel quel, et rien de ce qui est posé n'y manque.
            code = "utf-16-le" if octets.startswith(b"\xff\xfe") else "latin-1"
            lus[fichier] = (octets, code, original(octets.decode(code)))
        except (OSError, ValueError):
            log.warning("Sous-titres : %s illisible", fichier.name, exc_info=True)

    boutons = config.boutons_dialogues.get(game.id)
    if boutons is None:
        boutons = manette_lecture.manette_branchee()
    noms = noms_montres(game, config)
    ton = config.ton_dialogues.get(game.id, False)

    def aider(fichier: Path, avec_noms: bool | None) -> str:
        texte, langue = lus[fichier][2], _AIDEES.get(fichier.suffix.lower())
        if langue is None:
            return texte
        texte = boutons_dialogues.transformer(game.id, texte, langue, boutons)
        return texte if avec_noms is None else noms_dialogues.transformer(
            game.id, texte, langue, avec_noms, ton)

    codes = {lg.code: _suffixe(lg) for lg in langues(game, config)}
    voix = codes.get(game_language.resoudre(game, config) or "")
    premier = codes.get(config.sous_titres.get(game.id, ""), voix)
    second = codes.get(config.sous_titres_deux.get(game.id, ""))
    if second == premier:
        second = None
    freres = {(f.stem.lower(), f.suffix.lower()): f for f in lus}
    entre = f"{_ENTRE.get(game.id, ' / ')}[{config.sous_titres_deux.get(game.id, '').upper()}] "
    ecrits = 0
    for fichier, (octets, code, nu) in lus.items():
        texte = aider(fichier, noms)
        if fichier.suffix.lower() == voix and (premier != voix or second) and nu.lstrip("\ufeff").startswith("["):
            un, deux = (freres.get((fichier.stem.lower(), s or "")) for s in (premier, second))
            texte = fondre(texte, aider(un, noms) if un else "", aider(deux, False) if deux else "", entre)
            texte += _GARDE + nu[nu.index("]") + 1:]
        try:
            neuf = texte.encode(code)
            if neuf != octets:
                ecrire_octets_atomique(fichier, neuf)
                ecrits += 1
        except (OSError, UnicodeError):
            log.warning("Sous-titres : %s non réécrit", fichier.name, exc_info=True)
    return ecrits


def _fichiers(game: GameData, config: Config) -> list[Path]:
    dossier = (config.install_path / game.executable).parent
    try:
        return [f for f in dossier.iterdir() if concerne(game.id, f)]
    except OSError:
        log.warning("Sous-titres : %s illisible", dossier, exc_info=True)
        return []


def _suffixe(langue: LangueFichiers) -> str:
    return "." + next((p.value.lower() for p in langue.ini if p.key == "Language"), langue.code)


def _repliques(texte: str) -> dict[str, str]:
    return {m["nom"].strip().lower(): m["texte"].strip() for m in _LIGNE.finditer(texte)}
