"""L'outil des mesures sous Linux borné : ce qui se vérifie sans cgroup."""

import json

import pytest

from src.core.assistant import etapes_a_rattraper
from src.core.config import APP_VERSION
from src.core.game_data import load_catalog
from tools import petite_machine as pm


def test_la_frequence_se_deduit_de_la_duree():
    # 300 millions de tours de 3 cycles en 0,3 s : 3 GHz.
    assert pm.frequence_ghz(0.3, 300_000_000) == pytest.approx(3.0)


def test_les_compteurs_du_noyau():
    assert pm.compteurs("low 0\noom_kill 2\n") == {"low": 0, "oom_kill": 2}


def test_les_lectures_du_disque():
    assert pm.lectures("8:0 rbytes=4096 wbytes=1 rios=2 wios=1\n259:0 rbytes=10 rios=1\n8:16\n") == (4106, 3)


def test_la_maison_preparee_a_tous_les_jeux_et_une_config_muette(tmp_path):
    pm.preparer(tmp_path)
    jeux = tmp_path / "Games" / "AccioLauncher"
    config = json.loads((jeux / "_Launcher" / "config.json").read_text(encoding="utf-8"))
    assert config["son_coupe"] is True and config["discord_presence"] is False
    assert etapes_a_rattraper(config["etapes_assistant"], config["theme"], False) == (), "une question figerait le banc"
    assert config["version_lancee"] == APP_VERSION, "les Nouveautés couvriraient l'accueil"
    catalogue = load_catalog().games
    assert set(config["installed_versions"]) == {jeu.id for jeu in catalogue}
    assert all((jeux / jeu.executable).is_file() for jeu in catalogue)


def test_les_effets_coupes_seulement_a_la_demande(tmp_path):
    for suite, attendu in (([], "auto"), (["non"], "non")):
        maison = tmp_path / attendu
        assert pm.principal(["preparer", str(maison), *suite]) == 0
        config = json.loads((maison / "Games/AccioLauncher/_Launcher/config.json").read_text(encoding="utf-8"))
        assert config["effets_animes"] == attendu


@pytest.mark.parametrize("argv", [["autre"], ["preparer"], ["preparer", "d", "oui"]])
def test_une_commande_inconnue_est_refusee(capsys, argv):
    assert pm.principal(argv) == 2
    assert "preparer DOSSIER" in capsys.readouterr().err
