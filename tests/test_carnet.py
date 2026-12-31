"""Le Carnet (Folio, Défis, Relevé) et la rubrique Captures des Collections, sur une vraie fenêtre."""

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel

from src.core import folio


@pytest.fixture
def fenetre_carnet(make_window, monkeypatch, tmp_path):
    """Deux jeux du folio « installés » (les deux premiers du catalogue), sans fichiers ni parties."""
    from src.core.game_manager import GameManager
    win = make_window()
    jeux = [e.game.id for e in win.manager.get_games() if e.game.id in folio.JEUX][:2]
    if len(jeux) < 2:
        pytest.skip("le catalogue n'a pas deux jeux du folio")
    monkeypatch.setattr(GameManager, "is_installed", lambda self, j: j in jeux)
    monkeypatch.setattr(GameManager, "get_game_path", lambda self, j: tmp_path / j)
    return win, jeux


class TestCarnet:
    def test_l_onglet_ouvre_le_folio(self, fenetre_carnet):
        from src.ui.carnet_page import FOLIO, CarnetPage
        from src.ui.folio_page import FolioPage
        from src.ui.title_bar import CARNET
        win, jeux = fenetre_carnet
        win._on_onglet(CARNET)
        page = win._pages.page
        assert isinstance(page, CarnetPage) and page.rubrique_courante == FOLIO
        assert isinstance(page._pile.currentWidget(), FolioPage)
        assert page.jeu in jeux
        assert win._title_bar.onglet(CARNET).isChecked()

    def test_le_releve_puis_retour_au_folio_du_jeu(self, fenetre_carnet):
        from src.ui.carnet_page import FOLIO, RELEVE
        from src.ui.stats_dialog import StatsDialog
        from src.ui.title_bar import CARNET
        win, jeux = fenetre_carnet
        win._on_onglet(CARNET)
        page = win._pages.page
        page.rubrique(RELEVE)
        assert isinstance(page._pile.currentWidget(), StatsDialog)
        assert not page._choix.isEnabled(), "le choix du jeu ne sert qu'au folio et aux défis"
        assert not page._choix.isHidden(), "éteint, pas caché : la page ne saute pas"
        page._pile.currentWidget().ouvrir_folio(jeux[1])
        assert page.rubrique_courante == FOLIO and page.jeu == jeux[1]

    def test_un_jeu_desinstalle_ouvert_depuis_le_releve_le_dit(self, fenetre_carnet):
        """Son temps de jeu reste au Relevé : le Carnet montrait le folio du jeu
        choisi avant, sa pastille cochée (audit du 2026-11-02)."""
        from src.ui.carnet_page import FOLIO, RELEVE
        from src.ui.title_bar import CARNET
        win, jeux = fenetre_carnet
        absent = next(e.game for e in win.manager.get_games()
                      if e.game.id in folio.JEUX and e.game.id not in jeux)
        win._on_onglet(CARNET)
        page = win._pages.page
        page.rubrique(RELEVE)
        page._pile.currentWidget().ouvrir_folio(absent.id)
        assert page.rubrique_courante == FOLIO
        assert page._pile.currentWidget() is page._vide
        assert absent.name in page._vide_texte.text()
        assert not any(b.isChecked() for b in page._boutons.values())
        page._boutons[jeux[0]].click()
        assert page._pile.currentWidget() is page._folio and page._folio.game.id == jeux[0]

    def test_revenir_sur_un_jeu_retrouve_son_folio(self, fenetre_carnet):
        """Ludo, 2026-12-30 : « changer de jeu et revenir on dirait que tout doit se recharger »."""
        from src.ui.title_bar import CARNET
        win, jeux = fenetre_carnet
        win._on_onglet(CARNET)
        page = win._pages.page
        page.montrer(jeux[0])
        avant = page._folio
        page.montrer(jeux[1])
        assert page._folio is not avant and page._folio.game.id == jeux[1]
        page.montrer(jeux[0])
        assert page._folio is avant and page._pile.currentWidget() is avant

    def test_une_sauvegarde_ecrite_rebatit_le_folio_de_son_jeu(self, fenetre_carnet, monkeypatch):
        from src.core import sauvegardes
        from src.ui.title_bar import CARNET
        win, jeux = fenetre_carnet
        win._on_onglet(CARNET)
        page = win._pages.page
        page.montrer(jeux[0])
        avant = page._folio
        page.montrer(jeux[1])
        monkeypatch.setattr(sauvegardes, "releve", lambda _spec: {"Save0.usa": sauvegardes.Etat(1.0, None)})
        page.montrer(jeux[0])
        assert page._folio is not avant and page._pile.indexOf(avant) == -1

    def test_le_folio_remplace_ou_detruit_arrete_son_travail(self, fenetre_carnet, monkeypatch):
        """Audit du 2026-10-29 : le `done` du folio n'était jamais appelé depuis
        le Carnet, et le fil de HP4 décodait les illustrations d'une page
        détruite. Le faux est posé sur l'INSTANCE (règle 12)."""
        from src.ui.title_bar import CARNET
        win, jeux = fenetre_carnet
        win._on_onglet(CARNET)
        page = win._pages.page
        monkeypatch.setattr("src.core.memoire.vues_gardees", lambda: 1)
        page.montrer(jeux[0])
        appels = []
        page._folio.arreter = lambda: appels.append("remplace")
        page.montrer(jeux[1])
        page._folio.arreter = lambda: appels.append("ferme")
        page.done(0)
        assert appels == ["remplace"], "fermé, le Carnet garde son folio"
        win._pages.oublier()
        assert appels == ["remplace", "ferme"]

    def test_changer_de_jeu_apres_le_releve_montre_le_folio(self, fenetre_carnet):
        """Bug vu par Ludo le 2026-10-24 : retirer l'ancien folio faisait passer
        la pile sur le Relevé, et la page croyait alors être dans le Relevé."""
        from src.ui.carnet_page import FOLIO, RELEVE
        from src.ui.folio_page import FolioPage
        from src.ui.title_bar import CARNET
        win, jeux = fenetre_carnet
        win._on_onglet(CARNET)
        page = win._pages.page
        page.rubrique(RELEVE)
        page.rubrique(FOLIO)
        page._boutons[jeux[1]].click()
        assert isinstance(page._pile.currentWidget(), FolioPage)
        assert page._pile.currentWidget().game.id == jeux[1]

    def test_le_lien_de_la_fiche_souligne_l_onglet(self, fenetre_carnet):
        from src.ui.carnet_page import CarnetPage
        from src.ui.title_bar import CARNET
        win, jeux = fenetre_carnet
        win._detail.game = next(e.game for e in win.manager.get_games() if e.game.id == jeux[1])
        win._detail.ouvrir_folio()
        page = win._pages.page
        assert isinstance(page, CarnetPage) and page.jeu == jeux[1]
        assert win._title_bar.onglet(CARNET).isChecked()

    def test_echap_dans_le_folio_ferme_le_carnet(self, fenetre_carnet, qtbot):
        from src.ui.title_bar import CARNET
        win, _jeux = fenetre_carnet
        win.show()
        qtbot.waitExposed(win)
        win._on_onglet(CARNET)
        page = win._pages.page
        qtbot.keyClick(page._folio, Qt.Key.Key_Escape)
        assert win._pages.page is None

    def test_sans_jeu_installe(self, make_window, monkeypatch):
        from src.core.game_manager import GameManager
        from src.ui.title_bar import CARNET
        monkeypatch.setattr(GameManager, "is_installed", lambda self, j: False)
        win = make_window()
        win._on_onglet(CARNET)
        page = win._pages.page
        assert page._pile.currentWidget() is page._vide and page._choix.isHidden()


class TestCaptures:
    def test_rubrique_captures(self, make_window):
        from src.ui.galerie_page import GaleriePage
        from src.ui.mediatheque import CAPTURES
        from src.ui.title_bar import COLLECTIONS
        win = make_window()
        win._on_onglet(COLLECTIONS)
        page = win._pages.page
        assert page.rubrique_courante == CAPTURES, "l'onglet ouvre sur les captures"
        assert isinstance(page._pile.currentWidget(), GaleriePage)
        # Les pastilles des Collections restent, avec « Tous » : la Galerie n'a plus les siennes
        # (audit UI col12).
        assert not page._jeux.isHidden() and page._galerie()._filtres == {}
        assert win._title_bar.onglet(COLLECTIONS).isChecked()
        page.accept()
        assert win._pages.page is None


class TestDefis:
    def test_la_rubrique_suit_le_jeu_choisi(self, fenetre_carnet):
        from src.ui.carnet_page import DEFIS
        from src.ui.defis_page import DefisPage
        from src.ui.title_bar import CARNET
        win, jeux = fenetre_carnet
        win._on_onglet(CARNET)
        page = win._pages.page
        page.rubrique(DEFIS)
        assert isinstance(page._pile.currentWidget(), DefisPage)
        assert not page._choix.isHidden(), "les défis se lisent jeu par jeu"
        avant = page._defis
        page._boutons[jeux[1]].click()
        assert page.rubrique_courante == DEFIS
        assert page._pile.currentWidget() is page._defis and page._defis is not avant
        assert page._defis.game.id == jeux[1]
        # Le folio caché ne se bâtit plus en coulisse : 150 à 630 ms par clic (audit UI, 2026-11-13).
        assert page._folio is None
        from src.ui.carnet_page import FOLIO
        page.rubrique(FOLIO)
        assert page._folio is not None and page._folio.game.id == jeux[1]


def test_le_releve_prend_la_hauteur_de_la_fenetre(fenetre_carnet, qtbot):
    """car14 (2026-11-13) : à 1920×1080, le bas de la page restait vide sous des timbres."""
    from src.ui.carnet_page import RELEVE
    from src.ui.stats_releve import _HAUTEUR_LIGNE
    from src.ui.title_bar import CARNET
    win, _jeux = fenetre_carnet
    win.show()
    win.resize(1920, 1080)
    win._on_onglet(CARNET)
    page = win._pages.page
    page.rubrique(RELEVE)
    releve = page._releve._releve
    qtbot.waitUntil(lambda: releve.hauteur_ligne > _HAUTEUR_LIGNE, timeout=3000)
    zone = page._releve._zone
    assert page._releve._contenu.height() <= zone.viewport().height() + 1, "rien ne défile pour autant"


@pytest.mark.parametrize("langue", ["fr", "en", "es", "pl"])
def test_le_releve_ne_coupe_ni_duree_ni_date(qtbot, langue):
    """En polonais, « 15 godz. 05 min » et « 14 października 2026 » débordaient de leurs colonnes."""
    from datetime import date
    from types import SimpleNamespace

    from src.core import i18n
    from src.ui import stats_releve

    i18n.set_language(langue)
    jeu = SimpleNamespace(id="hp5", name="Harry Potter", annee=5, cover_image="")
    releve = stats_releve._Releve([SimpleNamespace(game=jeu)], {"hp5": 15 * 3600 + 300}, {"hp5": 14},
                                  {"hp5": date(2025, 9, 28)}, {}, set())
    qtbot.addWidget(releve)
    releve.resize(900, 200)
    releve.show()
    for lbl in releve._lignes[0].findChildren(QLabel):
        if lbl.text() and not isinstance(lbl, stats_releve._Nom):
            assert lbl.width() >= lbl.sizeHint().width(), lbl.text()
