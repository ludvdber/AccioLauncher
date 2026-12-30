"""Ce dossier est-il sur un disque dur (à plateaux) ? Un disque dur lit mieux un fichier à la fois : 61 Mo/s à un fil
contre 48 à huit (à froid, Hitachi 250 Go, 2026-12-30), les têtes ne sautent plus d'un fichier à l'autre."""

import os
import sys
from pathlib import Path

_SEEK_PENALTY, _TRIM = 7, 8     # StorageDeviceSeekPenaltyProperty, StorageDeviceTrimProperty
_IOCTL_QUERY_PROPERTY = 0x002D1400


def tournant(chemin: Path) -> bool:
    """Vrai si le système le dit. Un disque réseau ou un volume composé restent muets : faux."""
    try:
        return _windows(chemin) if sys.platform == "win32" else _linux(chemin)
    except (OSError, ValueError, AttributeError):
        return False


def _linux(chemin: Path, sysfs: Path = Path("/sys/dev/block")) -> bool:
    if sys.platform == "win32":
        return False
    numero = os.stat(chemin).st_dev
    disque = (sysfs / f"{os.major(numero)}:{os.minor(numero)}").resolve(strict=True)
    for dossier in (disque, disque.parent):             # une partition est rangée dans son disque
        indice = dossier / "queue" / "rotational"
        if indice.is_file():
            return indice.read_text(encoding="ascii").strip() == "1"
    return False


def _verdict(penalite: bool | None, trim: bool | None) -> bool:
    """Un vieux disque dur ne répond pas sur la pénalité (Hitachi de 2006 : erreur 31) mais dit ignorer TRIM. Une clé
    USB aussi : lue un fichier à la fois, elle n'y perd rien. Pure."""
    return penalite if penalite is not None else trim is False


def _windows(chemin: Path) -> bool:
    if sys.platform != "win32":
        return False
    lettre = os.path.splitdrive(os.path.realpath(chemin))[0]
    if len(lettre) != 2 or lettre[1] != ":":            # partage réseau
        return False
    import ctypes
    from ctypes import wintypes
    noyau = ctypes.WinDLL("kernel32", use_last_error=True)
    noyau.CreateFileW.restype = wintypes.HANDLE
    noyau.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                  wintypes.DWORD, wintypes.HANDLE]
    noyau.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                      ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    noyau.CloseHandle.argtypes = [wintypes.HANDLE]
    # Aucun droit demandé (0) : la question se pose sans être administrateur, et rien ne peut s'écrire.
    volume = noyau.CreateFileW(rf"\\.\{lettre}", 0, 3, None, 3, 0, None)
    if volume in (None, wintypes.HANDLE(-1).value):
        return False
    try:
        def demander(propriete: int) -> bool | None:
            question = (wintypes.DWORD * 3)(propriete, 0, 0)
            reponse, lus = (ctypes.c_ubyte * 12)(), wintypes.DWORD()      # version, taille, booléen
            lu = noyau.DeviceIoControl(volume, _IOCTL_QUERY_PROPERTY, question, ctypes.sizeof(question), reponse,
                                       ctypes.sizeof(reponse), ctypes.byref(lus), None)
            return reponse[8] != 0 if lu and lus.value >= 9 else None
        return _verdict(demander(_SEEK_PENALTY), demander(_TRIM))
    finally:
        noyau.CloseHandle(volume)
