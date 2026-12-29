"""« Mise à jour disponible » : la une de la version proposée, lue à son tag (maquette validée le 2026-12-29)."""

import json

import pytest

from src.core import nouveautes

pytest.importorskip("pytestqt")

from PyQt6.QtCore import QRect, Qt  # noqa: E402
from PyQt6.QtWidgets import QLabel  # noqa: E402

from src.core.game_data import load_catalog  # noqa: E402
from src.ui import dialogues_fenetre  # noqa: E402
from src.ui.edition_speciale import EditionSpeciale  # noqa: E402
from src.ui.gazette import LigneChangement  # noqa: E402
from src.ui.stats_releve import _Jaquette  # noqa: E402


def _gazette(**entree) -> str:
    return json.dumps({"versions": [{"version": "9.9", **entree}]})


def _point(titre: str, *jeux: str) -> dict:
    return {"titre": titre, "texte": f"Texte de {titre}.", "jeux": list(jeux)}


def _change(genre: str, texte: str) -> dict:
    return {"genre": genre, "texte": texte}


class TestLaUne:
    def _une(self, **entree) -> nouveautes.Une:
        contenu = nouveautes.lire(_gazette(**entree), "9.9", "fr")
        assert contenu is not None
        return nouveautes.la_une(contenu)

    def test_l_annonce_passe_devant(self):
        une = self._une(annonce={"titre": "Annonce", "paragraphes": ["Un.", "Deux."]},
                        points_forts=[_point("Point", "hp1")])
        assert (une.titre, une.texte, une.jeux) == ("Annonce", "Un.", ())
        assert une.breves == (nouveautes.Changement("nouveau", "Point"),)

    def test_sans_annonce_le_premier_point_fort(self):
        une = self._une(points_forts=[_point("A", "hp1"), _point("B")])
        assert (une.titre, une.texte, une.jeux) == ("A", "Texte de A.", ("hp1",))
        assert [b.texte for b in une.breves] == ["B"]

    def test_des_changements_seuls(self):
        une = self._une(changements=[_change("corrige", "Un défaut. Et son détail."), _change("nouveau", "Neuf.")])
        assert (une.titre, une.texte) == ("Neuf.", "")
        assert une.breves == (nouveautes.Changement("corrige", "Un défaut."),)

    def test_quatre_breves_d_une_phrase(self):
        une = self._une(points_forts=[_point(t) for t in "ABC"],
                        changements=[_change("corrige", f"Phrase {i}, avec la 1.6 dedans. Détail.") for i in range(9)])
        assert [b.texte for b in une.breves] == ["B", "C", "Phrase 0, avec la 1.6 dedans.",
                                                 "Phrase 1, avec la 1.6 dedans."]

    @pytest.mark.parametrize("brut", ["", "{", "[]", "[" * 200_000, '{"versions": 3}', '{"versions": [{"version": "9.9"}]}'])
    def test_illisible_ne_leve_pas(self, brut):
        assert nouveautes.lire(brut, "9.9") is None


def _fenetre(qtbot, brut: str, jeux=()) -> EditionSpeciale:
    contenu = nouveautes.lire(brut, "9.9", "fr")
    assert contenu is not None
    fenetre = EditionSpeciale(None, contenu, "Mécanique.", "Mettre à jour", jeux)
    qtbot.addWidget(fenetre)
    return fenetre


class TestLaFenetre:
    def test_tout_le_texte_tient_sans_vide_ni_barre(self, qtbot):
        long = "Une phrase assez longue pour passer à la ligne au moins une fois dans la feuille, et même deux fois."
        fenetre = _fenetre(qtbot, _gazette(
            annonce={"titre": "Un titre", "paragraphes": [long * 3]},
            changements=[_change("corrige", long), _change("ameliore", long)]))
        fenetre.show()
        qtbot.waitExposed(fenetre)
        assert fenetre.zone.verticalScrollBar().maximum() == 0
        for lbl in fenetre.findChildren(QLabel):
            if lbl.wordWrap():
                assert lbl.height() >= lbl.heightForWidth(lbl.width()), lbl.text()[:40]
        journal = fenetre.feuille.layout()
        assert journal.itemAt(journal.count() - 1).geometry().height() <= 2, "un vide en bas de la feuille"

    def test_les_boutons_restent_visibles_sur_un_petit_ecran(self, qtbot, monkeypatch):
        class Ecran:
            def availableGeometry(self): return QRect(0, 0, 800, 400)
        monkeypatch.setattr(EditionSpeciale, "screen", lambda self: Ecran())
        fenetre = _fenetre(qtbot, _gazette(annonce={"titre": "T", "paragraphes": ["Long. " * 300]}))
        fenetre.show()
        qtbot.waitExposed(fenetre)
        assert fenetre.height() == 360
        assert fenetre.zone.verticalScrollBar().maximum() > 0
        assert fenetre.rect().contains(fenetre.accepter.geometry())

    def test_le_texte_reste_brut(self, qtbot):
        fenetre = _fenetre(qtbot, _gazette(
            nom="<b>N</b>", annonce={"titre": "<img src=x>", "paragraphes": ["<a href='x'>y</a>"]},
            changements=[_change("nouveau", "<b>z</b>")]))
        for lbl in fenetre.findChildren(QLabel):
            if "<" in lbl.text():
                assert lbl.textFormat() == Qt.TextFormat.PlainText, lbl.text()

    @pytest.mark.parametrize("ids", [("hp1",), ("hp4", "hp5", "hp6", "inconnu")])
    def test_les_jaquettes_des_jeux_connus(self, qtbot, ids):
        fenetre = _fenetre(qtbot, _gazette(points_forts=[_point("A", *ids)]), load_catalog().games)
        assert len(fenetre.findChildren(_Jaquette)) == len([i for i in ids if i != "inconnu"])

    def test_echap_remet_a_plus_tard_et_entree_accepte(self, qtbot):
        for touche, resultat in ((Qt.Key.Key_Escape, 0), (Qt.Key.Key_Return, 1)):
            fenetre = _fenetre(qtbot, _gazette(changements=[_change("nouveau", "Neuf.")]))
            fenetre.show()
            qtbot.waitExposed(fenetre)
            qtbot.keyClick(fenetre, touche)
            assert not fenetre.isVisible() and fenetre.result() == resultat


class TestLaQuestion:
    @pytest.mark.parametrize(("auto", "libelle", "mecanique"), [
        (True, "Mettre à jour", "Le launcher se met à jour et redémarre tout seul."),
        (False, "Télécharger", "La page de téléchargement va s'ouvrir dans votre navigateur.")])
    @pytest.mark.parametrize("reponse", [True, False])
    def test_la_gazette_puis_la_reponse(self, qtbot, monkeypatch, auto, libelle, mecanique, reponse):
        vues = []

        def exec_(fenetre):
            vues.append((fenetre.accepter.text(), [lbl.text() for lbl in fenetre.findChildren(QLabel)],
                         len(fenetre.findChildren(LigneChangement))))
            (fenetre.accepter if reponse else fenetre.plus_tard).click()
            return fenetre.result()
        monkeypatch.setattr(EditionSpeciale, "exec", exec_)
        brut = _gazette(points_forts=[_point("Gros titre"), _point("B")])
        assert dialogues_fenetre.proposer_mise_a_jour(None, "9.9", brut, auto) is reponse
        bouton, textes, breves = vues[0]
        assert bouton == libelle and mecanique in textes and "Gros titre" in textes and breves == 1
