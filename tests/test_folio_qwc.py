"""Le folio de Quidditch, sur la partie fabriquée de `test_partie_qwc`."""
import pytest

from src.core import folio, folio_qwc
from tests.test_partie_qwc import _partie


def test_cartes_records_et_meilleur_temps(tmp_path):
    chemin = tmp_path / "Harry Potter - CM Quidditch"
    chemin.write_bytes(_partie())
    p = folio_qwc.releve(chemin)
    assert p is not None and p.lu
    assert (p.cartes, p.records) == (2, 1)
    assert [d.numero for d in p.defis] == [1, 2, 3, 4, 5, 6]
    assert p.defis[0].temps == pytest.approx(89.83) and p.defis[1].temps is None
    assert chemin.read_bytes() == _partie(), "lecture seule"


def test_le_meilleur_des_quatre_maisons():
    battre = (1.0, 2.0, 3.0)
    defis = folio_qwc._defis([(0, 0, 3, 80.0, battre), (1, 0, 3, 70.0, battre), (2, 0, 5, 0.0, battre),
                              (3, 0, 3, float("nan"), battre)])
    assert [d.temps for d in defis] == [70.0]


def test_un_fichier_qui_n_est_pas_une_partie(tmp_path):
    chemin = tmp_path / "x"
    chemin.write_bytes(b"\0" * 64)
    p = folio_qwc.releve(chemin)
    assert p is not None and not p.lu
    assert folio_qwc.releve(tmp_path / "absent") is None


@pytest.mark.parametrize("secondes, attendu", [(119.9, "1'59\"9"), (89.83, "1'29\"8"), (27.1, "0'27\"1")])
def test_le_temps_s_ecrit_comme_dans_le_jeu(secondes, attendu):
    assert folio_qwc.chrono(secondes) == attendu


def test_la_page(qtbot, tmp_path, monkeypatch):
    from pathlib import Path

    from PyQt6.QtWidgets import QLabel

    from src.core import sauvegardes
    from src.core.game_data import load_catalog
    from src.ui.folio_jeux import FolioPageQWC, page_folio
    game = next(g for g in load_catalog(Path("src/data/games.json")).games if g.id == "qwc")
    chemin = tmp_path / "Harry Potter - CM Quidditch"
    chemin.write_bytes(_partie())
    monkeypatch.setattr(sauvegardes, "fichiers", lambda _s: {"x": chemin})
    assert "qwc" in folio.JEUX
    page = page_folio(game, tmp_path, integree=True)
    qtbot.addWidget(page)
    assert isinstance(page, FolioPageQWC)
    textes = {lab.text() for lab in page.findChildren(QLabel)}
    assert {"2 / 104", "1'29\"8", "1'59\"9"} <= textes
