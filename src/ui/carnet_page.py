"""Le Carnet : ce qui se lit dans les sauvegardes, en rubriques.

Trois rubriques : le Folio d'abord, les Défis, puis le Relevé de scolarité (et les
Courses de la 1.5 après les Défis, quand une course est gardée). Une
idée qui se lit dans les sauvegardes viendra ici en rubrique, pas dans un
onglet de plus.

Folio et Relevé sont les pages d'avant (`folio_jeux.page_folio`,
`stats_dialog.StatsDialog`), posées en mode intégré : le Carnet porte le
retour, le titre, les rubriques et le choix du jeu. Chacune est bâtie à la
première visite ; le folio est rebâti quand le jeu change.

Les Défis (2026-10-26) : les succès en médailles (`defis_page.py`), entre les
deux, sur le jeu choisi comme le Folio. Bâtis à la visite, oubliés quand le
jeu change.

Les Courses (1.5, `courses_page.py`) : les courses gardées du jeu choisi, après
les Défis, et seulement quand une course a été gardée. Bâties à la visite,
oubliées quand le jeu change, comme les Défis.
"""

from pathlib import Path

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QButtonGroup, QDialog, QFrame, QHBoxLayout, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from src.core import classement, course, folio
from src.core.game_manager import GameManager
from src.core.i18n import tr
from src.ui.courses_page import CoursesPage
from src.ui.composants import colonne_centree, TAILLE_MINIMALE_PAGE, feuille_de_style, filtre, texte
from src.ui.flow_layout import FlowLayout
from src.ui.choix_jeux import espacee, numeros, pastille
from src.ui.icon_button import pixmap_icone
from src.ui.theme import themed
from src.ui.title_bar import CARNET

FOLIO = "folio"
RELEVE = "releve"
DEFIS = "defis"
COURSES = "courses"
# Les rubriques qui suivent le jeu choisi en haut.
_PAR_JEU = (FOLIO, DEFIS, COURSES)

_STYLE = """
QDialog#carnet { background: #070712; }
QWidget#transparent { background: transparent; }
QFrame#filet { background: rgba(214, 167, 44, 0.12); border: none; }
"""


def _transparent(widget: QWidget) -> QWidget:
    widget.setObjectName("transparent")
    return widget


class CarnetPage(QDialog):
    """Le Carnet, en page : Folio, Défis et Relevé ; le jeu choisi en haut pour les deux premiers."""

    def __init__(self, manager: GameManager, parent: QWidget | None = None,
                 rubrique: str = FOLIO, jeu: str = "") -> None:
        super().__init__(parent)
        self.setObjectName("carnet")
        # Ouvert depuis la fiche (lien FOLIO), il souligne quand même son onglet.
        self.setProperty("onglet", CARNET)
        self.setWindowTitle(tr("Carnet"))
        self.setMinimumSize(*TAILLE_MINIMALE_PAGE)
        self.setStyleSheet(themed(_STYLE) + feuille_de_style())
        self.manager = manager
        self._jeux = [e.game for e in manager.get_games()
                      if e.game.id in folio.JEUX and manager.is_installed(e.game.id)]
        self._folio: QDialog | None = None
        self._releve: QDialog | None = None
        self._defis: QWidget | None = None
        self._courses: CoursesPage | None = None
        # Les courses gardées et le classement Accio, lus UNE fois (règle 140) : la rubrique n'existe que
        # s'il y a l'un ou l'autre pour un jeu installé.
        self._gardees = course.passees()
        self._classement = classement.en_cache()
        self.jeu = ""
        # La rubrique affichée, tenue ici : la DÉDUIRE de la pile se trompait.
        # Retirer l'ancien folio fait passer la pile sur le Relevé, et changer
        # de jeu dans le Folio montrait le Relevé (Ludo, 2026-10-24).
        self._rubrique = FOLIO

        # Dans la colonne centrée en plein écran (audit, 2026-11-16).
        colonne_centree(self)
        racine = QVBoxLayout(self)
        racine.setContentsMargins(0, 0, 0, 0)
        racine.setSpacing(0)
        racine.addWidget(self._entete())
        filet = QFrame()
        filet.setObjectName("filet")
        filet.setFixedHeight(1)
        racine.addWidget(filet)
        self._pile = QStackedWidget()
        self._vide = _transparent(QWidget())
        v = QVBoxLayout(self._vide)
        v.setContentsMargins(40, 28, 40, 28)
        self._vide_texte = texte(tr("Installez un jeu pour voir son folio et ses défis."), 16, "#c9c7da", retour=True)
        v.addWidget(self._vide_texte)
        v.addStretch()
        self._pile.addWidget(self._vide)
        racine.addWidget(self._pile, stretch=1)

        ids = [g.id for g in self._jeux]
        if jeu not in ids:
            dernier = manager.last_played_game_id()
            jeu = dernier if dernier in ids else (ids[0] if ids else "")
        if jeu:
            self.montrer(jeu)
        self.rubrique(rubrique if rubrique in self._rubriques else FOLIO)

    # ── Construction ──

    def _entete(self) -> QWidget:
        entete = _transparent(QWidget())
        e = QVBoxLayout(entete)
        e.setContentsMargins(40, 18, 40, 14)
        e.setSpacing(0)
        # Pas de « ← Bibliothèque » : l'onglet du haut le dit déjà, et Échap
        # ferme la page (Ludo, 2026-10-27 : « retire le bibliothèque répété »).
        # Une seule ligne : rubriques, puis les jeux après un filet (car8, Ludo
        # 2026-11-13). Quatre étages (surtitre qui expliquait la méthode, titre,
        # rubriques, jeux) faisaient 166 px avant le contenu. Plus de grand titre :
        # l'onglet souligné au-dessus le dit déjà (col11). Les rubriques à la marge de
        # gauche : tout à droite, on ne les voyait pas (Ludo, 2026-10-24).
        ligne = QHBoxLayout()
        ligne.setSpacing(10)
        self._rubriques: dict[str, QPushButton] = {}
        groupe = QButtonGroup(self)
        groupe.setExclusive(True)
        rubriques = [(FOLIO, tr("Folio"), "folio"), (DEFIS, tr("Défis"), "medaille")]
        ids = {g.id for g in self._jeux}
        if any(c.jeu in ids for c in self._gardees) or any(self._classement.categories(j) for j in ids):
            rubriques.append((COURSES, tr("Courses"), "chrono"))
        rubriques.append((RELEVE, tr("Relevé"), "stats"))
        for cle, libelle, icone in rubriques:
            b = filtre(libelle, grand=True)
            pictogramme, taille = espacee(pixmap_icone(icone, 18, QColor("#e6e4f0")), QSize(18, 18))
            b.setIcon(pictogramme)
            b.setIconSize(taille)
            b.clicked.connect(lambda _c=False, r=cle: self.rubrique(r))
            groupe.addButton(b)
            ligne.addWidget(b, alignment=Qt.AlignmentFlag.AlignVCenter)
            self._rubriques[cle] = b
        ligne.addSpacing(8)
        filet = QFrame()
        filet.setFixedSize(1, 24)
        filet.setStyleSheet("background: rgba(255, 255, 255, 0.14); border: none;")
        ligne.addWidget(filet, alignment=Qt.AlignmentFlag.AlignVCenter)
        ligne.addSpacing(8)

        # Les jeux à la suite, à la ligne quand la place manque.
        self._choix = _transparent(QWidget())
        flux = FlowLayout(self._choix, spacing=8)
        self._boutons: dict[str, QPushButton] = {}
        jeux = QButtonGroup(self)
        jeux.setExclusive(True)
        self._groupe_jeux = jeux
        etiquettes = numeros(self._jeux)
        for game in self._jeux:
            b = pastille(game, etiquettes[game.id])
            b.clicked.connect(lambda _c=False, j=game.id: self.montrer(j))
            jeux.addButton(b)
            flux.addWidget(b)
            self._boutons[game.id] = b
        ligne.addWidget(self._choix, stretch=1, alignment=Qt.AlignmentFlag.AlignVCenter)
        e.addLayout(ligne)
        return entete

    def _poser(self, page: QDialog) -> QDialog:
        """Une page d'avant, en rubrique : sans cadre, et son Échap ferme le Carnet."""
        page.setWindowFlags(Qt.WindowType.Widget)
        page.setMinimumSize(0, 0)
        page.finished.connect(self._interne_fermee)
        self._pile.addWidget(page)
        return page

    def _interne_fermee(self, resultat: int) -> None:
        self.done(resultat)

    def done(self, resultat: int) -> None:
        """Le Carnet se ferme : le folio posé dedans aussi (audit du 2026-10-29)."""
        if self._folio is not None:
            self._folio.arreter()
        super().done(resultat)

    # ── Rubriques ──

    def montrer(self, jeu: str) -> None:
        """Le folio de `jeu` ; le Relevé, lui, ne dépend pas du jeu choisi."""
        game = next((g for g in self._jeux if g.id == jeu), None)
        if game is None:
            self._sans_folio(jeu)
            return
        if jeu != self.jeu:
            self._retirer_folio()
            self.jeu = jeu
            self._retirer_defis()
            self._retirer_courses()
        self._boutons[jeu].setChecked(True)
        if self._rubrique == FOLIO:
            self._montrer_folio()
        elif self._rubrique == DEFIS:
            self._montrer_defis()
        elif self._rubrique == COURSES:
            self._montrer_courses()

    def _retirer_folio(self) -> None:
        """Le folio d'un autre jeu : rebâti à la prochaine visite de la rubrique. Changer de jeu
        dans les Défis bâtissait aussi le folio caché, 150 à 630 ms (audit UI, 2026-11-13)."""
        ancien, self._folio = self._folio, None
        if ancien is not None:
            ancien.finished.disconnect(self._interne_fermee)
            # Son `done` n'est jamais appelé ici : le fil de HP4 décodait
            # encore toutes les illustrations d'une page détruite.
            ancien.arreter()
            self._pile.removeWidget(ancien)
            ancien.deleteLater()

    def _montrer_folio(self) -> None:
        game = next((g for g in self._jeux if g.id == self.jeu), None)
        if game is None:
            self._pile.setCurrentWidget(self._vide)
            return
        if self._folio is None:
            from src.ui import filtres_globaux
            from src.ui.folio_jeux import page_folio
            self._folio = self._poser(filtres_globaux.batie(lambda: page_folio(
                game, self.manager.config.install_path, self, integree=True, config=self.manager.config)))
        self._pile.setCurrentWidget(self._folio)

    def _sans_folio(self, jeu: str) -> None:
        """Un jeu désinstallé ouvert depuis le Relevé (son temps de jeu reste
        connu) : le dire, sans pastille cochée. C'était le folio du jeu choisi
        avant, sa pastille cochée, sans un mot (audit du 2026-11-02)."""
        connu = self.manager.get_game_by_id(jeu)
        self._vide_texte.setText(tr("Installez {} pour voir son folio et ses défis.").format(
            connu.name if connu is not None else jeu))
        self._groupe_jeux.setExclusive(False)
        for b in self._boutons.values():
            b.setChecked(False)
        self._groupe_jeux.setExclusive(True)
        self._pile.setCurrentWidget(self._vide)

    def _retirer_defis(self) -> None:
        """Les défis d'un autre jeu : rebâtis à la prochaine visite."""
        if self._defis is not None:
            self._pile.removeWidget(self._defis)
            self._defis.deleteLater()
            self._defis = None

    def _montrer_defis(self) -> None:
        game = next((g for g in self._jeux if g.id == self.jeu), None)
        if game is None:
            self._pile.setCurrentWidget(self._vide)
            return
        if self._defis is None:
            from src.ui.defis_page import DefisPage
            self._defis = DefisPage(game, dossier_exe=self.manager.config.install_path
                                    / Path(game.executable).parent)
            self._pile.addWidget(self._defis)
        self._pile.setCurrentWidget(self._defis)

    def _retirer_courses(self) -> None:
        """Les courses d'un autre jeu : rebâties à la prochaine visite (sur la liste relue si une course a été
        effacée entre-temps)."""
        if self._courses is not None:
            if self._courses.modifiee:
                self._gardees = course.passees()
            self._pile.removeWidget(self._courses)
            self._courses.deleteLater()
            self._courses = None

    def _montrer_courses(self) -> None:
        game = next((g for g in self._jeux if g.id == self.jeu), None)
        if game is None:
            self._pile.setCurrentWidget(self._vide)
            return
        if self._courses is None:
            self._courses = CoursesPage(game, self._gardees, self._classement)
            self._pile.addWidget(self._courses)
        self._pile.setCurrentWidget(self._courses)

    def _depuis_le_releve(self, jeu: str) -> None:
        self.rubrique(FOLIO)
        self.montrer(jeu)

    def rubrique(self, cle: str) -> None:
        self._rubrique = cle
        self._rubriques[cle].setChecked(True)
        # Éteints au Relevé, pas cachés : la page ne remonte plus de 36 px au clic.
        self._choix.setVisible(bool(self._jeux))
        self._choix.setEnabled(cle in _PAR_JEU)
        if self.jeu in self._boutons:
            self._boutons[self.jeu].setChecked(True)
        if cle == RELEVE:
            if self._releve is None:
                from src.ui.stats_dialog import StatsDialog
                self._releve = self._poser(StatsDialog(self.manager, self, folio=self._depuis_le_releve,
                                                       integree=True))
            self._pile.setCurrentWidget(self._releve)
        elif cle == DEFIS:
            self._montrer_defis()
        elif cle == COURSES:
            self._montrer_courses()
        else:
            self._montrer_folio()

    @property
    def rubrique_courante(self) -> str:
        return self._rubrique
