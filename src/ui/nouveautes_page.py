"""La page « Nouveautés » du launcher, mise en page comme une gazette de sorciers
(contenu : `src/core/nouveautes.py`).

Gazette acceptée par Ludo le 2026-12-03 (« Nouveautés et actualités dans une page de
journal sorcier, accessible, jamais imposée ») ; elle reprend la maquette « Gazette »
des accueils du 2026-11-01 (papier, encre, manchette à double filet). Une feuille de
journal posée sur le fond sombre : la manchette, l'édition (numéro et nom de la
version), puis la une (l'annonce, sinon le premier point fort), les autres points forts
en articles côte à côte, et les changements en brèves, chacune marquée de ce qu'elle
est (nouveau, amélioré, corrigé). Ouverte seule au premier lancement d'une version plus
récente, et à la demande depuis le numéro de version d'À propos.

Une PAGE à la place de la bibliothèque (`pages.py`), comme Mes années : pas une
fenêtre posée sur la fiche, qu'on fermerait sans la lire.
"""

from collections.abc import Iterable, Mapping

from PyQt6.QtCore import QEvent, QObject, QPointF, Qt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPaintEvent,
)
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.core.game_data import GameData
from src.core.i18n import tr
from src.core.liens import DISCORD_URL
from src.core.nouveautes import Annonce, Nouveautes, PointFort
from src.ui.composants import (
    colonne_centree,
    transparent,
    bouton,
    bouton_retour,
    feuille_de_style,
    police,
    Rangee,
    texte,
)
from src.ui.fonts import cinzel
from src.ui.gazette import (
    ENCRE, JAQUETTE_UNE, PAPIER, ROUGE, Feuille, LigneChangement, filet, jaquettes, manchette, rubrique,
    titre_article,
)
from src.ui.icon_button import pixmap_icone
from src.ui.theme import bg_qcolor, themed
from src.ui.utils import open_url, zone_defilable

_MARGES = (64, 30, 64, 28)
# La feuille : de l'air autour du texte, comme la marge d'un journal.
_MARGES_FEUILLE = (52, 26, 52, 40)
_JAQUETTE = (42, 58)

_STYLE = f"""
QDialog#nouveautes {{ background: #060611; }}
QFrame#pointFort {{ background: transparent; border: none; border-top: 2px solid {ENCRE}; }}
QFrame#annonce {{ background: transparent; border: none; border-top: 3px solid {ENCRE}; }}
QFrame#annonce QPushButton#principal {{
    background: {ENCRE}; color: {PAPIER}; border: none; border-radius: 0px; padding: 10px 22px;
}}
QFrame#annonce QPushButton#principal:hover {{ background: {ROUGE}; }}
"""


def _fonte_une() -> QFont:
    """Le titre de la une : Cinzel gras. Les capitales d'Accio Titres débordent à gauche de
    leur chasse, et la boucle du « B » de « BIENTÔT » (1.3.2) était coupée."""
    return cinzel(19, bold=True)


class _CartePointFort(QFrame):
    """Un point fort, en article. Ses jeux en jaquettes, comme des photos : la page, la
    première vue après une mise à jour, n'avait que des paragraphes qui nommaient les jeux
    (audit UI acc9). `une` : l'article de tête, en grand, ses photos à droite."""

    def __init__(self, point: PointFort, jeux: Mapping[str, GameData], une: bool = False) -> None:
        super().__init__()
        self.setObjectName("pointFort")
        connus = [jeux[j] for j in point.jeux if j in jeux]
        lay = QHBoxLayout(self) if une else QVBoxLayout(self)
        lay.setContentsMargins(0, 14, 0, 4)
        lay.setSpacing(28 if une else 10)
        colonne = QVBoxLayout()
        colonne.setSpacing(10)
        if une:
            colonne.addWidget(rubrique(tr("À la une")))
        icone = QLabel()
        icone.setPixmap(pixmap_icone(point.icone, 22, QColor(ROUGE)))
        icone.setStyleSheet("background: transparent; border: none;")
        titre = titre_article(point.titre, _fonte_une() if une else cinzel(13, bold=True))
        entete = QHBoxLayout()
        entete.setSpacing(10)
        entete.addWidget(icone, alignment=Qt.AlignmentFlag.AlignTop)
        entete.addWidget(titre, stretch=1)
        colonne.addLayout(entete)
        corps = texte(point.texte, 17 if une else 15, ENCRE, retour=True)
        corps.setStyleSheet(corps.styleSheet() + " border: none;")
        colonne.addWidget(corps)
        colonne.addStretch()
        if une:
            lay.addLayout(colonne, stretch=1)
            if connus:
                photos = QVBoxLayout()
                photos.addLayout(jaquettes(connus, JAQUETTE_UNE))
                photos.addStretch()
                lay.addLayout(photos)
            return
        lay.addLayout(colonne)
        if connus:
            lay.addSpacing(4)
            lay.addLayout(jaquettes(connus, _JAQUETTE))


class _CarteAnnonce(QFrame):
    """L'annonce de la version, à la une : à lire avant le reste."""

    def __init__(self, annonce: Annonce) -> None:
        super().__init__()
        self.setObjectName("annonce")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 16, 0, 6)
        lay.setSpacing(10)
        lay.addWidget(rubrique(tr("À la une")))
        lay.addWidget(titre_article(annonce.titre, _fonte_une()))
        for paragraphe in annonce.paragraphes:
            corps = texte(paragraphe, 17, ENCRE, retour=True)
            corps.setStyleSheet(corps.styleSheet() + " border: none;")
            lay.addWidget(corps)
        if annonce.appel:
            lay.addSpacing(4)
            appel = QLabel(annonce.appel)
            appel.setObjectName("appelAnnonce")
            appel.setTextFormat(Qt.TextFormat.PlainText)
            appel.setWordWrap(True)
            appel.setFont(police(18, gras=True))
            appel.setStyleSheet(f"color: {ROUGE}; background: transparent; border: none;")
            lay.addWidget(appel)
        if annonce.discord:
            lay.addSpacing(4)
            # Son nom d'objet reste « principal » ; la feuille de la page le passe à l'encre.
            self.rejoindre = bouton(tr("Rejoindre le Discord"), principal=True)
            self.rejoindre.setAutoDefault(False)
            self.rejoindre.clicked.connect(lambda: open_url(DISCORD_URL))
            lay.addWidget(self.rejoindre, alignment=Qt.AlignmentFlag.AlignLeft)


class _FonduBas(QWidget):
    """Le bas de la zone qui défile se fond dans la page tant qu'il reste à lire.

    Les cartes du bas étaient coupées net par le pied, au milieu d'une phrase :
    la page paraissait finie alors qu'elle continuait (revue du 2026-11-01).
    Enfant de la ZONE, pas du viewport : `QWidget.scroll` déplacerait aussi ses
    enfants."""

    HAUTEUR = 64

    def __init__(self, zone: QScrollArea) -> None:
        super().__init__(zone)
        self._zone = zone
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        barre = zone.verticalScrollBar()
        barre.valueChanged.connect(self._suivre)
        barre.rangeChanged.connect(self._suivre)
        zone.installEventFilter(self)
        self._suivre()

    def eventFilter(self, objet: QObject | None, evenement: QEvent | None) -> bool:
        if evenement is not None and evenement.type() == QEvent.Type.Resize:
            self._suivre()
        return False

    def _suivre(self, *_: int) -> None:
        cadre = self._zone.viewport().geometry()
        self.setGeometry(cadre.left(), cadre.bottom() + 1 - self.HAUTEUR, cadre.width(), self.HAUTEUR)
        barre = self._zone.verticalScrollBar()
        self.setVisible(barre.maximum() - barre.value() > 4)
        self.raise_()

    def paintEvent(self, event: QPaintEvent | None) -> None:
        p = QPainter(self)
        degrade = QLinearGradient(QPointF(0, 0), QPointF(0, self.height()))
        degrade.setColorAt(0.0, bg_qcolor(0))
        degrade.setColorAt(1.0, bg_qcolor(255))
        p.fillRect(self.rect(), degrade)
        p.end()


class NouveautesPage(QDialog):
    """Ce qu'apporte la version installée du launcher, en gazette."""

    def __init__(self, nouveautes: Nouveautes, apres_mise_a_jour: bool = False,
                 parent: QWidget | None = None, jeux: Iterable[GameData] = ()) -> None:
        super().__init__(parent)
        self.setObjectName("nouveautes")
        self.nouveautes = nouveautes
        self._jeux = {game.id: game for game in jeux}
        self.setWindowTitle(tr("Nouveautés"))
        self.setStyleSheet(themed(_STYLE) + feuille_de_style())
        # Dans la colonne centrée en plein écran (audit, 2026-11-16).
        colonne_centree(self)
        racine = QVBoxLayout(self)
        racine.setContentsMargins(0, 0, 0, 0)
        racine.setSpacing(0)
        zone = zone_defilable(self._contenu(apres_mise_a_jour))
        self.fondu = _FonduBas(zone)
        racine.addWidget(zone, stretch=1)

    def _contenu(self, apres_mise_a_jour: bool) -> QWidget:
        page = QWidget()
        transparent(page)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(*_MARGES)
        lay.setSpacing(0)

        # Le retour des autres pages, à la place d'un bouton « Aller à la
        # bibliothèque » en bas à droite, sous l'onglet qui la soulignait déjà.
        retour = bouton_retour(tr("Bibliothèque"), self.accept)
        lay.addWidget(retour, alignment=Qt.AlignmentFlag.AlignLeft)
        lay.addSpacing(14)

        feuille = Feuille()
        journal = QVBoxLayout(feuille)
        journal.setContentsMargins(*_MARGES_FEUILLE)
        journal.setSpacing(0)
        # Ouverte seule au premier lancement : il faut dire pourquoi.
        manchette(journal, self.nouveautes, tr("Mise à jour installée") if apres_mise_a_jour else "")

        points = list(self.nouveautes.points_forts)
        if self.nouveautes.annonce is not None:
            journal.addSpacing(22)
            journal.addWidget(_CarteAnnonce(self.nouveautes.annonce))
        elif points:
            # Sans annonce, le premier point fort fait la une.
            journal.addSpacing(22)
            journal.addWidget(_CartePointFort(points.pop(0), self._jeux, une=True))
        if points:
            journal.addSpacing(26)
            cartes: list[QWidget] = [_CartePointFort(p, self._jeux) for p in points]
            rangee = Rangee(cartes, len(cartes), seuil=720, ecart=32)
            # La hauteur de leur texte, pas celle de la fenêtre : en plein
            # écran, les cartes prenaient 300 px de vide (Ludo, 2026-10-14). Aucune
            # borne de taille : bornées à leur `sizeHint`, calculée pour une
            # autre largeur, les cartes coupaient leur dernière ligne (2026-10-26).
            # Jamais plus haute que son contenu (audit plein écran, 2026-11-16) : une rangée dont un bloc
            # s'étire passe pour « extensible », et la page lui donnait tout le bas de l'écran malgré son
            # ressort (deux cartes de 370 px pour deux lignes chacune).
            rangee.setSizePolicy(rangee.sizePolicy().horizontalPolicy(), QSizePolicy.Policy.Maximum)
            journal.addWidget(rangee)
        if self.nouveautes.changements:
            journal.addSpacing(30)
            journal.addWidget(filet(2, ENCRE))
            journal.addSpacing(10)
            journal.addWidget(rubrique(tr("Brèves")))
            journal.addSpacing(14)
            lignes: list[QWidget] = [LigneChangement(c) for c in self.nouveautes.changements]
            liste = Rangee(lignes, 2, seuil=760, ecart=14)
            grille = liste.layout()
            if isinstance(grille, QGridLayout):
                grille.setHorizontalSpacing(48)
            journal.addWidget(liste)
        feuille.setSizePolicy(feuille.sizePolicy().horizontalPolicy(), QSizePolicy.Policy.Maximum)
        lay.addWidget(feuille)
        lay.addStretch()
        return page
