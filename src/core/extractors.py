"""Extracteurs d'archives 7z et zip avec protection Zip Slip.

Indépendant de Qt — l'orchestrateur (Installer) injecte les callbacks de progression
et le check d'annulation.

7z.exe (bundlé avec l'app) est l'unique extracteur 7z : progression fine,
annulation immédiate (kill du process), support natif des archives
multi-volumes (.7z.001) et de tous les filtres (BCJ2…). py7zr a été retiré
le 2026-06-10 : il ne savait ni annuler, ni progresser, ni lire BCJ2.
"""

import logging
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import zipfile
from collections import deque
from pathlib import Path
from typing import IO, Any
from collections.abc import Callable, Iterable, Iterator

from src.core.chemins import chemin_relatif_sur

log = logging.getLogger(__name__)

# Règle 6 : nommée à l'import et sous garde, la constante n'existe que sous Windows.
if sys.platform == "win32":
    _SANS_FENETRE = subprocess.CREATE_NO_WINDOW
else:
    _SANS_FENETRE = 0


class ExtractionEchouee(RuntimeError):
    """7-Zip a rendu un code d'échec. `sortie` garde ses dernières lignes.

    Sans elles, la seule chose connue était « code 2 », qui couvre aussi bien
    une archive tronquée qu'un fichier qu'un antivirus refuse de laisser
    écrire : la boîte d'échec accusait l'archive dans tous les cas (ACT-003).
    Les messages propres de 7-Zip sont en anglais quelle que soit la langue de
    Windows ; c'est sur eux que `echecs.cause_installation` s'appuie.
    """

    def __init__(self, message: str, sortie: str = "") -> None:
        super().__init__(message)
        self.sortie = sortie


class SeptZipIntrouvable(RuntimeError):
    """Ni 7-Zip embarqué ni 7-Zip du système : rien ne peut décompresser."""


class ArchiveRefusee(ValueError):
    """Une entrée sortirait du dossier d'installation (avant ou après extraction)."""

# Callbacks injectés depuis l'Installer.
ProgressCb = Callable[[int], None]
CancelledCb = Callable[[], bool]

# Délai max pour lister le contenu d'une archive avant extraction.
_LIST_TIMEOUT_S = 120
# Délai de récupération du process 7z APRÈS la fin de son flux de sortie.
# Ce n'est pas une limite de durée d'extraction : à ce point-là, 7z.exe a
# déjà fini d'écrire.
_REAP_TIMEOUT_S = 30


def check_path_traversal(destination: Path, member_name: str) -> bool:
    r"""Vérifie qu'un fichier extrait ne sort pas du dossier de destination (Zip Slip).

    Les « \ » sont normalisés d'abord, comme le fait déjà `chemins.refus_de_chemin`.
    Nos archives sont fabriquées sous Windows et leurs entrées portent donc des
    antislashs — or sous POSIX ce n'est PAS un séparateur : « ..\..\evil.dll »
    y passait pour un nom de fichier ordinaire, et la vérification le déclarait
    sûr. Le garde-fou anti-Zip-Slip était donc inopérant hors Windows.
    """
    target = (destination / member_name.replace("\\", "/")).resolve()
    return target.is_relative_to(destination.resolve())


def is_unsafe_entry(name: str) -> bool:
    """True si un nom d'entrée d'archive sortirait du dossier de destination.

    Fonction pure (testable sans 7z ni disque) : la barrière commune à tout
    chemin venu du dehors (`chemins.refus_de_chemin`, ACT-007).
    """
    return not chemin_relatif_sur(name)


def find_7z_exe() -> str | None:
    """Cherche 7z.exe : d'abord bundlé avec l'app, puis sur le système.

    Sous Linux, le 7-Zip OFFICIEL pour Linux (`7zzs`, lié statiquement : il ne
    dépend pas de la libstdc++ de la machine), embarqué comme 7z.exe l'est
    sous Windows ; puis celui du système — `7zz` (l'officiel), `7z` et `7za`
    (p7zip, présent dans l'image Bazzite). Jamais py7zr (règle 92).
    """
    if getattr(sys, "frozen", False):
        base = Path(sys._MEIPASS)  # type: ignore[attr-defined]
    else:
        base = Path(__file__).resolve().parent.parent.parent
    if sys.platform != "win32":
        return _find_7z_linux(base)
    bundled = base / "assets" / "7z" / "7z.exe"
    if bundled.exists():
        return str(bundled)

    candidates = [
        Path(r"C:\Program Files\7-Zip\7z.exe"),
        Path(r"C:\Program Files (x86)\7-Zip\7z.exe"),
    ]
    for p in candidates:
        if p.exists():
            return str(p)
    # Sous Windows, on s'arrête là. L'ancien repli lançait « 7z » par son SEUL
    # nom, donc cherché d'abord dans le dossier de l'exe appelant — souvent
    # Téléchargements (cf. `win_utils.commande_systeme`) — pour un cas qui
    # n'arrive pas : l'exe embarqué est toujours là, en mode gelé comme en
    # développement. Sous Linux (`_find_7z_linux`), `shutil.which` rend un
    # chemin ABSOLU trouvé dans le PATH, sans lancer quoi que ce soit.
    return None


def _find_7z_linux(base: Path) -> str | None:
    """7-Zip sous Linux : l'embarqué, sinon celui du système (chemin ABSOLU)."""
    embarque = base / "assets" / "7z" / "linux" / "7zzs"
    if embarque.is_file() and os.access(embarque, os.X_OK):
        return str(embarque)
    for nom in ("7zz", "7z", "7za"):
        trouve = shutil.which(nom)
        if trouve:
            return os.path.abspath(trouve)
    return None


# Ce que 7-Zip écrit pour revenir sur sa ligne de progression. Sous Linux, le
# 7-Zip officiel ne passe PAS à la ligne entre deux pourcentages : il recule
# avec des retours arrière (`\b`), relevé sur 7zzs 26.00 (« 0%\b\b\b\b 29% 1 -
# src/f1.bin\b\b… »). Lu ligne à ligne, tout le flux d'une extraction n'était
# qu'UNE ligne : la barre restait à 0 % jusqu'à la fin.
_RETOURS_DE_7Z = re.compile(rb"[\r\n\x08]+")


def _segments_de_progression(flux: IO[str]) -> Iterator[str]:
    """Le flux de 7-Zip découpé à chaque retour — ligne, chariot OU arrière.

    Lu sur le descripteur brut, par blocs : `os.read` rend ce qui est déjà
    arrivé, au lieu d'attendre une fin de ligne qui ne vient pas.
    """
    fd = flux.fileno()
    reste = b""
    while True:
        bloc = os.read(fd, 4096)
        if not bloc:
            break
        *morceaux, reste = _RETOURS_DE_7Z.split(reste + bloc)
        for morceau in morceaux:
            if morceau:
                yield morceau.decode("utf-8", "replace")
    if reste:
        yield reste.decode("utf-8", "replace")


# 7z.exe écrit sur une console dans la page OEM (cp850) ; lue comme ANSI, la liste
# rendait « Ph‚nix » pour « Phénix » et perdait le tiret long : la barrière Zip Slip
# contrôlait d'autres noms que ceux écrits sur le disque (mesuré le 2026-10-25).
# Sous Linux, 7zz écrit déjà en UTF-8 et un 7z système ancien ne connaît pas -scc.
_SORTIE_UTF8 = ("-sccUTF-8",) if sys.platform == "win32" else ()

# Toutes les combien de secondes l'annulation est regardée quand 7-Zip se tait.
_VEILLE_ANNULATION_S = 0.2


def _lu_a_part(lignes: Iterable[str]) -> queue.Queue[str | None]:
    """Les lignes de 7-Zip lues par un fil à part, None à la fin du flux.

    Lire le flux dans la boucle même ne regardait l'annulation qu'à chaque ligne :
    un 7-Zip figé (disque qui ne répond plus, antivirus qui retient un fichier)
    n'écrit plus rien, et « Annuler » restait sans effet (ticket #64). Le fil
    s'arrête de lui-même quand le processus est tué : son flux se ferme.
    """
    file: queue.Queue[str | None] = queue.Queue()

    def lire() -> None:
        try:
            for ligne in lignes:
                file.put(ligne)
        except (OSError, ValueError):
            pass      # flux fermé par le kill : fin normale d'une annulation
        finally:
            file.put(None)

    threading.Thread(target=lire, name="sortie-7z", daemon=True).start()
    return file


def list_7z_entries(archive: Path, exe: str) -> list[str]:
    """Noms des entrées d'une archive 7z, via `7z l -slt`."""
    return noms_des_entrees(_sortie_slt(archive, exe))


def noms_des_entrees(sortie_slt: str) -> list[str]:
    """Les « Path = » d'une liste `7z l -slt`. Pure."""
    return [
        line[len("Path = "):].strip()
        for line in sortie_slt.splitlines()
        if line.startswith("Path = ")
    ]


def _sortie_slt(archive: Path, exe: str) -> str:
    """La liste `7z l -slt` brute d'une archive.

    `-ba` supprime l'en-tête (sinon l'archive elle-même apparaît comme entrée),
    `-p` fournit un mot de passe vide : sans lui, une archive à en-têtes
    chiffrés ferait attendre 7z.exe sur une invite invisible, et le thread
    d'installation resterait bloqué pour toujours.
    """
    kwargs: dict[str, Any] = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = _SANS_FENETRE
    # `exe` est un chemin absolu (`find_7z_exe`), l'archive est la nôtre ;
    # liste d'arguments, aucun shell.
    proc = subprocess.run(  # nosec B603  # noqa: S603
        [exe, "l", "-slt", "-ba", "-p", *_SORTIE_UTF8, str(archive)],
        capture_output=True, encoding="utf-8", errors="replace",
        timeout=_LIST_TIMEOUT_S, **kwargs,
    )
    if proc.returncode != 0:
        raise ExtractionEchouee(
            f"Contenu de l'archive illisible (7z.exe code {proc.returncode})",
            "\n".join((proc.stdout + "\n" + proc.stderr).strip().splitlines()[-8:]),
        )
    return str(proc.stdout)


# Une entrée de type LIEN, dans la liste `-slt` de 7-Zip : « Symbolic Link = »
# non vide, ou un mode Unix qui commence par « l » (« A_ lrwxrwxrwx »).
_MODE_LIEN = re.compile(r"(?:^|\s)l[rwxsStT-]{9}(?:\s|$)")


def liens_de_l_archive(sortie_slt: str) -> list[str]:
    """Les entrées qui sont des liens symboliques, d'après `7z l -slt`. Pure."""
    liens, nom = [], ""
    for ligne in sortie_slt.splitlines():
        if ligne.startswith("Path = "):
            nom = ligne[len("Path = "):].strip()
        elif ligne.startswith("Symbolic Link = ") and ligne[len("Symbolic Link = "):].strip():
            liens.append(nom)
        elif ligne.startswith("Attributes = ") and _MODE_LIEN.search(ligne[len("Attributes = "):]):
            liens.append(nom)
    return sorted(set(liens))


def refus_d_entree(nom: str, dossier_du_jeu: str | None) -> str | None:
    """Pourquoi une entrée d'archive est refusée, ou None. Pure.

    La destination est le dossier des JEUX : il contient `_Launcher/` (config,
    copies de sauvegardes), les autres jeux et, sous Linux, le préfixe Wine.
    Une entrée doit donc rester DANS le dossier du jeu (le premier composant
    de son `executable`), pas seulement dans la destination (audit du
    2026-10-29). Relevé sur les 38 archives publiées, toutes versions : chacune
    n'a qu'un premier niveau, ce dossier-là.
    """
    if is_unsafe_entry(nom):
        return "chemin hors destination"
    if dossier_du_jeu is None:
        return None
    parties = [x for x in nom.replace("\\", "/").split("/") if x not in ("", ".")]
    if not parties or parties[0].casefold() != dossier_du_jeu.casefold():
        return f"hors du dossier {dossier_du_jeu}"
    return None


def liens_sortants(dossier: Path) -> list[Path]:
    """Les liens (symboliques, jonctions) DÉJÀ présents dans `dossier` qui mènent
    hors de lui. 7-Zip écrit À TRAVERS un lien existant (prouvé avec `7zzs`) :
    une extraction par-dessus (réparation) écrirait ailleurs."""
    if not dossier.exists() and not dossier.is_symlink():
        return []
    racine = dossier.resolve()
    sortants = []
    candidats = [dossier]
    for parent, dossiers, fichiers in os.walk(dossier, followlinks=False):
        candidats += [Path(parent) / n for n in (*dossiers, *fichiers)]
    for chemin in candidats:
        est_lien = chemin.is_symlink() or (hasattr(os.path, "isjunction") and os.path.isjunction(chemin))
        if est_lien and (chemin == dossier or not chemin.resolve().is_relative_to(racine)):
            sortants.append(chemin)
    return sortants


def verify_archive_entries(archive: Path, exe: str, dossier_du_jeu: str | None = None) -> list[str]:
    """Refuse une archive dont une entrée sortirait du dossier de destination.

    Contrôle AVANT extraction : c'est le seul moment où l'on peut encore
    empêcher l'écriture. `verify_extracted_paths` ne peut pas jouer ce rôle —
    il parcourt l'intérieur de la destination, donc un fichier écrit dehors
    n'y apparaît par construction jamais. 7-Zip neutralise les `..` de son
    côté, mais c'est un comportement non documenté ici et hors de notre
    contrôle : on le vérifie explicitement.
    """
    sortie = _sortie_slt(archive, exe)
    entries = noms_des_entrees(sortie)
    unsafe = [n for n in entries if refus_d_entree(n, dossier_du_jeu) is not None]
    # Un lien, même interne, est refusé : une entrée suivante écrirait à travers.
    unsafe += [n for n in liens_de_l_archive(sortie) if n not in unsafe]
    if unsafe:
        log.critical("Archive refusée : %d entrée(s) hors du dossier du jeu ou liens : %s",
                     len(unsafe), unsafe[:5])
        raise ArchiveRefusee(
            f"Archive refusée : {len(unsafe)} entrée(s) tentent de sortir du "
            f"dossier d'installation (première : {unsafe[0]!r})"
        )
    log.info("Contenu de l'archive validé : %d entrées, aucune évasion", len(entries))
    return entries


def premiers_niveaux(entries: Iterable[str]) -> set[str]:
    """Noms de premier niveau que pose une archive (`HP2/system/x` → `HP2`). Pure."""
    niveaux = set()
    for nom in entries:
        parties = [x for x in nom.replace("\\", "/").split("/") if x not in ("", ".")]
        if parties and parties[0] != "..":
            niveaux.add(parties[0])
    return niveaux


def verify_extracted_paths(destination: Path, racines: Iterable[str] | None = None) -> None:
    """Vérifie post-extraction qu'aucun lien ne pointe hors de destination.

    Complément de `verify_archive_entries` : le parcours n'énumère que
    l'intérieur de la destination, il ne peut donc PAS détecter un fichier
    écrit dehors — mais `resolve()` suit les liens, ce qui attrape un lien
    symbolique ou une jonction extraits qui pointeraient ailleurs.

    Ne résout QUE les liens : un `resolve()` par fichier faisait des dizaines de
    milliers d'appels système sur un jeu de plusieurs Go, barre figée à 100 %.
    Un `is_symlink()` est un simple lstat, et un fichier ordinaire ne peut pas
    sortir de la destination puisqu'il y a été écrit.

    `racines` : les noms de premier niveau que l'archive a posés — on ne
    parcourt QU'EUX. La destination est le dossier des jeux, qui contient
    aussi `_Launcher/` et, sous Linux, le préfixe Wine, où `dosdevices/z:`
    est un lien LÉGITIME vers `/`. Parcourir tout le dossier refusait donc
    TOUTE installation une fois Wine préparé (« Path traversal détecté après
    extraction : …/prefixes/umu/dosdevices/z: », HP2 sur Bazzite, 2026-09-30),
    et visitait au passage les milliers de fichiers du préfixe.
    """
    dest_resolved = destination.resolve()
    if racines is None:
        departs = [destination]
    else:
        departs = [destination / nom for nom in sorted(racines)]
    for depart in departs:
        elements = [depart] if depart.is_symlink() else (
            depart.rglob("*") if depart.is_dir() else [])
        for item in elements:
            if not item.is_symlink():
                continue
            if not item.resolve().is_relative_to(dest_resolved):
                log.critical("Lien hors destination détecté post-extraction : %s", item)
                raise ArchiveRefusee(f"Path traversal détecté après extraction : {item}")


def extract_7z_subprocess(
    archive: Path, destination: Path,
    progress: ProgressCb, cancelled: CancelledCb, dossier_du_jeu: str | None = None,
) -> None:
    """Extraction via 7z.exe — progression parsée sur stdout (-bsp1), kill sur annulation."""
    exe = find_7z_exe()
    if exe is None:
        raise SeptZipIntrouvable(
            "7z.exe introuvable : l'extraction de cette archive a échoué.\n"
            "Réinstallez Accio Launcher ou installez 7-Zip depuis https://7-zip.org."
        )

    # Valider le contenu AVANT d'écrire quoi que ce soit sur le disque.
    entries = verify_archive_entries(archive, exe, dossier_du_jeu)
    if dossier_du_jeu is not None:
        _refuser_les_liens_sortants(destination / dossier_du_jeu)

    # Sous Linux, CHEMIN compris : embarqué ou celui du système, ce n'est pas
    # le même 7-Zip, et c'est la première chose à savoir d'une extraction ratée.
    outil = "7z.exe" if sys.platform == "win32" else exe
    log.info("Extraction via %s : %s → %s", outil, archive, destination)
    # -snl- : ne jamais matérialiser de lien symbolique (un lien extrait pourrait
    # pointer hors du dossier d'installation et servir de relais d'écriture).
    cmd = [exe, "x", str(archive), f"-o{destination}", "-y", "-bsp1", "-snl-", *_SORTIE_UTF8]
    kwargs: dict[str, Any] = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = _SANS_FENETRE

    # Même 7z.exe absolu que ci-dessus, liste d'arguments, aucun shell.
    proc = subprocess.Popen(  # nosec B603  # noqa: S603
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        # stdin fermé, pour la même raison que le `-p` de `list_7z_entries` :
        # 7z.exe peut demander un mot de passe (archive à contenu chiffré) ou
        # une confirmation que `-y` ne couvre pas. Avec un stdin hérité d'un
        # terminal, il attendrait une saisie que personne ne peut lui donner —
        # la boucle de lecture ci-dessous bloque sur une invite sans retour à
        # la ligne, donc `cancelled()` n'est plus jamais testé. Vérifié : avec
        # DEVNULL, 7z rend la main immédiatement (code 255) au lieu d'attendre.
        stdin=subprocess.DEVNULL,
        encoding="utf-8", errors="replace", **kwargs,
    )

    # Sous Windows, le flux tel qu'il a toujours été lu. Ailleurs, découpé
    # aussi aux retours arrière (cf. `_RETOURS_DE_7Z`).
    sortie = proc.stdout
    if sortie is None:      # stdout=PIPE ci-dessus : seul le typage en doute
        raise OSError("7-Zip sans sortie lisible")
    lignes = sortie if sys.platform == "win32" else _segments_de_progression(sortie)
    # Les dernières lignes qui ne sont PAS de la progression : c'est là que
    # 7-Zip dit pourquoi il échoue (« Data Error », « Unexpected end of
    # archive », « Cannot open output file »…).
    messages: deque[str] = deque(maxlen=12)
    try:
        last_pct = 0
        file = _lu_a_part(lignes)
        while True:
            if cancelled():
                proc.kill()
                return
            try:
                ligne = file.get(timeout=_VEILLE_ANNULATION_S)
            except queue.Empty:
                continue        # 7-Zip se tait : l'annulation est regardée quand même
            if ligne is None:
                break
            line = ligne.strip()
            if line and "%" not in line:
                messages.append(line)
            if line.endswith("%") or "%" in line:
                try:
                    pct_str = line.split("%")[0].strip().split()[-1]
                    pct = int(pct_str)
                    if pct != last_pct:
                        progress(pct)
                        last_pct = pct
                except (ValueError, IndexError):
                    pass

        # NB : ce délai ne borne PAS la durée d'extraction — on n'arrive ici
        # qu'une fois stdout épuisé, donc une fois 7z.exe terminé. Il ne couvre
        # que le temps de reap du processus. C'est le bon comportement (un jeu
        # de 8 Go doit pouvoir prendre le temps qu'il faut) ; c'est le message
        # d'erreur qui prétendait le contraire.
        ret = proc.wait(timeout=_REAP_TIMEOUT_S)
        if ret != 0:
            log.error("Sortie de 7-Zip :\n%s", "\n".join(messages))
            raise ExtractionEchouee(f"7z.exe a échoué (code {ret})", "\n".join(messages))
        progress(100)
        verify_extracted_paths(destination, premiers_niveaux(entries))
        log.info("Extraction %s terminée", "7z.exe" if sys.platform == "win32" else Path(exe).name)
    except subprocess.TimeoutExpired as exc:
        log.error("7z.exe ne rend pas la main après la fin de son flux, kill du processus")
        proc.kill()
        proc.wait(timeout=10)
        raise RuntimeError("7z.exe ne s'est pas terminé après la fin de l'extraction") from exc
    finally:
        if proc.stdout:
            proc.stdout.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)


def _refuser_les_liens_sortants(dossier: Path) -> None:
    sortants = liens_sortants(dossier)
    if sortants:
        log.critical("Extraction refusée : lien(s) hors du dossier du jeu : %s", sortants[:5])
        raise ArchiveRefusee(
            f"Extraction refusée : {len(sortants)} lien(s) du dossier du jeu mènent "
            f"ailleurs (premier : {sortants[0]})")


def extract_7z(archive: Path, destination: Path,
               progress: ProgressCb, cancelled: CancelledCb, dossier_du_jeu: str | None = None) -> None:
    """Extrait une archive .7z (ou multi-volumes .7z.001) via 7z.exe, confinée au
    dossier du jeu quand il est connu (toujours, depuis l'installeur)."""
    extract_7z_subprocess(archive, destination, progress, cancelled, dossier_du_jeu)


def extract_zip(archive: Path, destination: Path,
                progress: ProgressCb, cancelled: CancelledCb, dossier_du_jeu: str | None = None) -> None:
    """Extrait une archive .zip avec progression et protection Zip Slip."""
    with zipfile.ZipFile(archive, "r") as zf:
        members = zf.infolist()
        total = len(members)
        if total == 0:
            return

        # Valider TOUTES les entrées avant d'en écrire une seule — même contrat
        # que verify_archive_entries côté 7z.
        unsafe = [m.filename for m in members if refus_d_entree(m.filename, dossier_du_jeu)
                  or not check_path_traversal(destination, m.filename)
                  # Le type Unix est dans les 16 bits hauts : 0o12 = lien symbolique.
                  or (m.external_attr >> 28) == 0o12]
        if dossier_du_jeu is not None:
            _refuser_les_liens_sortants(destination / dossier_du_jeu)
        if unsafe:
            log.critical("Archive zip refusée — %d entrée(s) hors destination : %s",
                         len(unsafe), unsafe[:5])
            raise ArchiveRefusee(
                f"Archive refusée : {len(unsafe)} entrée(s) tentent de sortir du "
                f"dossier d'installation (première : {unsafe[0]!r})"
            )

        for i, member in enumerate(members, 1):
            if cancelled():
                return
            zf.extract(member, destination)
            progress(i * 100 // total)
