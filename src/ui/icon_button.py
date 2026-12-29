"""Boutons à pictogramme — commandes de la fenêtre, barre de bande-annonce, actions.

**Les pictogrammes sont de vrais dessins, jamais des tracés maison.** Ils viennent
de `assets/icons/`, sous leur nom d'origine :

· **Phosphor** (MIT) pour tout ce qui est à nous, en graisse **Bold** (la normale,
  1,1 px à 18 px, disparaît sur une illustration claire) ; lecture et pause en
  version PLEINE.
· **Les logos OFFICIELS** pour les marques : le Clyde du kit de Discord, la tasse
  de Ko-fi (tracé publié par Simple Icons).

**Discord ne se recolore pas** : ses règles ne permettent que le blanc, le noir et
son bleu « Blurple ». Il est blanc au repos, Blurple au survol, jamais à l'or de la
maison. Tout le reste suit l'accent du thème.

La couleur est posée PAR-DESSUS le rendu (`CompositionMode_SourceIn`) au lieu de
réécrire le SVG : la teinte ne dépend pas de ce que le fichier déclare.

**Aucun pictogramme en caractère** (vérifié par `tests/test_icon_button.py`) :
Windows en rend certains en couleur, même `Emoji_Presentation=No` (l'engrenage
U+2699). La chaîne de repli de la plateforme décide, pas Unicode.
"""

from functools import lru_cache

from PyQt6.QtCore import QByteArray, QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QCursor, QGuiApplication, QImage, QPainter, QPen, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QAbstractButton, QWidget

from src.core.config import ASSETS_DIR
from src.ui import theme
from src.ui.focus_visible import PASTILLE, forme

_DOSSIER = ASSETS_DIR / "icons"

# Nom d'usage → fichier. La provenance se lit dans le chemin.
_FICHIERS = {
    "play": "phosphor/play-fill.svg",
    "pause": "phosphor/pause-fill.svg",
    "arret": "phosphor/stop-fill.svg",
    "replay": "phosphor/arrow-counter-clockwise-bold.svg",
    "volume": "phosphor/speaker-high-bold.svg",
    "muet": "phosphor/speaker-x-bold.svg",
    "reglages": "phosphor/gear-six-bold.svg",
    "stats": "phosphor/chart-bar-bold.svg",
    "plein_ecran": "phosphor/corners-out-bold.svg",
    "quitter_plein_ecran": "phosphor/corners-in-bold.svg",
    "site": "phosphor/globe-bold.svg",
    "deplier": "phosphor/caret-down-bold.svg",
    "replier": "phosphor/caret-up-bold.svg",
    # Rubriques des Paramètres.
    "dossier": "phosphor/folder-simple-bold.svg",
    "ecran": "phosphor/monitor-bold.svg",
    "telechargement": "phosphor/download-simple-bold.svg",
    "integrations": "phosphor/plugs-connected-bold.svg",
    "infos": "phosphor/info-bold.svg",
    "retour": "phosphor/arrow-left-bold.svg",
    "rapport": "phosphor/clipboard-text-bold.svg",
    "oeil": "phosphor/eye-bold.svg",
    "clavier": "phosphor/keyboard-bold.svg",
    "drapeau": "phosphor/flag-bold.svg",
    # La rubrique « Jeu » des réglages d'un jeu : démarrage, arrière-plan, captures.
    "curseurs": "phosphor/sliders-horizontal-bold.svg",
    "jauge": "phosphor/gauge-bold.svg",
    # La difficulté (onglet des réglages du jeu et bouton de la fiche).
    "epee": "phosphor/sword-bold.svg",
    "manette": "phosphor/game-controller-bold.svg",
    "fleche_haut": "phosphor/arrow-up-bold.svg",
    "fleche_bas": "phosphor/arrow-down-bold.svg",
    "fleche_droite": "phosphor/arrow-right-bold.svg",
    # Assistant, fenêtres d'erreur, désinstallation du launcher.
    "coche": "phosphor/check-bold.svg",
    "attention": "phosphor/warning-bold.svg",
    "corbeille": "phosphor/trash-bold.svg",
    "sortie": "phosphor/sign-out-bold.svg",
    # Barre de titre : les caractères ─ □ ✕ prenaient la police de repli de Windows.
    "reduire": "phosphor/minus-bold.svg",
    "agrandir": "phosphor/square-bold.svg",
    "restaurer": "phosphor/copy-bold.svg",
    "fermer": "phosphor/x-bold.svg",
    # Atelier des artistes et galerie de captures.
    "pinceau": "phosphor/paint-brush-bold.svg",
    "images": "phosphor/images-bold.svg",
    "archive": "phosphor/file-archive-bold.svg",
    "appareil": "phosphor/camera-bold.svg",
    "copier": "phosphor/copy-bold.svg",
    # Folio, depuis la fiche du jeu.
    "folio": "phosphor/book-open-text-bold.svg",
    # Défis du Carnet.
    "medaille": "phosphor/medal-bold.svg",
    # Collections : cinématiques et musiques.
    "musique": "phosphor/music-notes-bold.svg",
    "precedent": "phosphor/skip-back-fill.svg",
    "suivant": "phosphor/skip-forward-fill.svg",
    "cadenas": "phosphor/lock-simple-bold.svg",
    "film": "phosphor/film-strip-bold.svg",
    # Personnages et Bestiaire des Collections.
    "personnages": "phosphor/users-three-bold.svg",
    "patte": "phosphor/paw-print-bold.svg",
    # « Apporter votre copie » : dessiné pour Accio.
    "disque": "accio/disque.svg",
    # Mode course.
    "chrono": "phosphor/timer-bold.svg",
    "discord": "marques/Discord-Symbol-White.svg",
    "kofi": "marques/kofi.svg",
}
ICONES = tuple(_FICHIERS)

# Le second fichier officiel de Discord, et non une teinte : recolorer le blanc
# serait précisément ce que leurs règles interdisent.
_DISCORD_SURVOL = "marques/Discord-Symbol-Blurple.svg"
BLURPLE = QColor(0x58, 0x65, 0xF2)

# Un SVG Phosphor porte sa marge dans sa boîte (le globe va de 24 à 232 sur
# 256) ; un logo de marque, non, sa boîte colle à l'encre. Sans ce retrait,
# Clyde et la tasse paraîtraient d'un cran plus gros que leurs voisins.
_MARGE = {"discord": 0.10, "kofi": 0.10}

# Part du bouton occupée par la boîte du pictogramme. Réglé à l'image, à 125 % :
# plus grand, il mange son galet ; plus petit, le trait passe sous le pixel.
_PROPORTION = 0.68

_COULEUR = QColor(234, 234, 234)
_BLANC = QColor(255, 255, 255)


def _cadrage(boite: QRectF, taille: float, marge: float) -> QRectF:
    """La boîte du SVG posée dans un carré `taille`, proportions conservées."""
    utile = taille * (1.0 - 2.0 * marge)
    rapport = boite.width() / boite.height() if boite.height() else 1.0
    largeur, hauteur = ((utile, utile / rapport) if rapport >= 1.0
                        else (utile * rapport, utile))
    return QRectF((taille - largeur) / 2.0, (taille - hauteur) / 2.0, largeur, hauteur)


@lru_cache(maxsize=128)
def _source(fichier: str) -> bytes:
    """Le SVG lu une fois, pour toutes les tailles et teintes."""
    return (_DOSSIER / fichier).read_bytes()


@lru_cache(maxsize=128)
def _dessin(fichier: str, marge: float, taille: int, ratio: float,
            teinte: int | None) -> QImage:
    """Le SVG rendu une fois pour toutes à cette taille, cette échelle, cette teinte.

    Mis en cache : la barre audio est posée SUR la bande-annonce, ses boutons
    sont repeints à chaque image de la vidéo.

    Une `QImage` et non une `QPixmap` : le cache vit aussi longtemps que le
    module, donc au-delà de la `QApplication`, et une `QImage` n'en dépend pas.
    """
    cote = max(1, round(taille * ratio))
    img = QImage(cote, cote, QImage.Format.Format_ARGB32_Premultiplied)
    img.setDevicePixelRatio(ratio)
    img.fill(Qt.GlobalColor.transparent)

    rendu = QSvgRenderer(QByteArray(_source(fichier)))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    rendu.render(p, _cadrage(rendu.viewBoxF(), cote / ratio, marge))
    if teinte is not None:
        # L'encre du SVG ne sert plus que de MASQUE : la couleur la remplace
        # en gardant son alpha, donc l'antialiasing est conservé tel quel.
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        p.fillRect(QRectF(0, 0, cote / ratio, cote / ratio), QColor.fromRgba(teinte))
    p.end()
    return img


def _image(icone: str, taille: int, couleur: QColor, ratio: float) -> QImage:
    marge = _MARGE.get(icone, 0.0)
    if icone == "discord":
        # Jamais teinté : l'un des deux fichiers officiels, tel quel.
        fichier = _DISCORD_SURVOL if couleur.rgb() == BLURPLE.rgb() else _FICHIERS[icone]
        return _dessin(fichier, marge, taille, ratio, None)
    return _dessin(_FICHIERS[icone], marge, taille, ratio, couleur.rgba())


class IconButton(QAbstractButton):
    """Bouton carré à pictogramme, accordé au thème.

    Survol : la couleur passe à l'accent de la maison et un disque très discret
    apparaît dessous — assez pour désigner la cible, pas assez pour faire une
    tache sur une bande-annonce.
    """

    def __init__(self, icone: str, taille: int = 26,
                 parent: QWidget | None = None, *,
                 cadre: str | None = None, galet: bool = False,
                 second: str | None = None) -> None:
        """Trois habillages, selon ce qu'il y a derrière le bouton.

        `cadre` : couleur du contour, ou None pour un bouton nu. Dans une rangée
        d'actions, il reprend la géométrie et les alphas de `GlowButton` outline
        (rayon 6, 1,5 px, 120 au repos, 180 au survol).

        `galet` : disque sombre PERMANENT, pour un bouton posé à même
        l'illustration ou la bande-annonce, qu'un plan clair effacerait. La barre
        audio peint déjà le sien.

        `second` : un deuxième pictogramme à droite du premier, dans un bouton
        plus large (la musique et les images des Collections).
        """
        super().__init__(parent)
        for nom in (icone, second):
            if nom is not None and nom not in ICONES:
                raise ValueError(f"icône inconnue : {nom!r}")
        self._icone = icone
        self._second = second
        self._survol = False
        self._cadre = QColor(cadre) if cadre else None
        # L'anneau du clavier (`focus_visible`) épouse le cadre, ou le rond sans cadre.
        forme(self, 6 if cadre else PASTILLE)
        self._galet = galet
        self.setFixedSize(round(taille * 1.6) if second else taille, taille)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def icone(self) -> str:
        return self._icone

    def set_icone(self, icone: str) -> None:
        if icone not in ICONES:
            raise ValueError(f"icône inconnue : {icone!r}")
        if icone != self._icone:
            self._icone = icone
            self.update()

    def keyPressEvent(self, event) -> None:
        # Espace est géré par QAbstractButton, Entrée non : elle remonterait à
        # MainWindow, qui la prend pour JOUER (règle 15).
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not event.isAutoRepeat():
                self.animateClick()
            event.accept()
            return
        super().keyPressEvent(event)

    # ── Survol ──

    def enterEvent(self, event) -> None:
        self._survol = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._survol = False
        self.update()
        super().leaveEvent(event)

    def moveEvent(self, event) -> None:
        # Recréé sous une souris immobile puis déplacé par la mise en page, le bouton ne reçoit
        # jamais de Leave : il resterait doré. Seulement à l'écran : un bouton jamais montré se
        # croirait sous le vrai pointeur.
        super().moveEvent(event)
        if not self.isVisible():
            return
        survol = self.rect().contains(self.mapFromGlobal(QCursor.pos()))
        if survol != self._survol:
            self._survol = survol
            self.update()

    # ── Peinture ──

    def _encre(self, actif: bool) -> QColor:
        if self._icone == "discord":
            return BLURPLE if actif else _BLANC
        if actif:
            return theme.accent_qcolor()
        if self._cadre is not None:
            # La couleur du cadre, comme GlowButton en style outline : deux boutons
            # voisins ne doivent pas avoir deux gris différents.
            return QColor(self._cadre)
        return _COULEUR

    def _halo(self, alpha: int) -> QColor:
        """Disque de survol : dans la couleur du pictogramme qu'il porte."""
        if self._icone == "discord":
            return QColor(BLURPLE.red(), BLURPLE.green(), BLURPLE.blue(), alpha)
        return theme.accent_qcolor(alpha)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        actif = self._survol or self.isDown()
        if self._galet:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 153 if actif else 102))
            p.drawEllipse(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5))

        if self._cadre is not None:
            cadre_rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 12) if self.isDown()
                       else QColor(self._cadre.red(), self._cadre.green(),
                                   self._cadre.blue(), 20) if self._survol
                       else QColor(255, 255, 255, 6))
            p.drawRoundedRect(cadre_rect, 6, 6)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(self._cadre.red(), self._cadre.green(),
                                 self._cadre.blue(), 180 if actif else 120), 1.5))
            p.drawRoundedRect(cadre_rect, 6, 6)
        elif actif:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self._halo(30 if self._survol else 52))
            p.drawEllipse(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5))

        ratio = self.devicePixelRatioF()
        if self._second is not None:
            # Deux pictogrammes plus petits, côte à côte et centrés ensemble.
            cote = round(self.height() * 0.5)
            ecart = round(cote * 0.25)
            gauche = (self.width() - 2 * cote - ecart) / 2.0
            y = round((self.height() - cote) / 2.0 * ratio) / ratio
            for i, nom in enumerate((self._icone, self._second)):
                x = round((gauche + i * (cote + ecart)) * ratio) / ratio
                p.drawImage(QPointF(x, y), _image(nom, cote, self._encre(actif), ratio))
            p.end()
            return
        cote = round(min(self.width(), self.height()) * _PROPORTION)
        img = _image(self._icone, cote, self._encre(actif), ratio)
        # Origine calée sur la grille des pixels PHYSIQUES : posée sur un
        # demi-pixel (presque toujours le cas à 125 %), l'image serait floue.
        x = round((self.width() - cote) / 2.0 * ratio) / ratio
        y = round((self.height() - cote) / 2.0 * ratio) / ratio
        p.drawImage(QPointF(x, y), img)
        p.end()


def pixmap_icone(icone: str, taille: int,
                 couleur: QColor | None = None) -> QPixmap:
    """Le pictogramme SEUL, sur fond transparent — pour un `QPushButton`.

    Rendu DIRECTEMENT à la taille physique, `devicePixelRatio` posé ensuite :
    aucun `scale` ne s'y ajoute (le double facteur rognait le tiers droit de
    chaque pictogramme à 125 %, cf. `tests/test_rendu_dpi.py`).

    Pour `discord`, la couleur ne s'applique pas : Blurple donne le logo
    Blurple, toute autre couleur le logo blanc — les deux seuls permis.
    """
    ecran = QGuiApplication.primaryScreen()
    ratio = ecran.devicePixelRatio() if ecran is not None else 1.0
    encre = QColor(couleur) if couleur is not None else QColor(_COULEUR)
    pm = QPixmap.fromImage(_image(icone, taille, encre, ratio))
    pm.setDevicePixelRatio(ratio)
    return pm
