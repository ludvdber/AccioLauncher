"""Le folio de Quidditch, sur la partie fabriquée de `test_partie_qwc` et un jeu réduit à ses cartes."""
import struct

import accio_lecteurs
import pytest

from src.core import folio, folio_qwc
from tests.test_partie_qwc import _partie


def test_cartes_records_et_meilleur_temps(tmp_path):
    chemin = tmp_path / "Harry Potter - CM Quidditch"
    chemin.write_bytes(_partie())
    p = folio_qwc.releve(chemin)
    assert p is not None and p.lu
    assert (p.cartes, p.records) == (2, 1)
    assert p.possedees == {(0, 0), (14, 5)}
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


def _ccd(brut: bytes) -> bytes:
    """Un conteneur FKNL dont le flux RefPack ne porte que des littéraux."""
    flux = b"\x15\xfb" + struct.pack(">I", len(brut))
    entiers = len(brut) // 4 * 4
    for i in range(0, entiers, 4):
        flux += b"\xe0" + brut[i:i + 4]
    flux += bytes([0xFC + len(brut) - entiers]) + brut[entiers:]
    return b"FKNL" + struct.pack("<III", 2, 16, len(brut)) + flux


def _langue(textes: dict[int, str]) -> bytes:
    table, corps, debut = b"", b"", 0x18 + 8 * len(textes)
    for cle, texte in textes.items():
        table += struct.pack("<II", cle, debut + len(corps))
        corps += struct.pack("<HH", 0, len(texte)) + texte.encode("utf-16le")
        corps += b"\0" * (-len(corps) % 4)
    return _ccd(b"\0" * 0x18 + table + corps)


def _illustration(nom: str) -> bytes:
    """Une image de 16 × 16 d'une seule couleur, telle que le jeu la range."""
    blocs = struct.pack("<IHH8x", (16 + 256) << 8 | 0x7B, 16, 16) + b"\1" * 256
    blocs += struct.pack("<IH10x", (16 + 1024) << 8 | 0x2A, 256) + bytes(4) + bytes((10, 20, 30, 0)) + bytes(1016)
    blocs += struct.pack("<I", 0x70) + nom.encode() + b"\0"
    return b"SHPI" + struct.pack("<II", 32 + len(blocs), 1) + b"G357" + b"test" + struct.pack("<I", 32) + bytes(8) + blocs


@pytest.fixture
def jeu(tmp_path):
    """Un dossier QWC avec les textes français et les illustrations de Poufsouffle."""
    racine = tmp_path / "QWC"
    lignes = "".join(folio_qwc._TABLE).split()
    textes = {}
    for n, ligne in enumerate(lignes, 1):
        textes[int(ligne[2:10], 16)] = f"Carte n° {n}"
        textes.setdefault(int(ligne[10:], 16), f"Fais {n} ")
    textes |= {cle: f"Équipe {g}" for g, cle in enumerate(folio_qwc._EQUIPES) if cle}
    (racine / "language").mkdir(parents=True)
    (racine / "language" / "FRENCH.ccd").write_bytes(_langue(textes))
    tentes = racine / "frontend" / "TeamTent"
    tentes.mkdir(parents=True)
    (tentes / "VCPC00.ccd").write_bytes(_ccd(b"".join(map(_illustration, (
        "huf_beaters", "huf_chasers", "huf_keeper", "huf_quidcup", "huf_seeker", "huf_sheild", "huf_teammove",
        "huf_teamphoto")))))
    return racine


def test_la_table_a_chaque_carte_une_fois():
    from itertools import pairwise
    lignes = "".join(folio_qwc._TABLE).split()
    places = [(int(x[0], 16), int(x[1], 16)) for x in lignes]
    tailles = [10] * 4 + [4] + [6] * 10
    assert len(lignes) == folio_qwc.CARTES
    assert sorted(places) == [(g, r) for g, t in enumerate(tailles) for r in range(t)]
    assert len({x[2:10] for x in lignes}) == folio_qwc.CARTES
    assert len(folio_qwc._EQUIPES) == 15 and all(a != b for a, b in pairwise(folio_qwc._EQUIPES[5:14]))


def test_catalogue_et_images(jeu, tmp_path):
    cat = folio_qwc.catalogue(jeu, "fr")
    assert (cat.cartes[0].groupe, cat.cartes[0].rang, cat.cartes[0].nom, cat.cartes[0].comment) == (
        0, 0, "Carte n° 1", "Fais 1")
    assert cat.equipes[0] == "Équipe 0" and cat.equipes[4] == ""
    images = folio_qwc.images(jeu, 0, 4)
    assert sorted(images) == list(range(10)), "les trois combinaisons partagent la leur"
    assert images[0] == (4, 4, bytes((10, 20, 30, 255)) * 16)
    assert folio_qwc.images(jeu, 1, 4) == {}
    assert folio_qwc.catalogue(tmp_path / "absent", "fr").cartes == ()


def test_un_ccd_abime_se_refuse(jeu):
    brut = (jeu / "language" / "FRENCH.ccd").read_bytes()
    for abime in (b"", b"BIGF" + brut[4:], brut[:200]):
        with pytest.raises(ValueError):
            accio_lecteurs.textes_ccd(abime, [1])


def test_l_album_montre_les_cartes_gagnees(qtbot, tmp_path, monkeypatch, jeu):
    page = _page(qtbot, tmp_path, monkeypatch)
    assert len(page._cases) == folio_qwc.CARTES and sum(c.trouvee for c in page._cases) == 2
    assert page.carte_montree == 1 and page._fiche_nom.text() == "Carte n° 1"
    assert not page._fiche_image.isHidden() and page._fiche_dates.text() == "Gagnée"
    manquante = next(c for c in page._cases if c.numero == 2)
    manquante.click()
    assert page._fiche_image.isHidden() and page._fiche_texte.text() == "Fais 2"
    for largeur in (980, 1536):
        page.resize(largeur, 700)
        page.show()
        # Les cases se règlent en plusieurs passages : sur une machine chargée, un seul montrait l'état d'avant.
        qtbot.waitUntil(lambda: page._zone.widget().minimumSizeHint().width() <= page._zone.viewport().width())


def _page(qtbot, tmp_path, monkeypatch):
    from pathlib import Path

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
    return page


def test_la_page_sans_le_jeu(qtbot, tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QLabel
    page = _page(qtbot, tmp_path, monkeypatch)
    assert page._cases == []
    textes = {lab.text() for lab in page.findChildren(QLabel)}
    assert {"2 / 104", "1'29\"8", "1'59\"9"} <= textes


def test_la_fiche_montre_la_partie_la_plus_recente(qtbot, tmp_path, jeu):
    """Quidditch n'avait qu'une pastille « Folio » sur sa fiche (Ludo, 2026-12-29)."""
    import os

    from src.ui.resume_partie import BlocFolio, cartes_eventail, phrase_resume
    assert "qwc" in folio.FICHES
    vieille, neuve, abimee = (tmp_path / n for n in ("vieille", "neuve", "abimee"))
    for rang, (chemin, contenu) in enumerate(((vieille, _partie()), (neuve, _partie()), (abimee, b"x" * 40))):
        chemin.write_bytes(contenu)
        os.utime(chemin, (1_000_000 + rang, 1_000_000 + rang))
    resume = folio_qwc.resume({c.name: c for c in (neuve, vieille, abimee)})
    assert resume is not None and resume.releve.chemin == neuve
    assert (resume.trouvees, resume.total, phrase_resume(resume)) == (2, 104, "2 cartes sur 104")
    assert folio_qwc.resume({"abimee": abimee}) is None
    # Les images du groupe 14 manquent à ce jeu réduit : une seule carte, sans erreur.
    cartes = cartes_eventail("qwc", jeu, resume.releve, 1.0)
    assert len(cartes) == 1
    bloc = BlocFolio()
    qtbot.addWidget(bloc)
    bloc.montrer(resume, cartes)
    assert bloc.texte_compte() == "2 cartes sur 104" and bloc._detail.text() == "1 record battu"
