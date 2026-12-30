"""Le Carnet et les Collections bâtis d'avance, quand personne ne touche au launcher.

La première visite d'un jeu y prend 100 à 400 ms, que rien n'oblige à passer
devant le joueur. Un minuteur fait UN petit travail à la fois (un travail qui rend vrai a une suite), et seulement si :
- la machine a de la mémoire à y mettre (`memoire.a_l_aise`) ;
- aucun geste depuis `_CALME_S` (`_CALME_DANS_LA_PAGE_S` quand on regarde une de ces pages :
  le prochain clic y demande sans doute un des jeux à bâtir) ;
- rien d'autre ne tourne : ni partie, ni téléchargement, ni bande-annonce, ni lecture
  des sauvegardes (les listes se bâtiraient sans elle).

Une machine trop lente s'en dispense d'elle-même : au premier travail plus long que
`_TROP_LONG_S`, le reste se bâtira à la demande, comme avant.

`oublier` rend tout (un jeu démarre) ou jette ce qui n'est plus vrai (un jeu installé,
une partie finie) ; la préparation repart au calme suivant.
"""

import logging
import time
from collections import deque
from collections.abc import Callable
from typing import TYPE_CHECKING

from PyQt6.QtCore import QObject, QTimer
from PyQt6.QtWidgets import QDialog

from src.core import memoire
from src.ui.title_bar import CARNET, COLLECTIONS

if TYPE_CHECKING:
    from src.ui.main_window import MainWindow

log = logging.getLogger(__name__)

_CALME_S = 1.5
_CALME_DANS_LA_PAGE_S = 0.4
_TROP_LONG_S = 0.6
_BATTEMENT_MS = 40
_DEPART_MS = 1800           # après les fonds de l'accueil (`game_detail`)


class Prechauffe(QObject):
    def __init__(self, fenetre: MainWindow) -> None:
        super().__init__(fenetre)
        self._fenetre = fenetre
        self._dernier_geste = 0.0
        self._dossier = fenetre.config.install_path
        self._travaux: deque[Callable[[], object]] = deque()
        self._pages_vues: dict[str, QDialog] = {}      # celles dont les travaux sont déjà dans la file
        self._minuteur = QTimer(self)
        self._minuteur.setInterval(_BATTEMENT_MS)
        self._minuteur.timeout.connect(self._battement)
        fenetre._session.demarree.connect(lambda _nom: self.oublier())
        fenetre._session.terminee.connect(lambda *_a: self.oublier())
        fenetre._detail.state_changed.connect(self.oublier)
        # Aussi ce qui ne vient ni de la souris ni du clavier : la manette, un raccourci de la fiche.
        fenetre._carousel.game_selected.connect(lambda _i: self.geste())
        fenetre._pages.ouverte.connect(lambda _cle: self.geste())
        fenetre._pages.fermee.connect(self.geste)
        if memoire.a_l_aise():
            self._depart = QTimer(self)
            self._depart.setSingleShot(True)
            self._depart.timeout.connect(self._minuteur.start)
            self._depart.start(_DEPART_MS)

    def geste(self) -> None:
        """Le joueur fait quelque chose : la préparation attend."""
        self._dernier_geste = time.monotonic()

    def oublier(self) -> None:
        self._travaux.clear()
        self._pages_vues.clear()
        self._fenetre._pages.oublier()
        if memoire.a_l_aise() and not self._depart.isActive():
            self._minuteur.start()

    def dossier_change(self) -> None:
        """La config vient de changer : les pages ne sont à refaire que si le dossier des jeux n'est plus le même."""
        if self._fenetre.config.install_path != self._dossier:
            self._dossier = self._fenetre.config.install_path
            self.oublier()

    def arreter(self) -> None:
        self._minuteur.stop()

    def _au_calme(self) -> bool:
        f = self._fenetre
        calme = _CALME_DANS_LA_PAGE_S if f._pages.cle in (COLLECTIONS, CARNET) else _CALME_S
        return (time.monotonic() - self._dernier_geste >= calme and f.isVisible() and not f.isMinimized()
                and f._mediatheque.lue() and not f._session.nom_en_cours and not f._detail.ops.is_busy and not f._detail.video_en_cours())

    def _battement(self) -> None:
        if not self._au_calme():
            return
        travail = self._suivant()
        if travail is None:
            self._minuteur.stop()
            return
        debut = time.perf_counter()
        encore = travail() is True
        if time.perf_counter() - debut > _TROP_LONG_S:
            log.info("Pages préparées d'avance : machine trop lente, elles se bâtiront à la demande")
            self._travaux.clear()
            self._minuteur.stop()
        elif encore:
            self._travaux.appendleft(travail)

    def _batir_carnet(self) -> QDialog:
        from src.ui.carnet_page import CarnetPage
        return CarnetPage(self._fenetre.manager, self._fenetre)

    def _suivant(self) -> Callable[[], object] | None:
        """Les deux pages d'abord, puis chacun de leurs jeux."""
        pages = self._fenetre._pages
        for cle, batir in ((COLLECTIONS, self._fenetre._mediatheque.batir_page),
                           (CARNET, self._batir_carnet)):
            gardee = pages.gardee(cle)
            if gardee is None:
                if pages.cle == cle:           # ouverte et bâtie avant un `oublier` : elle vit sa vie
                    continue
                return lambda c=cle, b=batir: pages.preparer(c, b)
            if self._pages_vues.get(cle) is not gardee:
                self._pages_vues[cle] = gardee
                self._travaux.append(lambda p=gardee: pages.peindre_d_avance(p))
                self._travaux.extend(gardee.a_preparer())   # type: ignore[attr-defined]   # Carnet ou Collections
        return self._travaux.popleft() if self._travaux else None
