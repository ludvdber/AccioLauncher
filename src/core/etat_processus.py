"""Ce que le launcher porte en lui : programmes accrochés, mémoire, poignées. Pour le journal.

Un tas abîmé (`0xC0000374`, ticket #132) se voit longtemps après la faute, là où Windows retouche la mémoire : la pile
montre une victime. Deux choses aident alors : les DLL étrangères chargées dans notre processus (surimpression,
antivirus, enregistreur vidéo) et ce que pesait le launcher.

Windows seulement ; ailleurs, rien. Ne lève jamais.
"""

import logging
import sys
import threading
from collections.abc import Iterable
from pathlib import Path, PureWindowsPath

log = logging.getLogger(__name__)

_deja_dits: frozenset[str] = frozenset()


def etrangers(modules: Iterable[str], a_nous: Iterable[str]) -> list[str]:
    """Les modules hors des dossiers `a_nous` (le launcher et Windows), triés. Pure."""
    racines = [PureWindowsPath(r) for r in a_nous if r]
    return sorted({m for m in modules if not any(PureWindowsPath(m).is_relative_to(r) for r in racines)},
                  key=str.lower)


def _dossiers_a_nous() -> list[str]:
    from src.core.win_utils import dossier_windows
    return [dossier_windows(), str(getattr(sys, "_MEIPASS", "")), sys.base_prefix, sys.prefix,
            str(Path(sys.executable).parent), str(Path(__file__).resolve().parents[2])]


def modules_charges() -> list[str]:
    """Le chemin de chaque DLL chargée dans ce processus ; [] si Windows refuse."""
    if sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes
    # Une instance À NOUS : `argtypes` reste local (cf. `win_utils`).
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.K32EnumProcessModules.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                          ctypes.POINTER(wintypes.DWORD)]
    k32.GetModuleFileNameW.argtypes = [wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
    poignees = (wintypes.HMODULE * 2048)()
    utiles = wintypes.DWORD()
    if not k32.K32EnumProcessModules(k32.GetCurrentProcess(), poignees, ctypes.sizeof(poignees),
                                     ctypes.byref(utiles)):
        return []
    combien = min(utiles.value // ctypes.sizeof(wintypes.HMODULE), len(poignees))
    tampon = ctypes.create_unicode_buffer(32768)
    chemins = []
    for i in range(combien):
        # Une DLL déchargée entre-temps rend 0 : on passe.
        if k32.GetModuleFileNameW(poignees[i], tampon, len(tampon)):
            chemins.append(tampon.value.removeprefix("\\\\?\\"))
    return chemins


def poids() -> str:
    """« 412 Mo, 1203 poignées », vide hors Windows."""
    if sys.platform != "win32":
        return ""
    import ctypes
    from ctypes import wintypes

    class _Memoire(ctypes.Structure):          # PROCESS_MEMORY_COUNTERS
        _fields_ = [("cb", wintypes.DWORD), ("fautes", wintypes.DWORD), ("pointe", ctypes.c_size_t),
                    ("actuelle", ctypes.c_size_t), *((f"quota{i}", ctypes.c_size_t) for i in range(4)),
                    ("pagefile", ctypes.c_size_t), ("pagefile_pointe", ctypes.c_size_t)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Memoire), wintypes.DWORD]
    k32.GetProcessHandleCount.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    moi = k32.GetCurrentProcess()
    memoire, poignees = _Memoire(), wintypes.DWORD()
    memoire.cb = ctypes.sizeof(_Memoire)
    if not (k32.K32GetProcessMemoryInfo(moi, ctypes.byref(memoire), ctypes.sizeof(memoire))
            and k32.GetProcessHandleCount(moi, ctypes.byref(poignees))):
        return ""
    return f"{memoire.actuelle / 1024 ** 2:.0f} Mo, {poignees.value} poignées"


def noter(moment: str) -> None:
    """Une ligne de poids, et les programmes accrochés s'il y en a de nouveaux."""
    global _deja_dits
    try:
        if texte := poids():
            log.info("Launcher %s : %s, %d fils Python", moment, texte, threading.active_count())
        nouveaux = [m for m in etrangers(modules_charges(), _dossiers_a_nous()) if m not in _deja_dits]
    except (OSError, AttributeError) as exc:
        log.info("État du launcher illisible : %s", exc)
        return
    if nouveaux:
        _deja_dits |= set(nouveaux)
        log.info("Programmes extérieurs chargés dans le launcher : %s", " ; ".join(nouveaux))


def noter_en_fond(moment: str) -> None:
    """`noter` hors du fil de l'interface."""
    if sys.platform == "win32":
        threading.Thread(target=noter, args=(moment,), name="etat-launcher", daemon=True).start()
