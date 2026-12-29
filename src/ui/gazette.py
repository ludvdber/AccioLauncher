"""Le papier de la Gazette d'Accio : ce que partagent la page « Nouveautés » (`nouveautes_page.py`) et la une qui
propose une mise à jour (`edition_speciale.py`)."""

from html import escape

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QImage, QPainter, QPaintEvent, QPen, QPixmap, QRadialGradient
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from src.core.game_data import GameData
from src.core.i18n import tr
from src.core.liens import NOTES_VERSIONS_URL
from src.core.nouveautes import GENRES, Changement, Nouveautes
from src.ui.composants import html_lien, lien_au_clavier, police, surtitre, texte, titre_page
from src.ui.fonts import cinzel, cinzel_decorative
from src.ui.stats_releve import _Jaquette, _jaquette
from src.ui.utils import open_url

# Les photos de la une : décodées à 130 px de haut (`stats_releve`), nettes jusqu'à 88 px à 150 %.
JAQUETTE_UNE = (64, 88)

# Le papier et ses encres : contrastes relevés au-dessus de 4,5:1 sur le papier (revue de la maquette, 2026-11-01).
PAPIER = "#ebe3cf"
_PAPIER_BORD = "#d6c8a8"
ENCRE = "#1b1711"
ENCRE_2 = "#4a4236"
ROUGE = "#7a1b1b"
_FILET = "#8a8170"

# Le grain du papier : un carreau de bruit tiré une fois (graine fixe), posé en mosaïque.
_GRAIN: QPixmap | None = None


def _grain() -> QPixmap:
    global _GRAIN
    if _GRAIN is None:
        # Une suite congruentielle et non `random` : un décor n'a pas à passer pour un tirage
        # (test_securite, `random` réservé aux effets visuels nommés).
        etat = 1692

        def suivant(borne: int) -> int:
            nonlocal etat
            etat = (etat * 1103515245 + 12345) & 0x7FFFFFFF
            return (etat >> 8) % borne

        image = QImage(128, 128, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        for _ in range(2600):
            ton = 60 + suivant(60)
            image.setPixelColor(suivant(128), suivant(128), QColor(ton, ton - 12, ton - 30, 10 + suivant(16)))
        _GRAIN = QPixmap.fromImage(image)
    return _GRAIN


def _libelle_genre(genre: str) -> tuple[str, str]:
    """(libellé, encre) de la marque d'une brève, lisible sur le papier."""
    if genre == "nouveau":
        return tr("Nouveau"), "#1f3d78"
    if genre == "ameliore":
        return tr("Amélioré"), ROUGE
    return tr("Corrigé"), "#2c5a31"


def filet(epaisseur: int = 1, encre: str = _FILET) -> QFrame:
    """Un filet horizontal de journal."""
    trait = QFrame()
    trait.setFixedHeight(epaisseur)
    trait.setStyleSheet(f"background: {encre}; border: none;")
    return trait


def titre_article(contenu: str, fonte: QFont, encre: str = ENCRE) -> QLabel:
    """Un titre à la ligne dont la hauteur suit la largeur (`texte(retour=True)`)."""
    lbl = texte(contenu, 15, encre, retour=True)
    lbl.setFont(fonte)
    return lbl


def rubrique(contenu: str) -> QLabel:
    """Le nom d'une rubrique (« À la une », « Brèves »), en capitales espacées à l'encre rouge."""
    lbl = QLabel(contenu.upper())
    lbl.setTextFormat(Qt.TextFormat.PlainText)
    f = cinzel(9, bold=True)
    f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 3)
    lbl.setFont(f)
    lbl.setStyleSheet(f"color: {ROUGE}; background: transparent; border: none;")
    return lbl


def italique(px: int) -> QFont:
    f = police(px)
    f.setItalic(True)
    return f


class Feuille(QFrame):
    """La feuille de journal : papier, bords jaunis et grain, peints à la main."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("gazette")
        self.setStyleSheet("QFrame#gazette { background: transparent; border: none; }")

    def paintEvent(self, event: QPaintEvent | None) -> None:
        p = QPainter(self)
        cadre = QRectF(self.rect())
        p.fillRect(cadre, QColor(PAPIER))
        # Les bords jaunis : un voile qui s'épaissit loin du centre.
        voile = QRadialGradient(cadre.center(), max(cadre.width(), cadre.height()) * 0.75)
        voile.setColorAt(0.55, QColor(0, 0, 0, 0))
        bord = QColor(_PAPIER_BORD)
        bord.setAlpha(150)
        voile.setColorAt(1.0, bord)
        p.fillRect(cadre, voile)
        p.drawTiledPixmap(self.rect(), _grain())
        p.setPen(QPen(QColor("#b4a582"), 1))
        p.drawRect(cadre.adjusted(0.5, 0.5, -0.5, -0.5))
        p.end()


def jaquettes(jeux: list[GameData], taille: tuple[int, int]) -> QHBoxLayout:
    rangee = QHBoxLayout()
    rangee.setSpacing(8)
    for game in jeux:
        vignette = _Jaquette(_jaquette(game.cover_image))
        vignette.setFixedSize(*taille)
        vignette.setToolTip(f"<qt>{escape(game.name, quote=False)}</qt>")
        vignette.setAccessibleName(game.name)
        rangee.addWidget(vignette)
    rangee.addStretch()
    return rangee


class LigneChangement(QWidget):
    """Une brève : sa marque en petites capitales, puis la phrase."""

    def __init__(self, changement: Changement) -> None:
        super().__init__()
        self.genre = changement.genre
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(12)
        libelle, encre = _libelle_genre(changement.genre)
        marque = QLabel(libelle.upper())
        marque.setTextFormat(Qt.TextFormat.PlainText)
        f = cinzel(8, bold=True)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2)
        marque.setFont(f)
        marque.setStyleSheet(f"color: {encre}; background: transparent;")
        # Une colonne de marques alignée : la largeur de la plus longue des trois.
        largeur = max(marque.fontMetrics().horizontalAdvance(_libelle_genre(g)[0].upper()) + 8
                      for g in GENRES)
        marque.setFixedWidth(largeur)
        marque.setContentsMargins(0, 4, 0, 0)
        h.addWidget(marque, alignment=Qt.AlignmentFlag.AlignTop)
        phrase = texte(changement.texte, 15, ENCRE, retour=True)
        # En haut : sa voisine de colonne peut faire deux lignes, et une phrase
        # centrée dans la hauteur commune décrochait de sa marque.
        phrase.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        h.addWidget(phrase, stretch=1)


def manchette(journal: QVBoxLayout, nouveautes: Nouveautes, accroche: str = "", corps: int = 36,
              versions: bool = True) -> None:
    """Le haut du journal : la ligne d'édition (`accroche` à gauche), le titre, le double filet, le numéro et le nom de
    la version ; `versions` ajoute le lien vers toutes les autres."""
    haut = QHBoxLayout()
    haut.setSpacing(16)
    if accroche:
        annonce = surtitre(accroche)
        annonce.setStyleSheet(f"color: {ROUGE}; background: transparent;")
        haut.addWidget(annonce)
    haut.addStretch()
    prix = texte(tr("Prix : une Noise"), 14, ENCRE_2)
    prix.setFont(italique(14))
    haut.addWidget(prix)
    journal.addLayout(haut)
    journal.addSpacing(6)
    journal.addWidget(filet(1, ENCRE))
    journal.addSpacing(8)

    nom_du_journal = titre_page(tr("La Gazette d'Accio"))
    nom_du_journal.setFont(cinzel_decorative(corps))
    nom_du_journal.setAlignment(Qt.AlignmentFlag.AlignCenter)
    nom_du_journal.setStyleSheet(f"color: {ENCRE}; background: transparent;")
    journal.addWidget(nom_du_journal)
    journal.addSpacing(8)
    journal.addWidget(filet(3, ENCRE))
    journal.addSpacing(3)
    journal.addWidget(filet(1, ENCRE))
    journal.addSpacing(8)

    edition = QHBoxLayout()
    edition.setSpacing(14)
    numero = QLabel(tr("Accio Launcher {}").format(nouveautes.version).upper())
    numero.setTextFormat(Qt.TextFormat.PlainText)
    f = cinzel(9, bold=True)
    f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2.5)
    numero.setFont(f)
    numero.setStyleSheet(f"color: {ENCRE}; background: transparent;")
    edition.addWidget(numero, alignment=Qt.AlignmentFlag.AlignVCenter)
    if nouveautes.nom:
        nom = QLabel(nouveautes.nom)
        nom.setObjectName("nomVersion")
        nom.setTextFormat(Qt.TextFormat.PlainText)
        nom.setFont(italique(16))
        nom.setStyleSheet(f"color: {ROUGE}; background: transparent;")
        edition.addWidget(nom, alignment=Qt.AlignmentFlag.AlignVCenter)
    edition.addStretch()
    if versions:
        lien = QLabel(html_lien(NOTES_VERSIONS_URL, escape(tr("Toutes les versions"), quote=False), encre=ENCRE))
        lien.setObjectName("toutesLesVersions")
        lien.setTextFormat(Qt.TextFormat.RichText)
        lien.setFont(italique(14))
        lien_au_clavier(lien)
        lien.linkActivated.connect(open_url)
        edition.addWidget(lien, alignment=Qt.AlignmentFlag.AlignVCenter)
    journal.addLayout(edition)
