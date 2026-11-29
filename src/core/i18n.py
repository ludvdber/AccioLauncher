"""Internationalisation FR / EN / ES — sans dépendance Qt.

Le français est la langue SOURCE : les chaînes du code SONT les clés.
Les traductions vivent dans `src/data/i18n/<code>.json`, jamais dans ce module —
un traducteur bénévole n'a donc aucune ligne de Python à toucher :

    {"_meta": {"code": "es", "name": "Español", "translators": ["Nom"]},
     "strings": {"clé française": "traducción", …}}

Ajouter une langue = déposer un fichier. `available_languages()` le découvre
seul et le sélecteur des Paramètres l'affiche sans le moindre changement de code.

Repli en cascade : langue active → anglais → clé française. Une traduction
partielle reste donc utilisable telle quelle, ce qui permet d'accepter une
contribution à 60 % sans jamais afficher de trou.

Un fichier déposé dans `~/Games/AccioLauncher/_Launcher/i18n/<code>.json` est fusionné
par-dessus celui embarqué : un traducteur voit son travail dans le vrai
launcher, sans attendre ni merge ni release.

Les chaînes paramétrées utilisent des gabarits `{}` : `tr("Version {}").format(x)`.
Changer de langue nécessite un redémarrage (les chaînes sont posées à la
construction des widgets) — l'UI le précise.
"""

import json
import locale
import logging
import os
import re
import string
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NamedTuple

from src.core.config import DEFAULT_LANGUAGE, I18N_DIR, USER_I18N_DIR

log = logging.getLogger(__name__)

# Langue dans laquelle le code est écrit : ses chaînes servent de clés.
SOURCE_LANGUAGE = "fr"
# `DEFAULT_LANGUAGE` (= "en") vient de config.py : c'est aussi la valeur par
# défaut de `Config.langue`, et config.py ne peut pas importer ce module.


class LanguageInfo(NamedTuple):
    """Une langue proposable à l'utilisateur."""
    code: str          # "fr", "en", "es"…
    name: str          # nom dans la langue elle-même ("Español")
    translators: tuple[str, ...]
    # Séparateur décimal : « 1,1 Go » en français et en espagnol, « 1.1 GB » en
    # anglais. Ce n'est pas une chaîne à traduire mais une propriété de la
    # langue — d'où sa place dans `_meta` et non dans `strings`. La virgule est
    # le défaut parce que c'est le cas majoritaire : une langue ajoutée sans y
    # penser tombe du bon côté, et l'anglais, lui, le déclare.
    decimal: str = ","


_SOURCE_INFO = LanguageInfo(SOURCE_LANGUAGE, "Français", ("ASTeam",), ",")

_lang = SOURCE_LANGUAGE
# Cache des dictionnaires chargés : code → {clé française: traduction}
_strings: dict[str, dict[str, str]] = {}
# Cache de la découverte des fichiers (None tant que rien n'a été scanné)
_catalogue: dict[str, LanguageInfo] | None = None


def _read_pack(path: Path) -> tuple[dict[str, str], dict[str, Any]]:
    """Lit un fichier de langue. Retourne ({} , {}) si illisible ou aberrant.

    Un fichier de traduction peut venir d'une contribution extérieure ou du
    dossier utilisateur : il ne doit JAMAIS empêcher le launcher de démarrer.
    """
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:     # RecursionError : `[[[[…` sur 100 000 niveaux (B3)
        log.warning("Fichier de langue illisible (%s) : %s", path.name, exc)
        return {}, {}
    if not isinstance(raw, dict):
        log.warning("Fichier de langue aberrant (%s) : racine non-objet", path.name)
        return {}, {}
    meta = raw.get("_meta")
    strings = raw.get("strings")
    if not isinstance(meta, dict):
        meta = {}
    if not isinstance(strings, dict):
        log.warning("Fichier de langue sans bloc « strings » : %s", path.name)
        return {}, meta
    # On ne garde que les paires réellement exploitables — une valeur non-texte
    # ferait planter le premier setText() qui la reçoit.
    # Et dont les champs `{…}` sont ceux de la clé : un fichier déposé dans `_Launcher/i18n/` avec « {n} games »
    # pour « {} jeux » faisait lever le `.format()` de l'appelant (B7, audit du 2026-11-18).
    clean = {k: v for k, v in strings.items() if isinstance(k, str) and isinstance(v, str)
             and _gabarits(v) == _gabarits(k)}
    if len(clean) != len(strings):
        log.warning("%d entrée(s) ignorée(s) dans %s (valeur non-texte ou champs {…} différents de la clé)",
                    len(strings) - len(clean), path.name)
    return clean, meta


def _gabarits(texte: str) -> list[str] | None:
    """Les champs `{…}` d'un texte, triés (l'ordre des champs nommés change d'une langue à l'autre) ; None s'il
    est mal formé (une `{` seule)."""
    try:
        return sorted(champ for _, champ, _, _ in string.Formatter().parse(texte) if champ is not None)
    except ValueError:
        return None


def _discover() -> dict[str, LanguageInfo]:
    """Scanne les langues embarquées puis celles du dossier utilisateur."""
    global _catalogue
    if _catalogue is not None:
        return _catalogue

    found: dict[str, LanguageInfo] = {SOURCE_LANGUAGE: _SOURCE_INFO}
    for directory in (I18N_DIR, USER_I18N_DIR):
        try:
            paths = sorted(directory.glob("*.json"))
        except OSError:
            continue
        for path in paths:
            code = path.stem.lower()
            if code == SOURCE_LANGUAGE:
                continue  # le français est la source, il n'a pas de fichier
            strings, meta = _read_pack(path)
            if not strings:
                continue
            previous = _strings.get(code, {})
            # Le dossier utilisateur complète l'embarqué au lieu de l'écraser :
            # une surcharge partielle reste utilisable.
            _strings[code] = {**previous, **strings}
            names = meta.get("translators")
            translators = tuple(n for n in names if isinstance(n, str)) \
                if isinstance(names, list) else ()
            existing = found.get(code)
            # Une valeur fantaisiste ne doit pas se retrouver au milieu d'un
            # nombre : seuls la virgule et le point sont acceptés.
            sep = meta.get("decimal")
            if sep not in (",", "."):
                sep = existing.decimal if existing else ","
            found[code] = LanguageInfo(
                code=code,
                name=str(meta.get("name") or (existing.name if existing else code.upper())),
                translators=tuple(dict.fromkeys((existing.translators if existing else ())
                                                + translators)),
                decimal=sep,
            )

    _catalogue = found
    return found


def available_languages() -> tuple[LanguageInfo, ...]:
    """Langues proposables : le français d'abord, puis les autres par code."""
    found = _discover()
    others = sorted((info for code, info in found.items() if code != SOURCE_LANGUAGE),
                    key=lambda i: i.code)
    return (found[SOURCE_LANGUAGE], *others)


def decimal_separator() -> str:
    """Séparateur décimal de la langue courante (« , » ou « . »)."""
    info = _discover().get(_lang)
    return info.decimal if info is not None else ","


def is_supported(lang: str) -> bool:
    return lang in _discover()


def langue_windows(langid: int) -> str:
    """Le code de langue (« fr ») d'un LANGID Windows, "" s'il est inconnu.

    Par la table de la bibliothèque standard (`locale.windows_locale`), pas
    par une liste codée : un `de.json` déposé est pré-choisi sur un Windows
    allemand (règle 54 ; audit du 2026-11-02).
    """
    return locale.windows_locale.get(langid, "").split("_")[0]


def detect_system_language() -> str:
    """Langue du système si elle est disponible, sinon `DEFAULT_LANGUAGE`.

    Volontairement sans Qt (ce module est importé par du code métier pur) et
    sans supposer Windows : le portage Linux passe par les variables d'env.
    """
    raw = ""
    if sys.platform == "win32":
        try:
            import ctypes
            raw = langue_windows(ctypes.windll.kernel32.GetUserDefaultUILanguage())
        except (AttributeError, OSError) as exc:
            log.debug("Langue système Windows indéterminable : %s", exc)
    if not raw:
        raw = next((c for c in _langues_posix(os.environ) if is_supported(c)), "")
    return raw if raw and is_supported(raw) else DEFAULT_LANGUAGE


def _langues_posix(env: Mapping[str, str]) -> list[str]:
    """Les codes de langue que l'environnement propose, du préféré au dernier.

    L'ordre de gettext : `LANGUAGE` d'abord, liste « fr:en » de préférences
    (réglage courant d'Ubuntu, avec `LANG=en_US`), puis `LC_ALL`,
    `LC_MESSAGES`, `LANG`. « C » et « POSIX » ne disent aucune langue : on
    passe au suivant. Lu en dernier, `LANGUAGE` donnait « en » au lieu de
    « fr », et `LC_ALL=C` arrêtait la recherche (audit du 2026-11-16).
    """
    valeurs = [*env.get("LANGUAGE", "").split(":"),
               *(env.get(var, "") for var in ("LC_ALL", "LC_MESSAGES", "LANG"))]
    codes = [v.split(".")[0].split("@")[0].split("_")[0].strip().lower() for v in valeurs]
    return [c for c in codes if c and c not in ("c", "posix")]


def set_language(lang: str) -> None:
    """Fixe la langue active. Une langue inconnue retombe sur la source."""
    global _lang
    _lang = lang if is_supported(lang) else SOURCE_LANGUAGE


def get_language() -> str:
    return _lang


def texte_dans(valeur: object, langue: str) -> str:
    """Un texte de catalogue (chaîne, ou `{code: texte}`) dans `langue`, sinon dans
    la langue source ; "" si rien d'utilisable. Pure.

    Recopiée à l'identique dans `atelier` et `nouveautes` jusqu'au 2026-10-25.
    """
    if isinstance(valeur, str):
        return valeur.strip()
    if not isinstance(valeur, dict):
        return ""
    for code in (langue, SOURCE_LANGUAGE):
        texte = valeur.get(code)
        if isinstance(texte, str) and texte.strip():
            return texte.strip()
    return ""


# Texte de données embarquées gardé dans un objet figé : la chaîne seule, ou les
# paires (code, texte) triées (hachable, contrairement à un dict).
TexteTraduit = str | tuple[tuple[str, str], ...]


def texte_traduit(valeur: object) -> TexteTraduit | None:
    """Chaîne ou `{code: texte}` (avec la langue source) lu d'un JSON embarqué ;
    None si inutilisable. Pure."""
    if isinstance(valeur, str):
        return valeur
    if (isinstance(valeur, dict) and isinstance(valeur.get(SOURCE_LANGUAGE), str)
            and all(isinstance(k, str) and isinstance(v, str) for k, v in valeur.items())):
        return tuple(sorted(valeur.items()))
    return None


def dans_la_langue(texte: TexteTraduit) -> str:
    """`texte` dans la langue courante, lue à chaque appel : un objet gardé depuis
    le démarrage suit le changement de langue (règle 67)."""
    return texte_dans(texte if isinstance(texte, str) else dict(texte), _lang)


def tr(text: str) -> str:
    """Traduit une chaîne source française vers la langue active.

    Repli en cascade : langue active → anglais → français (la clé). Un trou de
    traduction dégrade donc vers une langue lisible, jamais vers du vide.
    """
    if _lang == SOURCE_LANGUAGE:
        return text
    _discover()
    hit = _strings.get(_lang, {}).get(text)
    if hit is not None:
        return hit
    if _lang != DEFAULT_LANGUAGE:
        hit = _strings.get(DEFAULT_LANGUAGE, {}).get(text)
        if hit is not None:
            return hit
    return text


_FINE_AVANT = re.compile(r" ([;!?])")
_INSECABLE_AVANT = re.compile(r" ([:»%])")


def typo(texte: str) -> str:
    """En français, les espaces de la typographie deviennent insécables : fine avant ; ! ?,
    insécable avant : » % et après «. Une ligne ne commence plus par « : » ni ne finit sur
    « « » (fiches d'aide, à 1280×800 : « : plus de déchirure… », audit UI, 2026-11-13).
    Pour le texte riche, sans danger : ses attributs n'ont jamais d'espace avant « : »."""
    if _lang != SOURCE_LANGUAGE:
        return texte
    texte = _FINE_AVANT.sub("\u202f\\1", texte)
    texte = _INSECABLE_AVANT.sub("\u00a0\\1", texte)
    return texte.replace("« ", "«\u00a0")


def trn(n: int, un: str, plusieurs: str) -> str:
    """Le gabarit traduit qui s'accorde avec `n` ; l'appelant le formate.

    « 1 points », « et 1 autres » : les pluriels étaient écrits pour le cas
    courant, et le cas 1 arrivait tôt ou tard (audit du 2026-10-29). Deux
    CLÉS françaises, chacune traduite. En français, 0 et 1 prennent le
    singulier ; en anglais et en espagnol, 1 seul.
    """
    singulier = n in (0, 1) if _lang == SOURCE_LANGUAGE else n == 1
    return tr(un if singulier else plusieurs)


def translator_credits() -> tuple[tuple[str, tuple[str, ...]], ...]:
    """(nom de langue, traducteurs) pour l'écran « À propos ».

    Le français est exclu : c'est la langue source, elle n'est pas traduite.
    """
    return tuple((info.name, info.translators) for info in available_languages()
                 if info.code != SOURCE_LANGUAGE and info.translators)


def _reset_for_tests() -> None:
    """Vide les caches de découverte (tests uniquement)."""
    global _catalogue
    _catalogue = None
    _strings.clear()
