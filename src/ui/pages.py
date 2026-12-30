"""Les pages de la fenêtre : la bibliothèque, et ce qui s'ouvre à sa place.

Le Carnet, les Collections, les Paramètres et les réglages d'un jeu prennent la place
de la fiche et du carrousel, sous la barre du haut ; leur bouton de retour ramène à la
bibliothèque.

Les classes restent des `QDialog` : `accept()`/`reject()` ferment la page, Échap
aussi, et `done()` enregistre. Elles ne sont simplement pas des fenêtres
(`Qt.WindowType.Widget`).

Une page GARDÉE (le Carnet et les Collections, quand la mémoire le permet) n'est pas
détruite en se fermant : elle se cache, et `rouvrir` la remontre telle quelle. Ce qui
change ce qu'elle montre (une partie, un jeu installé…) passe par `oublier`. La barre de progression reste sous la pile : une
opération se suit depuis n'importe où.
"""

import logging
from collections.abc import Callable

from PyQt6.QtCore import QEvent, QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import QDialog, QStackedWidget, QVBoxLayout, QWidget

from src.core import memoire
from src.ui import filtres_globaux
from src.ui.title_bar import BIBLIOTHEQUE

log = logging.getLogger(__name__)


class Pages(QStackedWidget):
    """La bibliothèque en page 0 ; une seule autre page à la fois par-dessus."""

    ouverte = pyqtSignal(str)
    fermee = pyqtSignal()

    def __init__(self, fiche, carrousel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        bibliotheque = QWidget()
        lay = QVBoxLayout(bibliotheque)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(fiche, stretch=1)
        lay.addWidget(carrousel)
        self.addWidget(bibliotheque)
        self._fiche = fiche
        self._particules = None
        self._barre = None
        self._fenetre: QWidget | None = None
        self.cle = ""
        self._gardees: dict[str, QDialog] = {}

    def brancher(self, particules, barre_titre) -> None:
        """Ce qui naît après la pile : les particules et la barre du haut."""
        self._particules = particules
        self._barre = barre_titre
        # Réduite, ou cachée dans la zone de notification : la page le voit d'ici.
        self._fenetre = self.window()
        self._fenetre.installEventFilter(self)

    def eventFilter(self, objet: QObject | None, event: QEvent | None) -> bool:  # noqa: N802 (Qt)
        if (objet is self._fenetre and event is not None and event.type() in
                (QEvent.Type.WindowStateChange, QEvent.Type.Hide, QEvent.Type.Show)):
            self.set_reduite(self._fenetre.isMinimized() or self._fenetre.isHidden())
        return super().eventFilter(objet, event)

    @property
    def page(self) -> QDialog | None:
        courante = self.currentWidget()
        return courante if isinstance(courante, QDialog) else None

    def batir[P: QDialog](self, fabrique: Callable[[], P], cle: str = "") -> P:
        """Bâtit la page sans les filtres globaux (`filtres_globaux` : un quart du temps de toute
        construction), puis l'ouvre. Ses signaux se branchent ensuite : aucun ne part avant un geste."""
        page = filtres_globaux.batie(fabrique)
        self.ouvrir(page, cle)
        return page

    def rouvrir[P: QDialog](self, cle: str, fabrique: Callable[[], P], reprendre: Callable[[P], bool]) -> P:
        """La page gardée de l'onglet `cle`, remise à jour par `reprendre` (faux : elle ne peut pas
        resservir) ; sinon une neuve, gardée à son tour si la mémoire le permet."""
        gardee: P | None = self._gardees.get(cle)  # type: ignore[assignment]   # rangée par cette même méthode
        if gardee is not None:
            if self.page is not gardee:
                self.fermer()
            with filtres_globaux.suspendus():
                bonne = reprendre(gardee)
            if bonne:
                if self.page is not gardee:
                    self._montrer(gardee, cle)
                return gardee
            self._detruire(self._gardees.pop(cle))
        page = filtres_globaux.batie(fabrique)
        self.ouvrir(page, cle)
        if memoire.a_l_aise():
            self._gardees[cle] = page
        return page

    def preparer(self, cle: str, fabrique: Callable[[], QDialog]) -> None:
        """Bâtit d'avance la page gardée de `cle`, cachée ; `peindre_d_avance` fait le reste."""
        if cle in self._gardees or self.cle == cle:
            return
        page = filtres_globaux.batie(fabrique)
        self._adopter(page)
        self._gardees[cle] = page

    def gardee(self, cle: str) -> QDialog | None:
        return self._gardees.get(cle)

    def peindre_d_avance(self, widget: QWidget) -> None:
        """Mise en page et première peinture hors de l'écran : au premier affichage, il ne reste rien à faire."""
        if widget is self.page:             # ouverte entre-temps : c'est déjà fait
            return
        with filtres_globaux.suspendus():
            if widget.parentWidget() is self:
                widget.resize(self.size())
            widget.grab()

    def oublier(self) -> None:
        """Ce que montrent les pages gardées a changé : elles se rebâtiront. Celle qu'on regarde reste,
        et sera détruite en se fermant."""
        gardees, self._gardees = self._gardees, {}
        for page in gardees.values():
            if page is not self.page:
                self._detruire(page)

    def _adopter(self, dlg: QDialog) -> None:
        # Parent et drapeaux d'UN geste : chaque rattachement repasse la feuille de style sur
        # tous les widgets de la page. Filtres globaux retirés (`filtres_globaux`).
        with filtres_globaux.suspendus():
            dlg.setParent(self, Qt.WindowType.Widget)
        # Ses minimums de FENÊTRE n'ont plus cours : la page défile, et la
        # fenêtre du launcher a les siens.
        dlg.setMinimumSize(0, 0)
        dlg.finished.connect(lambda _r, d=dlg: self._retirer(d))
        self.addWidget(dlg)

    def _detruire(self, dlg: QDialog) -> None:
        liberer = getattr(dlg, "liberer", None)
        if liberer is not None:
            liberer()
        self.removeWidget(dlg)
        dlg.deleteLater()

    def ouvrir(self, dlg: QDialog, cle: str = "") -> None:
        """Pose `dlg` à la place de la bibliothèque. `cle` : l'onglet à souligner,
        sinon celui que la page déclare (propriété Qt « onglet » : le Carnet ouvert
        depuis la fiche souligne son onglet)."""
        cle = cle or str(dlg.property("onglet") or "")
        self.fermer()
        self._adopter(dlg)
        self._montrer(dlg, cle)

    def _montrer(self, dlg: QDialog, cle: str) -> None:
        self.cle = cle
        log.info("Page ouverte : %s", type(dlg).__name__)
        self.setCurrentWidget(dlg)
        dlg.show()
        dlg.setFocus(Qt.FocusReason.OtherFocusReason)
        # La fiche est cachée : sa bande-annonce ne doit pas jouer pour personne.
        self._fiche.pause()
        self._particules.hide()
        self._barre.set_onglet(cle or BIBLIOTHEQUE)
        self.ouverte.emit(cle)

    def affiche(self, cle: str) -> bool:
        """L'onglet `cle` est-il déjà ce qu'on voit ? Le recliquer décochait
        son onglet, et rebâtissait la page (rubrique perdue, scan relancé)."""
        if self.page is None:
            return cle == BIBLIOTHEQUE
        return bool(self.cle) and cle == self.cle

    def set_reduite(self, oui: bool) -> None:
        """Fenêtre réduite ou cachée : une page qui joue une vidéo la suspend."""
        suspendre = getattr(self.page, "set_reduite", None)
        if suspendre is not None:
            suspendre(oui)

    def fermer(self) -> None:
        page = self.page
        if page is not None:
            page.accept()

    def _retirer(self, dlg: QDialog) -> None:
        if self.indexOf(dlg) < 0:
            return
        if dlg not in self._gardees.values():
            self._detruire(dlg)
        elif self.currentWidget() is not dlg:
            return
        else:
            self.setCurrentIndex(0)
        # Les paquets entiers des jeux lus par la page (jusqu'à 59 Mo chacun) se rendent ;
        # les textures extraites restent, petites (`textures_ue1.liberer`).
        from src.core import textures_ue1
        textures_ue1.liberer()
        if self.page is not None:
            return
        self.setCurrentIndex(0)
        self.cle = ""
        self._fiche.resume()
        self._fiche.refresh_video()
        self._particules.show()
        self._particules.raise_()
        self._barre.set_onglet(BIBLIOTHEQUE)
        self.fermee.emit()
