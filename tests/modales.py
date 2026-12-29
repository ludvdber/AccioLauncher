"""Agir sur une boîte modale ouverte par `exec()`, qui bloque le test tant qu'elle vit.

La boîte est REFUSÉE même si l'action échoue (bouton absent, assertion) : sinon `exec()` ne rend jamais la
main et la suite gèle. L'erreur remonte au test par pytest-qt ; si aucune boîte ne s'ouvre en 5 s, on cesse.
"""

import time

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QDialog

from src.ui.fenetre_message import FenetreMessage

_DELAI_S = 5.0


def quand_ouverte(action, genre: type[QDialog] = FenetreMessage) -> None:
    """Appelle `action(boite)` dès qu'une boîte modale de `genre` s'affiche."""
    fin = time.monotonic() + _DELAI_S

    def essayer() -> None:
        boite = QApplication.activeModalWidget()
        if not isinstance(boite, genre):
            if time.monotonic() < fin:
                QTimer.singleShot(10, essayer)
            return
        try:
            action(boite)
        finally:
            if boite.isVisible():
                boite.reject()

    QTimer.singleShot(0, essayer)
