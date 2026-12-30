"""Le Carnet : ce qui se lit dans les sauvegardes, en rubriques.

Le Folio d'abord, les Défis, les Courses (seulement quand une course est gardée),
puis le Relevé de scolarité. Une idée qui se lit dans les sauvegardes viendra ici en
rubrique, pas dans un onglet de plus.

Folio et Relevé (`folio_jeux.page_folio`, `stats_dialog.StatsDialog`) sont posés en
mode intégré : le Carnet porte les rubriques et le choix du jeu. Chaque rubrique est
bâtie à la première visite ; Folio, Défis et Courses, qui dépendent du jeu choisi,
gardent une page par jeu (`vues_gardees`), rebâtie seulement quand ses sauvegardes ont changé.
"""

from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QButtonGroup, QDialog, QFrame, QHBoxLayout, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from src.core import classement, course, folio, sauvegardes
from src.core.game_manager import GameManager
from src.core.i18n import tr
from src.ui import filtres_globaux
from src.ui.courses_page import CoursesPage
from src.ui.composants import colonne_centree, TAILLE_MINIMALE_PAGE, feuille_de_style, filtre, texte
from src.ui.flow_layout import FlowLayout
from src.ui.choix_jeux import espacee, numeros, pastille
from src.ui.icon_button import pixmap_icone
from src.ui.theme import themed
from src.ui.title_bar import CARNET
from src.ui.vues_gardees import VuesGardees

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
        self._releve: QDialog | None = None
        # Les courses gardées et le classement Accio, lus UNE fois (règle 140) : la rubrique n'existe que
        # s'il y a l'un ou l'autre pour un jeu installé.
        self._gardees = course.passees()
        self._classement = classement.en_cache()
        self.jeu = ""
        # La rubrique affichée, tenue ici et jamais DÉDUITE de la pile : retirer
        # l'ancien folio fait passer la pile sur le Relevé.
        self._rubrique = FOLIO

        # Dans la colonne centrée en plein écran.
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
        self._folios: VuesGardees[QDialog] = VuesGardees(self._pile, self._folio_retire)
        self._defis_par_jeu: VuesGardees[QWidget] = VuesGardees(self._pile)
        self._courses_par_jeu: VuesGardees[CoursesPage] = VuesGardees(self._pile)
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
        # Une seule ligne : rubriques à la marge de gauche, puis les jeux après un
        # filet. Ni « ← Bibliothèque » ni grand titre : l'onglet souligné du haut dit
        # déjà où l'on est, et Échap ferme la page.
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

    def liberer(self) -> None:
        """Le Carnet va être détruit (`Pages`) : ce que ses folios font tourner s'arrête."""
        self._folios.vider()

    @staticmethod
    def _folio_retire(page: QDialog) -> None:
        # Son `done` n'est jamais appelé ici : le fil de HP4 décodait
        # encore toutes les illustrations d'une page détruite.
        page.arreter()  # type: ignore[attr-defined]   # une `FolioPage`

    def reprendre(self, rubrique: str, jeu: str = "") -> bool:
        """Le Carnet gardé revient à l'écran comme si on venait de l'ouvrir ; faux si les jeux installés
        ont changé."""
        installes = [e.game.id for e in self.manager.get_games()
                     if e.game.id in folio.JEUX and self.manager.is_installed(e.game.id)]
        if installes != [g.id for g in self._jeux]:
            return False
        if jeu not in installes:
            dernier = self.manager.last_played_game_id()
            jeu = self.jeu or (dernier if dernier in installes else "")
        self._rubrique = rubrique if rubrique in self._rubriques else FOLIO
        if jeu:
            self.jeu = jeu
        self.rubrique(self._rubrique)
        return True

    def a_preparer(self) -> list[Callable[[], None]]:
        """Ce que la page peut bâtir d'avance, un petit travail à la fois (`prechauffe`)."""
        travaux: list[Callable[[], None]] = []
        for g in self._jeux:
            for batir in (self._folio_de, self._defis_de):     # bâtir, puis peindre (déjà bâtie) : deux petits travaux
                travaux += [lambda b=batir, g=g: b(g), lambda b=batir, g=g: self._peindre(b(g))]
        return [*travaux, lambda: self._peindre(self._releve_bati())]

    def _peindre(self, page: QWidget) -> None:
        """Mise en page et première peinture d'une page encore cachée."""
        if page is not self._pile.currentWidget():
            page.resize(self._pile.size())
            page.grab()

    # ── Rubriques ──

    def montrer(self, jeu: str) -> None:
        """Le folio de `jeu` ; le Relevé, lui, ne dépend pas du jeu choisi."""
        game = next((g for g in self._jeux if g.id == jeu), None)
        if game is None:
            self._sans_folio(jeu)
            return
        self.jeu = jeu
        self._boutons[jeu].setChecked(True)
        if self._rubrique in _PAR_JEU:
            self._montrer_du_jeu()

    @property
    def _folio(self) -> QDialog | None:
        return self._folios.trouver(self.jeu)

    @property
    def _defis(self) -> QWidget | None:
        return self._defis_par_jeu.trouver(self.jeu)

    @property
    def _courses(self) -> CoursesPage | None:
        return self._courses_par_jeu.trouver(self.jeu)

    @staticmethod
    def _signature(game) -> tuple[object, ...]:
        """Ce dont dépendent le folio et les défis d'un jeu : ses sauvegardes, telles qu'elles sont sur le disque."""
        return tuple(sorted((rel, e.modifie, e.avancement or 0)
                            for rel, e in sauvegardes.releve(game.sauvegardes).items()))

    def _montrer_du_jeu(self) -> None:
        """La page du jeu choisi dans la rubrique ouverte. Seule elle est bâtie : changer de jeu dans les
        Défis bâtissait aussi le folio caché, 150 à 630 ms."""
        game = next((g for g in self._jeux if g.id == self.jeu), None)
        if game is None:
            self._pile.setCurrentWidget(self._vide)
            return
        batir = {FOLIO: self._folio_de, DEFIS: self._defis_de, COURSES: self._courses_de}[self._rubrique]
        self._pile.setCurrentWidget(batir(game))

    def _folio_de(self, game) -> QDialog:
        from src.ui.folio_jeux import page_folio
        return self._folios.prendre(game.id, self._signature(game), lambda: self._poser(filtres_globaux.batie(
            lambda: page_folio(game, self.manager.config.install_path, self, integree=True,
                               config=self.manager.config))))[0]

    def _defis_de(self, game) -> QWidget:
        from src.ui.defis_page import DefisPage
        return self._defis_par_jeu.prendre(game.id, self._signature(game), lambda: filtres_globaux.batie(
            lambda: DefisPage(game, dossier_exe=self.manager.config.install_path / Path(game.executable).parent)))[0]

    def _courses_de(self, game) -> CoursesPage:
        if any(page.modifiee for page in self._courses_par_jeu.toutes()):
            self._gardees = course.passees()     # une course vient d'être effacée
            self._courses_par_jeu.vider()
        return self._courses_par_jeu.prendre(game.id, None, lambda: CoursesPage(
            game, self._gardees, self._classement))[0]

    def _releve_bati(self) -> QDialog:
        if self._releve is None:
            from src.ui.stats_dialog import StatsDialog
            self._releve = self._poser(StatsDialog(self.manager, self, folio=self._depuis_le_releve, integree=True))
        return self._releve

    def _sans_folio(self, jeu: str) -> None:
        """Un jeu désinstallé ouvert depuis le Relevé (son temps de jeu reste
        connu) : le dire, sans pastille cochée. C'était le folio du jeu choisi
        avant, sa pastille cochée, sans un mot."""
        connu = self.manager.get_game_by_id(jeu)
        self._vide_texte.setText(tr("Installez {} pour voir son folio et ses défis.").format(
            connu.name if connu is not None else jeu))
        self._groupe_jeux.setExclusive(False)
        for b in self._boutons.values():
            b.setChecked(False)
        self._groupe_jeux.setExclusive(True)
        self._pile.setCurrentWidget(self._vide)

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
            self._pile.setCurrentWidget(self._releve_bati())
        else:
            self._montrer_du_jeu()

    @property
    def rubrique_courante(self) -> str:
        return self._rubrique
