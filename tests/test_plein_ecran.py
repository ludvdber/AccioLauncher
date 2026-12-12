"""Audit plein écran (Ludo, 2026-11-16 : « le launcher est horrible en plein écran ») : la colonne centrée des
pages, les bandeaux qui s'alignent dessus, l'air entre pictogramme et nom, et la langue qui ne fait plus sauter
la carte."""

import pytest

pytest.importorskip("pytestqt")

from PyQt6.QtWidgets import QWidget  # noqa: E402

from src.ui import composants  # noqa: E402


class TestColonneCentree:
    def test_retrait(self):
        assert composants.retrait_de_colonne(1280) == 0
        assert composants.retrait_de_colonne(composants.LARGEUR_PAGE_MAX) == 0
        assert composants.retrait_de_colonne(2048) == (2048 - composants.LARGEUR_PAGE_MAX) // 2

    def test_les_marges_suivent_la_largeur(self, qtbot):
        w = QWidget()
        qtbot.addWidget(w)
        composants.colonne_centree(w)
        w.resize(2048, 600)
        w.show()
        qtbot.waitExposed(w)
        assert w.contentsMargins().left() == w.contentsMargins().right() == 304
        w.resize(1200, 600)
        qtbot.wait(10)
        assert w.contentsMargins().left() == 0


@pytest.fixture
def parametres(qtbot, tmp_path, monkeypatch):
    from src.core.config import Config
    from src.core.game_manager import GameManager
    from src.ui.settings_panel import SettingsDialog
    monkeypatch.setattr("src.core.config.CONFIG_FILE_PATH", tmp_path / "c.json")
    cfg = Config(install_path=tmp_path / "g", cache_path=tmp_path / "g" / "c", langue="fr")
    dlg = SettingsDialog(cfg, GameManager(cfg))
    qtbot.addWidget(dlg)
    yield dlg
    dlg._shutdown_scan()


class TestParametresEnPleinEcran:
    def test_la_page_et_les_pastilles_dans_la_colonne(self, parametres, qtbot):
        from src.ui.composants import MARGES_PAGE
        parametres.resize(2048, 1100)
        parametres.show()
        qtbot.waitExposed(parametres)
        qtbot.wait(30)   # les marges posées au redimensionnement se mettent en page au tour suivant
        retrait = composants.retrait_de_colonne(2048)
        page = parametres._pages.currentWidget().widget().layout().itemAt(0).widget()
        gauche = page.mapTo(parametres, page.rect().topLeft()).x()
        assert gauche == retrait + MARGES_PAGE[0]
        assert parametres._nav.mapTo(parametres, parametres._nav.rect().topLeft()).x() == gauche
        droite = page.mapTo(parametres, page.rect().topRight()).x()
        assert abs((2048 - droite) - gauche) <= 2, "centrée : autant de vide à droite qu'à gauche"

    def test_une_autre_langue_ne_fait_pas_sauter_la_carte(self, parametres, qtbot):
        """« Redémarrez » prend la place de la phrase d'aide au lieu de s'y ajouter (« un effet bizarre »)."""
        parametres.resize(1280, 800)
        parametres.show()
        qtbot.waitExposed(parametres)
        assert parametres._lang_hint.isHidden() and not parametres._lang_desc.isHidden()
        autre = next(i for i in range(parametres._choix_langue.count())
                     if parametres._choix_langue.itemData(i) != "fr")
        parametres._choix_langue.tuiles[autre].click()
        assert not parametres._lang_hint.isHidden() and parametres._lang_desc.isHidden()
        parametres._choix_langue.setCurrentIndex(parametres._choix_langue.findData("fr"))
        assert parametres._lang_hint.isHidden() and not parametres._lang_desc.isHidden()


class TestBandeau:
    def test_le_contenu_s_aligne_sur_la_colonne(self, qtbot):
        from PyQt6.QtWidgets import QLabel, QVBoxLayout
        from src.ui.bandeau_jeu import Bandeau, fond_du_jeu
        bandeau = Bandeau(fond_du_jeu("hp6"))
        qtbot.addWidget(bandeau)
        lay = QVBoxLayout(bandeau)
        lay.setContentsMargins(40, 18, 40, 14)
        lay.addWidget(QLabel("nom"))
        bandeau.resize(2048, 180)
        bandeau.show()
        qtbot.waitExposed(bandeau)
        assert lay.contentsMargins().left() == 40 + composants.retrait_de_colonne(2048)
        bandeau.resize(1280, 180)
        qtbot.wait(10)
        assert lay.contentsMargins().left() == 40

    def test_l_image_du_jeu_s_arrete_au_bord_de_la_colonne(self, qtbot):
        """Ancrée au bord de la fenêtre, l'image laissait un trou noir entre le nom et elle dès 2 048 px
        (Ludo, 2026-12-12) : elle finit au bord droit de la colonne, et couvre sa moitié droite."""
        from PyQt6.QtCore import QSize
        from src.ui.bandeau_jeu import Bandeau, fond_du_jeu, hauteur_bandeau
        chemin = fond_du_jeu("hp6")
        if not chemin.is_file():
            pytest.skip("fonds absents")
        bandeau = Bandeau(chemin)
        qtbot.addWidget(bandeau)
        bandeau.resize(QSize(2560, 180))
        bandeau.show()
        qtbot.waitExposed(bandeau)
        assert bandeau.height() == hauteur_bandeau(2560)
        fond = bandeau._fond()
        assert fond is not None
        image = fond.toImage()
        retrait = composants.retrait_de_colonne(2560)
        y = image.height() // 3
        assert image.pixelColor(retrait + composants.LARGEUR_PAGE_MAX * 3 // 4, y).name() != "#060611"
        assert image.pixelColor(retrait + composants.LARGEUR_PAGE_MAX + 8, y).name() == "#060611"

    def test_le_nom_s_arrete_avant_l_image(self, qtbot):
        from PyQt6.QtWidgets import QPushButton
        from src.ui.bandeau_jeu import bandeau_du_jeu

        class Jeu:
            id, name = "hp6", "Harry Potter et le Prince de sang-mêlé"
        bandeau, nom, _rangee = bandeau_du_jeu(Jeu(), QPushButton("Bibliothèque"))
        qtbot.addWidget(bandeau)
        bandeau.resize(2560, 200)
        bandeau.show()
        qtbot.waitExposed(bandeau)
        assert nom.maximumWidth() == composants.LARGEUR_PAGE_MAX // 2 - 50


class TestPictogrammes:
    def test_de_l_air_entre_le_pictogramme_et_le_nom(self, qtbot):
        from src.ui.bandeau_jeu import pastille_rubrique
        b = pastille_rubrique("À propos", "infos")
        qtbot.addWidget(b)
        assert b.iconSize().width() == 16 + composants.ECART_PICTO
        pm = b.icon().pixmap(b.iconSize())
        assert pm.width() >= (16 + composants.ECART_PICTO) * pm.devicePixelRatio() - 1


class TestDefis:
    def test_la_tuile_du_compte_reste_a_sa_taille(self, qtbot):
        """Extensible, la tuile « 2 / 5 » prenait la place libre : un cadre vide de 500 × 240 px."""
        from types import SimpleNamespace
        from src.ui.defis_page import _LARGEUR_TUILE, DefisPage
        page = DefisPage(SimpleNamespace(id="hp1", name="HP1", sauvegardes=None))
        qtbot.addWidget(page)
        page.resize(1440, 1000)
        page.show()
        qtbot.waitExposed(page)
        tuile = next(w for w in page.findChildren(QWidget, "tuile"))
        assert tuile.width() <= _LARGEUR_TUILE
        assert tuile.height() <= tuile.sizeHint().height() + 2
