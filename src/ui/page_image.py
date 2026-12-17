"""L'onglet Image des réglages d'un jeu (les huit), refait d'après la maquette « Curseurs gradués »
(2026-11-12, choisie par Ludo) : six catégories en onglets, une recherche, une ligne par réglage
(nom, coût, contrôle) et, à droite, la fiche du réglage survolé.

Ce que la maquette corrige de la page d'avant :

- une longue page de 35 lignes : six catégories, comme dans un jeu ;
- un « ? » et un œil sur chaque ligne : la fiche de droite les remplace et dit en plus ce que
  fait le jeu d'origine, ce que livre Accio, et la valeur choisie ;
- des listes déroulantes pour des nombres : un curseur gradué (`CurseurGradue`) avec ses
  paliers nommés, le repère Accio (or) et celui du jeu (argent), et une valeur exacte ;
- deux à cinq choix courts : des boutons côte à côte, lisibles sans ouvrir de liste.

Tout s'écrit AUSSITÔT là où vit le réglage (`reglages_image.Magasin` : l'ini du correctif, le rendu
D3D11 de HP1/HP2 gardé dans la config jusqu'au lancement, les réglages graphiques de HP3), comme le
reste de la fenêtre ; un échec remet le contrôle sur ce que porte le fichier et la fenêtre le dit.
"""

import html
import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from PyQt6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFocusEvent, QFont, QFontMetrics, QKeyEvent, QMouseEvent, QPainter, QPainterPath, QPen, QWheelEvent
from PyQt6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from src.core import reglages_correctif as rc
from src.core import apercus_image, reglages_image, resolution_jeu
from src.core.config import Config
from src.core.game_data import GameData
from src.core.i18n import tr, trn, typo
from src.core.reglages_table import Reglage
from src.ui.composants import (
    bouton, ENCRE_DOUCE, icone_de_bouton, lien, LISTE, MARGES_PAGE, pastille, petit_titre, police, Rangee,
    transparent,
)
from src.ui.comparateur_image import Comparateur
from src.ui.fonts import cinzel
from src.ui.reglages_rubriques import _COULEUR_NOTE, _COULEURS_COUT, _NIVEAUX, _RESSOURCES
from src.ui.reglages_widgets import _CartePrereglage, _etiquette_beta, _Points, _texte_beta
from src.ui.theme import RAYON_CARTE, accent_qcolor, themed
from src.ui.theme import current as theme_courant
from src.ui.toggle_switch import ToggleSwitch
from src.ui.utils import liste_deroulante, zone_defilable

log = logging.getLogger(__name__)

# Les deux repères : Accio dans l'accent de la maison (la marque, et la valeur conseillée), le jeu en
# argent, pour ne pas lui faire concurrence (maquette, « Designer ») ; l'or fixe restait sous un
# thème rouge, vert ou bleu (audit UI f54).
ARGENT = "#b9bccb"
# Une mise en garde (la note d'« Écran » de HP1/HP2) : l'orange des erreurs de la fenêtre.
_COULEUR_AVERTIR = "#e8955a"
# La fiche de droite, et la largeur sous laquelle elle laisse sa place à la liste (la description
# passe alors dans l'infobulle de la ligne).
_LARGEUR_FICHE = 300
# En grande fenêtre, la fiche de la page Image s'élargit jusqu'à montrer l'avant/après en 640 px, sa taille
# d'origine (Ludo, 2026-12-03 : « la colonne reste petite en plein écran »). La liste garde d'abord ceci.
_LARGEUR_FICHE_MAX = 640 + 36
_LISTE_AVANT_FICHE = 600
# La colonne des contrôles : un curseur y tient avec ses étiquettes, sa valeur et son retour à Accio.
_LARGEUR_CONTROLE = 330
# La liste ne s'étire pas au-delà : en plein écran, 800 à 980 px séparaient un nom de son
# contrôle, contre 300 à la taille d'ouverture (audit UI v40, 2026-11-13). Le reste de la
# largeur reste à droite de la fiche. Les autres pages des réglages d'un jeu s'y arrêtent
# aussi (`GameSettingsDialog`, audit UI reg11).
LARGEUR_LISTE = 880
# Sous ce nombre de lignes, tout se voit d'un coup d'œil : pas de champ de recherche (HP7 : trois
# réglages, et 220 px de recherche à côté d'un onglet seul ; audit UI f63).
_SEUIL_RECHERCHE = 8
# L'identifiant de la ligne « Résolution », qui n'est pas un réglage du correctif mais du launcher.
RESOLUTION = "resolution_ecran"
# La colonne des catégories et de la recherche (maquette B) : au moins la largeur du champ de recherche.
_LARGEUR_LISTE_CATEGORIES = 210
# Le rang de la page des préréglages, hors des catégories : ils règlent d'un coup Qualité, Éclairage et
# Distance. Rangés dans Qualité, ils écrasaient sans le dire ce qu'on avait réglé ailleurs (Ludo, 2026-11-16).
_RANG_PREREGLAGES = -1
# 860 px pour la liste et la fiche, plus la colonne des catégories et son écart (maquette B).
_SEUIL_FICHE = 860 + _LARGEUR_LISTE_CATEGORIES + 24

_STYLE = f"""
QFrame#carteImage {{
    background: #0d0d1a; border: 1px solid rgba(214, 167, 44, 0.14); border-radius: {RAYON_CARTE}px;
}}
QFrame#ficheImage {{
    background: #0b0b18; border: 1px solid rgba(255, 255, 255, 0.07); border-radius: {RAYON_CARTE}px;
}}
QPushButton#categorie {{
    color: #c8c6dc; background: transparent; border: none; border-left: 2px solid transparent;
    border-radius: 6px; padding: 9px 14px; text-align: left;
}}
QPushButton#categorie:hover {{ color: #f4f2f8; background: rgba(255, 255, 255, 0.04); }}
QPushButton#categorie:checked {{
    color: #f2e6c4; background: rgba(214, 167, 44, 0.12); border-left-color: #d6a72c;
}}
QPushButton#segment {{
    color: #d8d6e6; background: #12121f; border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 6px; padding: 5px 10px;
}}
QPushButton#segment:hover {{ border-color: rgba(214, 167, 44, 0.55); }}
QPushButton#segment:checked {{
    color: #f4e2a8; border-color: #d6a72c; background: rgba(214, 167, 44, 0.16);
}}
QPushButton#segment:disabled {{ color: #5d5b72; border-color: rgba(255, 255, 255, 0.05); }}
QPushButton#retourAccio {{
    background: transparent; border: none; border-radius: 6px; padding: 0px 2px;
}}
QPushButton#retourAccio:hover {{ background: rgba(214, 167, 44, 0.14); }}
QPushButton#deplierFins {{
    color: {ENCRE_DOUCE}; background: transparent; border: none; border-radius: 6px; padding: 2px 4px;
}}
QPushButton#deplierFins:hover {{ color: #f2e6c4; }}
QLineEdit#recherche {{
    color: #ecebf3; background: #10101d; border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 6px; padding: 6px 10px;
}}
"""


# La ligne dont parle la fiche de droite (survolée ou au focus) se voit (Ludo, 2026-11-13).
_STYLE_LIGNE = """
QFrame#ligneImage { background: transparent; border-radius: 6px; }
QFrame#ligneImage[active="true"] { background: rgba(214, 167, 44, 0.12); }
"""


def _texte(reglage: Reglage, valeur: object) -> str:
    """Une valeur pour la personne : le nom du cran, sinon le nombre à la virgule de sa langue."""
    if valeur is None:
        return tr("inconnue")
    if not reglage.choix:
        return tr("Allumé") if valeur else tr("Éteint")
    if reglage.ident == "ciel_heure" and isinstance(valeur, (int, float)):
        heures, minutes = int(valeur), round((float(valeur) - int(valeur)) * 60)
        return tr("{} h {:02d}").format(heures % 24, minutes)
    for c in reglage.choix:
        if rc.meme_valeur(c, valeur):
            return rc.libelle_choix(reglage, c)
    return rc.texte_valeur(valeur)


def _nom_palier(reglage: Reglage, valeur: object) -> str:
    """Le nom court d'un palier sous le curseur (« Moyenne », sans son chiffre : la valeur exacte est à côté)."""
    if rc.meme_valeur(valeur, reglage.choix[0]) and reglage.zero:
        return tr(reglage.zero)
    noms = dict(reglage.etiquettes)
    for v, nom in noms.items():
        if rc.meme_valeur(v, valeur):
            return tr(nom)
    return _texte(reglage, valeur)


def _chiffre(reglage: Reglage, valeur: object) -> str:
    """La valeur exacte d'un curseur, à droite de sa piste : « 0,35 », « 60 % », « 19 h 30 »."""
    if reglage.ident == "ciel_heure":
        return _texte(reglage, valeur)
    if reglage.ident == "force_halo" and isinstance(valeur, (int, float)):
        return f"{rc.texte_valeur(valeur)} %"
    return rc.texte_valeur(valeur)


class _Repere:
    """Les deux formes des repères, peintes partout pareil : un losange de l'accent, un rond argent."""

    @staticmethod
    def accio(p: QPainter, centre: QPointF, r: float = 4.0) -> None:
        chemin = QPainterPath()
        chemin.moveTo(centre.x(), centre.y() - r)
        chemin.lineTo(centre.x() + r, centre.y())
        chemin.lineTo(centre.x(), centre.y() + r)
        chemin.lineTo(centre.x() - r, centre.y())
        chemin.closeSubpath()
        p.fillPath(chemin, accent_qcolor())

    @staticmethod
    def jeu(p: QPainter, centre: QPointF, r: float = 3.2) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(ARGENT))
        p.drawEllipse(centre, r, r)


class _Segment(QPushButton):
    """Un choix parmi deux à cinq. Sans repère dans les coins : la fiche dit ce que livrent le jeu
    et Accio, et le choix coché suffit (audit UI reg22 : un point argent et un losange or par bouton)."""

    def __init__(self, texte: str, teinte: str = "") -> None:
        super().__init__("" if teinte else texte)
        self.setObjectName("segment")
        self.setCheckable(True)
        self.setAutoDefault(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFont(police(12))
        self.setAccessibleName(texte)
        if teinte:
            # La couleur EST le choix : une pastille, son nom au survol. Cochée, un cercle
            # blanc, lisible sur les sept teintes et les cinq maisons : l'or se fondait dans
            # « Doré » et jurait sous un thème rouge (audit UI f5) ; survolée, un cercle plus
            # clair (f59).
            self.setToolTip(texte)
            self.setFixedSize(30, 26)
            self.setStyleSheet(
                f"QPushButton#segment {{ background: #{teinte}; border: 2px solid rgba(255,255,255,0.12);"
                " border-radius: 13px; padding: 0px; }"
                "QPushButton#segment:hover { border-color: rgba(255,255,255,0.45); }"
                "QPushButton#segment:checked { border-color: #ffffff; }")


class Boutons(QWidget):
    """Deux à cinq choix côte à côte (ou des pastilles de couleur) ; `choisi` à chaque clic."""

    choisi = pyqtSignal(object)

    def __init__(self, reglage: Reglage) -> None:
        super().__init__()
        transparent(self)
        self._groupe = QButtonGroup(self)
        self._groupe.setExclusive(True)
        self._valeurs = list(reglage.choix)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6 if reglage.ident == "ciel_couleur" else 4)
        lay.addStretch()
        for rang, v in enumerate(self._valeurs):
            teinte = str(v) if reglage.ident == "ciel_couleur" else ""
            b = _Segment(_texte(reglage, v), teinte)
            self._groupe.addButton(b, rang)
            lay.addWidget(b)
        self._groupe.idClicked.connect(lambda rang: self.choisi.emit(self._valeurs[rang]))

    def boutons(self) -> list[QPushButton]:
        return [b for b in self._groupe.buttons() if isinstance(b, QPushButton)]

    def valeur(self) -> object:
        rang = self._groupe.checkedId()
        return self._valeurs[rang] if rang >= 0 else None

    def poser(self, valeur: object) -> None:
        """Coche le choix qui porte `valeur` ; une valeur posée à la main n'en coche aucun."""
        rang = next((i for i, v in enumerate(self._valeurs) if rc.meme_valeur(v, valeur)), -1)
        self._groupe.setExclusive(False)
        for b in self._groupe.buttons():
            b.setChecked(self._groupe.id(b) == rang)
        self._groupe.setExclusive(True)


class CurseurGradue(QWidget):
    """Un curseur peint pour des nombres : paliers nommés, repères Accio et jeu, aimant à 2 %.

    QSlider ne connaît que des entiers et ne dessine pas d'étiquettes (maquette, « Développeur »).
    `glisse` pendant le geste (la ligne seule se met à jour), `choisi` au relâchement et au clavier :
    l'ini n'est écrit qu'une fois par geste. La molette ne le règle que s'il a le focus : dans une
    page qui défile, il ne la vole pas.
    """

    glisse = pyqtSignal(float)
    choisi = pyqtSignal(float)

    _HAUT_PISTE = 13
    _RAYON = 7

    def __init__(self, reglage: Reglage, accio: object, jeu: object) -> None:
        super().__init__()
        bornes = rc.curseur(reglage)
        if bornes is None:
            raise ValueError(f"{reglage.ident} n'a pas de curseur")
        self.reglage = reglage
        self.bas, self.haut, self.pas = bornes
        self.accio = float(accio) if isinstance(accio, (int, float)) and not isinstance(accio, bool) else None
        self.jeu = float(jeu) if isinstance(jeu, (int, float)) and not isinstance(jeu, bool) else None
        self.paliers = sorted((float(v), _nom_palier(reglage, v)) for v in reglage.choix
                              if isinstance(v, (int, float)) and not isinstance(v, bool))
        # D'où part le remplissage : la valeur du jeu, sinon le premier cran (« l'éteint »).
        premier = reglage.choix[0]
        depart = self.jeu if self.jeu is not None else (
            float(premier) if isinstance(premier, (int, float)) else self.bas)
        self.origine = min(self.haut, max(self.bas, depart))
        self._valeur = self.origine
        self._geste = False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumWidth(180)
        self.setFixedHeight(46)
        self.setFont(police(11))
        self.setAccessibleName(tr(reglage.libelle))

    # ── valeur ──

    def valeur(self) -> float:
        return self._valeur

    def poser(self, valeur: object) -> None:
        if isinstance(valeur, (int, float)) and not isinstance(valeur, bool):
            self._valeur = float(valeur)
            self.update()

    def _borner(self, x: float) -> float:
        return float(rc.arrondir(self.reglage, x))

    def _x(self, v: float) -> float:
        marge = self._RAYON + 1
        return marge + (v - self.bas) / (self.haut - self.bas) * (self.width() - 2 * marge)

    def _depuis_x(self, x: float) -> float:
        marge = self._RAYON + 1
        part = (x - marge) / max(1.0, self.width() - 2 * marge)
        v = self.bas + part * (self.haut - self.bas)
        aimants = [p for p, _n in self.paliers] + [a for a in (self.accio, self.jeu) if a is not None]
        proche = min(aimants, key=lambda a: abs(a - v), default=None)
        if proche is not None and abs(proche - v) < (self.haut - self.bas) * 0.02:
            return proche
        return self._borner(v)

    # ── souris, clavier, molette ──

    def mousePressEvent(self, e: QMouseEvent | None) -> None:  # noqa: N802 (Qt)
        if e is None or e.button() != Qt.MouseButton.LeftButton or not self.isEnabled():
            return
        self._geste = True
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self._suivre(e.position().x())

    def mouseMoveEvent(self, e: QMouseEvent | None) -> None:  # noqa: N802 (Qt)
        if e is not None and self._geste:
            self._suivre(e.position().x())

    def mouseReleaseEvent(self, e: QMouseEvent | None) -> None:  # noqa: N802 (Qt)
        if e is not None and e.button() == Qt.MouseButton.LeftButton:
            self._finir_geste()

    # La fenêtre qui perd la main avant le relâché (Alt+Tab) ne l'envoie jamais : le curseur
    # disait 0,5 et l'ini gardait 0,35, jusqu'à un aller-retour de catégorie (audit UI f66).
    def focusOutEvent(self, e) -> None:  # noqa: N802 (Qt)
        self._finir_geste()
        super().focusOutEvent(e)

    def hideEvent(self, e) -> None:  # noqa: N802 (Qt)
        self._finir_geste()
        super().hideEvent(e)

    def _finir_geste(self) -> None:
        if self._geste:
            self._geste = False
            self.choisi.emit(self._valeur)

    def _suivre(self, x: float) -> None:
        v = self._depuis_x(x)
        if v != self._valeur:
            self._valeur = v
            self.update()
            self.glisse.emit(v)

    def keyPressEvent(self, e: QKeyEvent | None) -> None:  # noqa: N802 (Qt)
        if e is None:
            return
        v = self._valeur
        crans = sorted({p for p, _n in self.paliers} | ({self.accio} if self.accio is not None else set()))
        suite = {
            Qt.Key.Key_Right: v + self.pas, Qt.Key.Key_Up: v + self.pas,
            Qt.Key.Key_Left: v - self.pas, Qt.Key.Key_Down: v - self.pas,
            Qt.Key.Key_Home: self.bas, Qt.Key.Key_End: self.haut,
            Qt.Key.Key_PageUp: next((c for c in crans if c > v + 1e-9), self.haut),
            Qt.Key.Key_PageDown: next((c for c in reversed(crans) if c < v - 1e-9), self.bas),
        }.get(Qt.Key(e.key()))
        if suite is None:
            super().keyPressEvent(e)
            return
        nouvelle = self._borner(suite)
        if nouvelle != self._valeur:
            self._valeur = nouvelle
            self.update()
            self.choisi.emit(nouvelle)

    def wheelEvent(self, e: QWheelEvent | None) -> None:  # noqa: N802 (Qt)
        if e is None:
            return
        if not self.hasFocus():
            e.ignore()           # la page défile
            return
        sens = 1 if e.angleDelta().y() > 0 else -1
        nouvelle = self._borner(self._valeur + sens * self.pas)
        if nouvelle != self._valeur:
            self._valeur = nouvelle
            self.update()
            self.choisi.emit(nouvelle)

    # ── dessin ──

    def _etiquettes(self, fm: QFontMetrics) -> list[tuple[float, str]]:
        """Les paliers dont le nom tient sans chevaucher : les deux bouts et Accio d'abord."""
        def priorite(item: tuple[float, str]) -> int:
            v = item[0]
            if v in (self.paliers[0][0], self.paliers[-1][0]):
                return 0
            return 1 if self.accio is not None and rc.meme_valeur(v, self.accio) else 2
        gardees: list[tuple[float, float, float, str]] = []   # (valeur, gauche, droite, nom)
        for v, nom in sorted(self.paliers, key=priorite):
            largeur = fm.horizontalAdvance(nom)
            centre = self._x(v)
            gauche = min(max(0.0, centre - largeur / 2), self.width() - largeur)
            if all(gauche > d + 6 or gauche + largeur < g - 6 for _v, g, d, _n in gardees):
                gardees.append((v, gauche, gauche + largeur, nom))
        return [(g, nom) for _v, g, _d, nom in sorted(gardees)]

    def paintEvent(self, _event) -> None:  # noqa: N802 (Qt)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        actif = self.isEnabled()
        y = float(self._HAUT_PISTE)
        g, d = self._x(self.bas), self._x(self.haut)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 30))
        p.drawRoundedRect(QRectF(g, y - 2, d - g, 4), 2, 2)
        # Le remplissage, depuis la valeur du jeu.
        x0, x1 = sorted((self._x(self.origine), self._x(self._valeur)))
        p.setBrush(accent_qcolor() if actif else QColor(120, 118, 140))
        p.drawRoundedRect(QRectF(x0, y - 2, max(0.0, x1 - x0), 4), 2, 2)
        # Graduations : dix petites, et une plus haute par palier nommé.
        p.setPen(QPen(QColor(255, 255, 255, 45), 1))
        for k in range(11):
            x = g + k * (d - g) / 10
            p.drawLine(QPointF(x, y + 5), QPointF(x, y + 7))
        p.setPen(QPen(QColor(255, 255, 255, 110), 1))
        for v, _n in self.paliers:
            x = self._x(v)
            p.drawLine(QPointF(x, y + 5), QPointF(x, y + 9))
        if self.accio is not None:
            _Repere.accio(p, QPointF(self._x(self.accio), y - 8), 3.6)
        if self.jeu is not None:
            _Repere.jeu(p, QPointF(self._x(self.jeu), y + 12), 2.6)
        # La poignée.
        x = self._x(self._valeur)
        # Sans anneau à elle : un clic l'allumait comme le clavier, et l'anneau unique
        # (`focus_visible`) dit déjà le focus clavier (audit UI f2, f58).
        p.setPen(QPen(QColor(0, 0, 0, 120), 1))
        p.setBrush(QColor(theme_courant().accent_light) if actif else QColor(140, 138, 160))
        p.drawEllipse(QPointF(x, y), self._RAYON, self._RAYON)
        # Les noms des paliers.
        fm = QFontMetrics(self.font())
        p.setFont(self.font())
        for gauche, nom in self._etiquettes(fm):
            atteint = any(rc.meme_valeur(v, self._valeur) and n == nom for v, n in self.paliers)
            p.setPen(QColor(theme_courant().accent_light) if atteint else QColor(ENCRE_DOUCE))
            p.drawText(QPointF(gauche, self.height() - 4), nom)
        p.end()


class _Fiche(QFrame):
    """La fiche du réglage survolé : ce qu'il fait, ses trois valeurs, ce qu'il coûte. `simple` :
    le titre et le texte seuls, pour les pages dont les réglages n'ont ni valeur Accio ni curseur."""

    accio = pyqtSignal()
    jeu = pyqtSignal()

    def __init__(self, simple: bool = False) -> None:
        super().__init__()
        self.setObjectName("ficheImage")
        self.setFixedWidth(_LARGEUR_FICHE)
        self.setSizePolicy(self.sizePolicy().horizontalPolicy(), self.sizePolicy().Policy.Maximum)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 18)
        lay.setSpacing(10)
        self.titre = QLabel("")
        self.titre.setWordWrap(True)
        self.titre.setTextFormat(Qt.TextFormat.PlainText)
        self.titre.setFont(cinzel(12, bold=True))
        self.titre.setStyleSheet("color: #f4f2f8; background: transparent;")
        lay.addWidget(self.titre)
        # L'avant/après pris en jeu, quand le réglage en a un (HP5, HP6) : caché sinon.
        self.apercu = Comparateur(_LARGEUR_FICHE - 36)
        lay.addWidget(self.apercu)
        self.texte = QLabel("")
        self.texte.setWordWrap(True)
        self.texte.setTextFormat(Qt.TextFormat.RichText)
        self.texte.setFont(police(13))
        self.texte.setStyleSheet("color: #d8d6e6; background: transparent;")
        lay.addWidget(self.texte)
        self.valeurs = QLabel("")
        self.valeurs.setWordWrap(True)      # « Plein écran sans bordure » était coupé (2026-11-13)
        self.valeurs.setTextFormat(Qt.TextFormat.RichText)
        self.valeurs.setFont(police(13))
        transparent(self.valeurs)
        lay.addWidget(self.valeurs)
        self.notes = QLabel("")
        self.notes.setWordWrap(True)
        self.notes.setTextFormat(Qt.TextFormat.RichText)
        self.notes.setFont(police(12))
        self.notes.setStyleSheet(f"color: {ENCRE_DOUCE}; background: transparent;")
        lay.addWidget(self.notes)
        boutons = QHBoxLayout()
        boutons.setSpacing(8)
        self.bouton_accio = bouton(tr("Valeur Accio"))
        self.bouton_jeu = bouton(tr("Jeu d'origine"))
        for b, signal in ((self.bouton_accio, self.accio), (self.bouton_jeu, self.jeu)):
            b.setAutoDefault(False)
            b.clicked.connect(signal)
            boutons.addWidget(b)
        boutons.addStretch()
        lay.addLayout(boutons)
        lay.addStretch()
        if simple:
            for w in (self.apercu, self.valeurs, self.notes, self.bouton_accio, self.bouton_jeu):
                w.hide()

    def elargir(self, largeur: int) -> None:
        """La fiche et son avant/après, qui en suit la largeur."""
        self.setFixedWidth(largeur)
        self.apercu.elargir(largeur - 36)


class PageAvecFiche(QWidget):
    """Une page de lignes (Jeu, Difficulté) et, à sa droite, la même fiche que la page Image (audit UI
    reg20 : l'explication était tantôt à droite, tantôt derrière un « ? »). Trop étroite pour la fiche,
    la page la remplace par l'infobulle de chaque ligne. Posée vide, puis remplie (règle 143) : ses
    lignes arrivent par `suivre` ; sans ligne (Langue, Fichiers), la fiche reste cachée."""

    def __init__(self, contenu: QWidget) -> None:
        super().__init__()
        transparent(self)
        self.setStyleSheet(themed(_STYLE))
        self.fiche = _Fiche(simple=True)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        self.zone = zone_defilable(contenu)     # la colonne de lignes, qui défile
        h.addWidget(self.zone, stretch=1)
        self._zone_fiche = QWidget()
        transparent(self._zone_fiche)
        v = QVBoxLayout(self._zone_fiche)
        v.setContentsMargins(0, MARGES_PAGE[1], MARGES_PAGE[2], 0)
        v.addWidget(self.fiche)
        v.addStretch()
        h.addWidget(self._zone_fiche)
        self._zone_fiche.hide()   # jusqu'à la première taille : la colonne ne se tasse jamais d'abord
        # Assez large pour la colonne de lignes ET la fiche, sans rogner la colonne.
        self._seuil = LARGEUR_LISTE + MARGES_PAGE[0] + MARGES_PAGE[2] + _LARGEUR_FICHE + MARGES_PAGE[2]
        self._active: _LigneImage | None = None
        self._lignes = False

    def suivre(self, lignes: list[tuple[_LigneImage, str, str]]) -> None:
        """Les lignes de la page, que la fiche suit (survol et focus)."""
        self._lignes = bool(lignes)
        for ligne, titre, corps in lignes:
            ligne.setToolTip(typo(corps))
            ligne.fiche_ouverte = self._zone_fiche.isVisible
            ligne.survolee.connect(lambda _i, li=ligne, ti=titre, co=corps: self._montrer(li, ti, co))
        if lignes:
            self._montrer(*lignes[0])
        self._ajuster()

    def _montrer(self, ligne: _LigneImage, titre: str, corps: str) -> None:
        self.fiche.titre.setText(titre)
        self.fiche.texte.setText(typo(corps))
        if self._active is not None and self._active is not ligne:
            self._active.marquer(False)
        self._active = ligne
        ligne.marquer(self._zone_fiche.isVisible())

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt)
        super().resizeEvent(event)
        self._ajuster()

    def _ajuster(self) -> None:
        large = self._lignes and self.width() >= self._seuil
        if self._zone_fiche.isVisibleTo(self) != large:
            self._zone_fiche.setVisible(large)
            if self._active is not None:
                self._active.marquer(large)


def _html_fiche(reglage: Reglage, aide: str, declares: Mapping[str, Reglage], note_affichee: bool = False) -> str:
    """La description, puis ce que la ligne ne dit pas : se voit, bêta, dépendances. Quand la ligne
    est grisée, sa note dit déjà de quoi elle dépend : la fiche la répétait mot pour mot à
    400 px (audit UI f95)."""
    e = html.escape
    paragraphes = [e(aide)]
    if reglage.se_voit:
        paragraphes.append(f'<span style="color:{theme_courant().accent}">{e(tr("Se voit nettement à l’écran."))}</span>')
    if reglage.beta:
        paragraphes.append(e(_texte_beta()))

    def deja_dit(autre: Reglage) -> bool:
        return rc.textes(autre)[0].lower() in aide.lower()

    parent = declares.get(reglage.depend_de)
    if parent is not None and not deja_dit(parent) and not note_affichee:
        paragraphes.append(e(tr("Sans effet tant que « {} » est éteint.").format(rc.textes(parent)[0])))
    exclu = declares.get(reglage.exclut)
    if exclu is not None and not deja_dit(exclu):
        paragraphes.append(e(tr("L'allumer éteint « {} », qui ne peut pas agir en même temps.").format(
            rc.textes(exclu)[0])))
    return "".join(f"<p>{p}</p>" for p in paragraphes)


def _html_cout(reglage: Reglage) -> str:
    e = html.escape
    if not reglage.cout:
        return e(tr("Sans coût notable."))
    return "<br>".join(tr("{} : {}").format(e(tr(_RESSOURCES.get(r, r))),
                                            f'<span style="color:{_COULEURS_COUT[n]}">'
                                            f"{e(tr(_NIVEAUX[n]))} {'●' * n}</span>") for r, n in reglage.cout)


class _LigneImage(QFrame):
    """Une ligne : le nom (et « Bêta »), les points du coût, le contrôle dans sa colonne.

    `note` dit sous le nom ce qui la prive d'effet ; `survolee` part au survol et au focus de son
    contrôle : la fiche de droite suit ; `quittee` à la sortie de la souris ou du focus.
    """

    survolee = pyqtSignal(str)
    quittee = pyqtSignal(str)

    def __init__(self, ident: str, nom: str, reglage: Reglage | None, controle: QWidget,
                 retrait: bool, fin: QWidget | None = None) -> None:
        super().__init__()
        self.setObjectName("ligneImage")
        # Sur la ligne elle-même : le « background: transparent » sans sélecteur des conteneurs
        # (plus proches que la page) écrasait la surbrillance posée par la feuille de la page.
        self.setStyleSheet(themed(_STYLE_LIGNE))
        self.ident = ident
        self.controle = controle
        # La fiche de droite est-elle là ? Alors l'infobulle répéterait sa description (Ludo,
        # 2026-11-13 : « inutile ») ; sous 860 px, sans fiche, elle reste le seul endroit du texte.
        self.fiche_ouverte: Callable[[], bool] = lambda: False
        # 48 px au moins : à 40, les lignes de « Qualité » se marchaient dessus (audit UI reg22).
        self.setMinimumHeight(48)
        v = QVBoxLayout(self)
        v.setContentsMargins(14 + (22 if retrait else 0), 6, 12, 6)
        v.setSpacing(2)
        # Du haut vers le bas (règle 143) : chaque conteneur posé avant d'être rempli.
        self.haut = QWidget()
        transparent(self.haut)
        v.addWidget(self.haut)
        h = QHBoxLayout(self.haut)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        self.libelle = QLabel(nom)
        self.libelle.setTextFormat(Qt.TextFormat.PlainText)
        self.libelle.setWordWrap(True)
        self.libelle.setMinimumWidth(1)
        self.libelle.setFont(police(14))
        self.libelle.setStyleSheet("color: #ecebf3; background: transparent;")
        h.addWidget(self.libelle, stretch=1)
        # Pas sur la Difficulté, tout entière en essai : la pastille de son titre le dit une fois.
        if reglage is not None and reglage.beta and reglage.onglet != "difficulte":
            h.addWidget(_etiquette_beta(), alignment=Qt.AlignmentFlag.AlignVCenter)
        niveau = max((n for _r, n in reglage.cout), default=0) if reglage is not None else 0
        # Le coût faible ne se dit pas sur la ligne : même un PC très modeste n'y voit pas de
        # différence. Orange et rouge seulement (refonte B, Ludo 2026-11-13) ; la fiche le dit.
        niveau = niveau if niveau >= 2 else 0
        self.points = _Points(niveau)
        if niveau and reglage is not None:
            detail = "\n".join(tr("{} : {}").format(tr(_RESSOURCES.get(r, r)), tr(_NIVEAUX[n])) for r, n in reglage.cout)
            self.points.setToolTip(detail)
            self.points.setAccessibleName(detail)
        h.addWidget(self.points)
        case = QWidget()
        case.setObjectName("caseControle")
        transparent(case)
        case.setFixedWidth(_LARGEUR_CONTROLE)
        h.addWidget(case)
        hc = QHBoxLayout(case)
        hc.setContentsMargins(0, 0, 0, 0)
        hc.setSpacing(6)
        if not isinstance(controle, CurseurGradue):
            hc.addStretch()
        hc.addWidget(controle, stretch=1 if isinstance(controle, CurseurGradue) else 0)
        if fin is not None:
            hc.addWidget(fin)
        self.note = QLabel("")
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setWordWrap(True)
        f = police(12)
        f.setItalic(True)
        self.note.setFont(f)
        self.note.setStyleSheet(f"color: {_COULEUR_NOTE}; background: transparent;")
        self.note.hide()
        v.addWidget(self.note)
        controle.setAccessibleName(nom)
        for w in [controle, *controle.findChildren(QWidget), self.points]:
            w.installEventFilter(self)

    def event(self, e: QEvent | None) -> bool:
        if e is not None and e.type() == QEvent.Type.ToolTip and self.fiche_ouverte():
            return True
        return super().event(e)

    def enterEvent(self, event) -> None:  # noqa: N802 (Qt)
        self.survolee.emit(self.ident)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802 (Qt)
        self.quittee.emit(self.ident)
        super().leaveEvent(event)

    def eventFilter(self, objet: QObject | None, event: QEvent | None) -> bool:  # noqa: N802 (Qt)
        # Un focus que la personne a donné (clavier, clic), pas celui que la fenêtre rend en
        # revenant d'Alt+Tab ou qu'un menu rend en se fermant : la fiche sautait sur le
        # contrôle au focus alors que la souris lisait une autre ligne (audit UI f123).
        if isinstance(event, QFocusEvent) and event.reason() not in (
                Qt.FocusReason.ActiveWindowFocusReason, Qt.FocusReason.PopupFocusReason):
            if event.type() == QEvent.Type.FocusIn:
                self.survolee.emit(self.ident)
            elif event.type() == QEvent.Type.FocusOut:
                self.quittee.emit(self.ident)
        if objet is self.points and event is not None and event.type() == QEvent.Type.ToolTip:
            return self.fiche_ouverte()      # le coût est déjà en clair dans la fiche
        return False

    def marquer(self, active: bool) -> None:
        if self.property("active") != active:
            self.setProperty("active", active)
            self.style().unpolish(self)
            self.style().polish(self)


class _Onglet(QPushButton):
    """Une catégorie en haut de la page (sans pastille de compte : Ludo, 2026-11-13, « inutile et moche »)."""

    def __init__(self, nom: str) -> None:
        super().__init__(nom)
        self.setObjectName("categorie")
        self.setCheckable(True)
        self.setAutoDefault(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFont(police(14))
        self.nom = nom
        # Une ligne de la liste de gauche (maquette B, Ludo 2026-11-13) : en onglets, les sept catégories
        # de HP6 passaient sur deux lignes (Ludo, 2026-11-15, « moche »). Jamais rognée : la colonne
        # prend la largeur de la plus longue.
        self.setMinimumWidth(self.fontMetrics().horizontalAdvance(nom) + 28 + 4)


def _bulle(aide: str) -> str:
    """L'aide d'une ligne en paragraphe de 420 px : sans la fiche, elle passait en infobulle sur
    une seule bande de 1 336 px qui cachait les lignes voisines (audit UI v51)."""
    return f"<qt><table width='420'><tr><td>{html.escape(aide)}</td></tr></table></qt>"


def _textes_cherches(r: Reglage) -> tuple[str, str]:
    """Le nom et la description, plus le mot technique : un connaisseur cherche « FXAA »."""
    libelle, aide = rc.textes(r)
    return libelle, f"{aide} {tr(r.technique)}" if r.technique else aide


@dataclass(frozen=True)
class LigneLibre:
    """Une ligne d'« Écran » que le launcher règle lui-même (taille du texte, carte graphique de HP1/HP2) :
    son contrôle, déjà branché par la fenêtre, et ce que dit sa fiche."""
    ident: str
    nom: str
    aide: str
    controle: QWidget


class PageImage(QWidget):
    """L'onglet Image d'un jeu. Voir le module.

    `magasins` : chaque magasin et les réglages qu'il porte. `prereglages` : ceux du jeu (rendu D3D11,
    HP3) ; None, ceux du correctif réduits à ses réglages. `libres` et `note_ecran` complètent « Écran ».
    `montrer_erreur(réglage)` et `apres_ecriture()` sont ceux de la fenêtre : le message d'échec et le
    pied (« Rétablir » s'allume à la première retouche) vivent chez elle.
    """

    def __init__(self, game: GameData, config: Config,
                 magasins: Iterable[tuple[reglages_image.Magasin, tuple[Reglage, ...]]],
                 montrer_erreur: Callable[[Reglage], None], apres_ecriture: Callable[[], None],
                 enregistrer_config: Callable[[], None] | None = None,
                 prereglages: tuple[rc.Prereglage, ...] | None = None,
                 libres: tuple[LigneLibre, ...] = (), note_ecran: str = "",
                 parent: QWidget | None = None) -> None:
        # `parent` : bâtie DANS sa page (règle 143), elle ne repasse pas sous la feuille de style au rattachement.
        super().__init__(parent)
        self.setStyleSheet(themed(_STYLE) + "PageImage { background: transparent; }")
        self.game, self.config = game, config
        self._montrer_erreur, self._apres_ecriture = montrer_erreur, apres_ecriture
        self._enregistrer_config = enregistrer_config
        self._magasins: dict[str, reglages_image.Magasin] = {}
        self.reglages: dict[str, Reglage] = {}
        for magasin, portes in magasins:
            for r in portes:
                self._magasins[r.ident] = magasin
                self.reglages[r.ident] = r
        reglages = tuple(self.reglages.values())
        self._valeurs: dict[str, object] = {}
        self._accio: dict[str, object] = {}
        self._jeu: dict[str, object] = {}
        self._relire_tout(reglages)
        for r in reglages:
            self._accio[r.ident] = self._magasins[r.ident].accio(r)
            self._jeu[r.ident] = self._magasins[r.ident].jeu(r)
        # La résolution : réglée par le launcher, écrite au lancement (`resolution_jeu`).
        self._resolution = game.resolution is not None
        self._libres = {li.ident: li for li in libres}
        self._note_ecran = note_ecran
        self.categories = reglages_image.ranger(reglages)
        if (self._resolution or libres) and not any(c.ident == "ecran" for c in self.categories):
            self.categories = (reglages_image.Categorie("ecran", tr("Écran"), (
                reglages_image.Groupe("Affichage", ()),)), *self.categories)
        if prereglages is None:
            self._prereglages = rc.prereglages_du_jeu(
                [r for r in reglages if reglages_image.place(r)[0] not in ("couleurs", "fluidite")])
        else:
            self._prereglages = tuple((i, n, t, {k: v for k, v in valeurs.items() if k in self.reglages})
                                      for i, n, t, valeurs in prereglages)
        # Les lignes de chaque réglage (une dans sa catégorie, une autre dans la recherche).
        self._lignes: dict[str, list[_LigneImage]] = {}
        self._cartes_prereglage: dict[str, _CartePrereglage] = {}
        self._actif = ""
        self._sous_la_main = ""      # la ligne sous la souris ou au focus (fenêtre sans fiche)
        self._construites: set[int] = set()
        # Les groupes repliés des catégories bâties : (bouton, carte, réglages qu'elle porte).
        self._fins: list[tuple[QPushButton, QFrame, tuple[Reglage, ...]]] = []
        self._rang = 0                  # la catégorie ouverte, rouverte quand la recherche se vide
        # Les résultats de recherche, bâtis à la première lettre : identifiant → (nom, aide, ligne).
        self._trouvables: dict[str, tuple[str, str, QWidget]] | None = None
        self._construire()

    # ── lecture ──

    def _relire(self, r: Reglage) -> None:
        try:
            self._valeurs[r.ident] = self._magasins[r.ident].lire(r)
        except OSError:
            log.warning("Image : %s illisible", r.ident, exc_info=True)

    def _relire_tout(self, reglages: Iterable[Reglage]) -> None:
        """Chaque magasin lu une fois pour tous ses réglages ; illisible, un réglage après l'autre (ce qui
        se lit encore se montre)."""
        lots: dict[int, tuple[reglages_image.Magasin, list[Reglage]]] = {}
        for r in reglages:
            magasin = self._magasins[r.ident]
            lots.setdefault(id(magasin), (magasin, []))[1].append(r)
        for magasin, lot in lots.values():
            try:
                self._valeurs.update(magasin.lire_tout(lot))
            except OSError:
                for r in lot:
                    self._relire(r)

    def valeur(self, ident: str) -> object:
        return self._valeurs.get(ident)

    def ligne(self, ident: str) -> _LigneImage:
        """La ligne d'un réglage dans sa catégorie, bâtie au besoin (la catégorie s'ouvre)."""
        if ident not in self._lignes or not self._lignes[ident]:
            rang = next(i for i, c in enumerate(self.categories)
                        if ident in {r.ident for r in c.reglages}
                        or ((ident == RESOLUTION or ident in self._libres) and c.ident == "ecran"))
            self.montrer(rang)
        return self._lignes[ident][0]

    def categorie_de(self, ident: str) -> str:
        return next(c.ident for c in self.categories if ident in {r.ident for r in c.reglages})

    def rafraichir(self) -> None:
        """Après une remise à l'origine : tout reprend ce que porte le fichier, et la résolution
        revient sur « Remplir l'écran ». Elle restait sur 1600 × 1024 alors que la confirmation
        annonçait l'Image remise (audit UI v49, 2026-11-13)."""
        self._relire_tout(self.reglages.values())
        if self._resolution:
            self.liste_resolution.setCurrentIndex(0)
        self._maj()

    # ── construction ──

    def _construire(self) -> None:
        # Maquette B (Ludo, 2026-11-13) : la recherche et les catégories en liste à GAUCHE, les lignes au
        # milieu, la fiche à droite. En onglets au-dessus, les sept catégories de HP6 passaient sur deux
        # lignes (Ludo, 2026-11-15, « moche »).
        racine = QHBoxLayout(self)
        racine.setContentsMargins(0, 0, 0, 0)
        racine.setSpacing(24)
        tete = QWidget()
        transparent(tete, "teteImage")
        # Posée dans la page AVANT d'être rendue visible : sans parent, `setVisible(True)` la montrait
        # comme une fenêtre à part, un quart de seconde à l'ouverture (Ludo, 2026-11-15, 1.3.4 publiée).
        racine.addWidget(tete, alignment=Qt.AlignmentFlag.AlignTop)
        haut = QVBoxLayout(tete)
        haut.setContentsMargins(0, 0, 0, 0)
        haut.setSpacing(12)
        self.recherche = QLineEdit()
        self.recherche.setObjectName("recherche")
        self.recherche.setPlaceholderText(tr("Rechercher un réglage"))
        self.recherche.setClearButtonEnabled(True)
        self.recherche.setFont(police(13))
        self.recherche.textChanged.connect(self._chercher)
        # Échap vide d'abord le champ ; il fermait toute la page des réglages (audit UI v46).
        self.recherche.installEventFilter(self)
        haut.addWidget(self.recherche)
        rangee = QWidget()
        transparent(rangee, "ongletsImage")
        liste = QVBoxLayout(rangee)
        liste.setContentsMargins(0, 0, 0, 0)
        liste.setSpacing(2)
        self._groupe_onglets = QButtonGroup(self)
        self._groupe_onglets.setExclusive(True)
        self.onglets: dict[str, _Onglet] = {}
        self.onglet_prereglages: _Onglet | None = None
        if self._prereglages:
            # En tête de la liste, à part : ils touchent plusieurs catégories, aucune ne les porte.
            self.onglet_prereglages = _Onglet(tr("Préréglages"))
            self.onglet_prereglages.clicked.connect(lambda: self.montrer(_RANG_PREREGLAGES))
            self._groupe_onglets.addButton(self.onglet_prereglages, len(self.categories))
            liste.addWidget(self.onglet_prereglages)
            liste.addSpacing(12)
        for rang, cat in enumerate(self.categories):
            o = _Onglet(tr(cat.nom))
            o.clicked.connect(lambda _c=False, r=rang: self.montrer(r))
            self._groupe_onglets.addButton(o, rang)
            self.onglets[cat.ident] = o
            liste.addWidget(o)
        haut.addWidget(rangee)
        largeur = max([o.minimumWidth() for o in self.onglets.values()] + [_LARGEUR_LISTE_CATEGORIES])
        tete.setFixedWidth(largeur)
        # Une catégorie seule ne choisit rien ; peu de lignes ne se cherchent pas. Sans l'une ni
        # l'autre, la colonne entière se cache, et son écart avec elle.
        onglets = len(self.categories) + bool(self._prereglages) > 1
        cherchable = len(self.reglages) + bool(self._resolution) + len(self._libres) >= _SEUIL_RECHERCHE
        rangee.setVisible(onglets)
        self.recherche.setVisible(cherchable)
        tete.setVisible(onglets or cherchable)

        self._tete = tete
        self._corps = corps = QHBoxLayout()
        corps.setSpacing(20)
        self.pile = QStackedWidget()
        transparent(self.pile)
        for _cat in self.categories:
            self.pile.addWidget(QWidget())     # bâtie à son premier affichage
        # Juste après les catégories ; les résultats de recherche restent la dernière page de la pile.
        self.pile.addWidget(zone_defilable(self._page_prereglages()) if self._prereglages else QWidget())
        self._resultats = QWidget()
        transparent(self._resultats)
        self._lay_resultats = QVBoxLayout(self._resultats)
        self._lay_resultats.setContentsMargins(0, 0, 0, 0)
        self._lay_resultats.setSpacing(12)
        self.pile.addWidget(zone_defilable(self._resultats))
        self.pile.setMaximumWidth(LARGEUR_LISTE)
        corps.addWidget(self.pile, stretch=1)
        self.fiche = _Fiche()
        self.fiche.accio.connect(lambda: self._vers(self._accio))
        self.fiche.jeu.connect(lambda: self._vers(self._jeu))
        # Dans sa propre zone : sur un petit écran, la fenêtre rapetisse et la fiche défile.
        self._zone_fiche = zone_defilable(self.fiche)
        self._zone_fiche.setFixedWidth(_LARGEUR_FICHE + 12)
        corps.addWidget(self._zone_fiche)
        corps.addStretch()
        racine.addLayout(corps, stretch=1)
        if self.categories:
            self.montrer(0)

    def montrer(self, rang: int) -> None:
        """Ouvre la catégorie `rang` ; elle se bâtit la première fois (70 lignes d'un coup ralentissaient
        l'ouverture de la fenêtre)."""
        if self.recherche.text():
            self.recherche.blockSignals(True)
            self.recherche.clear()
            self.recherche.blockSignals(False)
        self._vider_resultats()
        self._rang = rang
        if rang == _RANG_PREREGLAGES:
            self.pile.setCurrentIndex(len(self.categories))
            if self.onglet_prereglages is not None:
                self.onglet_prereglages.setChecked(True)
            self._activer("", main=False)
            if self.isVisible():     # sinon, son redimensionnement à l'affichage la place
                self._placer_fiche()
            self._apercu("")
            self._maj()
            return
        if rang not in self._construites:
            # Du haut vers le bas (règle 143) : la page posée VIDE dans sa zone et dans la pile, puis
            # remplie ; remplie d'abord, chaque ligne repassait sous la feuille de style à chaque étage.
            ancienne = self.pile.widget(rang)
            contenu = QWidget()
            page = zone_defilable(contenu)
            self.pile.insertWidget(rang, page)
            if ancienne is not None:
                self.pile.removeWidget(ancienne)
                ancienne.deleteLater()
            self._page(self.categories[rang], contenu)
            self._construites.add(rang)
            self._ordre_de_tab(page)
        self.pile.setCurrentIndex(rang)
        bouton_ = self._groupe_onglets.button(rang)
        if bouton_ is not None:
            bouton_.setChecked(True)
        if self.isVisible():
            self._placer_fiche()
        premier = next(iter(self.categories[rang].reglages), None)
        if self.categories[rang].ident == "ecran" and (self._resolution or self._libres):
            self._activer(RESOLUTION if self._resolution else next(iter(self._libres)), main=False)
        elif premier is not None:
            self._activer(premier.ident, main=False)
        self._maj()

    def _ordre_de_tab(self, page: QWidget) -> None:
        """Une catégorie bâtie à son premier affichage finit au bout de la chaîne du focus : Tab
        passait par la fiche et « Revenir à l'installation » avant le premier réglage (audit UI
        v47). Ses contrôles reprennent leur place, juste après la recherche."""
        precedent: QWidget = self.recherche
        for w in page.findChildren(QWidget):
            if w.focusPolicy() & Qt.FocusPolicy.TabFocus and not isinstance(w, QScrollArea):
                QWidget.setTabOrder(precedent, w)
                precedent = w

    def _page(self, cat: reglages_image.Categorie, contenu: QWidget) -> None:
        """Remplit `contenu`, déjà posé dans sa zone : chaque carte est posée avant ses lignes."""
        transparent(contenu)
        v = QVBoxLayout(contenu)
        v.setContentsMargins(0, 0, 8, 0)
        v.setSpacing(0)
        for groupe in cat.groupes:
            ecran = cat.ident == "ecran" and groupe.nom == "Affichage"
            if not groupe.reglages and not (ecran and (self._resolution or self._libres)):
                continue
            carte = QFrame()
            carte.setObjectName("carteImage")
            if groupe.nom == reglages_image.GROUPE_FIN:
                v.addWidget(self._bouton_fins(carte, groupe.reglages), alignment=Qt.AlignmentFlag.AlignLeft)
            else:
                v.addWidget(petit_titre(tr(groupe.nom)))
            v.addSpacing(6)
            v.addWidget(carte)
            v.addSpacing(16)
            lay = QVBoxLayout(carte)
            lay.setContentsMargins(0, 6, 0, 6)
            lay.setSpacing(0)
            if ecran:
                if self._resolution:
                    lay.addWidget(self._ligne_resolution())
                for libre in self._libres.values():
                    lay.addWidget(self._ligne_libre(libre))
            presents = {r.ident for r in groupe.reglages}
            for r in groupe.reglages:
                lay.addWidget(self._ligne(r, retrait=r.depend_de in presents))
        if cat.ident == "ecran" and self._note_ecran:
            note = QLabel(self._note_ecran)
            note.setObjectName("noteEcran")
            note.setFont(police(13))
            note.setWordWrap(True)
            note.setTextFormat(Qt.TextFormat.PlainText)
            note.setStyleSheet(f"color: {_COULEUR_AVERTIR}; background: transparent;")
            v.addWidget(note)
        v.addStretch()

    def _bouton_fins(self, carte: QFrame, reglages: tuple[Reglage, ...]) -> QPushButton:
        """Le titre du groupe replié (Ludo, 2026-11-20) : un clic montre ou cache ses dosages. Fermé à
        chaque ouverture de la fenêtre ; la recherche trouve ses lignes, qu'il soit ouvert ou non."""
        b = QPushButton(tr("Réglages fins").upper())
        b.setObjectName("deplierFins")
        f = cinzel(8, bold=True)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.8)
        b.setFont(f)
        b.setCheckable(True)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setAutoDefault(False)
        b.setAccessibleName(tr("Réglages fins"))

        def basculer(ouvert: bool) -> None:
            b.setIcon(icone_de_bouton("replier" if ouvert else "deplier", 12, QColor(ENCRE_DOUCE)))
            carte.setVisible(ouvert)

        b.toggled.connect(basculer)
        basculer(False)
        self._fins.append((b, carte, reglages))
        return b

    def _page_prereglages(self) -> QWidget:
        """Leur propre page, en tête de la liste : un préréglage règle d'un coup plusieurs catégories.
        Elle nomme ces catégories, et le préréglage survolé ou au focus montre AVANT le clic chaque
        réglage qu'il changera, avec sa catégorie : rien n'est écrasé sans qu'on le voie (Ludo,
        2026-11-16)."""
        contenu = QWidget()
        transparent(contenu)
        v = QVBoxLayout(contenu)
        v.setContentsMargins(0, 0, 8, 0)
        v.setSpacing(0)
        # « Sur mesure » à côté du titre quand aucun préréglage ne correspond, comme le
        # sceau de la Difficulté (audit UI reg9) : la carte qui le disait est partie (f45).
        tete = QHBoxLayout()
        tete.setContentsMargins(0, 0, 0, 0)
        tete.setSpacing(10)
        tete.addWidget(petit_titre(tr("Préréglages")))
        self.sur_mesure = pastille(tr("Sur mesure"), ENCRE_DOUCE, "rgba(169, 167, 196, 0.35)")
        politique = self.sur_mesure.sizePolicy()
        politique.setRetainSizeWhenHidden(True)   # le titre ne bouge pas quand il paraît
        self.sur_mesure.setSizePolicy(politique)
        tete.addWidget(self.sur_mesure, alignment=Qt.AlignmentFlag.AlignVCenter)
        tete.addStretch()
        v.addLayout(tete)
        v.addSpacing(6)
        touchees = {reglages_image.place(self.reglages[cle])[0]
                    for _i, _n, _t, valeurs in self._prereglages for cle in valeurs}
        noms = [tr(nom) for ident, nom in reglages_image.CATEGORIES if ident in touchees]
        self.portee_prereglages = QLabel(tr("Chacun règle d'un coup : {}.").format(", ".join(noms)))
        self.portee_prereglages.setWordWrap(True)
        self.portee_prereglages.setFont(police(13))
        self.portee_prereglages.setStyleSheet(f"color: {ENCRE_DOUCE}; background: transparent;")
        v.addWidget(self.portee_prereglages)
        v.addSpacing(12)
        v.addWidget(self._bloc_prereglages())
        v.addSpacing(18)
        # Le jeu d'origine contre le préréglage, pris en jeu : il reste quand la souris quitte la carte, pour
        # que l'on puisse en tirer le trait (Ludo, 2026-12-03).
        self.image_prereglage = Comparateur(_LARGEUR_FICHE)
        v.addWidget(self.image_prereglage)
        v.addSpacing(12)
        self.titre_apercu = petit_titre("")
        v.addWidget(self.titre_apercu)
        v.addSpacing(6)
        self.carte_apercu = QFrame()
        self.carte_apercu.setObjectName("carteImage")
        dedans = QVBoxLayout(self.carte_apercu)
        dedans.setContentsMargins(18, 12, 18, 12)
        self.apercu = QLabel("")
        self.apercu.setWordWrap(True)
        self.apercu.setTextFormat(Qt.TextFormat.RichText)
        self.apercu.setFont(police(13))
        self.apercu.setStyleSheet("color: #d8d6e6; background: transparent;")
        dedans.addWidget(self.apercu)
        v.addWidget(self.carte_apercu)
        v.addStretch()
        self._apercu("")
        return contenu

    def _bloc_prereglages(self) -> QWidget:
        """Les préréglages sur une rangée (empilés sous 190 px chacun). Plus de carte
        « Sur mesure » : elle prenait une demi-rangée pour dire qu'aucune n'est cochée,
        et à 980 × 660 les cartes mangeaient 62 % de la zone (audit UI f45)."""
        self._groupe_prereglages = QButtonGroup(self)
        self._groupe_prereglages.setExclusive(True)
        cartes = []
        for rang, (ident, nom, texte, _v) in enumerate(self._prereglages):
            carte = _CartePrereglage(tr(nom), tr(texte), _Points(min(rang + 1, 3), largeur_segment=16))
            carte.clicked.connect(lambda _c=False, i=ident: self.choisir_prereglage(i))
            carte.setProperty("prereglage", ident)
            carte.installEventFilter(self)
            self._groupe_prereglages.addButton(carte)
            self._cartes_prereglage[ident] = carte
            cartes.append(carte)
        rangee = Rangee(cartes, len(cartes), seuil=len(cartes) * 190, ecart=10)
        # À leur hauteur : extensible, la rangée prenait la place libre et les cartes s'allongeaient à vide.
        rangee.setSizePolicy(rangee.sizePolicy().horizontalPolicy(), QSizePolicy.Policy.Maximum)
        return rangee

    def changements(self, ident: str) -> list[tuple[Reglage, object, object]]:
        """Ce que le préréglage `ident` changerait : (réglage, valeur actuelle, valeur voulue)."""
        voulues = next(v for i, _n, _t, v in self._prereglages if i == ident)
        return [(self.reglages[cle], self._valeurs.get(cle), valeur) for cle, valeur in voulues.items()
                if not rc.meme_valeur(self._valeurs.get(cle), valeur)]

    def _apercu(self, ident: str) -> None:
        """La carte sous les préréglages : ce que change celui qu'on survole, sinon rien."""
        montre = ident
        if not ident and self.image_prereglage.isHidden():
            montre = rc.prereglage_courant(self._prereglages, self._valeurs) or self._prereglages[-1][0]
        if montre:
            self.image_prereglage.montrer(apercus_image.apercus(self.game.id, f"prereglage_{montre}"),
                                          next(tr(n) for i, n, _t, _v in self._prereglages if i == montre))
        if not ident:
            self.titre_apercu.hide()
            self.carte_apercu.hide()
            return
        nom = next(tr(n) for i, n, _t, _v in self._prereglages if i == ident)
        changes = self.changements(ident)
        noms_cat = dict(reglages_image.CATEGORIES)
        e = html.escape
        self.titre_apercu.setText(tr("Ce que change « {} »").format(nom).upper())
        if not changes:
            self.apercu.setText(e(tr("Rien : ses réglages sont déjà en place.")))
        else:
            lignes = "".join(
                f'<tr><td style="padding:3px 16px 3px 0">{e(rc.textes(r)[0])}</td>'
                f'<td style="color:{ENCRE_DOUCE}; padding:3px 16px 3px 0">'
                f'{e(tr(noms_cat[reglages_image.place(r)[0]]))}</td>'
                f'<td style="padding:3px 0">{e(_texte(r, avant))} → '
                f'<span style="color:{theme_courant().accent_light}">{e(_texte(r, apres))}</span></td></tr>'
                for r, avant, apres in changes)
            self.apercu.setText(f"<table cellspacing='0' cellpadding='0'>{lignes}</table>")
        self.titre_apercu.show()
        self.carte_apercu.show()

    def _controle(self, r: Reglage) -> tuple[QWidget, QWidget | None]:
        """Le contrôle d'un réglage, et ce qui le suit dans sa colonne (valeur et retour d'un curseur)."""
        sorte = reglages_image.controle(r)
        accio, jeu, v = self._accio.get(r.ident), self._jeu.get(r.ident), self._valeurs.get(r.ident)
        if sorte == "inter":
            bascule = ToggleSwitch(bool(v))
            bascule.toggled.connect(lambda oui, i=r.ident: self.regler(i, oui))
            return bascule, None
        if sorte in ("boutons", "teinte"):
            boutons = Boutons(r)
            boutons.poser(v)
            boutons.choisi.connect(lambda x, i=r.ident: self.regler(i, x))
            return boutons, None
        if sorte == "curseur":
            c = CurseurGradue(r, accio, jeu)
            c.poser(v)
            valeur = QLabel(_chiffre(r, v))
            valeur.setObjectName("valeurCurseur")
            valeur.setFont(police(12))
            valeur.setFixedWidth(58)
            valeur.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            valeur.setStyleSheet(themed("color: #f4e2a8; background: transparent;"))
            # Le pictogramme « remettre » des autres boutons de la fenêtre : le « ↺ » sortait
            # d'une police de secours, plus fin, et tournait dans l'autre sens (audit UI f72).
            retour = QPushButton()
            retour.setObjectName("retourAccio")
            retour.setIcon(icone_de_bouton("replay", 14, accent_qcolor()))
            retour.setIconSize(QSize(14, 14))
            retour.setCursor(Qt.CursorShape.PointingHandCursor)
            retour.setFixedWidth(22)
            retour.setAutoDefault(False)
            retour.setToolTip(tr("Revenir à la valeur Accio ({})").format(_texte(r, accio)))
            retour.setAccessibleName(retour.toolTip())
            retour.clicked.connect(lambda _c=False, i=r.ident: self.regler(i, self._accio.get(i)))
            c.glisse.connect(lambda x, lbl=valeur, rr=r: (lbl.setText(_chiffre(rr, x)), self._maj_fiche(x)))
            c.choisi.connect(lambda x, i=r.ident, rr=r: self.regler(i, rc.arrondir(rr, x)))
            fin = QWidget()
            transparent(fin)
            hf = QHBoxLayout(fin)
            hf.setContentsMargins(0, 0, 0, 0)
            hf.setSpacing(2)
            hf.addWidget(valeur)
            hf.addWidget(retour)
            return c, fin
        liste = liste_deroulante()
        liste.setFont(police(13))
        liste.setCursor(Qt.CursorShape.PointingHandCursor)
        liste.setStyleSheet(themed(LISTE))
        for n in r.choix:
            texte = rc.libelle_choix(r, n)
            if rc.meme_valeur(n, accio):
                texte += "  ◆"
            liste.addItem(texte, n)
        self._poser_liste(liste, r, v)
        liste.currentIndexChanged.connect(lambda _i, lst=liste, i=r.ident: self.regler(i, lst.currentData()))
        liste.setFixedWidth(_LARGEUR_CONTROLE - 10)
        return liste, None

    @staticmethod
    def _poser_liste(liste: QComboBox, r: Reglage, v: object) -> None:
        index = next((i for i in range(liste.count()) if rc.meme_valeur(liste.itemData(i), v)), -1)
        if index < 0:
            # Une valeur posée à la main dans l'ini : montrée telle quelle, pas remplacée.
            for i in reversed(range(liste.count())):
                if liste.itemData(i) not in r.choix:
                    liste.removeItem(i)
            index = rc.rang_a_la_main(r, v)
            liste.insertItem(index, tr("{} (réglé à la main)").format(rc.texte_valeur(v)), v)
        liste.blockSignals(True)
        liste.setCurrentIndex(index)
        liste.blockSignals(False)

    def _ligne(self, r: Reglage, retrait: bool = False) -> _LigneImage:
        controle, fin = self._controle(r)
        libelle, aide = rc.textes(r)
        ligne = _LigneImage(r.ident, libelle, r, controle, retrait, fin)
        ligne.setToolTip(_bulle(aide))
        ligne.fiche_ouverte = self._fiche_ouverte
        ligne.survolee.connect(self._activer)
        ligne.quittee.connect(self._quitter)
        self._lignes.setdefault(r.ident, []).append(ligne)
        return ligne

    def _ligne_resolution(self) -> _LigneImage:
        """La taille de l'image : parmi les modes de l'écran, l'écran entier par défaut."""
        liste = liste_deroulante()
        liste.setFont(police(13))
        liste.setCursor(Qt.CursorShape.PointingHandCursor)
        liste.setStyleSheet(themed(LISTE))
        place = resolution_jeu.place_pour(self.game, self.config)
        modes = resolution_jeu.modes_pour(self.game, self.config)
        liste.addItem((tr("Remplir l'écran ({} × {})").format(*place) if place else tr("Remplir l'écran")) + "  ◆", "")
        for taille in resolution_jeu.proposees(place, modes):
            liste.addItem("{} × {}".format(*taille), resolution_jeu.ecrire(taille))
        courant = self.config.resolution_jeu.get(self.game.id, "")
        if courant and liste.findData(courant) < 0:
            taille = resolution_jeu.lire(courant)
            if taille is not None:
                liste.addItem(tr("{} × {} (plus grande que cet écran)").format(*taille), courant)
        liste.setCurrentIndex(max(0, liste.findData(courant)))
        liste.currentIndexChanged.connect(lambda _i: self._on_resolution(liste.currentData()))
        liste.setFixedWidth(_LARGEUR_CONTROLE - 10)
        self.liste_resolution = liste
        ligne = _LigneImage(RESOLUTION, tr("Résolution"), None, liste, False)
        ligne.setToolTip(_bulle(self._aide_resolution()))
        ligne.fiche_ouverte = self._fiche_ouverte
        ligne.survolee.connect(self._activer)
        ligne.quittee.connect(self._quitter)
        self._lignes.setdefault(RESOLUTION, []).append(ligne)
        return ligne

    def _ligne_libre(self, libre: LigneLibre) -> _LigneImage:
        ligne = _LigneImage(libre.ident, libre.nom, None, libre.controle, False)
        ligne.setToolTip(_bulle(libre.aide))
        ligne.fiche_ouverte = self._fiche_ouverte
        ligne.survolee.connect(self._activer)
        ligne.quittee.connect(self._quitter)
        self._lignes.setdefault(libre.ident, []).append(ligne)
        return ligne

    def _aide_resolution(self) -> str:
        if self.game.resolution is not None and not resolution_jeu.du_correctif(self.game.resolution):
            # HP1/HP2 : une fenêtre à cadre, que le moteur ouvre lui-même.
            return tr("La taille de l'image du jeu. Par défaut, la plus grande dont la fenêtre tient à "
                      "l'écran, barre de titre comprise, sans passer sous la barre des tâches. Une taille "
                      "plus petite allège le travail de la carte graphique. Appliquée à chaque lancement, "
                      "même si le menu du jeu ou Alt+Entrée l'a changée entre-temps.")
        if "surechantillonnage" not in self.game.fix_settings:
            return tr("La taille de l'image du jeu. Par défaut, celle de votre écran : l'image la plus nette. "
                      "Une taille plus petite allège le travail de la carte graphique. Appliquée à chaque "
                      "lancement, même si le menu du jeu l'a changée.")
        return tr("La taille de l'image du jeu. Par défaut, celle de votre écran : l'image la plus nette. "
                  "Une taille plus petite allège le travail de la carte graphique. La « Résolution de rendu » "
                  "s'ajoute par-dessus : elle calcule l'image plus grande que cette taille, puis la réduit. "
                  "Appliquée à chaque lancement, même si le menu du jeu l'a changée.")

    def _on_resolution(self, valeur: str) -> None:
        resolutions = self.config.resolution_jeu
        if valeur:
            resolutions[self.game.id] = valeur
        else:
            resolutions.pop(self.game.id, None)
        (self._enregistrer_config or self.config.save)()
        self._maj_fiche()

    # ── écriture ──

    def regler(self, ident: str, valeur: object) -> None:
        """Écrit AUSSITÔT ; un échec remet la ligne sur ce que porte le fichier, et le dit."""
        r = self.reglages[ident]
        if valeur is None:
            return
        if r.choix and valeur not in r.choix and not rc.sur_le_curseur(r, valeur):
            return   # l'entrée « réglé à la main » : c'est déjà ce que porte le fichier
        try:
            self._valeurs.update(self._magasins[ident].ecrire_tout([(r, valeur)]))
        except (OSError, ValueError):
            log.warning("Image : %s non écrit", ident, exc_info=True)
            self._relire(r)
            self._montrer_erreur(r)
            self._maj()
            return
        self._apres_ecriture()
        self._exclure(r)
        self._maj()

    def _exclure(self, r: Reglage) -> None:
        """Allumer un réglage éteint celui qu'il exclut (MSAA ↔ ombres de contact), dans l'ini aussi."""
        autre = self.reglages.get(r.exclut)
        if autre is None or not rc.allume(r, self._valeurs.get(r.ident)) \
                or not rc.allume(autre, self._valeurs.get(autre.ident)):
            return
        try:
            self._valeurs.update(self._magasins[autre.ident].ecrire_tout([(autre, rc.eteint(autre))]))
        except (OSError, ValueError):
            log.warning("Image : %s non éteint", autre.ident, exc_info=True)
            self._montrer_erreur(autre)
            self._relire(autre)

    def _vers(self, cible: dict[str, object]) -> None:
        """Le bouton de la fiche : le réglage affiché à sa valeur Accio, ou à celle du jeu."""
        if self._actif == RESOLUTION:
            if cible is self._accio:
                self.liste_resolution.setCurrentIndex(0)
            return
        if self._actif in self._libres:
            return
        voulue = cible.get(self._actif)
        if voulue is not None:
            self.regler(self._actif, voulue)

    def choisir_prereglage(self, ident: str) -> None:
        voulues = next(v for i, _n, _t, v in self._prereglages if i == ident)
        # Un lot par magasin : chaque fichier (ou la config) lu et écrit UNE fois pour tout le préréglage.
        lots: dict[int, tuple[reglages_image.Magasin, list[tuple[Reglage, object]]]] = {}
        for cle, valeur in voulues.items():
            magasin = self._magasins[cle]
            lots.setdefault(id(magasin), (magasin, []))[1].append((self.reglages[cle], valeur))
        rate: Reglage | None = None
        for magasin, lot in lots.values():
            try:
                self._valeurs.update(magasin.ecrire_tout(lot))
            except (OSError, ValueError):
                log.warning("Image : préréglage %s non écrit", ident, exc_info=True)
                rate = rate or lot[0][0]
                self._relire_tout(r for r, _v in lot)
        if rate is not None:
            self._montrer_erreur(rate)
        else:
            self._apres_ecriture()
        self._maj()
        if self.carte_apercu.isVisibleTo(self):
            self._apercu(ident)      # le même aperçu le dit aussitôt : « Rien : déjà en place »

    # ── mise à jour de l'écran ──

    def _maj(self) -> None:
        for ident, lignes in self._lignes.items():
            if ident == RESOLUTION or ident in self._libres:
                continue
            for ligne in lignes:
                self._poser(ligne, self.reglages[ident])
        self._maj_dependances()
        self._maj_prereglage()
        self._maj_fiche()

    def _poser(self, ligne: _LigneImage, r: Reglage) -> None:
        v = self._valeurs.get(r.ident)
        c = ligne.controle
        c.blockSignals(True)
        if isinstance(c, ToggleSwitch):
            c.setChecked(bool(v))
        elif isinstance(c, (Boutons, CurseurGradue)):
            c.poser(v)
        elif isinstance(c, QComboBox):
            self._poser_liste(c, r, v)
        c.blockSignals(False)
        valeur = ligne.findChild(QLabel, "valeurCurseur")
        if valeur is not None:
            valeur.setText(_chiffre(r, v))
        retour = ligne.findChild(QPushButton, "retourAccio")
        if retour is not None:
            retour.setVisible(not rc.meme_valeur(v, self._accio.get(r.ident)))

    def _maj_dependances(self) -> None:
        """Ce qu'un réglage éteint prive d'effet se replie sous lui dans sa catégorie (audit UI reg22 :
        grisé avec sa phrase, il restait une ligne de plus à lire). Dans la recherche, où on l'a
        demandé, il reste là, grisé, et DIT lequel le prive d'effet. La valeur n'est jamais réécrite."""
        trouvees = {id(ligne) for _n, _a, ligne in (self._trouvables or {}).values()}
        for ident, lignes in self._lignes.items():
            r = self.reglages.get(ident)
            bloquant = rc.bloque_par(r, self._valeurs, self.reglages) if r is not None else None
            for ligne in lignes:
                if id(ligne) not in trouvees:
                    ligne.setVisible(bloquant is None)
                    continue
                ligne.setEnabled(bloquant is None)
                if bloquant is None:
                    ligne.haut.setGraphicsEffect(None)
                    ligne.note.hide()
                    continue
                if ligne.haut.graphicsEffect() is None:
                    effet = QGraphicsOpacityEffect(ligne.haut)
                    effet.setOpacity(0.42)
                    ligne.haut.setGraphicsEffect(effet)
                ligne.note.setText(rc.phrase_blocage(r, bloquant))
                ligne.note.show()
        # Un groupe replié dont aucune ligne n'agit (« Couleurs retravaillées » éteint) disparaît avec elles :
        # ouvert, il montrait une carte vide.
        for bouton_, carte, reglages in self._fins:
            utile = any(rc.bloque_par(r, self._valeurs, self.reglages) is None for r in reglages)
            bouton_.setVisible(utile)
            carte.setVisible(utile and bouton_.isChecked())

    def _maj_prereglage(self) -> None:
        if not self._cartes_prereglage:
            return
        courant = rc.prereglage_courant(self._prereglages, self._valeurs)
        carte = self._cartes_prereglage.get(courant)
        self.sur_mesure.setVisible(carte is None)
        if carte is not None:
            carte.setChecked(True)
            return
        # Hors des préréglages : aucune carte cochée (un groupe exclusif n'en décoche pas seul).
        self._groupe_prereglages.setExclusive(False)
        for c in self._cartes_prereglage.values():
            c.setChecked(False)
        self._groupe_prereglages.setExclusive(True)

    def _fiche_ouverte(self) -> bool:
        return self._zone_fiche.isVisibleTo(self)

    def _activer(self, ident: str, main: bool = True) -> None:
        """La fiche décrit `ident` ; `main` : la souris ou le focus y est (pas une catégorie
        qui s'ouvre, ni le premier résultat d'une recherche)."""
        self._actif = ident
        if main:
            self._sous_la_main = ident
        self._marquer()
        self._maj_fiche()

    def _quitter(self, ident: str) -> None:
        if self._sous_la_main == ident:
            self._sous_la_main = ""
            self._marquer()

    def _marquer(self) -> None:
        """Avec la fiche, la ligne qu'elle décrit ; sans elle, seulement celle sous la souris ou au
        focus : la première ligne d'une catégorie s'ouvrait marquée, et la dernière survolée le
        restait, comme une ligne choisie (audit UI f57)."""
        cible = self._actif if self._fiche_ouverte() else self._sous_la_main
        for i, lignes in self._lignes.items():
            for ligne in lignes:
                ligne.marquer(i == cible)

    def _maj_fiche(self, en_cours: object = None) -> None:
        """La fiche du réglage actif ; `en_cours` : la valeur d'un curseur pendant le geste."""
        f = self.fiche
        e = html.escape
        r = self.reglages.get(self._actif)
        f.apercu.montrer(apercus_image.apercus(self.game.id, r.ident) if r is not None else (),
                         self._nom_livree(self._actif))
        if self._actif == RESOLUTION:
            f.titre.setText(tr("Résolution"))
            f.texte.setText(typo(f"<p>{e(self._aide_resolution())}</p>"))
            place = resolution_jeu.place_pour(self.game, self.config)
            ecran = "{} × {}".format(*place) if place else tr("Remplir l'écran")
            taille = resolution_jeu.lire(self.liste_resolution.currentData() or "")
            f.valeurs.setText(self._html_valeurs("{} × {}".format(*resolution_jeu.taille_livree(self.game)), ecran,
                                                 "{} × {}".format(*taille) if taille else ecran))
            f.notes.setText("")
            f.bouton_accio.setEnabled(self.liste_resolution.currentIndex() != 0)
            f.bouton_jeu.setEnabled(False)
            return
        if (libre := self._libres.get(self._actif)) is not None:
            f.titre.setText(libre.nom)
            f.texte.setText(typo(f"<p>{e(libre.aide)}</p>"))
            f.valeurs.setText("")
            f.notes.setText("")
            f.bouton_accio.setEnabled(False)
            f.bouton_jeu.setEnabled(False)
            return
        if r is None:
            # Une recherche sans résultat : la fiche ne parle plus du réglage d'avant (v45).
            for champ in (f.titre, f.texte, f.valeurs, f.notes):
                champ.setText("")
            f.bouton_accio.setEnabled(False)
            f.bouton_jeu.setEnabled(False)
            return
        libelle, aide = rc.textes(r)
        f.titre.setText(f"{libelle} ({tr(r.technique)})" if r.technique else libelle)
        note = any(not ligne.note.isHidden() for ligne in self._lignes.get(r.ident, ()))
        f.texte.setText(typo(_html_fiche(r, aide, self.reglages, note)))
        v = self._valeurs.get(r.ident) if en_cours is None else en_cours
        jeu = self._jeu.get(r.ident)
        accio = self._accio.get(r.ident)
        f.valeurs.setText(self._html_valeurs(
            _texte(r, jeu) if jeu is not None else tr("sans équivalent"),
            _texte(r, accio) if accio is not None else tr("inconnue"), _texte(r, v)))
        f.notes.setText(typo(_html_cout(r)))
        f.bouton_accio.setEnabled(accio is not None and not rc.meme_valeur(v, accio))
        f.bouton_jeu.setEnabled(jeu is not None and not rc.meme_valeur(v, jeu))

    def _nom_livree(self, ident: str) -> str:
        """Le nom du côté livré de l'avant/après : « D'origine » quand Accio y laisse le jeu tel quel, sinon
        l'image la moins belle portait le nom d'Accio (Ludo, 2026-12-03)."""
        jeu = self._jeu.get(ident)
        return tr("D'origine") if jeu is not None and rc.meme_valeur(self._accio.get(ident), jeu) else "Accio"

    @staticmethod
    def _html_valeurs(jeu: str, accio: str, actuel: str) -> str:
        e = html.escape
        lignes = ((f'<span style="color:{ARGENT}">●</span>', tr("Jeu d'origine"), jeu),
                  (f'<span style="color:{theme_courant().accent}">◆</span>', tr("Accio par défaut"), accio),
                  ("", tr("Actuel"), actuel))
        corps = "".join(
            f'<tr><td style="color:{ENCRE_DOUCE}; padding-right:12px; white-space:nowrap">{m}&nbsp;{e(nom)}</td>'
            f'<td style="color:{theme_courant().accent_light if nom == tr("Actuel") else "#ecebf3"}">{e(val)}</td></tr>'
            for m, nom, val in lignes)
        return f"<table width='100%' cellspacing='0' cellpadding='2'>{corps}</table>"

    # ── recherche ──

    def _chercher(self, texte: str) -> None:
        """Les résultats sont bâtis UNE fois, à la première lettre, puis montrés ou cachés : chaque
        lettre jetait et rebâtissait ~240 contrôles, 0,8 s figées pour « ombres » (audit UI v21).
        La Résolution, qui n'est pas un réglage du correctif, se trouve aussi (v45) ; pendant la
        recherche, aucun onglet n'est souligné et la fiche ne parle que d'un réglage trouvé."""
        if not texte.strip():
            self._vider_resultats()
            self.montrer(self._rang)
            return
        if self._trouvables is None:
            self._batir_resultats()
        trouves = [ident for ident, (libelle, aide, _ligne) in self._trouvables.items()
                   if reglages_image.correspond(libelle, aide, texte)]
        for ident, (_libelle, _aide, ligne) in self._trouvables.items():
            ligne.setVisible(ident in trouves)
        self._compte_trouves.setText(trn(len(trouves), "{} réglage", "{} réglages").format(len(trouves)))
        self._compte_trouves.setVisible(bool(trouves))
        self._carte_trouves.setVisible(any(i in self.reglages for i in trouves))
        self._aucun.setText(tr("Aucun réglage ne parle de « {} ».").format(texte))
        self._aucun.setVisible(not trouves)
        self._groupe_onglets.setExclusive(False)
        for onglet in self._groupe_onglets.buttons():
            onglet.setChecked(False)
        self._groupe_onglets.setExclusive(True)
        self._activer(trouves[0] if trouves else "", main=False)
        self.pile.setCurrentIndex(self.pile.count() - 1)
        self._maj()

    def _batir_resultats(self) -> None:
        """Une ligne par réglage, cachée ; la Résolution et les lignes libres mènent à leur place dans
        « Écran »."""
        lay = self._lay_resultats
        self._trouvables = {}
        self._compte_trouves = petit_titre("")
        lay.addWidget(self._compte_trouves)
        ailleurs = [(li.ident, li.nom, li.aide) for li in self._libres.values()]
        if self._resolution:
            ailleurs.insert(0, (RESOLUTION, tr("Résolution"), self._aide_resolution()))
        for ident, nom, aide in ailleurs:
            vers = lien(tr("{}, dans « Écran »").format(nom))
            vers.clicked.connect(lambda _c=False, i=ident: self._vers_ecran(i))
            lay.addWidget(vers, alignment=Qt.AlignmentFlag.AlignLeft)
            self._trouvables[ident] = (nom, aide, vers)
        self._carte_trouves = QFrame()
        self._carte_trouves.setObjectName("carteImage")
        dedans = QVBoxLayout(self._carte_trouves)
        dedans.setContentsMargins(0, 6, 0, 6)
        for cat in self.categories:
            for r in cat.reglages:
                ligne = self._ligne(r)
                dedans.addWidget(ligne)
                self._trouvables[r.ident] = (*_textes_cherches(r), ligne)
        lay.addWidget(self._carte_trouves)
        self._aucun = QLabel()
        self._aucun.setFont(police(13))
        self._aucun.setStyleSheet(f"color: {ENCRE_DOUCE}; background: transparent;")
        lay.addWidget(self._aucun)
        lay.addStretch()

    def _vider_resultats(self) -> None:
        """Le champ vidé : les lignes de résultat s'en vont, et leurs doubles avec elles."""
        if self._trouvables is None:
            return
        while self._lay_resultats.count():
            item = self._lay_resultats.takeAt(0)
            w = item.widget() if item is not None else None
            if w is not None:
                for ident, lignes in self._lignes.items():
                    self._lignes[ident] = [li for li in lignes if not w.isAncestorOf(li) and li is not w]
                w.deleteLater()
        self._trouvables = None

    def _vers_ecran(self, ident: str) -> None:
        rang = next(i for i, cat in enumerate(self.categories) if cat.ident == "ecran")
        self.recherche.clear()          # vide les résultats et rouvre la catégorie d'avant…
        self.montrer(rang)              # …puis Écran, la ligne trouvée active
        controle = self.liste_resolution if ident == RESOLUTION else self._libres[ident].controle
        controle.setFocus(Qt.FocusReason.TabFocusReason)

    # ── place ──

    def eventFilter(self, objet, event) -> bool:  # noqa: N802 (Qt)
        if (objet is self.recherche and event.type() == QEvent.Type.KeyPress
                and event.key() == Qt.Key.Key_Escape and self.recherche.text()):
            self.recherche.clear()
            return True
        ident = objet.property("prereglage") if isinstance(objet, _CartePrereglage) else None
        if ident:
            if event.type() in (QEvent.Type.Enter, QEvent.Type.FocusIn):
                self._apercu(ident)
            elif event.type() in (QEvent.Type.Leave, QEvent.Type.FocusOut):
                self._apercu("")
        return super().eventFilter(objet, event)

    def _placer_fiche(self) -> None:
        """La fiche décrit un réglage : la page des préréglages n'en a pas, son aperçu en tient lieu."""
        voulue = self.width() >= _SEUIL_FICHE and self._rang != _RANG_PREREGLAGES
        if self._zone_fiche.isVisibleTo(self) != voulue:
            self._zone_fiche.setVisible(voulue)
            self._marquer()
        place = self.width() - (0 if self._tete.isHidden() else self._tete.width() + 24)
        if self._prereglages:
            self.image_prereglage.elargir(max(_LARGEUR_FICHE, min(LARGEUR_LISTE, place) - 8))
        if voulue:
            place -= self._corps.spacing() + _LISTE_AVANT_FICHE + 12
            largeur = max(_LARGEUR_FICHE, min(_LARGEUR_FICHE_MAX, place))
            if self.fiche.width() != largeur:
                self.fiche.elargir(largeur)
                self._zone_fiche.setFixedWidth(largeur + 12)

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt)
        super().resizeEvent(event)
        self._placer_fiche()

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt)
        return QSize(900, 600)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt)
        return QSize(_LARGEUR_CONTROLE + 220, 160)

