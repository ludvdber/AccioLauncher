"""La taille du texte de HP3 : quatre nombres de `SAPFont`, à la hauteur de l'écran."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core import texte_hp3, texte_ue1
from src.core.config import Config

GABARIT = "[all]\r\nBigFontName=Arial\r\nBigFontSize={}\r\nMedFontSize={}\r\nSmallFontSize={}\r\nTinyFontSize={}"


@pytest.fixture
def jeu(tmp_path):
    systeme = tmp_path / "HP3" / "system"
    systeme.mkdir(parents=True)
    (systeme / "SAPFont.fre").write_bytes(GABARIT.format(30, 22, 16, 14).encode())
    (systeme / "SAPFont.pol").write_bytes(GABARIT.format(20, 16, 12, 10).encode())
    (systeme / "HpDialog.fre").write_bytes(b"BigFontSize=1")
    game = SimpleNamespace(id="hp3", executable="HP3/system/hppoa.exe")
    return game, Config(install_path=tmp_path), systeme


@pytest.mark.parametrize("hauteur, choix, tailles", [
    (1440, "", (50, 38, 28, 22)), (1080, "", (40, 30, 22, 18)), (480, "", (20, 15, 11, 9)),
    (1440, texte_ue1.ORIGINE, (20, 15, 11, 9)), (1440, "tres_grand", (50, 50, 41, 34)),
    (2160, "", (50, 50, 41, 34)),
])
def test_les_quatre_tailles_suivent_l_ecran(jeu, hauteur, choix, tailles):
    game, config, systeme = jeu
    config.taille_texte["hp3"] = choix
    texte_ue1.appliquer(game, config, hauteur)
    assert (systeme / "SAPFont.fre").read_bytes() == GABARIT.format(*tailles).encode()


def test_chaque_langue_part_de_ses_tailles(jeu):
    game, config, systeme = jeu
    assert texte_ue1.appliquer(game, config, 1080) == 2.0
    assert (systeme / "SAPFont.pol").read_bytes() == GABARIT.format(40, 32, 24, 20).encode()
    assert (systeme / "HpDialog.fre").read_bytes() == b"BigFontSize=1"


def test_deux_lancements_ne_se_cumulent_pas(jeu):
    game, config, systeme = jeu
    texte_ue1.appliquer(game, config, 1440)
    une_fois = (systeme / "SAPFont.fre").read_bytes()
    texte_ue1.appliquer(game, config, 1440)
    assert (systeme / "SAPFont.fre").read_bytes() == une_fois


def test_dossier_absent_ne_leve_pas(tmp_path):
    game = SimpleNamespace(id="hp3", executable="HP3/system/hppoa.exe")
    assert texte_ue1.appliquer(game, Config(install_path=tmp_path), 1440) is None


def test_un_fichier_reecrit_n_est_pas_a_reposer():
    assert texte_hp3.concerne("hp3", Path("HP3/system/SAPFont.fre"))
    assert not texte_hp3.concerne("hp3", Path("HP3/system/HpDialog.fre"))
    assert not texte_hp3.concerne("hp2", Path("HP2/system/SAPFont.fre"))
