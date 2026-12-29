"""Redimensionnement d'une fenêtre sans cadre par la saisie de ses bords.

La géométrie est faite de FONCTIONS PURES (`bords_a`, `curseur_pour`…), séparées
du curseur : elles se testent sans fenêtre, ni écran, ni Qt vivant.
"""

import math

from PyQt6.QtCore import QEvent, QObject, QRect, Qt
from PyQt6.QtGui import QCursor, QGuiApplication
from PyQt6.QtWidgets import QWidget

# Zone de saisie des bords, en pixels : en dessous de 6, le bord se rate à la
# souris ; au-dessus, il vole des clics aux boutons posés près du cadre.
MARGE_BORD = 6

# Taille minimale de la fenêtre, en pixels LOGIQUES : sous elle, le panneau
# d'infos et le carrousel ne tiennent plus (`test_fenetre_mise_en_page`).
TAILLE_MINIMALE = (980, 660)


def geometrie_d_ouverture(dispo: QRect) -> QRect:
    """Taille d'ouverture proportionnée à l'écran, fenêtre centrée. Pure.

    Une fraction de la zone disponible, bornée des deux côtés : une taille fixe de
    1200×800 débordait d'un portable 1366×768 (~728 px sous la barre des tâches) et
    paraissait étriquée sur un grand écran. 62 % en largeur : plus large, les huit
    jaquettes (~900 px) flottent entre deux grandes marges vides.
    """
    largeur = max(TAILLE_MINIMALE[0], min(1320, int(dispo.width() * 0.62)))
    hauteur = max(TAILLE_MINIMALE[1], min(880, int(dispo.height() * 0.76)))
    # Jamais plus grand que l'écran, même si les bornes basses l'imposaient.
    largeur = min(largeur, dispo.width())
    hauteur = min(hauteur, dispo.height())
    return QRect(dispo.x() + (dispo.width() - largeur) // 2,
                 dispo.y() + (dispo.height() - hauteur) // 2, largeur, hauteur)


def echelle_plafonnee(largeur_physique: int, hauteur_physique: int, echelle: float,
                      minimum: tuple[int, int] = TAILLE_MINIMALE) -> float | None:
    """Le `QT_SCALE_FACTOR` qui fait tenir la taille minimale dans l'écran. Pure.

    `largeur_physique` × `hauteur_physique` : la zone de travail de l'écran
    principal en pixels PHYSIQUES ; `echelle` : sa mise à l'échelle Windows (1,75 à
    175 %). None quand la fenêtre minimale y tient déjà, sinon le facteur à poser
    AVANT `QApplication`. Sans lui, `setMinimumSize` l'emporte sur le plafond de
    `geometrie_d_ouverture` : à 175 % sur un 1920×1080, la fenêtre débordait de
    91 px sous la barre des tâches.

    Jamais sous l'échelle 1 (texte plus petit qu'à 100 %). Arrondi PAR DÉFAUT au
    millième, pour que la zone logique ne tombe jamais juste sous le minimum.
    """
    if echelle <= 1 or largeur_physique <= 0 or hauteur_physique <= 0:
        return None
    if (largeur_physique / echelle >= minimum[0]
            and hauteur_physique / echelle >= minimum[1]):
        return None
    effective = min(largeur_physique / minimum[0], hauteur_physique / minimum[1])
    if effective <= 1:
        # Écran physiquement trop petit : l'échelle 1, arrondie par EXCÈS.
        facteur = math.ceil(1000 / echelle - 1e-6) / 1000
    else:
        facteur = math.floor(effective / echelle * 1000 - 1e-6) / 1000
    return facteur if 0 < facteur < 1 else None


# Liseré d'un pixel autour de la fenêtre : sur un fond presque noir, le bord d'une
# fenêtre sans cadre se perd dans le bureau. Le fond de QMainWindow (couleur de
# bordure du thème, `MAIN_STYLE`) se voit dans cette marge.
LISERE = 1


def marge_lisere(agrandie: bool) -> int:
    """Agrandie ou plein écran, la fenêtre n'a plus de bord à montrer. Pure."""
    return 0 if agrandie else LISERE


def poser_lisere(fenetre) -> None:
    m = marge_lisere(fenetre.isMaximized() or fenetre.isFullScreen())
    fenetre.setContentsMargins(m, m, m, m)


def habiller(fenetre) -> bool:
    """Windows 11 : coins arrondis et trait natifs (`win_utils.habiller_fenetre`).

    Seulement sur la vraie plateforme `windows` : sous `offscreen` (tests,
    audit), `winId()` n'est pas une fenêtre du système.
    """
    if QGuiApplication.platformName() != "windows":
        return False
    from src.core.win_utils import habiller_fenetre
    from src.ui.theme import current
    h = current().border.lstrip("#")
    return habiller_fenetre(int(fenetre.winId()), (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)))


def bords_a(x: int, y: int, largeur: int, hauteur: int,
            marge: int = MARGE_BORD) -> Qt.Edge:
    """Bords touchés par le point (x, y) dans une fenêtre `largeur`×`hauteur`. Pure.

    Un coin rend DEUX bords (`LeftEdge | TopEdge`) : c'est ce que
    `startSystemResize` attend pour la diagonale. Les `elif` sont voulus : sur une
    fenêtre plus étroite que deux fois la marge, gauche et droite se
    recouvriraient et le `|` rendrait un couple contradictoire.
    """
    bords = Qt.Edge(0)
    if x <= marge:
        bords |= Qt.Edge.LeftEdge
    elif x >= largeur - marge:
        bords |= Qt.Edge.RightEdge
    if y <= marge:
        bords |= Qt.Edge.TopEdge
    elif y >= hauteur - marge:
        bords |= Qt.Edge.BottomEdge
    return bords


def curseur_pour(bords: Qt.Edge) -> Qt.CursorShape | None:
    """Forme du curseur annonçant ce redimensionnement, None s'il n'y en a pas. Pure.

    `FDiag` descend vers la droite (haut-gauche ↔ bas-droite), `BDiag` monte.
    """
    E = Qt.Edge
    if (bords & E.LeftEdge and bords & E.TopEdge) or \
       (bords & E.RightEdge and bords & E.BottomEdge):
        return Qt.CursorShape.SizeFDiagCursor
    if (bords & E.RightEdge and bords & E.TopEdge) or \
       (bords & E.LeftEdge and bords & E.BottomEdge):
        return Qt.CursorShape.SizeBDiagCursor
    if bords & (E.LeftEdge | E.RightEdge):
        return Qt.CursorShape.SizeHorCursor
    if bords & (E.TopEdge | E.BottomEdge):
        return Qt.CursorShape.SizeVerCursor
    return None


class _Rhabiller(QObject):
    """Remet l'habillage à chaque nouvelle fenêtre native (`WinIdChange`).

    Qt RECRÉE la fenêtre native quand un enfant dessiné par la carte graphique
    s'installe (fond de l'accueil, visionneuse 3D) : nouveau handle, et les coins
    arrondis posés sur l'ancien disparaissent."""

    def eventFilter(self, objet, evenement) -> bool:  # noqa: N802 (Qt)
        if evenement.type() == QEvent.Type.WinIdChange and isinstance(objet, QWidget):
            habiller(objet)
        return False


class WindowChrome:
    """Curseur de bord et redimensionnement natif d'une fenêtre sans cadre.

    Son seul état : `_curseur_pose`, qui dit si un override-cursor est empilé.
    `setOverrideCursor` EMPILE : sans dépilement exact, un curseur de
    redimensionnement resterait collé sur toute l'application, dialogues compris.
    """

    def __init__(self, fenetre, marge: int = MARGE_BORD) -> None:
        self._fenetre = fenetre
        self._marge = marge
        self._curseur_pose = False
        poser_lisere(fenetre)
        habiller(fenetre)
        fenetre.installEventFilter(_Rhabiller(fenetre))

    def etat_change(self) -> None:
        """Fenêtre agrandie, restaurée ou en plein écran : le liseré suit, et le
        curseur de bord posé avant Win+↑ est relâché (le survol n'est plus suivi
        une fois agrandie)."""
        poser_lisere(self._fenetre)
        if self._fenetre.isMaximized() or self._fenetre.isFullScreen():
            self.relacher_curseur()

    @property
    def curseur_pose(self) -> bool:
        """Un override-cursor est-il empilé en ce moment ?"""
        return self._curseur_pose

    def bords_sous(self, local) -> Qt.Edge:
        """Bords sous un point en coordonnées locales de la fenêtre."""
        return bords_a(local.x(), local.y(),
                       self._fenetre.width(), self._fenetre.height(),
                       self._marge)

    def survol(self, local) -> None:
        """Pose, change ou retire le curseur selon le bord survolé."""
        forme = curseur_pour(self.bords_sous(local))
        if forme is None:
            self.relacher_curseur()
            return
        if self._curseur_pose:
            QGuiApplication.changeOverrideCursor(QCursor(forme))
        else:
            QGuiApplication.setOverrideCursor(QCursor(forme))
            self._curseur_pose = True

    def relacher_curseur(self) -> None:
        """Dépile le curseur s'il y en a un. Idempotent — un dépilement de
        trop retirerait le curseur de quelqu'un d'autre."""
        if self._curseur_pose:
            QGuiApplication.restoreOverrideCursor()
            self._curseur_pose = False

    def evenement(self, obj, event) -> bool:
        """Un événement vu par le filtre applicatif de la fenêtre. True = consommé.

        Survol → curseur de bord ; clic gauche sur un bord d'un de NOS widgets →
        redimensionnement natif ; souris sortie → le curseur est relâché (sinon
        il resterait collé). Rien de tout ça fenêtre agrandie, et le curseur
        seulement fenêtre active.

        Le curseur posé est celui de TOUTE l'application, fenêtre inactive comprise. Il part donc
        quand la fenêtre perd la main, quand la souris la quitte, et à tout survol d'une fenêtre
        inactive : sinon il reste en double flèche jusqu'au clic suivant.
        """
        fen = self._fenetre
        genre = event.type()
        if genre == QEvent.Type.MouseMove:
            if not fen.isMaximized() and fen.isActiveWindow():
                self.survol(fen.mapFromGlobal(event.globalPosition().toPoint()))
            else:
                self.relacher_curseur()
        elif genre == QEvent.Type.WindowDeactivate:
            self.relacher_curseur()
        elif genre == QEvent.Type.MouseButtonPress and not fen.isMaximized():
            return (event.button() == Qt.MouseButton.LeftButton
                    and isinstance(obj, QWidget) and obj.window() is fen
                    and self.saisir(fen.mapFromGlobal(event.globalPosition().toPoint())))
        elif genre == QEvent.Type.Leave and (obj is fen or not fen.underMouse()):
            self.relacher_curseur()
        return False

    def saisir(self, local) -> bool:
        """Démarre le redimensionnement natif. True = pris en charge.

        Par le gestionnaire de fenêtres (`startSystemResize`), qui connaît les
        accrochages et les bords d'écran, plutôt qu'en suivant la souris.
        """
        bords = self.bords_sous(local)
        poignee = self._fenetre.windowHandle()
        if not bords or poignee is None:
            return False
        poignee.startSystemResize(bords)
        return True
