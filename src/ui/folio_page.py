"""Le folio d'un jeu, en PAGE : les emplacements à gauche, ce que dit la sauvegarde à droite.

Les cartes trouvées, les dragées et la Coupe des quatre maisons en sabliers
(les points de chaque maison sont dans la sauvegarde). Posée dans le Carnet
(`integree`, sans retour). Lecture seule : `src/core/folio.py` lit la
sauvegarde, les textes du jeu et les images des cartes (`textures_ue1.py`),
dans la copie installée. La carte choisie s'affiche dans une colonne FIXE à
droite : sous la grille, elle tombait hors de l'écran.
"""

from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QCoreApplication, QEvent, QObject, QRectF, QSize, Qt
from PyQt6.QtGui import (
    QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, qRgba,
)
from PyQt6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.core import folio, sauvegardes
from src.core.config import Config
from src.core.i18n import get_language, tr, trn
from src.ui.composants import TAILLE_MINIMALE_PAGE, bouton_retour, ENCRE, ENCRE_DOUCE, feuille_de_style, police, surtitre, survol, texte, transparent, LARGEUR_RAIL, titre_page
from src.ui.flow_layout import FlowLayout
from src.ui.fonts import cinzel
from src.ui.galerie_page import nom_court
from src.ui.reglages_widgets import _STYLE as _STYLE_RAIL
from src.ui.stats_widgets import _duree
from src.ui.theme import RAYON_CARTE, RAYON_CONTROLE, accent_qcolor, current as current_theme, themed
from src.ui.utils import zone_defilable

_VIGNETTE = 56        # hauteur de l'image d'une sauvegarde dans le rail
_MARGE_RAIL = 18      # marges latérales du rail
_MARGE_LIGNE = 12     # marges latérales d'une ligne de partie
_LARGEUR_FICHE = (236, 420)   # suit la fenêtre : 30 % de ce qui reste après le rail
_MARGE_FICHE = 24
_IMAGE_FICHE = 220        # la carte du jeu fait 256 : jamais agrandie
_COLONNES = 5             # 25 cartes : cinq rangées de cinq, au moins
_ECART_CASES = 8
# Plafonds relevés le 2026-10-14 (108 et 290 px) : en plein écran, la grille
# restait minuscule à gauche d'un grand vide (capture de Ludo, 2552 px).
_CASE_MIN, _CASE_MAX = 56, 160
# HP1 seul : au-delà de cinq colonnes, la grille en prend autant que la place
# le permet (capture de Ludo, 2026-10-16 : un tiers vide à droite), et des
# cases jusqu'à 200 px (la grande texture fait 256).
_CASE_MAX_HP1 = 200

# Les couleurs des maisons (maquette) : le haut du sablier, puis le bas.
_COULEURS = {
    folio.GRYFFONDOR: ("#e0473f", "#ae0001"),
    folio.SERPENTARD: ("#3f9a5c", "#1a472a"),
    folio.SERDAIGLE: ("#5b7bd6", "#222f5b"),
    folio.POUFSOUFFLE: ("#ecb939", "#b8860b"),
}

_STYLE = f"""
QPushButton#emplacement {{
    background: transparent; border: 1px solid rgba(255, 255, 255, 0.06); border-radius: {RAYON_CONTROLE}px;
}}
QPushButton#emplacement:hover {{ background: rgba(255, 255, 255, 0.04); }}
QPushButton#emplacement:checked {{
    background: rgba(214, 167, 44, 0.09); border-color: rgba(214, 167, 44, 0.45);
}}
QFrame#tuile, QFrame#coupe, QFrame#objet {{
    background: #0d0d1a; border: 1px solid rgba(214, 167, 44, 0.16); border-radius: {RAYON_CARTE}px;
}}
#sortAppris {{
    color: #f2e6c4; background: rgba(214, 167, 44, 0.12);
    border: none; border-radius: 15px; padding: 6px 15px;
}}
#sortAVenir {{
    color: #8c8aa5; background: transparent;
    border: 1px dashed rgba(255, 255, 255, 0.16); border-radius: 15px; padding: 5px 14px;
}}
QFrame#fiche {{
    background: #0a0a16; border: none; border-left: 1px solid rgba(214, 167, 44, 0.16);
}}
"""


def nom_maison(maison: str) -> str:
    return {folio.GRYFFONDOR: tr("Gryffondor"), folio.SERPENTARD: tr("Serpentard"),
            folio.SERDAIGLE: tr("Serdaigle"), folio.POUFSOUFFLE: tr("Poufsouffle")}[maison]


def phrase_coupe(releve: folio.Releve) -> str:
    """« Serpentard mène de 18 points », « Gryffondor mène », « À égalité »."""
    tete = releve.en_tete()
    if tete is None:
        return tr("À égalité") if releve.lu and any(releve.points.values()) else ""
    maison, ecart = tete
    if maison == folio.GRYFFONDOR:
        return tr("Gryffondor mène")
    return trn(ecart, "{} mène de {} point", "{} mène de {} points").format(nom_maison(maison), ecart)


class _Sablier(QWidget):
    """Une colonne de sable aux couleurs de la maison, haute de ses points."""

    def __init__(self, maison: str, part: float) -> None:
        super().__init__()
        self._maison = maison
        self._part = max(0.0, min(1.0, part))
        self.setFixedSize(46, 120)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        verre = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor(255, 255, 255, 30), 1))
        p.setBrush(QColor(255, 255, 255, 8))
        p.drawRoundedRect(verre, 8, 8)
        if self._part > 0:
            haut = max(4.0, (verre.height() - 6) * self._part)
            sable = QRectF(verre.x() + 3, verre.bottom() - 3 - haut, verre.width() - 6, haut)
            clair, fonce = _COULEURS[self._maison]
            degrade = QLinearGradient(sable.topLeft(), sable.bottomLeft())
            degrade.setColorAt(0.0, QColor(clair))
            degrade.setColorAt(1.0, QColor(fonce))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(degrade)
            p.drawRoundedRect(sable, 5, 5)
        p.end()


def cadre_visible(tex) -> tuple[int, int, int, int] | None:
    """(x, y, largeur, hauteur) de ce qui n'est pas transparent dans une
    texture masquée ; None si rien à rogner. Les icônes du menu de HP2 n'occupent
    que le centre de leur texture de 128 px : sans ce cadre, un blason
    s'affichait à 40 % de sa taille."""
    if not tex.masquee:
        return None
    lignes = [y for y in range(tex.hauteur)
              if tex.indices[y * tex.largeur:(y + 1) * tex.largeur].strip(b"\x00")]
    if not lignes:
        return None
    gauche, droite = tex.largeur, 0
    for y in lignes:
        ligne = tex.indices[y * tex.largeur:(y + 1) * tex.largeur]
        gauche = min(gauche, len(ligne) - len(ligne.lstrip(b"\x00")))
        droite = max(droite, len(ligne.rstrip(b"\x00")))
    return gauche, lignes[0], droite - gauche, lignes[-1] - lignes[0] + 1


def pixmap_texture(tex, cote: int, dpr: float, rogner: bool = False) -> QPixmap:
    """Une texture du jeu (256 couleurs) en pixmap de `cote` px logiques ;
    `rogner` : seulement sa partie visible (icônes du menu)."""
    image = QImage(tex.indices, tex.largeur, tex.hauteur, tex.largeur,
                   QImage.Format.Format_Indexed8)
    image.setColorTable([qRgba(r, v, b, 0 if tex.masquee and i == 0 else 255)
                         for i, (r, v, b, _a) in enumerate(tex.palette)])
    cadre = cadre_visible(tex) if rogner else None
    if cadre is not None:
        image = image.copy(*cadre)
    physique = max(1, round(cote * dpr))
    pix = QPixmap.fromImage(
        image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied).scaled(
            physique, physique, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation))
    pix.setDevicePixelRatio(dpr)
    return pix


_OPAQUE = bytes(1 if alpha > 16 else 0 for alpha in range(256))


def _cadre_opaque(pixels: bytes, largeur: int, hauteur: int, gauche: int,
                  droite: int) -> tuple[int, int, int, int] | None:
    """(x, y, largeur, hauteur) de ce qui se voit (alpha > 16) entre les colonnes `gauche` et
    `droite` ; None si rien. Les alphas passent par une table et chaque ligne par `find` (en C) :
    la liste de tous les pixels opaques prenait 12 ms par image de 256 px, dans le fil de l'interface."""
    masque = pixels[3::4].translate(_OPAQUE)
    lignes = [(y, masque[y * largeur + gauche:y * largeur + droite]) for y in range(hauteur)]
    pleines = [(y, ligne) for y, ligne in lignes if 1 in ligne]
    if not pleines:
        return None
    debut = min(ligne.find(1) for _y, ligne in pleines)
    fin = max(ligne.rfind(1) for _y, ligne in pleines)
    return gauche + debut, pleines[0][0], fin - debut + 1, pleines[-1][0] - pleines[0][0] + 1


def image_bgra(image: tuple[int, int, bytes] | None, cote: int, dpr: float,
               rogner: bool = False, colonnes: tuple[float, float] = (0.0, 1.0)) -> QPixmap | None:
    """Une image du jeu en B V R A (HP3 à HP6) à `cote` px logiques, ou None.
    `colonnes` : la bande verticale gardée (les objets de la pensine de HP4 ont
    une volute de chaque côté) ; `rogner` : puis seulement sa partie visible."""
    if image is None:
        return None
    largeur, hauteur, pixels = image
    brute = QImage(pixels, largeur, hauteur, largeur * 4, QImage.Format.Format_ARGB32)
    gauche, droite = round(largeur * colonnes[0]), round(largeur * colonnes[1])
    x, y, w, h = gauche, 0, max(1, droite - gauche), hauteur
    if rogner:
        x, y, w, h = _cadre_opaque(pixels, largeur, hauteur, gauche, droite) or (x, y, w, h)
    physique = max(1, round(cote * dpr))
    pix = QPixmap.fromImage(brute.copy(x, y, w, h).scaled(
        physique, physique, Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation))
    pix.setDevicePixelRatio(dpr)
    return pix


class _Jauge(QWidget):
    """Une part sur un total, en or sur un rail discret."""

    def __init__(self, part: float) -> None:
        super().__init__()
        self.setFixedHeight(5)
        self._part = max(0.0, min(1.0, part))

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 30))
        p.drawRoundedRect(self.rect().toRectF(), 2.5, 2.5)
        if self._part > 0:
            plein = self.rect().toRectF()
            plein.setWidth(max(5.0, plein.width() * self._part))
            p.setBrush(accent_qcolor())
            p.drawRoundedRect(plein, 2.5, 2.5)
        p.end()


_ICONE_TUILE = 44


def _tuile(chiffre: str, libelle: str, part: float | None = None,
           icone: QPixmap | None = None) -> QFrame:
    """Le chiffre en or, son libellé, et sa jauge s'il a un total ; à droite,
    l'icône du jeu (dragées, cartes, écussons…), dans une place de même largeur
    pour toutes : les chiffres d'une rangée restent alignés."""
    tuile = QFrame()
    tuile.setObjectName("tuile")
    # Pas de largeur minimale imposée : elle passait sous celle du chiffre, et
    # « 6 / 80 » de HP3 se coupait à droite (capture de Ludo, 2026-10-17).
    h = QHBoxLayout(tuile)
    h.setContentsMargins(18, 14, 14, 14)
    h.setSpacing(10)
    v = QVBoxLayout()
    v.setSpacing(4)
    h.addLayout(v, stretch=1)
    if icone is not None:
        image = QLabel()
        transparent(image)
        image.setPixmap(icone)
        image.setFixedWidth(_ICONE_TUILE)
        image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h.addWidget(image, alignment=Qt.AlignmentFlag.AlignTop)
    # Tout en HAUT de la tuile, la hauteur en trop sous la jauge : les chiffres d'une rangée
    # restent sur une ligne même quand un libellé passe à cinq lignes (audit UI f26).
    nombre = texte(chiffre, 26, current_theme().accent_light)
    nombre.setFont(police(26, gras=True))
    v.addWidget(nombre, alignment=Qt.AlignmentFlag.AlignTop)
    v.addWidget(texte(libelle, 13, ENCRE_DOUCE, retour=True))
    if part is not None:
        v.addSpacing(4)
        v.addWidget(_Jauge(part))
    v.addStretch()
    return tuile


class Rangee(QWidget):
    """Les tuiles d'une page, de même largeur : sur une ligne quand elles y
    tiennent, sinon sur autant de lignes qu'il faut (4 tuiles → 2 × 2)."""

    def __init__(self, *tuiles: QFrame) -> None:
        super().__init__()
        transparent(self, "rangee")
        self._tuiles = tuiles
        self._grille = QGridLayout(self)
        self._grille.setContentsMargins(0, 0, 0, 0)
        self._grille.setSpacing(12)
        self._colonnes = 0
        self._placer(len(tuiles))

    def _placer(self, colonnes: int) -> None:
        colonnes = max(1, min(len(self._tuiles), colonnes))
        if colonnes == self._colonnes:
            return
        self._colonnes = colonnes
        for t in self._tuiles:
            self._grille.removeWidget(t)
        for c in range(self._grille.columnCount()):
            self._grille.setColumnStretch(c, 0)
        for i, t in enumerate(self._tuiles):
            self._grille.addWidget(t, i // colonnes, i % colonnes)
        for c in range(colonnes):
            self._grille.setColumnStretch(c, 1)

    def _colonnes_pour(self, largeur: int) -> int:
        tuile = max((t.minimumSizeHint().width() for t in self._tuiles), default=0)
        tiennent = max(1, (largeur + 12) // (tuile + 12))
        if tiennent >= len(self._tuiles):
            return len(self._tuiles)
        lignes = -(-len(self._tuiles) // tiennent)
        return -(-len(self._tuiles) // lignes)       # des lignes équilibrées

    def minimumSizeHint(self) -> QSize:
        # UNE tuile : la page peut se rétrécir, les tuiles passeront à la ligne.
        tuile = max((t.minimumSizeHint().width() for t in self._tuiles), default=0)
        return QSize(tuile, super().minimumSizeHint().height())

    def resizeEvent(self, event) -> None:
        self._placer(self._colonnes_pour(event.size().width()))
        super().resizeEvent(event)


def en_tete(titre: str, icone: QPixmap | None = None, compte: str = "") -> QHBoxLayout:
    """Le titre d'une section : son icône du jeu s'il y en a une, le surtitre,
    et à droite un compte (« 4 / 15 »)."""
    ligne = QHBoxLayout()
    ligne.setSpacing(8)
    if icone is not None:
        image = QLabel()
        transparent(image)
        image.setPixmap(icone)
        ligne.addWidget(image, alignment=Qt.AlignmentFlag.AlignTop)
    # Le titre passe à la ligne : sur une seule, deux séries côte à côte de
    # HP3 imposaient 729 px à une zone qui en avait 680 (2026-10-17).
    nom = surtitre(titre)
    nom.setWordWrap(True)
    ligne.addWidget(nom, stretch=1)
    if compte:
        ligne.addWidget(texte(compte, 12, ENCRE_DOUCE), alignment=Qt.AlignmentFlag.AlignTop)
    return ligne


class _EntreeClique(QObject):
    """Entrée clique la case, comme Espace (règle 15) : au Relevé, c'était l'inverse (f25)."""

    def eventFilter(self, objet, event) -> bool:  # noqa: N802 (Qt)
        if (event.type() == QEvent.Type.KeyPress and isinstance(objet, QPushButton)
                and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)):
            objet.click()
            return True
        return False


_entree_clique: _EntreeClique | None = None


def entree_clique(case: QPushButton) -> None:
    global _entree_clique
    if _entree_clique is None:
        _entree_clique = _EntreeClique()
    case.installEventFilter(_entree_clique)


def case_de_folio(case: QPushButton) -> None:
    """Une case cochable du folio : survolée, elle se repeint ; Entrée la choisit."""
    case.setCheckable(True)
    case.setAutoDefault(False)
    entree_clique(case)
    case.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
    case.setCursor(Qt.CursorShape.PointingHandCursor)


class _CarteSorcier(QPushButton):
    """Une case du folio : la carte trouvée telle que le jeu la dessine, son
    numéro si le jeu n'est plus installé, des pointillés si elle reste à trouver."""

    def __init__(self, numero: int, carte: folio.Carte | None, trouvee: bool,
                 vignette=None) -> None:
        super().__init__()
        self.numero = numero
        self.trouvee = trouvee
        self.vignette = vignette if trouvee else None   # textures_ue1.TexturePaletee, ou B V R A (Quidditch)
        self._pix: QPixmap | None = None
        case_de_folio(self)
        self.setFixedSize(_CASE_MIN, _CASE_MIN)
        nom = carte.nom if carte else tr("Carte {}").format(numero)
        self.setAccessibleName(nom if trouvee else tr("Carte pas encore trouvée"))

    def resizeEvent(self, event) -> None:
        self._pix = None
        super().resizeEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cadre = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        choisie = self.isChecked()
        # Les cases suivent la maison, comme le reste de la page (audit UI col18) :
        # l'or et le brun fixes restaient sur un thème Serpentard.
        vive = QColor(themed("#e8c547"))
        if self.trouvee:
            p.setBrush(accent_qcolor(46 if choisie else 22))
            p.setPen(QPen(vive if choisie else accent_qcolor(90), 2 if choisie else 1))
        else:
            p.setBrush(Qt.BrushStyle.NoBrush)
            stylo = QPen(vive if choisie else QColor(255, 255, 255, 46),
                         2 if choisie else 1)
            stylo.setStyle(Qt.PenStyle.DashLine)
            p.setPen(stylo)
        p.drawRoundedRect(cadre, 6, 6)
        if self.vignette is not None:
            if self._pix is None:
                lire = image_bgra if isinstance(self.vignette, tuple) else pixmap_texture
                self._pix = lire(self.vignette, self.width() - 6, self.devicePixelRatioF())
            p.drawPixmap(3, 3, self._pix)
        elif self.trouvee:
            p.setPen(QColor("#f2e6c4") if choisie else QColor("#d9cfae"))
            p.setFont(cinzel(10, bold=True))
            p.drawText(cadre, Qt.AlignmentFlag.AlignCenter, str(self.numero))
        survol(p, self, 6)
        p.end()


def nom_emplacement(releve) -> str:
    """« Sauvegarde rapide » ou « Emplacement 2 » (HP1, HP3)."""
    return (tr("Sauvegarde rapide") if releve.rapide
            else tr("Emplacement {}").format(releve.emplacement))


def vignette_sauvegarde(image: Path | QImage | None, dpr: float) -> QPixmap | None:
    """L'image d'une sauvegarde (BMP du jeu, ou image déjà décodée) à
    `_VIGNETTE` px de haut, coins arrondis ; None sans image lisible."""
    if image is None:
        return None
    source = image if isinstance(image, QImage) else QImage(str(image))
    if source.isNull():
        return None
    haut = round(_VIGNETTE * dpr)
    large = max(1, round(haut * source.width() / max(1, source.height())))
    pix = QPixmap(large, haut)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    chemin = QPainterPath()
    chemin.addRoundedRect(QRectF(0, 0, large, haut), 5 * dpr, 5 * dpr)
    p.setClipPath(chemin)
    p.drawImage(QRectF(0, 0, large, haut), source)
    p.end()
    pix.setDevicePixelRatio(dpr)
    return pix


class _LigneEmplacement(QPushButton):
    def __init__(self, nom: str, quand: datetime | None, lieu: str, plus_avance: bool,
                 vignette: QPixmap | None = None, temps: str = "") -> None:
        super().__init__()
        self.setObjectName("emplacement")
        self.setCheckable(True)
        self.setAutoDefault(False)
        entree_clique(self)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        # L'image de la sauvegarde à gauche (HP1 : celle du menu de chargement
        # du jeu ; HP2 : la capture prise en sauvegardant). Le rail devient
        # coloré, et l'endroit se reconnaît avant de lire son nom.
        dehors = QHBoxLayout(self)
        dehors.setContentsMargins(_MARGE_LIGNE, 9, _MARGE_LIGNE, 9)
        dehors.setSpacing(10)
        place_image = 0
        if vignette is not None:
            image = QLabel()
            image.setPixmap(vignette)
            image.setFixedSize(vignette.deviceIndependentSize().toSize())
            transparent(image)
            dehors.addWidget(image, alignment=Qt.AlignmentFlag.AlignTop)
            place_image = image.width() + dehors.spacing()
        v = QVBoxLayout()
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(3)
        dehors.addLayout(v, stretch=1)
        haut = QHBoxLayout()
        haut.setSpacing(8)
        titre = texte(nom, 15, ENCRE)
        titre.setFont(police(15, gras=True))
        titre.setMinimumWidth(titre.sizeHint().width())
        haut.addWidget(titre)
        haut.addStretch()
        v.addLayout(haut)
        date_texte = ""
        if quand is not None:
            from src.ui.versions_dialog import date_longue
            date_texte = date_longue(quand.strftime("%Y-%m-%d"))
            # TOUJOURS sous le titre : « Partie » de HP7 la prenait à côté, et
            # son rail ne ressemblait pas à celui des autres jeux (Ludo,
            # 2026-10-27) ; avec une vignette, une ligne sur trois montait déjà
            # à côté selon la longueur de la date (HP5, 2026-10-24).
            v.addWidget(texte(date_texte, 12, ENCRE_DOUCE))
        if lieu:
            v.addWidget(texte(lieu, 13, "#c9c7da", retour=place_image > 0))
        if plus_avance:
            v.addWidget(texte(tr("La plus avancée"), 12, current_theme().accent_light))
        # Le temps passé sur cette sauvegarde (il vivait dans le Relevé, 2026-10-24).
        temps_jeu = tr("{} de jeu").format(temps) if temps else ""
        if temps_jeu:
            v.addWidget(texte(temps_jeu, 12, ENCRE_DOUCE))
        etats = [nom, date_texte, lieu,
                 tr("La plus avancée") if plus_avance else "", temps_jeu]
        self.setAccessibleName(", ".join(e for e in etats if e))
        for enfant in self.findChildren(QLabel):
            enfant.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        # La hauteur de son CONTENU : un QPushButton ne la tire pas de son layout.
        self.setMinimumHeight(dehors.sizeHint().height())


def colonnes_hp1(dispo: int) -> int:
    """Le nombre de colonnes des 25 cartes de HP1 pour `dispo` px : le moins
    possible sans dépasser 200 px par case, cinq au minimum, et des rangées
    équilibrées (7 colonnes : 7-7-7-4, plutôt que 8 : 8-8-8-1)."""
    n = folio.CARTES_HP1
    voulu = max(_COLONNES, -(-(dispo + _ECART_CASES) // (_CASE_MAX_HP1 + _ECART_CASES)))
    rangees = -(-n // min(voulu, n))
    return max(_COLONNES, -(-n // rangees))


class FolioPage(QDialog):
    """Ce que les sauvegardes de HP1 disent de la partie.

    Les autres jeux (`ui/folio_jeux.py`) en héritent le rail des parties et
    la mise en page, et remplacent `_charger`, `_entree` et `_construire`."""

    _colonnes = _COLONNES
    _case_min = _CASE_MIN
    # Posée par `page_folio` : le son coupé du launcher (cartes de HP4).
    config: Config | None = None
    _case_max = _CASE_MAX

    def __init__(self, game, install_path: Path, parent: QWidget | None = None,
                 integree: bool = False) -> None:
        super().__init__(parent)
        # Intégrée (Carnet), widget avant d'avoir un enfant (`QDialog` impose `Dialog` à sa
        # naissance) : `setWindowFlags` après coup (`CarnetPage._poser`) la rattachait toute
        # bâtie, et chacun de ses widgets repassait son style (règle 143).
        if integree:
            self.setWindowFlags(Qt.WindowType.Widget)
        self.setObjectName("folio")
        self.game = game
        # Dans le Carnet (`carnet_page.py`), qui porte le retour et le choix du jeu.
        self._integree = integree
        self.setWindowTitle(tr("Folio"))
        self.setMinimumSize(*TAILLE_MINIMALE_PAGE)
        self.setStyleSheet(themed(_STYLE_RAIL + _STYLE) + feuille_de_style())
        self._system = install_path / Path(game.executable).parent
        self._cases: list[_CarteSorcier] = []
        self._grille_hp1: QGridLayout | None = None
        self._colonnes_hp1 = 0
        self._plus = None
        self.releves: list = []
        self._blasons: dict = {}      # maison → texture du jeu (`_charger`)
        # Les icônes du jeu, décodées une fois pour la page : elles sont les mêmes d'une partie à
        # l'autre, et les relire refaisait le tour du dossier Textures à chaque changement.
        self._icones_lues: dict[tuple, QPixmap | None] = {}
        self._charger()
        # Ce que le launcher a relevé de chaque fichier (temps de jeu) : la ligne
        # du rail le dit, les succès s'en servent.
        self._vues = {v.fichier: v for v in sauvegardes.vues(game.id, game.sauvegardes)}
        self._racine = sauvegardes.dossier(game.sauvegardes)
        self.releve = None
        self._lignes: dict[int, _LigneEmplacement] = {}

        racine = QHBoxLayout(self)
        racine.setContentsMargins(0, 0, 0, 0)
        racine.setSpacing(0)
        racine.addWidget(self._rail())
        self._hote = QVBoxLayout()
        self._hote.setContentsMargins(0, 0, 0, 0)
        corps = QWidget()
        corps.setLayout(self._hote)
        racine.addWidget(corps, stretch=1)
        self._corps: QWidget | None = None
        # id(partie) → (partie, sa page, son état) : chaque partie vue garde sa page.
        self._pages: dict[int, tuple[object, QWidget, dict[str, object]]] = {}
        depart = self._depart()
        if depart is not None:
            self.choisir(depart.emplacement)
        else:
            self._afficher(None)

    def arreter(self) -> None:
        """Ce que la page fait tourner s'arrête (HP4 décode sur un fil). Appelé
        par le Carnet quand il remplace ou ferme la page sans passer par `done`."""

    def _charger(self) -> None:
        self.releves = folio.emplacements_hp1(sauvegardes.fichiers(self.game.sauvegardes))
        self.cartes, self._titres = folio.textes_hp1(
            folio.fichier_textes(self._system, get_language()))
        self._paquet = folio.paquet_menu(self._system) if self._system.is_dir() else None
        self._plus = folio.le_plus_avance(self.releves)
        self._blasons = {m: folio.image_menu_hp1(self._paquet, nom)
                         for m, nom in folio.BLASONS_HP1.items()}

    def _depart(self):
        """La partie montrée à l'ouverture."""
        return folio.la_derniere_jouee(self.releves)

    def _entree(self, releve) -> tuple[str, datetime | None, str]:
        """Ce que le rail montre d'une partie : nom, date, lieu."""
        return nom_emplacement(releve), releve.modifie, folio.lieu(self._titres, releve.niveau)

    def _image(self, releve) -> Path | QImage | None:
        """L'image de la partie dans le rail ; None : la ligne n'en a pas. Les
        pages des autres jeux héritent de celle-ci : seul HP1 a ces images."""
        if self.game.id != "hp1":
            return None
        return folio.image_sauvegarde_hp1(self._system, releve.chemin)

    # ── Rail ──

    def _rail(self) -> QFrame:
        rail = QFrame()
        rail.setObjectName("rail")
        rail.setFixedWidth(LARGEUR_RAIL)
        lay = QVBoxLayout(rail)
        lay.setContentsMargins(_MARGE_RAIL, 22, _MARGE_RAIL, 20)
        lay.setSpacing(6)
        if not self._integree:
            retour = bouton_retour(tr("Bibliothèque"), self.accept)
            lay.addWidget(retour, alignment=Qt.AlignmentFlag.AlignLeft)
            lay.addSpacing(16)
            # Seul : dans le Carnet, la rubrique cochée en haut le dit déjà (car8).
            lay.addWidget(surtitre(tr("Folio")))
        nom = QLabel(nom_court(self.game.name))
        nom.setTextFormat(Qt.TextFormat.PlainText)   # le nom vient du CATALOGUE
        nom.setWordWrap(True)
        nom.setFont(cinzel(13, bold=True))
        nom.setStyleSheet(f"color: {ENCRE}; background: transparent;")
        lay.addWidget(nom)
        lay.addSpacing(16)
        if self.releves:
            lay.addWidget(surtitre(tr("Votre partie")))
            lay.addSpacing(4)
        self._groupe = QButtonGroup(self)
        self._groupe.setExclusive(True)
        # Les emplacements défilent : empilés à même le rail, ils s'imprimaient les
        # uns sur les autres quand la hauteur manquait (HP1 et ses 4 sauvegardes à
        # 980×660 ; 7 sauvegardes dès 1280×800 — audit du 2026-11-13).
        liste = QWidget()
        pile = QVBoxLayout(liste)
        pile.setContentsMargins(0, 0, 0, 0)
        pile.setSpacing(6)
        for r in self.releves:
            ligne = _LigneEmplacement(*self._entree(r), r is self._plus,
                                      vignette_sauvegarde(self._image(r), self.devicePixelRatioF()),
                                      self._temps(r))
            ligne.toggled.connect(lambda oui, rel=r: oui and self._afficher(rel))
            self._groupe.addButton(ligne)
            self._lignes[r.emplacement] = ligne
            pile.addWidget(ligne)
        pile.addStretch()
        lay.addWidget(zone_defilable(liste), stretch=1)
        return rail

    def choisir(self, emplacement: int) -> None:
        ligne = self._lignes.get(emplacement)
        if ligne is not None:
            ligne.setChecked(True)

    # ── Corps ──

    # Ce que `_construire` pose sur la page et qui n'appartient qu'à UNE partie : rendu à
    # la page gardée quand on y revient. Une sous-classe ajoute les siens.
    _ETAT_DE_PAGE: tuple[str, ...] = (
        "_zone", "_cases", "_grille_hp1", "_colonnes_hp1", "_groupe_cartes", "carte_montree",
        "_fiche", "_fiche_image", "_fiche_nom", "_fiche_dates", "_fiche_texte", "phrase_coupe")
    _PASSES_DE_MISE_EN_PAGE = 4

    def _afficher(self, releve: folio.Releve | None) -> None:
        """La page d'une partie, bâtie UNE fois puis gardée (Ludo, 2026-11-13 : « pourquoi tout
        se redessine au lieu de garder ce qui est commun aux deux ? »).

        Revenir sur une partie déjà vue la remontre telle quelle : la détruire puis la rebâtir
        figeait la fenêtre 0,4 à 0,75 s sur HP4, et redécodait toutes ses cartes. Une partie
        nouvelle se bâtit pendant que l'ancienne reste à l'écran, et rien ne se peint avant
        qu'elle soit mise en page : cases à leur taille, hauteur de défilement et carte choisie
        reprises de la partie quittée, pour comparer deux sauvegardes au même endroit.
        """
        ancienne = self._corps
        if ancienne is None:                 # première page : rien à l'écran à préserver
            self.releve = releve
            self._corps = self._batir(releve)
            self._corps.show()
            self._pages[id(releve)] = (releve, self._corps, self._etat())
            return
        zone = getattr(self, "_zone", None)
        defilement = zone.verticalScrollBar().value() if zone is not None else 0
        carte = self._cle_carte()
        self._pages[id(self.releve)] = (self.releve, ancienne, self._etat())
        self._quitter_la_page()
        self.releve = releve
        self.setUpdatesEnabled(False)
        try:
            gardee = self._pages.get(id(releve))
            if gardee is not None:
                self._corps = gardee[1]
                for nom, valeur in gardee[2].items():
                    setattr(self, nom, valeur)
            else:
                self._corps = self._batir(releve)
                self._pages[id(releve)] = (releve, self._corps, self._etat())
            ancienne.hide()
            self._corps.show()
            self._revenir_sur_la_page()
            if carte is not None:
                self._reprendre_carte(carte)
            self._mettre_en_page()
            zone = getattr(self, "_zone", None)
            if zone is not None:
                zone.verticalScrollBar().setValue(defilement)
        finally:
            self.setUpdatesEnabled(True)

    def _batir(self, releve: folio.Releve | None) -> QWidget:
        """La page d'une partie, dans l'hôte, filtres globaux suspendus. Une page bâtie par `_page`
        y est déjà, posée vide puis remplie (règle 143) ; les autres s'y posent ici."""
        from src.ui import filtres_globaux
        with filtres_globaux.suspendus():
            corps = self._construire(releve)
            if self._hote.indexOf(corps) < 0:
                self._hote.addWidget(corps)
        return corps

    def _etat(self) -> dict[str, object]:
        return {nom: getattr(self, nom) for nom in self._ETAT_DE_PAGE if hasattr(self, nom)}

    def _mettre_en_page(self) -> None:
        """Finit la mise en page AVANT la première peinture. La taille des cases suit la largeur
        du viewport, connue à son redimensionnement, qui redemande une passe : rendre la main à
        la boucle d'événements montrait une image aux cases serrées, puis la page sautait de
        35 px (HP2) à 108 px (HP3)."""
        zone = getattr(self, "_zone", None)
        avant = None
        for _ in range(self._PASSES_DE_MISE_EN_PAGE):
            QCoreApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
            maintenant = zone.verticalScrollBar().maximum() if zone is not None else None
            if maintenant == avant:
                break
            avant = maintenant

    def _cle_carte(self) -> object:
        """Ce qui désigne la carte montrée, d'une partie à l'autre (HP1 à HP3 : son numéro)."""
        return getattr(self, "carte_montree", None) if self._cases else None

    def _reprendre_carte(self, cle: object) -> None:
        meme = next((c for c in self._cases if getattr(c, "numero", None) == cle), None)
        if meme is not None:
            meme.setChecked(True)

    def _quitter_la_page(self) -> None:
        """La page montrée va être cachée (HP4 : le son de sa carte se tait)."""

    def _revenir_sur_la_page(self) -> None:
        """La page montrée vient de l'être, peut-être gardée d'avant un redimensionnement."""
        if self._cases and self._fiche.width() != self._largeur_fiche():
            self._fiche.setFixedWidth(self._largeur_fiche())
            self._montrer_carte(self.carte_montree)

    # ── Temps (venu du Relevé, 2026-10-24). Les succès, venus avec lui, sont
    # partis le 2026-10-27 : la rubrique Défis du Carnet les montre (Ludo). ──

    def _chemin(self, releve) -> Path | None:
        """Le fichier de la sauvegarde lue ; None quand un fichier porte
        plusieurs parties (HP4, HP5) : son temps n'est pas celui d'UNE partie."""
        return releve.chemin

    def _temps(self, releve) -> str:
        chemin = self._chemin(releve)
        if chemin is None or self._racine is None:
            return ""
        try:
            vue = self._vues.get(chemin.relative_to(self._racine).as_posix())
        except ValueError:
            return ""
        return _duree(vue.temps) if vue is not None and vue.temps else ""

    def _message_debut(self) -> str:
        """La page d'une partie qu'on ne sait pas encore lire (une sous-classe dit le sien)."""
        return tr("Partie tout juste commencée : pas encore de carte ni de points.")

    def _construire(self, releve: folio.Releve | None) -> QWidget:
        corps = QWidget()
        h = QHBoxLayout(corps)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        page = QWidget()
        transparent(page, "pageFolio")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(36, 30, 36, 28)
        lay.setSpacing(0)
        self._zone = zone_defilable(page)
        # La largeur utile est celle du VIEWPORT, connue après la mise en page
        # de la zone, pas au redimensionnement de la page (cases trop petites).
        self._zone.viewport().installEventFilter(self)
        h.addWidget(self._zone, stretch=1)
        self._cases = []
        self._grille_hp1 = None

        if releve is None or not releve.lu:
            message = (tr("Aucune sauvegarde trouvée pour ce jeu.") if releve is None else
                       self._message_debut())
            # Dans le Carnet, le message seul : le titre « FOLIO » répétait la rubrique cochée et
            # le surtitre du rail, trois fois le même mot sur 100 px (audit UI f28).
            if not self._integree:
                lay.addWidget(titre_page(tr("Folio")))
                lay.addSpacing(12)
            lay.addWidget(texte(message, 16, "#c9c7da", retour=True))
            lay.addStretch()
            return corps

        # Tout dans UNE colonne : à 980 px, rail, coupe et fiche côte à côte ne
        # laissaient que 380 px aux sabliers et aux cartes.
        lay.addWidget(Rangee(
            _tuile(f"{len(releve.cartes)} / {folio.CARTES_HP1}", tr("Cartes trouvées"),
                   len(releve.cartes) / folio.CARTES_HP1, self._icone("cartes")),
            _tuile(str(releve.dragees), tr("Dragées surprises"), None, self._icone("dragees"))))
        lay.addSpacing(12)
        lay.addWidget(self._coupe(releve))
        lay.addSpacing(26)
        sorts = folio.sorts_hp1(releve.niveau)
        if sorts is not None:
            lay.addWidget(surtitre(tr("Sorts appris")))
            lay.addSpacing(10)
            ligne = FlowLayout(spacing=8)
            for nom, appris in sorts:
                pastille = QLabel(nom)    # nom latin du sort : le même dans toutes les langues
                pastille.setObjectName("sortAppris" if appris else "sortAVenir")
                pastille.setFont(police(14, gras=appris))
                pastille.setAccessibleName(nom + (", " + tr("appris") if appris
                                                  else ", " + tr("pas encore appris")))
                ligne.addWidget(pastille)
            lay.addLayout(ligne)
            lay.addSpacing(26)

        # L'un SOUS l'autre : côte à côte, ils imposaient 470 px à la colonne
        # et la faisaient déborder sous la fiche de la carte à 980 px.
        lay.addWidget(surtitre(tr("Cartes des sorcières et sorciers célèbres")))
        lay.addSpacing(4)
        lay.addWidget(texte(tr("Pointillés : pas encore trouvée"), 12, ENCRE_DOUCE))
        lay.addSpacing(12)
        grille = QGridLayout()
        grille.setHorizontalSpacing(_ECART_CASES)
        grille.setVerticalSpacing(_ECART_CASES)
        self._grille_hp1 = grille
        self._groupe_cartes = QButtonGroup(corps)
        self._groupe_cartes.setExclusive(True)
        for numero in range(1, folio.CARTES_HP1 + 1):
            trouvee = numero in releve.cartes
            vignette = folio.image_carte_hp1(self._paquet, numero) if trouvee else None
            case = _CarteSorcier(numero, self.cartes.get(numero), trouvee, vignette)
            case.toggled.connect(lambda oui, n=numero: oui and self._montrer_carte(n))
            self._groupe_cartes.addButton(case)
            self._cases.append(case)
        self._colonnes_hp1 = 0
        lay.addLayout(grille)
        lay.addStretch()
        h.addWidget(self._colonne_fiche())
        premiere = min(releve.cartes) if releve.cartes else 1
        self._cases[premiere - 1].setChecked(True)
        self._ajuster_cases()
        return corps

    def _colonne_fiche(self) -> QFrame:
        """La carte choisie, toujours visible à droite de la grille."""
        self._fiche = QFrame()
        self._fiche.setObjectName("fiche")
        self._fiche.setFixedWidth(self._largeur_fiche())
        contenu = QWidget()
        transparent(contenu, "contenuFiche")
        f = QVBoxLayout(contenu)
        f.setContentsMargins(_MARGE_FICHE, 30, _MARGE_FICHE, 24)
        f.setSpacing(6)
        self._fiche_image = QLabel()
        self._fiche_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        transparent(self._fiche_image)
        f.addWidget(self._fiche_image)
        f.addSpacing(10)
        self._fiche_nom = texte("", 18, ENCRE, retour=True)
        self._fiche_nom.setFont(cinzel(13, bold=True))
        self._fiche_dates = texte("", 13, current_theme().accent_light, retour=True)
        self._fiche_texte = texte("", 14, "#c9c7da", retour=True)
        f.addWidget(self._fiche_nom)
        f.addWidget(self._fiche_dates)
        f.addSpacing(8)
        f.addWidget(self._fiche_texte)
        f.addStretch()
        v = QVBoxLayout(self._fiche)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(zone_defilable(contenu))
        return self._fiche

    def _largeur_fiche(self) -> int:
        mini, maxi = _LARGEUR_FICHE
        return max(mini, min(maxi, int((self.width() - LARGEUR_RAIL) * 0.3)))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._revenir_sur_la_page()

    def eventFilter(self, objet, event) -> bool:
        if event.type() == QEvent.Type.Resize and self._cases and objet is self._zone.viewport():
            self._ajuster_cases()
        return super().eventFilter(objet, event)

    def _ajuster_cases(self) -> None:
        """Les cases suivent la place : cinq par rangée, entre 56 et 160 px
        (la grande texture, 256 px : la petite serait floue à cette taille)."""
        if not self._cases:
            return
        marges = self._zone.widget().layout().contentsMargins()
        dispo = self._zone.viewport().width() - marges.left() - marges.right()
        colonnes, plafond = self._colonnes, self._case_max
        if self._grille_hp1 is not None:
            colonnes, plafond = colonnes_hp1(dispo), _CASE_MAX_HP1
            self._placer_hp1(colonnes)
        cote = (dispo - (colonnes - 1) * _ECART_CASES) // colonnes
        cote = max(self._case_min, min(plafond, cote))
        for case in self._cases:
            if case.width() != cote:
                case.setFixedSize(cote, cote)

    def _placer_hp1(self, colonnes: int) -> None:
        if colonnes == self._colonnes_hp1 or self._grille_hp1 is None:
            return
        self._colonnes_hp1 = colonnes
        grille = self._grille_hp1
        for case in self._cases:
            grille.removeWidget(case)
        for k, case in enumerate(self._cases):
            grille.addWidget(case, k // colonnes, k % colonnes)
        for c in range(grille.columnCount()):
            grille.setColumnStretch(c, 1 if c == colonnes else 0)

    def _icone_gardee(self, cle: tuple, lire) -> QPixmap | None:
        """`lire()` une fois par page pour cette clé (voir `_icones_lues`)."""
        if cle not in self._icones_lues:
            self._icones_lues[cle] = lire()
        return self._icones_lues[cle]

    def _icone(self, cle: str) -> QPixmap | None:
        """Une icône des tuiles (`folio.ICONES_HP1`), rognée à sa partie visible."""
        def lire() -> QPixmap | None:
            tex = folio.image_menu_hp1(self._paquet, folio.ICONES_HP1[cle])
            return (pixmap_texture(tex, 40, self.devicePixelRatioF(), rogner=True)
                    if tex is not None else None)
        return self._icone_gardee((cle,), lire)

    def _coupe(self, releve: folio.Releve) -> QFrame:
        coupe = QFrame()
        coupe.setObjectName("coupe")
        v = QVBoxLayout(coupe)
        v.setContentsMargins(20, 14, 20, 16)
        v.setSpacing(12)
        # La phrase SOUS le titre : côte à côte, ils faisaient déborder la colonne à 980 px.
        entete = QVBoxLayout()
        entete.setSpacing(4)
        entete.addWidget(surtitre(tr("La Coupe des quatre maisons")))
        self.phrase_coupe = texte(phrase_coupe(releve), 13, current_theme().accent_light)
        entete.addWidget(self.phrase_coupe)
        v.addLayout(entete)
        rangee = QHBoxLayout()
        rangee.setSpacing(10)
        plus_haut = max(1, *releve.points.values())
        tete = releve.en_tete()
        for maison in folio.MAISONS:
            points = releve.points.get(maison, 0)
            col = QVBoxLayout()
            col.setSpacing(6)
            blason = self._blasons.get(maison)
            if blason is not None:
                # Le blason du jeu au-dessus du sable (HPMenu.u, HP2_Menu.utx).
                image = QLabel()
                transparent(image)
                image.setPixmap(pixmap_texture(blason, 44, self.devicePixelRatioF(), rogner=True))
                col.addWidget(image, alignment=Qt.AlignmentFlag.AlignHCenter)
            chiffre = texte(str(points), 15, ENCRE)
            chiffre.setFont(police(15, gras=True))
            col.addWidget(chiffre, alignment=Qt.AlignmentFlag.AlignHCenter)
            col.addWidget(_Sablier(maison, points / plus_haut), alignment=Qt.AlignmentFlag.AlignHCenter)
            col.addWidget(texte(nom_maison(maison), 13, "#dcdaea"), alignment=Qt.AlignmentFlag.AlignHCenter)
            note = (tr("En tête") if tete and tete[0] == maison
                    else tr("Votre maison") if maison == folio.GRYFFONDOR else "")
            etiquette = texte(note, 11, current_theme().accent_light if note == tr("En tête")
                              else ENCRE_DOUCE)
            etiquette.setMinimumHeight(16)
            col.addWidget(etiquette, alignment=Qt.AlignmentFlag.AlignHCenter)
            rangee.addLayout(col, stretch=1)
        v.addLayout(rangee)
        coupe.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        return coupe

    def _montrer_carte(self, numero: int) -> None:
        carte = self.cartes.get(numero)
        trouvee = self.releve is not None and numero in self.releve.cartes
        # Une carte pas trouvée ne montre pas son image : ce serait la dévoiler.
        image = folio.image_carte_hp1(self._paquet, numero) if trouvee else None
        self._fiche_image.setVisible(image is not None)
        if image is not None:
            cote = min(_IMAGE_FICHE, self._fiche.width() - 2 * _MARGE_FICHE - 1)   # 1 : le liseré
            self._fiche_image.setFixedHeight(cote)
            self._fiche_image.setPixmap(pixmap_texture(image, cote, self.devicePixelRatioF()))
        if trouvee:
            self._fiche_nom.setText(carte.nom if carte else tr("Carte {}").format(numero))
            self._fiche_dates.setText(carte.dates if carte else "")
            self._fiche_texte.setText(carte.texte if carte else
                                      tr("Installez le jeu pour lire le texte de la carte."))
        else:
            self._fiche_nom.setText(tr("Pas encore trouvée"))
            self._fiche_dates.setText("")
            self._fiche_texte.setText(tr("Elle se cache quelque part dans le château."))
        self.carte_montree = numero
