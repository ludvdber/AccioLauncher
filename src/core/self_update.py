"""Auto-mise à jour du launcher : remplacement de l'exe courant et relance.

Windows : un .bat détaché attend la fin du processus, remplace l'exe et relance
la nouvelle version.

Linux : l'AppImage désignée par `$APPIMAGE` est remplacée TOUT DE SUITE — on
peut remplacer le fichier d'une AppImage qui tourne, puisqu'elle garde l'ancien
monté —, puis un `/bin/sh` détaché attend la mort du processus et relance. Hors
AppImage (depuis les sources), l'appelant retombe sur la page de release.
"""

import logging
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from src.core.win_utils import commande_systeme, dossier_systeme

log = logging.getLogger(__name__)


def can_self_update() -> bool:
    """True si l'auto-remplacement est possible : l'exe gelé (Windows) ou une
    AppImage (Linux), dans un dossier qui accepte l'écriture. Sinon, page de
    release, plutôt qu'un échec après le téléchargement."""
    if sys.platform == "win32":
        return (bool(getattr(sys, "frozen", False))
                and _dossier_inscriptible(Path(sys.executable).parent))
    cible = appimage_courante()
    return cible is not None and os.access(cible.parent, os.W_OK)


def _dossier_inscriptible(dossier: Path) -> bool:
    """Le dossier accepte-t-il la création d'un fichier ? On l'ESSAIE.

    `os.access(dossier, W_OK)` rend vrai pour « Program Files » alors que
    l'écriture y est refusée sans élévation : la mise à jour échouait en silence
    et se reproposait à chaque démarrage.
    """
    try:
        with tempfile.TemporaryFile(dir=dossier):
            return True
    except OSError as e:
        log.warning("Mise à jour automatique impossible : %s n'accepte pas l'écriture (%s). "
                    "Page de release à la place.", dossier, e)
        return False


def appimage_courante() -> Path | None:
    """Le fichier AppImage qui nous a lancés, ou None.

    `$APPIMAGE` est posé par le runtime AppImage. Surtout PAS `sys.executable` :
    dans une AppImage, il vit dans un montage temporaire qui disparaît avec le
    processus — le relancer après sa mort ne mènerait nulle part.
    """
    if sys.platform == "win32" or not getattr(sys, "frozen", False):
        return None
    chemin = os.environ.get("APPIMAGE", "")
    if not chemin:
        return None
    cible = Path(chemin)
    return cible if cible.is_file() else None


def nom_du_telechargement(version: str) -> str:
    """Nom du fichier de mise à jour téléchargé, selon la plateforme."""
    if sys.platform == "win32":
        return f"AccioLauncher_v{version}.exe"
    return f"AccioLauncher_v{version}.AppImage"


def _clean_pyinstaller_env() -> dict[str, str]:
    """Environnement purgé de l'état du bootloader PyInstaller.

    Un processus relancé qui hérite des variables `_PYI_*` (ou `_MEIPASS2`) se
    croit enfant onefile de l'instance mourante et cherche python*.dll dans son
    dossier `_MEI` déjà supprimé : « Failed to load Python DLL ».
    `PYINSTALLER_RESET_ENVIRONMENT=1` (PyInstaller ≥ 6.10) le force en plus à se
    considérer comme indépendant.
    """
    env = {
        k: v for k, v in os.environ.items()
        if not k.startswith("_PYI_") and k != "_MEIPASS2"
    }
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


# Drapeaux du processus détaché, résolus À L'IMPORT et sous garde : ces constantes
# n'existent QUE sous Windows, et les nommer dans l'appel lèverait `AttributeError`
# sous Linux, même dans un test qui remplace `Popen`.
if sys.platform == "win32":
    _DRAPEAUX_DETACHE = (subprocess.CREATE_NEW_PROCESS_GROUP
                         | subprocess.CREATE_NO_WINDOW)
else:
    _DRAPEAUX_DETACHE = 0


def _spawn_after_exit_bat(body: str, prefix: str,
                          variables: dict[str, str] | None = None) -> bool:
    """Lance un .bat détaché qui attend la mort du processus courant puis exécute `body`.

    L'attente (boucle tasklist + ping) garantit que le verrou d'instance unique est
    libéré. `ping` sert de sleep : `timeout /t` refuse de tourner sans console.

    **`body` en ASCII pur, et tout chemin par `variables`**, référencé `%NOM%` :
    cmd.exe relit le .bat dans la page OEM, qui ne sait pas écrire `Frédéric` ni
    `ハリー` (la mise à jour échouait en silence). Le bloc d'environnement, lui, est
    transmis en Unicode.
    """
    pid = os.getpid()
    bat_content = (
        "@echo off\r\n"
        ":wait\r\n"
        f'"%ACCIO_SYS%\\tasklist.exe" /FI "PID eq {pid}" 2>nul'
        f' | "%ACCIO_SYS%\\find.exe" "{pid}" >nul && (\r\n'
        '    "%ACCIO_SYS%\\PING.EXE" -n 2 127.0.0.1 >nul\r\n'
        "    goto wait\r\n"
        ")\r\n"
        f"{body}"
        'del "%~f0"\r\n'
    )
    try:
        fd, bat_path = tempfile.mkstemp(suffix=".bat", prefix=prefix)
        # newline="" : le contenu porte déjà des \r\n ; transformés en \r\r\n, cmd ne
        # sort JAMAIS de la boucle :wait. errors="strict" : un caractère hors ASCII
        # est une ERREUR franche, pas un « ? » qui donne un chemin inexistant.
        with os.fdopen(fd, "w", encoding="ascii", errors="strict", newline="") as f:
            f.write(bat_content)
        # CREATE_NO_WINDOW et non un détachement complet : sans console du tout, le
        # pipeline `tasklist | find` se bloque et la boucle :wait ne sort jamais.
        # Env nettoyé : le .bat ne doit PAS transmettre l'état du bootloader
        # PyInstaller. cmd.exe et `%ACCIO_SYS%` par chemin système : un programme
        # nommé seul est cherché d'abord dans le dossier de l'exe appelant (cf.
        # `commande_systeme`). `move`, `start` et `del` sont internes à cmd.
        variables = {"ACCIO_SYS": dossier_systeme(), **(variables or {})}
        subprocess.Popen(  # nosec B603  # noqa: S603
            [commande_systeme("cmd.exe"), "/c", bat_path],
            creationflags=_DRAPEAUX_DETACHE,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=_clean_pyinstaller_env() | variables,
        )
    except UnicodeEncodeError as exc:
        log.error("Corps de script non-ASCII (les chemins doivent passer par "
                  "`variables`) : %s", exc)
        return False
    except OSError as exc:
        log.error("Impossible de lancer le script détaché : %s", exc)
        return False
    return True


# Le même script détaché sert à la désinstallation (`desinstallation.py`).
executer_apres_la_fin = _spawn_after_exit_bat


# Remplacement de l'exe, RÉESSAYÉ jusqu'à ~30 s avant de relancer.
#
# L'exe est un onefile PyInstaller : le bootloader (qui tient l'image de l'exe)
# lance un enfant, le seul que voit `os.getpid()`. La boucle :wait attend donc
# l'enfant, et le bootloader vit encore 340 à 390 ms, le temps d'effacer son dossier
# `_MEI` : mesuré, 5 remplacements sur 5 refusés juste après la mort de l'enfant. Un
# antivirus peut aussi retenir le fichier. Au bout des essais, on relance l'exe en
# place : un launcher qui ne revient pas serait pire.
_CORPS_REMPLACEMENT = (
    "set ACCIO_ESSAIS=0\r\n"
    ":remplace\r\n"
    'move /y "%ACCIO_NOUVEL_EXE%" "%ACCIO_EXE%" >nul 2>&1 && goto relance\r\n'
    "set /a ACCIO_ESSAIS+=1\r\n"
    "if %ACCIO_ESSAIS% geq 30 goto relance\r\n"
    '"%ACCIO_SYS%\\PING.EXE" -n 2 127.0.0.1 >nul\r\n'
    "goto remplace\r\n"
    ":relance\r\n"
)


def apply_update_and_restart(new_exe: Path) -> bool:
    """Programme le remplacement de l'exe courant par `new_exe`, à exécuter après la fermeture.

    Retourne True si le script de remplacement est lancé (l'appelant doit alors
    quitter l'application), False si non applicable (mode dev, hors AppImage).
    """
    if not can_self_update():
        return False
    if sys.platform != "win32":
        return _remplacer_l_appimage(new_exe)
    current = Path(sys.executable).resolve()
    # Les deux chemins voyagent par l'environnement, pas dans le corps du .bat
    # (cf. _spawn_after_exit_bat : un chemin accentué y était mutilé).
    ok = _spawn_after_exit_bat(
        _CORPS_REMPLACEMENT + 'start "" "%ACCIO_EXE%"\r\n',
        prefix="accio_update_",
        variables={"ACCIO_NOUVEL_EXE": str(new_exe), "ACCIO_EXE": str(current)},
    )
    if ok:
        log.info("Mise à jour programmée : %s → %s", new_exe, current)
    return ok


def relaunch_after_exit() -> bool:
    """Programme une relance du launcher une fois le processus courant terminé.

    Pour « Redémarrer maintenant » et le dialogue de plantage. L'appelant doit
    ensuite fermer l'application.
    """
    if sys.platform == "win32":
        exe = Path(sys.executable).resolve()
        variables = {}
        if getattr(sys, "frozen", False):
            body = 'start "" "%ACCIO_EXE%"\r\n'
        else:
            # En dev, préférer pythonw.exe : pas de console parasite à la relance.
            pythonw = exe.with_name("pythonw.exe")
            if pythonw.exists():
                exe = pythonw
            main_py = Path(__file__).resolve().parents[2] / "main.py"
            body = 'start "" "%ACCIO_EXE%" "%ACCIO_MAIN%"\r\n'
            variables["ACCIO_MAIN"] = str(main_py)
        variables["ACCIO_EXE"] = str(exe)
        ok = _spawn_after_exit_bat(body, prefix="accio_relaunch_", variables=variables)
        if ok:
            log.info("Relance du launcher programmée")
        return ok
    cible = appimage_courante()
    if cible is not None:
        commande = [str(cible)]
    elif getattr(sys, "frozen", False):
        commande = [sys.executable]
    else:
        # Depuis les sources : l'interpréteur courant et `main.py`, par leurs
        # chemins ABSOLUS — `sys.argv[0]` est relatif au dossier de lancement.
        commande = [sys.executable, str(Path(__file__).resolve().parents[2] / "main.py")]
    ok = _relancer_apres_la_fin(commande)
    if ok:
        log.info("Relance du launcher programmée")
    return ok


# L'attente de la mort du processus, en sh. Le PID et la commande arrivent par
# l'environnement et par "$@", JAMAIS dans le corps du script : un chemin étrange ne
# peut ni se casser ni s'interpréter.
_SCRIPT_RELANCE = 'while kill -0 "$ACCIO_PID" 2>/dev/null; do sleep 0.5; done; exec "$@"'


def _relancer_apres_la_fin(commande: list[str]) -> bool:
    """Lance `commande` une fois le processus courant terminé (Linux).

    Relancé tout de suite, le nouveau launcher trouverait l'ancien encore en vie
    (instance unique) et quitterait.
    """
    from src.core.compat import environnement_hote

    env = environnement_hote() | {"ACCIO_PID": str(os.getpid()),
                                  "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    try:
        # `/bin/sh` par son chemin absolu ; script constant, arguments en liste.
        subprocess.Popen(  # nosec B603  # noqa: S603
            ["/bin/sh", "-c", _SCRIPT_RELANCE, "accio-relance", *commande],
            env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
    except OSError as exc:
        log.error("Impossible de relancer le launcher : %s", exc)
        return False
    return True


def _remplacer_l_appimage(nouvelle: Path) -> bool:
    """Remplace l'AppImage courante par `nouvelle`, puis programme la relance.

    TOUT DE SUITE, et atomiquement : copie à côté de la cible (le cache peut être sur
    un autre disque, que `os.replace` ne traverse pas), bit exécutable, puis
    `os.replace`. Le processus qui tourne garde l'ancien fichier monté.
    """
    cible = appimage_courante()
    if cible is None:
        return False
    temporaire = cible.with_name(f".{cible.name}.nouvelle")
    try:
        shutil.copyfile(nouvelle, temporaire)
        temporaire.chmod(0o755)
        os.replace(temporaire, cible)
    except OSError as exc:
        log.error("Remplacement de l'AppImage impossible : %s", exc)
        temporaire.unlink(missing_ok=True)
        return False
    try:
        nouvelle.unlink()
    except OSError:
        log.info("Téléchargement de la mise à jour laissé en cache : %s", nouvelle)
    log.info("AppImage remplacée : %s", cible)
    return _relancer_apres_la_fin([str(cible)])
