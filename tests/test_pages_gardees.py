"""Le déjà vu ne se rebâtit pas : une vue par jeu, des pages gardées d'un onglet à l'autre, préparées d'avance.

Ludo, 2026-12-30 : « Ouvrir un jeu dans les cinématiques ou personnages etc et puis changer de jeu et revenir on
dirait que tout doit se recharger »."""

from types import SimpleNamespace

import pytest
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtWidgets import QApplication, QStackedWidget, QWidget

from src.core import encyclopedie, memoire
from src.ui.title_bar import BIBLIOTHEQUE, CARNET, COLLECTIONS
from src.ui.vues_gardees import VuesGardees
from tests.test_carnet import fenetre_carnet  # noqa: F401
from tests.test_mediatheque import fenetre_avec_jeux  # noqa: F401


class TestVuesGardees:
    @pytest.fixture
    def pile(self, qtbot):
        pile = QStackedWidget()
        qtbot.addWidget(pile)
        return pile

    def test_meme_signature_meme_vue(self, pile):
        vues = VuesGardees(pile)
        a, neuve = vues.prendre("hp1", 1, QWidget)
        assert neuve and vues.prendre("hp1", 1, QWidget) == (a, False)

    def test_autre_signature_l_ancienne_s_arrete_et_part(self, pile):
        parties = []
        vues = VuesGardees(pile, parties.append)
        a, _ = vues.prendre("hp1", 1, QWidget)
        b, neuve = vues.prendre("hp1", 2, QWidget)
        assert neuve and b is not a and parties == [a] and pile.indexOf(a) == -1

    def test_peu_de_memoire_les_plus_anciennes_s_en_vont(self, pile, monkeypatch):
        monkeypatch.setattr(memoire, "vues_gardees", lambda: 2)
        vues = VuesGardees(pile)
        for jeu in ("hp1", "hp2", "hp1", "hp3"):
            vues.prendre(jeu, 0, QWidget)
        assert "hp2" not in vues and "hp1" in vues and "hp3" in vues and pile.count() == 2


@pytest.mark.parametrize(("go", "aise", "toutes"), [
    (0.0, False, False), (1.0, False, False), (3.8, False, True), (7.7, True, True), (16.0, True, True)])
def test_la_memoire_decide(monkeypatch, go, aise, toutes):
    """Une machine de 4 Go garde ses jeux dans la page ouverte ; de 8 Go, les pages entières aussi."""
    monkeypatch.setattr(memoire, "totale_go", lambda: go)
    assert memoire.a_l_aise() is aise
    assert (memoire.vues_gardees() > 9) is toutes


class TestCollections:
    def test_revenir_sur_un_jeu_retrouve_ses_lignes_et_sa_hauteur(self, fenetre_avec_jeux, qtbot):  # noqa: F811
        win = fenetre_avec_jeux
        win._mediatheque.ouvrir("musique", "hp2")
        vue = win._pages.page._musique
        qtbot.waitUntil(lambda: bool(vue._lignes), timeout=5000)
        liste, lignes = vue._listes.courante, list(vue._lignes)
        win._pages.page.montrer("hp3")
        assert vue._listes.courante is not liste
        win._pages.page.montrer("hp2")
        assert vue._listes.courante is liste and vue._lignes == lignes

    def test_les_premieres_lignes_se_peignent_avant_la_suite(self, qtbot):
        from PyQt6.QtWidgets import QLabel, QVBoxLayout

        from src.ui.mediatheque_page import _Paquets
        peintes = []

        class Corps(QWidget):
            def paintEvent(self, _event):
                peintes.append(len(self.findChildren(QLabel)))
        corps = Corps()
        qtbot.addWidget(corps)
        paquets = _Paquets(corps, QVBoxLayout(corps))
        corps.resize(400, 300)
        corps.show()
        qtbot.waitExposed(corps)
        peintes.clear()
        paquets.remplir([lambda parent: QLabel("ligne", parent)] * 109)
        qtbot.waitUntil(lambda: len(corps.findChildren(QLabel)) == 109, timeout=5000)
        assert peintes and peintes[0] == _Paquets.TAILLE

    def test_nouveau_ne_se_voit_qu_a_la_premiere_visite(self, fenetre_avec_jeux):  # noqa: F811
        win = fenetre_avec_jeux
        win._mediatheque.ouvrir("cinematiques", "hp3")
        page = win._pages.page
        ligne = page._cinematiques._lignes[0]
        assert ligne._badge is not None
        page.montrer("hp2")
        page.montrer("hp3")
        assert page._cinematiques._lignes[0] is ligne and ligne._badge is None

    def test_la_ligne_qui_joue_suit_l_ecoute_au_retour(self, fenetre_avec_jeux):  # noqa: F811
        win = fenetre_avec_jeux
        win._mediatheque.ouvrir("cinematiques", "hp3")
        page = win._pages.page
        vue = page._cinematiques
        page.montrer("hp2")
        vue._courante = vue._listes._vues.trouver("hp3").lignes[0].fichier
        page.montrer("hp3")
        assert vue._lignes[0].property("courante") is True

    def test_une_histoire_qui_avance_rebatit_la_liste(self, fenetre_avec_jeux, monkeypatch):  # noqa: F811
        win = fenetre_avec_jeux
        win._mediatheque.ouvrir("cinematiques", "hp3")
        page = win._pages.page
        avant = page._cinematiques._lignes[1]
        assert not avant.property("ouverte")
        monkeypatch.setattr(win._mediatheque, "ouvert", lambda _jeu, _seuil: True)
        page.montrer("hp3")
        assert page._cinematiques._lignes[1] is not avant and page._cinematiques._lignes[1].property("ouverte")

    def test_les_fiches_et_la_fiche_choisie_restent(self, fenetre_avec_jeux):  # noqa: F811
        win = fenetre_avec_jeux
        win._mediatheque.ouvrir(encyclopedie.PERSONNAGES, "hp2")
        page = win._pages.page
        vue = page._encyclo[encyclopedie.PERSONNAGES]
        fiches = vue.fiches
        vue.choisir(fiches[2])
        page.montrer("hp3")
        assert vue.fiches is not fiches and vue.fiches
        page.montrer("hp2")
        assert vue.fiches is fiches and vue._montree.choisie is fiches[2]
        assert vue.scene is not None and vue.scene._nom.text() == fiches[2].accessibleName()


class TestPagesGardees:
    @pytest.mark.parametrize("onglet", [COLLECTIONS, CARNET])
    def test_changer_d_onglet_et_revenir_rend_la_meme_page(self, fenetre_carnet, onglet):  # noqa: F811
        win, _jeux = fenetre_carnet
        win._on_onglet(onglet)
        page = win._pages.page
        win._on_onglet(BIBLIOTHEQUE)
        assert win._pages.page is None and page.isHidden()
        win._on_onglet(onglet)
        assert win._pages.page is page and not page.isHidden()
        assert win._title_bar.onglet(onglet).isChecked()

    def test_echap_dans_le_folio_puis_revenir(self, fenetre_carnet, qtbot):  # noqa: F811
        """Le folio posé dans le Carnet se fermait avec lui : au retour, une page vide."""
        win, _jeux = fenetre_carnet
        win.show()
        win._on_onglet(CARNET)
        page = win._pages.page
        folio = page._folio
        qtbot.keyClick(folio, Qt.Key.Key_Escape)
        assert win._pages.page is None
        win._on_onglet(CARNET)
        assert win._pages.page is page and page._folio is folio and folio.isVisible()

    def test_un_jeu_installe_entre_temps_rebatit(self, fenetre_carnet, monkeypatch):  # noqa: F811
        from src.core.game_manager import GameManager
        win, jeux = fenetre_carnet
        win._on_onglet(CARNET)
        page = win._pages.page
        win._on_onglet(BIBLIOTHEQUE)
        monkeypatch.setattr(GameManager, "is_installed", lambda self, j: j == jeux[0])
        win._on_onglet(CARNET)
        assert win._pages.page is not page and [g.id for g in win._pages.page._jeux] == [jeux[0]]

    def test_une_partie_rend_la_memoire(self, fenetre_carnet, qtbot):  # noqa: F811
        from PyQt6 import sip
        win, _jeux = fenetre_carnet
        for onglet in (CARNET, COLLECTIONS, BIBLIOTHEQUE):
            win._on_onglet(onglet)
        gardees = list(win._pages._gardees.values())
        assert len(gardees) == 2
        win._session.demarree.emit("jeu")
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert win._pages._gardees == {} and all(sip.isdeleted(p) for p in gardees)

    def test_la_page_regardee_reste_puis_part(self, fenetre_carnet):  # noqa: F811
        win, _jeux = fenetre_carnet
        win._on_onglet(CARNET)
        page = win._pages.page
        win._prechauffe.oublier()
        assert win._pages.page is page
        win._on_onglet(BIBLIOTHEQUE)
        assert win._pages.indexOf(page) == -1

    def test_peu_de_memoire_rien_n_est_garde(self, fenetre_carnet, monkeypatch):  # noqa: F811
        win, _jeux = fenetre_carnet
        monkeypatch.setattr(memoire, "a_l_aise", lambda: False)
        win._on_onglet(COLLECTIONS)
        page = win._pages.page
        win._on_onglet(BIBLIOTHEQUE)
        assert win._pages._gardees == {} and win._pages.indexOf(page) == -1


class TestPrechauffe:
    @staticmethod
    def _tout(prechauffe):
        for _ in range(400):
            prechauffe._dernier_geste = 0.0
            if not prechauffe._minuteur.isActive():
                return
            prechauffe._battement()
        pytest.fail("la préparation ne finit pas")

    @pytest.fixture
    def pret(self, fenetre_avec_jeux, monkeypatch):  # noqa: F811
        monkeypatch.setattr("src.ui.prechauffe._TROP_LONG_S", 60.0)      # une machine de CI chargée
        win = fenetre_avec_jeux
        win.show()
        win._detail._video_timer.stop()
        win._mediatheque._lecture.stop()
        win._mediatheque.actualiser()
        win._prechauffe._minuteur.start(10 ** 7)
        return win

    def test_tout_est_bati_avant_la_premiere_visite(self, pret):
        self._tout(pret._prechauffe)
        page = pret._pages.gardee(COLLECTIONS)
        assert pret._pages.page is None and page is not None and pret._pages.gardee(CARNET) is not None
        assert "hp2" in page._musique._listes._vues and "hp3" in page._cinematiques._listes._vues
        assert all("hp2" in vue._vues for vue in page._encyclo.values())
        # Rien n'a été « vu » en coulisse : le point or du nouveau reste.
        assert pret._mediatheque.nouveaux("hp3", "cinematiques")
        pret._on_onglet(COLLECTIONS)
        assert pret._pages.page is page
        page.rubrique("cinematiques")
        page.montrer("hp3")
        assert page._cinematiques._lignes[0]._badge is not None

    @pytest.mark.parametrize("cause", ["geste", "partie", "video"])
    def test_elle_attend_le_calme(self, pret, monkeypatch, cause):
        import time
        p = pret._prechauffe
        if cause == "geste":
            p._dernier_geste = time.monotonic()
        elif cause == "partie":
            monkeypatch.setattr(pret._session, "_monitor", SimpleNamespace(game_name="HP1"))
        else:
            monkeypatch.setattr(pret._detail, "video_en_cours", lambda: True)
        p._battement()
        assert pret._pages._gardees == {}

    def test_une_machine_trop_lente_s_arrete_d_elle_meme(self, pret, monkeypatch):
        monkeypatch.setattr("src.ui.prechauffe._TROP_LONG_S", -1.0)
        pret._prechauffe._battement()
        assert not pret._prechauffe._minuteur.isActive()

    def test_un_changement_de_jeu_a_la_manette_compte_comme_un_geste(self, pret):
        pret._prechauffe._dernier_geste = 0.0
        pret._carousel.game_selected.emit(0)
        assert pret._prechauffe._dernier_geste > 0

    def test_un_clic_compte_comme_un_geste(self, pret, qtbot):
        pret._prechauffe._dernier_geste = 0.0
        qtbot.mouseClick(pret._title_bar, Qt.MouseButton.LeftButton)
        assert pret._prechauffe._dernier_geste > 0
