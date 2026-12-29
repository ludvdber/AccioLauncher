"""« Mise à jour disponible » : l'édition spéciale de la Gazette (maquette validée par Ludo le 2026-12-29).

La question montrait les notes de GitHub en un pavé. Elle montre maintenant la une de la version proposée, dans la
langue du joueur, sur le papier de la page « Nouveautés » (`gazette.py`) : un titre, un paragraphe, quatre brèves.
Le reste se lit dans la Gazette, au redémarrage. Les boutons restent sous la feuille, qui défile sur un petit écran.
"""

from collections.abc import Iterable

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QShowEvent
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QVBoxLayout, QWidget

from src.core.game_data import GameData
from src.core.i18n import tr
from src.core.nouveautes import Nouveautes, la_une
from src.ui.composants import Paragraphe, bouton, feuille_de_style, texte
from src.ui.entree_focus import entree_suit_le_focus
from src.ui.fonts import cinzel
from src.ui.gazette import (
    ENCRE, ENCRE_2, JAQUETTE_UNE, Feuille, LigneChangement, filet, italique, jaquettes, manchette, rubrique,
    titre_article,
)
from src.ui.theme import themed
from src.ui.utils import zone_defilable

_LARGEUR = 780
_MARGES = (20, 20, 20, 18)
_MARGES_FEUILLE = (40, 18, 40, 24)
# Au-delà, les jaquettes serreraient le titre : elles passent sous le texte.
_JAQUETTES_A_DROITE = 2
_STYLE = "QDialog#editionSpeciale { background: #060611; }"


class EditionSpeciale(QDialog):
    """La une de la version proposée ; acceptée = mettre à jour, Échap ou la croix = plus tard."""

    def __init__(self, parent: QWidget | None, nouveautes: Nouveautes, mecanique: str, libelle: str,
                 jeux: Iterable[GameData] = ()) -> None:
        super().__init__(parent)
        self.setObjectName("editionSpeciale")
        self.setWindowTitle(tr("Mise à jour disponible"))
        self.setModal(True)
        self.setStyleSheet(themed(_STYLE) + feuille_de_style())
        entree_suit_le_focus(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*_MARGES)
        lay.setSpacing(16)
        self.feuille = self._feuille(nouveautes, {g.id: g for g in jeux})
        self.zone = zone_defilable(self.feuille)
        lay.addWidget(self.zone, stretch=1)
        self._pied = QHBoxLayout()
        self._pied.setSpacing(12)
        self._pied.addWidget(texte(mecanique, 14, "#b0b0c8", retour=True), stretch=1)
        self.plus_tard = bouton(tr("Plus tard"))
        self.plus_tard.clicked.connect(self.reject)
        self.accepter = bouton(libelle, principal=True)
        self.accepter.clicked.connect(self.accept)
        for btn in (self.plus_tard, self.accepter):
            btn.setAutoDefault(False)
            self._pied.addWidget(btn)
        lay.addLayout(self._pied)
        self.accepter.setDefault(True)
        self.accepter.setFocus()

    def showEvent(self, event: QShowEvent | None) -> None:  # noqa: N802 (Qt)
        """La hauteur de la feuille, bornée à l'écran."""
        # Un paragraphe garde la hauteur de sa largeur d'avant l'affichage, plus étroite : un vide restait en bas.
        for paragraphe in self.findChildren(Paragraphe):
            paragraphe.setMinimumHeight(0)
        gauche, haut, droite, bas = _MARGES
        largeur = _LARGEUR - gauche - droite
        voulue = (haut + self.feuille.heightForWidth(largeur) + 16
                  + max(self._pied.heightForWidth(largeur), self._pied.sizeHint().height()) + bas)
        ecran = self.screen()
        place = round(ecran.availableGeometry().height() * 0.9) if ecran is not None else voulue
        if voulue <= place:
            # Une barre passagère rétrécit la feuille, qui s'allonge, et la barre reste.
            self.zone.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFixedSize(_LARGEUR, min(voulue, place))
        super().showEvent(event)

    @staticmethod
    def _feuille(nouveautes: Nouveautes, jeux: dict[str, GameData]) -> Feuille:
        une = la_une(nouveautes)
        feuille = Feuille()
        journal = QVBoxLayout(feuille)
        journal.setContentsMargins(*_MARGES_FEUILLE)
        journal.setSpacing(0)
        manchette(journal, nouveautes, tr("Édition spéciale"), corps=30, versions=False)
        journal.addSpacing(18)

        colonne = QVBoxLayout()
        colonne.setSpacing(10)
        colonne.addWidget(titre_article(une.titre, cinzel(18, bold=True)))
        if une.texte:
            colonne.addWidget(texte(une.texte, 16, ENCRE, retour=True))
        article = QHBoxLayout()
        article.setSpacing(24)
        article.addLayout(colonne, stretch=1)
        journal.addLayout(article)
        photos = [jeux[j] for j in une.jeux if j in jeux]
        if len(photos) > _JAQUETTES_A_DROITE:
            journal.addSpacing(14)
            journal.addLayout(jaquettes(photos, JAQUETTE_UNE))
        elif photos:
            article.addLayout(jaquettes(photos, JAQUETTE_UNE))

        if une.breves:
            journal.addSpacing(18)
            journal.addWidget(filet(1, ENCRE))
            journal.addSpacing(10)
            journal.addWidget(rubrique(tr("Et aussi")))
            journal.addSpacing(10)
            for breve in une.breves:
                journal.addWidget(LigneChangement(breve))
                journal.addSpacing(8)
        journal.addSpacing(6)
        suite = texte(tr("La suite dans la Gazette, juste après la mise à jour."), 14, ENCRE_2, retour=True)
        suite.setFont(italique(14))
        journal.addWidget(suite)
        journal.addStretch()
        return feuille
