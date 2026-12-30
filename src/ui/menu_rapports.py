"""« Choisir un rapport… », à côté de « Copier le rapport » : prendre une seule chose, sans aller la chercher ailleurs.

« Copier le rapport » prend TOUT d'un coup (`about_page.enregistrer_rapport`). Ce menu-ci offre le launcher seul, son
dernier plantage, ou un jeu installé : le même fichier que « Rapport du jeu » dans ses réglages.
"""

from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import QPoint
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import QMenu, QPushButton

from src.core import rapports
from src.core.game_manager import GameState
from src.core.i18n import tr
from src.ui.composants import lien
from src.ui.utils import presse_papiers


def choix(manager, du_launcher: Callable[[], tuple[str, Path | None]]) -> list[tuple[str, Callable[[], tuple[str, Path | None]]]]:
    """(libellé, fabrique du couple résumé et fichier), dans l'ordre du menu. Rien n'est lu avant le clic."""
    from src.ui import rapport_jeu
    lignes = [(tr("Le launcher seul"), du_launcher)]
    if (dernier := rapports.dernier_plantage()) is not None:
        lignes.append((tr("Le dernier plantage du launcher"), lambda: (dernier.stem, dernier)))
    lignes += [(g.name, lambda g=g: (g.name, rapport_jeu.enregistrer(manager, g)))
               for g in manager.catalog.games if manager.get_state(g.id) != GameState.NOT_INSTALLED]
    return lignes


def bouton(manager, du_launcher: Callable[[], tuple[str, Path | None]], copie: Callable[[], None]) -> QPushButton:
    """Le lien et son menu, bâti à chaque ouverture ; `copie()` après chaque copie."""
    btn = lien(tr("Choisir un rapport…"))

    def copier(fabrique: Callable[[], tuple[str, Path | None]]) -> None:
        QGuiApplication.clipboard().setMimeData(presse_papiers(*fabrique()))
        copie()

    def ouvrir() -> None:
        menu = QMenu(btn)
        for libelle, fabrique in choix(manager, du_launcher):
            # « & » marque un raccourci dans un menu : un nom de jeu peut en porter un.
            menu.addAction(libelle.replace("&", "&&")).triggered.connect(lambda _c=False, f=fabrique: copier(f))
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(btn.mapToGlobal(QPoint(0, btn.height())))

    btn.clicked.connect(ouvrir)
    return btn
