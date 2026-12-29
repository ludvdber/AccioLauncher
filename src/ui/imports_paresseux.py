"""Imports paresseux de Python 3.15 (PEP 810), limités aux modules du launcher.

Une fois `activer()` appelée, un `import` de niveau module visant `src.*` ne
charge rien avant le premier usage du module. Mesuré : 62 modules de moins à
l'ouverture, démarrage 711 ms au lieu de 761, mémoire 51,5 Mo au lieu de 56,2.

Limité à `src.*` : en mode global (`-X lazy_imports=all`), pytest lui-même
tombe sur un `ImportCycleError`, et rendre paresseux aussi les imports de la
bibliothèque standard ne gagnait rien (708 ms).

La syntaxe `lazy import` reste interdite : le fuzzing tourne en 3.14, qui ne
la lit pas. La 3.14 n'a pas `sys.set_lazy_imports` : `activer()` n'y fait que
le préchargement.
"""

import importlib
import sys

# Règle 5 : un module d'extension Qt se crée au démarrage, jamais en pleine
# session. Avec la paresse, il ne se chargerait qu'au premier usage du module qui
# l'importe : on les crée ici, d'office (QtQml, QtQuick et QtOpenGL : 10 ms).
# `tests/test_imports_qt.py` vérifie que tout module d'extension importé dans
# `src/` figure dans cette liste.
MODULES_QT_A_CHARGER_TOT = ("PyQt6.QtNetwork", "PyQt6.QtSvg", "PyQt6.QtMultimedia",
                            "PyQt6.QtQml", "PyQt6.QtQuick", "PyQt6.QtQuickWidgets",
                            "PyQt6.QtOpenGL")


def seulement_le_launcher(_importeur: str | None, module: str,
                          _noms: tuple[str, ...] | None = None) -> bool:
    """Filtre de `sys.set_lazy_imports_filter` : paresseux pour `src.*` seul."""
    return module.startswith("src.")


def activer() -> bool:
    """Précharge les modules d'extension Qt, puis active la paresse si
    l'interpréteur la connaît. Vrai si elle est active. À appeler avant tout
    objet Qt et avant d'importer la fenêtre principale."""
    for nom in MODULES_QT_A_CHARGER_TOT:
        try:
            importlib.import_module(nom)
        except ImportError:   # QtMultimedia ou QtQuick peuvent manquer sous Linux : repli
            pass
    if not hasattr(sys, "set_lazy_imports"):
        return False
    sys.set_lazy_imports("all")
    sys.set_lazy_imports_filter(seulement_le_launcher)
    return True
