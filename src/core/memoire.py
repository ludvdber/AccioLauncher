"""La mémoire vive de la machine, et ce que le launcher peut en garder pour aller plus vite."""

import os
import sys
from functools import lru_cache

# Une machine vendue pour 8 Go en annonce un peu moins (part de la carte graphique) : garder et
# préparer les pages y prend 400 Mo, rendus quand un jeu démarre.
_A_L_AISE_GO = 7.0
# Sous ce total-ci, peu de jeux restent bâtis, même dans la page ouverte.
_TOUTES_LES_VUES_GO = 3.5
_VUES_PEU_DE_MEMOIRE = 3


@lru_cache(maxsize=1)
def totale_go() -> float:
    """La mémoire vive totale, en Go ; 0 si le système ne la dit pas."""
    if sys.platform != "win32":
        try:
            total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
        except (AttributeError, ValueError, OSError):
            return 0.0
        return max(0, total) / 1024 ** 3
    import ctypes

    class _Etat(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
    etat = _Etat()
    etat.dwLength = ctypes.sizeof(_Etat)
    try:
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(etat)):
            return 0.0
    except (AttributeError, OSError):
        return 0.0
    return float(etat.ullTotalPhys / 1024 ** 3)


def a_l_aise() -> bool:
    """Assez de mémoire pour garder les pages et les préparer d'avance (inconnue : non)."""
    return totale_go() >= _A_L_AISE_GO


def vues_gardees() -> int:
    """Combien de jeux une rubrique garde bâtis."""
    return 32 if totale_go() >= _TOUTES_LES_VUES_GO else _VUES_PEU_DE_MEMOIRE
