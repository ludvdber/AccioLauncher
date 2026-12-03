"""Les aperçus avant/après de la page Image (`core/apercus_image.py`, `ui/comparateur_image.py`)."""

import json

from PIL import Image

from src.core import apercus_image
from src.core.apercus_image import Apercu


def _dossier(tmp_path, index, fichiers=("lissage_accio.jpg", "lissage_autre.jpg")):
    (tmp_path / "hp5").mkdir()
    for nom in fichiers:
        Image.new("RGB", (64, 36), (40, 60, 90)).save(tmp_path / "hp5" / nom)
    (tmp_path / "index.json").write_text(json.dumps(index), encoding="utf-8")
    return tmp_path


class TestApercu:
    def test_un_reglage_qui_a_ses_deux_images(self, tmp_path):
        d = _dossier(tmp_path, {"hp5": {"lissage": {"autre": "Coupé"}}})
        a = apercus_image.apercus("hp5", "lissage", d)
        assert a == (Apercu(d / "hp5" / "lissage_accio.jpg", d / "hp5" / "lissage_autre.jpg", "Coupé"),)

    def test_rien_pour_un_autre_jeu_ou_un_autre_reglage(self, tmp_path):
        d = _dossier(tmp_path, {"hp5": {"lissage": {"autre": "Coupé"}}})
        assert apercus_image.apercus("hp4", "lissage", d) == ()
        assert apercus_image.apercus("hp5", "halo", d) == ()

    def test_une_image_manquante_ne_montre_rien(self, tmp_path):
        d = _dossier(tmp_path, {"hp5": {"lissage": {"autre": "Coupé"}}}, fichiers=("lissage_accio.jpg",))
        assert apercus_image.apercus("hp5", "lissage", d) == ()

    def test_un_index_absent_ou_mal_forme_ne_leve_pas(self, tmp_path):
        assert apercus_image.apercus("hp5", "lissage", tmp_path) == ()
        (tmp_path / "index.json").write_text("{pas du json", encoding="utf-8")
        assert apercus_image.apercus("hp5", "lissage", tmp_path) == ()
        (tmp_path / "index.json").write_text(json.dumps({"hp5": {"lissage": {"autre": 3}}}), encoding="utf-8")
        assert apercus_image.apercus("hp5", "lissage", tmp_path) == ()

    def test_un_libelle_hors_liste_n_est_pas_montre(self, tmp_path):
        """Il ne s'afficherait qu'en français : pas de traduction sans littéral dans le code."""
        d = _dossier(tmp_path, {"hp5": {"lissage": {"autre": "Inventé"}}})
        assert apercus_image.apercus("hp5", "lissage", d) == ()

    def test_chaque_libelle_est_traduit(self):
        for langue in ("en", "es"):
            textes = json.loads((apercus_image.ASSETS_DIR.parent / "src" / "data" / "i18n" / f"{langue}.json").read_text(encoding="utf-8"))["strings"]
            assert all(lib in textes for lib in apercus_image.LIBELLES), langue

    def test_les_apercus_livres_ont_tous_leurs_images(self):
        """Chaque entrée de l'index livré a ses deux images, et son libellé est traduit."""
        index = json.loads((apercus_image.DOSSIER / "index.json").read_text(encoding="utf-8"))
        en = json.loads((apercus_image.ASSETS_DIR.parent / "src" / "data" / "i18n" / "en.json").read_text(encoding="utf-8"))["strings"]
        assert index, "aucun aperçu livré"
        for jeu, reglages in index.items():
            for ident, fiche in reglages.items():
                assert apercus_image.apercus(jeu, ident), (jeu, ident)
                assert fiche["autre"] in en, fiche["autre"]


class TestComparateur:
    def test_cache_sans_apercu_montre_avec(self, qtbot, tmp_path):
        from src.ui.comparateur_image import Comparateur
        d = _dossier(tmp_path, {"hp5": {"lissage": {"autre": "Coupé"}}})
        c = Comparateur(264)
        qtbot.addWidget(c)
        assert c.isHidden()
        c.montrer(apercus_image.apercus("hp5", "lissage", d))
        assert not c.isHidden()
        c.montrer(())
        assert c.isHidden()

    def test_le_trait_ne_bouge_que_tire_et_reste_en_place(self, qtbot, tmp_path):
        from PyQt6.QtCore import QPoint, Qt
        from src.ui.comparateur_image import Comparateur
        d = _dossier(tmp_path, {"hp5": {"lissage": {"autre": "Coupé"}}})
        c = Comparateur(264)
        qtbot.addWidget(c)
        c.montrer(apercus_image.apercus("hp5", "lissage", d))
        c.show()
        qtbot.mouseMove(c, QPoint(66, 40))
        assert c._part == 0.5, "le survol ne le bouge pas"
        qtbot.mouseClick(c, Qt.MouseButton.LeftButton, pos=QPoint(66, 40))
        assert abs(c._part - 0.25) < 0.01
        c.montrer(())
        c.montrer(apercus_image.apercus("hp5", "lissage", d))
        assert abs(c._part - 0.25) < 0.01, "il reste où on l'a mis d'un réglage à l'autre"
        assert c.cursor().shape() == Qt.CursorShape.SizeHorCursor

    def test_l_image_s_ouvre_sur_toute_la_fenetre(self, qtbot, tmp_path):
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QDialog, QWidget
        from src.ui.comparateur_image import Comparateur
        d = _dossier(tmp_path, {"hp5": {"lissage": {"autre": "Coupé"}}})
        fenetre = QWidget()
        qtbot.addWidget(fenetre)
        fenetre.resize(1300, 800)
        c = Comparateur(264)
        c.setParent(fenetre)
        c.montrer(apercus_image.apercus("hp5", "lissage", d))
        c._part = 0.3
        fenetre.show()
        qtbot.mouseClick(c.plein, Qt.MouseButton.LeftButton)
        voile = fenetre.findChild(QDialog, "avantApresGrand")
        grand = voile.findChild(Comparateur)
        assert voile.isVisible() and grand.width() > 1200 and grand._part == 0.3
        with qtbot.waitSignal(voile.destroyed):
            qtbot.mouseClick(grand.plein, Qt.MouseButton.LeftButton)

    def test_le_bouton_passe_d_un_endroit_a_l_autre(self, qtbot, tmp_path):
        from PyQt6.QtCore import Qt
        from src.ui.comparateur_image import Comparateur
        d = _dossier(tmp_path, {"hp5": {"lissage": {"autre": "Coupé"}}}, fichiers=(
            "lissage_accio.jpg", "lissage_autre.jpg", "lissage_3_accio.jpg", "lissage_3_autre.jpg", "lissage_2_accio.jpg"))
        vues = apercus_image.apercus("hp5", "lissage", d)
        assert [v.accio.stem for v in vues] == ["lissage_accio", "lissage_3_accio"], "la deuxième n'a qu'une image"
        c = Comparateur(264)
        qtbot.addWidget(c)
        c.montrer(vues)
        c.show()
        assert c.suivant.text() == "1 / 2"
        qtbot.mouseClick(c.suivant, Qt.MouseButton.LeftButton)
        c.montrer(apercus_image.apercus("hp5", "lissage", d))
        assert c._vue == 1 and c.suivant.text() == "2 / 2", "l'endroit choisi reste"
        qtbot.mouseClick(c.suivant, Qt.MouseButton.LeftButton)
        assert c._vue == 0
        c.montrer(vues[:1])
        assert c.suivant.isHidden()
