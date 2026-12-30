"""`fonds_prets` : sur un PC lent, les fonds de l'accueil se relisent déjà décodés, identiques au pixel."""

import os

import pytest
from PyQt6.QtCore import QSize
from PyQt6.QtGui import QImage

from src.core import config, effets
from src.core.config import ASSETS_DIR
from src.ui import background_widget, fonds_prets

ECRAN = QSize(1366, 768)
FOND = ASSETS_DIR / "backgrounds" / "hp4_bg.jpg"


@pytest.fixture
def lent(qapp, tmp_path, monkeypatch):
    """Effets coupés, dossier du launcher neuf, écriture tout de suite."""
    monkeypatch.setattr(config, "CONFIG_FILE_PATH", tmp_path / "_Launcher" / "config.json")
    monkeypatch.setattr(effets, "_animes", False)
    monkeypatch.setattr(fonds_prets, "garder_plus_tard", fonds_prets.garder)
    return tmp_path / "_Launcher" / "cache" / "fonds"


def test_relu_identique_sans_redecoder(lent, monkeypatch):
    premier = background_widget._decoder(str(FOND), ECRAN)
    assert [f.name.partition("-")[0] for f in lent.iterdir()] == ["hp4_bg"]
    monkeypatch.setattr(background_widget.QImageReader, "read", lambda _s: pytest.fail("décodé une seconde fois"))
    second = background_widget._decoder(str(FOND), ECRAN)
    assert second == premier and second.format() == premier.format()


def test_effets_animes_rien_sur_le_disque(lent, monkeypatch):
    monkeypatch.setattr(effets, "_animes", True)
    assert not background_widget._decoder(str(FOND), ECRAN).isNull()
    assert not lent.exists()


@pytest.mark.parametrize("abimer", [lambda o: o[:-1], lambda o: b"", lambda o: b"P5" + o[2:], lambda o: bytes(len(o))])
def test_un_fichier_abime_se_redecode_et_se_refait(lent, abimer):
    bon = background_widget._decoder(str(FOND), ECRAN)
    garde = next(lent.iterdir())
    octets = garde.read_bytes()
    garde.write_bytes(abimer(octets))
    assert background_widget._decoder(str(FOND), ECRAN) == bon
    assert garde.read_bytes() == octets


def test_une_autre_taille_d_ecran_remplace_l_ancienne(lent):
    background_widget._decoder(str(FOND), ECRAN)
    background_widget._decoder(str(FOND), QSize(1280, 720))
    background_widget._decoder(str(ASSETS_DIR / "backgrounds" / "hp5_bg.jpg"), ECRAN)
    (lent / "tmpabc.tmp").write_bytes(b"un arret au milieu")
    background_widget._decoder(str(FOND), ECRAN)
    assert sorted(f.name.partition("-")[0] for f in lent.iterdir()) == ["hp4_bg", "hp5_bg"]


def test_une_image_remplacee_ne_ressort_pas(lent, tmp_path):
    source = tmp_path / "x_bg.png"
    image = QImage(64, 32, QImage.Format.Format_RGB32)
    for couleur in (0xFF112233, 0xFF445566):
        image.fill(couleur)
        source.unlink(missing_ok=True)
        assert image.save(str(source))
        os.utime(source, ns=(couleur, couleur))
        assert background_widget._decoder(str(source), ECRAN).pixel(0, 0) == couleur


def test_un_dossier_refuse_ne_casse_rien(lent):
    lent.parent.mkdir(parents=True)
    lent.write_bytes(b"un fichier a la place du dossier")
    assert not background_widget._decoder(str(FOND), ECRAN).isNull()


def test_l_ecriture_attend_la_fin_du_demarrage(lent, monkeypatch):
    monkeypatch.undo()
    lancees = []

    class Minuterie:
        daemon = False

        def __init__(self, delai, fonction, arguments):
            lancees.append((delai, fonction, len(arguments)))

        def start(self):
            assert self.daemon, "elle ne retient pas la fermeture du launcher"
    monkeypatch.setattr(fonds_prets.threading, "Timer", Minuterie)
    fonds_prets.garder_plus_tard(lent, QImage())
    assert lancees == [(fonds_prets._ATTENTE_S, fonds_prets.garder, 2)]
