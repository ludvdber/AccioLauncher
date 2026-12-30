"""La fin d'un import, pour CHAQUE jeu du catalogue : l'écran tient à toutes les largeurs.

Les onze langues de Quidditch sur une seule rangée élargissaient la page, qui se recentrait, donc s'élargissait encore :
pile débordée dans Qt, launcher fermé sans un mot (Ludo, 2026-12-29).
"""
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("pytestqt")

from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget  # noqa: E402

from src.core.game_data import load_catalog  # noqa: E402
from src.core.import_copie import FichierCible, Plan  # noqa: E402
from src.core.import_preparation import Analyse  # noqa: E402
from src.ui import composants, page_import  # noqa: E402
from src.ui.import_copie_ui import FINI, SessionImport  # noqa: E402

JEUX = {g.id: g for g in load_catalog(Path("src/data/games.json")).games}


@pytest.mark.parametrize("jeu", sorted(JEUX))
def test_l_ecran_de_fin_tient_a_toutes_les_largeurs(qtbot, tmp_path, jeu):
    game = JEUX[jeu]
    langues = list(game.langues.languages) if game.langues is not None else []
    manager = SimpleNamespace(langues_disponibles=lambda _g: langues,
                              game_language=lambda _g: langues[0].code if langues else "")
    session = SessionImport(game, SimpleNamespace(jeu=jeu, dossier_jeu=jeu), tmp_path, manager)
    page = page_import.ImportPage(session)
    qtbot.addWidget(page)
    session.etat = FINI
    for largeur, hauteur in ((1920, 1080), (1536, 800), (1100, 700), composants.TAILLE_MINIMALE_PAGE):
        page.resize(largeur, hauteur)
        page.show()
        page._montrer()
        radios = getattr(page, "_radios", {})
        # La barre de défilement arrive quelques tours de boucle après la page, et la rangée des langues est écrasée
        # entre-temps : laisser passer ce moment, puis exiger l'écran posé.
        qtbot.wait(50)
        qtbot.waitUntil(lambda rs=radios: all(r.parentWidget().rect().contains(r.geometry()) for r in rs.values()), timeout=3000)
        assert page.width() == largeur
        assert len(radios) == (len(langues) if len(langues) > 1 else 0)
        for radio in radios.values():
            assert radio.width() >= radio.sizeHint().width(), "un nom de langue coupé"
            assert radio.parentWidget().rect().contains(radio.geometry())
            assert radio.mapTo(page, radio.rect().topRight()).x() < largeur


def _page(qtbot, tmp_path):
    session = SessionImport(JEUX["qwc"], SimpleNamespace(jeu="qwc", dossier_jeu="QWC"), tmp_path, None)
    page = page_import.ImportPage(session)
    qtbot.addWidget(page)
    return page, session


def test_choisir_le_dossier_de_l_archive_retient_l_archive(qtbot, tmp_path, monkeypatch):
    (tmp_path / "qwc.7z").write_bytes(b"x")
    page, _session = _page(qtbot, tmp_path)
    page.choisir(page_import.DOSSIER)
    monkeypatch.setattr(page_import.QFileDialog, "getExistingDirectory", lambda *_a: str(tmp_path))
    page._parcourir()
    assert page._type == page_import.ARCHIVE and page._source == tmp_path / "qwc.7z"
    assert page.sources[page_import.ARCHIVE].isChecked() and page.principal.isEnabled()


def test_l_ecran_de_fin_recapitule_l_import_a_droite(qtbot, tmp_path):
    page, session = _page(qtbot, tmp_path)
    f = FichierCible("a.big", 2048, "0" * 64)
    session.source = tmp_path / "qwc.7z"
    session.analyse = Analyse(None, Plan([(f, None)], [f]), (), "", ())
    session.etat = FINI
    page._montrer()
    textes = [w.text() for w in page.findChildren(QLabel)]
    assert {"qwc.7z", "Depuis votre copie", "D'Accio", "Gardez votre copie"} <= set(textes)


def test_un_contenu_trop_large_ne_se_recentre_pas_sans_fin(qtbot):
    hote = QWidget()
    qtbot.addWidget(hote)
    ligne = QHBoxLayout(hote)
    trop_large = QLabel()
    trop_large.setMinimumWidth(composants.LARGEUR_PAGE_MAX + 60)
    ligne.addWidget(trop_large)
    composants.colonne_centree(hote)
    hote.resize(composants.LARGEUR_PAGE_MAX + 100, 300)
    hote.show()
    qtbot.wait(1)
    assert hote.contentsMargins().left() <= 50
    assert hote.width() == composants.LARGEUR_PAGE_MAX + 100


@pytest.mark.parametrize("antivirus", [True, False])
def test_l_aide_antivirus_seulement_quand_c_est_lui(qtbot, tmp_path, monkeypatch, antivirus):
    page, session = _page(qtbot, tmp_path)
    ouvertes: list[bool] = []
    monkeypatch.setattr(page_import.AideAntivirus, "exec", lambda _a: ouvertes.append(True))
    session._passer(page_import.APPORTER, "Bloqué.", antivirus)
    boutons = [b for b in page.findChildren(QPushButton) if b.text() == "Que faire ?"]
    assert len(boutons) == antivirus
    for b in boutons:
        b.click()
    assert ouvertes == [True] * antivirus


def test_une_place_libre_illisible_n_empeche_pas_l_import(qtbot, tmp_path, monkeypatch):
    """Un disque débranché entre l'analyse et l'écran : la page levait au lieu de se montrer."""
    page, session = _page(qtbot, tmp_path)
    f = FichierCible("a.big", 2048, "0" * 64)
    session.analyse = Analyse(None, Plan([(f, None)], [f]), (), "", ())

    def debranche(_dossier):
        raise OSError("disque débranché")

    monkeypatch.setattr(page_import.shutil, "disk_usage", debranche)
    page.principal, page.poids = QPushButton(page), QLabel(page)
    page._chiffrer()
    assert page.principal.isEnabled()
