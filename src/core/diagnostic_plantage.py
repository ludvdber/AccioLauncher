"""Dire POURQUOI un jeu vient de s'arrêter, à partir de ce que Windows a noté.

Pour HP4-HP8 (HP1-HP3 ont leur propre journal, lu par `config_cassee`). Deux
sources, lisibles SANS élévation :

**① L'événement 1000 « Application Error » du journal Application.** Il nomme
le fichier où le plantage a eu lieu (`ModuleName`, `ModulePath`), le code
d'exception et le processus.

**On ne retient un événement que s'il est CELUI de notre processus** : même
`ProcessId` que le `Popen`, même code d'exception que son code de sortie (un
processus tué par une exception non gérée sort AVEC ce code). Cela écarte un
bruit relevé : chaque lancement de `hp8.exe` laisse un `c0000409` 2 s après le
départ, dans un AUTRE processus, alors que la partie continue et sort en 0.

**② Les détections de Microsoft Defender (événement 1117).** Elles nomment le
fichier mis en quarantaine : le jeu démarre alors sur « lecteur CD
introuvable », et rien ne relie ce message à l'antivirus. Un antivirus tiers
n'écrit pas ce journal : on n'en dit rien plutôt que d'en supposer (règle 108).

**③ Les fichiers que Windows refuse de charger (CodeIntegrity, 3077 et 3033).** Le
Contrôle intelligent des applications, ou une stratégie du PC, refuse un fichier sans
signature : le jeu sort en `0xC0E90002` ou sur son propre message, et ni l'antivirus ni
une réinstallation n'y sont pour rien. Les événements 3034 et 3076 (audit : fichier
chargé quand même) ne sont pas lus. On nomme le fichier et la cause, sans plus.

Lecture seule, Windows seulement (Wine n'a pas ces journaux), ne lève jamais.
`wevtutil` coûte ~105 ms : l'appelant le fait hors du fil de l'interface.
"""

import logging
import re
import subprocess
import sys
# B405/B314 (règle 2) : le XML lu ici est la SORTIE de `wevtutil.exe` (chemin
# absolu), jamais un fichier venu d'ailleurs. Les attaques visées exigent une DTD
# dans le document : wevtutil n'en écrit pas et échappe le texte des événements.
import xml.etree.ElementTree as ET  # nosec B405
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path, PureWindowsPath

from src.core.i18n import tr, tr_rapport
from src.core.win_utils import commande_systeme

log = logging.getLogger(__name__)

# Résolu à l'import, sous garde (règle 6).
if sys.platform == "win32":
    _SANS_FENETRE = subprocess.CREATE_NO_WINDOW
else:
    _SANS_FENETRE = 0
_NS = {"e": "http://schemas.microsoft.com/win/2004/08/events/event"}
_DELAI_S = 10
# Le plantage est noté AVANT que le processus ne meure ; la marge couvre
# l'écart d'horloge entre le relevé du lancement et l'horodatage de Windows.
_MARGE = timedelta(seconds=5)
# Les détections plus anciennes n'intéressent plus : 200 couvrent des mois.
_DETECTIONS = 200

# Un code de sortie à partir de 0xC0000000 est un statut d'ERREUR NT : le
# processus a été tué par une exception. En dessous, le jeu a choisi de sortir
# (HP6 sort en 1 à chaque fermeture normale).
_ERREUR_NT = 0xC0000000
DLL_INTROUVABLE = 0xC0000135
DLL_INVALIDE = 0xC000007B
DLL_INIT = 0xC0000142

# « Une stratégie de contrôle d'application a bloqué ce fichier » : le statut NT du processus tué, par code
# Windows d'un exe refusé dès son lancement (reliés par `RtlNtStatusToDosError`).
BLOQUE = 0xC0E90002
_MALVEILLANT = 0xC0E90007
_HORS_LIGNE, _SERVICE_EN_PANNE = 0xC0E9000A, 0xC0E9000C
ERREURS_BLOQUE = {4551: BLOQUE, 4556: _MALVEILLANT, 4557: 0xC0E90008, 4558: 0xC0E90009, 4559: _HORS_LIGNE,
                  4580: 0xC0E9000B, 4581: _SERVICE_EN_PANNE, 4582: 0xC0E9000D}
_STATUTS_BLOQUE = frozenset(ERREURS_BLOQUE.values())
_INTEGRITE = "Microsoft-Windows-CodeIntegrity/Operational"
_BLOCAGES = 200
# Le rapport remonte à deux semaines : assez pour une partie ratée, trop peu pour une vieille histoire.
_RECENT = timedelta(days=14)
_CLE_CONTROLE = r"SYSTEM\CurrentControlSet\Control\CI\Policy"

# Les pilotes graphiques, par le début de leur nom de module (NVIDIA, AMD, Intel).
_PILOTES = re.compile(r"^(nvd3dum|nvwgf2um|nvoglv|nvldumd|atiumd|aticfx|atidxx|amdxx|"
                      r"amdihk|igdumd|igd9|igdusc|igc|igxelpicd|ig9icd|ig4icd|iglhxs)",
                      re.IGNORECASE)


@dataclass(frozen=True)
class Plantage:
    """Ce que Windows dit d'un plantage. `module` vide : rien n'a été noté."""
    code: int
    module: str = ""
    chemin_module: str = ""
    version_module: str = ""
    decalage: str = ""


@dataclass(frozen=True)
class Constat:
    """Ce qu'on dira au joueur. `genre` : « antivirus », « bloque » ou « plantage »."""
    genre: str
    cause: str
    detail: str = ""
    fichiers: tuple[str, ...] = field(default_factory=tuple)


def code_de_plantage(code: object) -> int | None:
    """Le code non signé si c'est un statut d'erreur NT, None sinon."""
    if not isinstance(code, int) or isinstance(code, bool):
        return None
    code &= 0xFFFFFFFF
    return code if code >= _ERREUR_NT else None


def _temps_xpath(quand: datetime) -> str:
    """Horodatage UTC au format qu'attend le filtre XPath du journal."""
    if quand.tzinfo is None:
        quand = quand.astimezone()          # heure locale, comme `datetime.now()`
    return quand.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _evenements(canal: str, requete: str, combien: int) -> list[dict[str, str]]:
    """Les événements, du plus récent au plus ancien, en {nom de champ: valeur}.

    `/uni:true` : sortie UTF-16, la seule qui garde les accents des chemins
    (« Deuxième Partie » sortait illisible dans la page de code de la console).
    """
    if sys.platform != "win32":
        return []
    try:
        # Chemin système absolu (règle 1), liste d'arguments, aucun shell ;
        # la requête est construite ici, rien ne vient du catalogue.
        r = subprocess.run(  # nosec B603  # noqa: S603
            [commande_systeme("wevtutil.exe"), "qe", canal, f"/q:{requete}",
             "/f:xml", "/rd:true", f"/c:{combien}", "/uni:true"],
            capture_output=True, timeout=_DELAI_S, creationflags=_SANS_FENETRE)
    except (OSError, subprocess.SubprocessError) as exc:
        log.info("Journal %s illisible : %s", canal, exc)
        return []
    if r.returncode != 0 or not r.stdout:
        return []
    return lire_evenements(r.stdout)


def lire_evenements(brut: bytes) -> list[dict[str, str]]:
    """Le XML de `wevtutil` (UTF-16, BOM ou non) en liste de dictionnaires."""
    try:
        texte = brut.decode("utf-16-le").lstrip("\ufeff")
        racine = ET.fromstring("<r>" + texte + "</r>")  # nosec B314  # noqa: S314
    except (UnicodeDecodeError, ET.ParseError):
        return []
    sortie = []
    for ev in racine:
        champs = {d.get("Name") or "": d.text or ""
                  for d in ev.findall("e:EventData/e:Data", _NS)}
        temps = ev.find("e:System/e:TimeCreated", _NS)
        champs["_temps"] = temps.get("SystemTime", "") if temps is not None else ""
        sortie.append(champs)
    return sortie


def _hex(texte: str) -> int | None:
    try:
        return int(texte, 16)
    except (TypeError, ValueError):
        return None


def choisir_evenement(evenements: list[dict[str, str]], exe: str, pid: int | None,
                      code: int | None) -> dict[str, str] | None:
    """L'événement 1000 de NOTRE processus, ou None. Raison dans l'en-tête.
    `code` None : inconnu (le launcher lui-même, `arret_brutal`), le processus suffit.

    Le PREMIER de ce processus, pas le dernier : un plantage en entraîne souvent
    un second pendant que le processus meurt (HP8 : `d3d9.dll` du correctif, puis
    `ntdll.dll` une seconde après, qui aurait accusé Windows à tort).
    `evenements` va du plus récent au plus ancien (`/rd:true`).
    """
    for ev in reversed(evenements):
        if ev.get("AppName", "").lower() != exe.lower():
            continue
        if code is not None and _hex(ev.get("ExceptionCode", "")) != code:
            continue
        if pid is not None and _hex(ev.get("ProcessId", "")) != pid:
            continue
        return ev
    return None


def plantage(exe: str, pid: int | None, code: int | None, debut: datetime) -> Plantage:
    """Ce que le journal Application dit du plantage de `exe` depuis `debut`."""
    requete = ("*[System[Provider[@Name='Application Error'] and (EventID=1000) and "
               f"TimeCreated[@SystemTime>='{_temps_xpath(debut - _MARGE)}']]]")
    ev = choisir_evenement(_evenements("Application", requete, 50), exe, pid, code)
    if ev is None:
        return Plantage(code or 0)
    return Plantage(code or _hex(ev.get("ExceptionCode", "")) or 0, ev.get("ModuleName", ""), ev.get("ModulePath", ""),
                    ev.get("ModuleVersion", ""), ev.get("FaultingOffset", ""))


def _sous(chemin: str, dossier: Path) -> str | None:
    """Le chemin relatif de `chemin` dans `dossier`, sans égard à la casse."""
    c = PureWindowsPath(chemin)
    d = PureWindowsPath(str(dossier))
    parts_c = [p.lower() for p in c.parts]
    parts_d = [p.lower() for p in d.parts]
    if len(parts_c) <= len(parts_d) or parts_c[:len(parts_d)] != parts_d:
        return None
    return str(PureWindowsPath(*c.parts[len(parts_d):]))


def fichiers_en_quarantaine(detections: list[dict[str, str]], dossier: Path) -> list[str]:
    """Les fichiers du jeu que Defender a retirés et qui MANQUENT toujours.

    `Path` vaut « file:_C:\\…\\paul.dll », parfois plusieurs ressources jointes
    par « ; » (fichier, processus, entrée de registre). Un fichier revenu
    depuis (restauré, jeu réinstallé) n'est plus une cause.
    """
    trouves: list[str] = []
    for det in detections:
        for ressource in det.get("Path", "").split(";"):
            if not ressource.lower().startswith("file:_"):
                continue
            rel = _sous(ressource[len("file:_"):].strip(), dossier)
            # Windows ne distingue pas la casse : PC\Paul.dll et pc\paul.dll
            # sont le même fichier, à ne nommer qu'une fois.
            if rel is None or rel.lower() in (t.lower() for t in trouves):
                continue
            if not (dossier / Path(*PureWindowsPath(rel).parts)).exists():
                trouves.append(rel)
    return trouves


def quarantaine(dossier: Path) -> list[str]:
    """Les fichiers de `dossier` retirés par Microsoft Defender (événement 1117)."""
    detections = _evenements("Microsoft-Windows-Windows Defender/Operational",
                             "*[System[(EventID=1117)]]", _DETECTIONS)
    return fichiers_en_quarantaine(detections, dossier)


def _sans_volume(chemin: str) -> str:
    """Le chemin sans son disque : CodeIntegrity écrit « \\Device\\HarddiskVolume3\\Jeux\\… » là où le
    launcher dit « D:\\Jeux\\… »."""
    parts = PureWindowsPath(chemin).parts
    if len(parts) > 2 and parts[1].lower() == "device":
        return str(PureWindowsPath("\\", *parts[3:]))
    return str(PureWindowsPath("\\", *parts[1:]))


def fichiers_bloques(evenements: list[dict[str, str]], dossier: Path) -> dict[str, int]:
    """Les fichiers de `dossier` que Windows a refusé de charger, du plus récent au plus ancien, et le statut de
    chaque refus."""
    racine = Path(_sans_volume(str(dossier)))
    trouves: dict[str, int] = {}
    for ev in evenements:
        # Le champ du fichier n'a pas le même nom dans les deux événements.
        rel = _sous(_sans_volume(ev.get("File Name") or ev.get("FileNameBuffer") or ""), racine)
        if rel is not None and rel.lower() not in (t.lower() for t in trouves):
            trouves[rel] = _hex(ev.get("Status", "")) or BLOQUE
    return trouves


def _blocages(depuis: datetime) -> list[dict[str, str]]:
    return _evenements(_INTEGRITE, "*[System[(EventID=3077 or EventID=3033) and "
                       f"TimeCreated[@SystemTime>='{_temps_xpath(depuis)}']]]", _BLOCAGES)


def controle_intelligent() -> int | None:
    """Le Contrôle intelligent des applications de Windows 11 : 0 éteint, 1 actif, 2 en évaluation (il ne bloque
    pas encore) ; None s'il n'existe pas ici."""
    if sys.platform != "win32":
        return None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _CLE_CONTROLE) as cle:
            valeur = winreg.QueryValueEx(cle, "VerifiedAndReputablePolicyState")[0]
    except OSError:
        return None
    return valeur if isinstance(valeur, int) else None


def blocage(fichiers: Iterable[str], exe: str, code: int) -> Constat:
    """Le constat d'un fichier refusé par Windows ; `fichiers` vide : le journal ne l'a pas nommé."""
    fichiers = tuple(fichiers)
    if code == _MALVEILLANT:
        cause = tr("Windows a reconnu ce fichier comme malveillant et refuse de le charger. Ne le débloquez pas : "
                   "envoyez le rapport sur le Discord.")
    elif code in (_HORS_LIGNE, _SERVICE_EN_PANNE):
        cause = tr("Windows n'a pas pu vérifier ce fichier auprès de son service en ligne, et refuse de le charger "
                   "en attendant. Vérifiez votre connexion internet, puis relancez le jeu.")
    elif controle_intelligent() == 1:
        cause = tr("Le Contrôle intelligent des applications de Windows refuse les fichiers sans signature "
                   "qu'il ne connaît pas. Ce n'est pas l'antivirus : ni une exclusion, ni une réinstallation "
                   "du jeu n'y changent rien.")
    else:
        cause = tr("Une stratégie de contrôle des applications, active sur ce PC, refuse de charger ce fichier. "
                   "Ce n'est pas l'antivirus : ni une exclusion, ni une réinstallation du jeu n'y changent rien.")
    technique = " · ".join([exe, f"0x{code:08x}", *fichiers])
    log.info("Bloqué par Windows : %s", technique)
    return Constat("bloque", cause, technique, fichiers)


def lignes_de_rapport(dossiers: list[tuple[str, Path]]) -> list[str]:
    """Pour un rapport : l'état du Contrôle intelligent des applications, puis les fichiers bloqués de chaque
    (jeu, dossier) ces deux dernières semaines."""
    etats = {0: tr_rapport("éteint"), 1: tr_rapport("actif"), 2: tr_rapport("en évaluation")}
    etat = controle_intelligent()
    lignes = [] if etat is None else [
        tr_rapport("Contrôle intelligent des applications : {}").format(etats.get(etat, etat))]
    evenements = _blocages(datetime.now() - _RECENT) if dossiers else []
    bloques = [f"  {jeu} · {f}" for jeu, dossier in dossiers for f in fichiers_bloques(evenements, dossier)]
    if bloques:
        lignes += [tr_rapport("Fichiers bloqués par Windows :"), *bloques]
    return lignes


def _dans_windows(chemin: str) -> bool:
    parts = [p.lower() for p in PureWindowsPath(chemin).parts]
    return len(parts) > 1 and parts[1] == "windows"


def expliquer(p: Plantage, dossier: Path, exe: str) -> str:
    """La cause, en une ou deux phrases que le joueur peut suivre."""
    if p.code == DLL_INTROUVABLE:
        return tr("Windows n'a pas trouvé un fichier DLL dont le jeu a besoin. "
                  "« Vérifier / réparer les fichiers », dans les réglages du jeu, le remet en place.")
    if p.code in (DLL_INVALIDE, DLL_INIT):
        return tr("Un fichier DLL du jeu est abîmé ou n'a pas pu démarrer. "
                  "« Vérifier / réparer les fichiers », dans les réglages du jeu, le remet en place.")
    if not p.module:
        return tr("Windows n'a pas noté où le plantage a eu lieu.")
    if p.module.lower() == exe.lower():
        return tr("Le plantage a eu lieu dans le jeu lui-même ({}).").format(p.module)
    if _sous(p.chemin_module, dossier) is not None:
        return tr("Le plantage a eu lieu dans {}, un fichier installé avec le jeu "
                  "(un correctif ou un composant).").format(p.module)
    if _PILOTES.match(p.module):
        return tr("Le plantage a eu lieu dans le pilote de la carte graphique ({}). "
                  "Mettre ce pilote à jour règle le plus souvent ce cas.").format(p.module)
    if _dans_windows(p.chemin_module):
        return tr("Le plantage a eu lieu dans un composant de Windows ({}). La cause est "
                  "souvent ailleurs : un pilote graphique ancien, ou un programme qui "
                  "s'affiche par-dessus le jeu.").format(p.module)
    return tr("Le plantage a eu lieu dans {}, un programme extérieur au jeu qui s'y "
              "accroche (une surimpression comme celle de Discord, Steam ou RivaTuner, "
              "un enregistreur vidéo…). Essayez de jouer sans lui.").format(p.module)


def detail(p: Plantage, exe: str) -> str:
    """Une ligne technique, à coller telle quelle sur Discord."""
    morceaux = [exe, f"0x{p.code:08x}"]
    if p.module:
        morceaux.append(" ".join(x for x in (p.module, p.version_module) if x))
        if p.decalage:
            morceaux.append(f"+0x{p.decalage}")
    return " · ".join(morceaux)


def apres_la_partie(dossier: Path | None, exe: str, pid: int | None, code: object,
                    debut: datetime | None, partie: bool) -> Constat | None:
    """Ce qu'il faut dire au joueur après cette partie, ou None si rien.

    Un plantage d'abord par son code ; la quarantaine seulement si le
    lancement a échoué (pas de vraie partie) ou planté : un jeu qui a tourné
    n'a pas besoin du fichier, et le redire à chaque retour serait du bruit.
    Même règle pour un fichier que Windows refuse de charger.
    """
    if sys.platform != "win32" or dossier is None or debut is None or not exe:
        return None
    nt = code_de_plantage(code)
    if nt is None and partie:
        return None
    retires = quarantaine(dossier)
    if retires:
        log.info("Fichiers du jeu en quarantaine Defender : %s", retires)
        return Constat("antivirus", "", fichiers=tuple(retires))
    # Un fichier refusé n'explique pas un plantage ordinaire (le jeu s'est passé de lui) : seulement un arrêt
    # au lancement, ou le code qui dit le refus.
    if nt in _STATUTS_BLOQUE or not partie:
        bloques = fichiers_bloques(_blocages(debut - _MARGE), dossier)
        if bloques or nt in _STATUTS_BLOQUE:
            code_refus = nt if nt in _STATUTS_BLOQUE and nt != BLOQUE else next(iter(bloques.values()), BLOQUE)
            return blocage(bloques, exe, code_refus)
    if nt is None:
        return None
    p = plantage(exe, pid, nt, debut)
    log.info("Plantage : %s", detail(p, exe))
    return Constat("plantage", expliquer(p, dossier, exe), detail(p, exe))
