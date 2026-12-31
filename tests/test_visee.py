"""Viser d'un clic (HP1 à HP3, issue #67) : une ligne d'alias de `User.ini`, posée au lancement."""

from pathlib import Path
from unittest.mock import patch

import pytest
from PyQt6.QtWidgets import QComboBox

from src.core import pre_launch, visee
from src.core.config import Config
from src.core.game_data import load_catalog
from src.core.game_manager import GameManager
from src.ui.game_settings_dialog import GameSettingsDialog
from src.ui.toggle_switch import ToggleSwitch

# Les deux alias tels que les trois jeux les livrent (relevés dans leurs `User.ini`).
FIRE = 'Aliases[0]=(Command="Button bFire | Fire",Alias=Fire)\r\n'
ALTFIRE = 'Aliases[1]=(Command="Button bAltFire | AltFire",Alias=AltFire)\r\n'
INI = ("[DefaultPlayer]\r\nName=Frédéric\r\n[Engine.Input]\r\n" + FIRE + ALTFIRE
       + "LeftMouse=AltFire | Button bBroomBrake\r\n")
UN_CLIC = {"hp1": (ALTFIRE, ALTFIRE.replace("Button", "Toggle")),
           "hp2": (ALTFIRE, ALTFIRE.replace("Button", "Toggle")),
           "hp3": (FIRE, FIRE.replace("Button", "Toggle"))}


def _jeu(ident):
    return next(g for g in load_catalog().games if g.id == ident)


@pytest.fixture
def pose(tmp_path, monkeypatch):
    """(le jeu, sa config, son `User.ini` là où le catalogue le nomme)."""
    docs = (tmp_path / "Documents").resolve()
    monkeypatch.setattr("src.core.pre_launch.get_documents_dir", lambda: docs)

    def _pose(ident) -> tuple:
        game, config = _jeu(ident), Config(install_path=tmp_path / "Jeux")
        ini: Path | None = pre_launch.resolve_safe_path(visee._fichier(game), game, config)
        assert ini is not None and ini.name == "User.ini"
        ini.parent.mkdir(parents=True)
        ini.write_bytes(INI.encode(pre_launch._INI_ENCODING))
        return game, config, ini
    return _pose


@pytest.mark.parametrize("ident", UN_CLIC)
def test_une_seule_ligne_change_et_revient(pose, ident):
    game, config, ini = pose(ident)
    origine, un_clic = UN_CLIC[ident]
    config.visee_d_un_clic[ident] = True
    assert visee.appliquer(game, config)
    assert ini.read_bytes().decode(pre_launch._INI_ENCODING) == INI.replace(origine, un_clic)
    config.visee_d_un_clic[ident] = False
    assert visee.appliquer(game, config)
    assert ini.read_bytes().decode(pre_launch._INI_ENCODING) == INI


def test_jamais_regle_rien_n_est_ecrit(pose):
    game, config, ini = pose("hp1")
    assert not visee.appliquer(game, config)
    assert ini.read_bytes().decode(pre_launch._INI_ENCODING) == INI


def test_les_autres_jeux_n_ont_pas_ce_reglage():
    assert {g.id for g in load_catalog().games if visee.gere(g)} == set(UN_CLIC)


@pytest.mark.parametrize("nom, champ", [("Viser d'un clic", "visee_d_un_clic"),
                                        ("Nom de celui qui parle", "noms_dialogues")])
def test_le_reglage_du_jeu_s_enregistre_pour_lui_seul(qtbot, tmp_path, nom, champ):
    with patch("src.core.config.CONFIG_FILE_PATH", tmp_path / "config.json"):
        config = Config(install_path=tmp_path, cache_path=tmp_path / ".cache")
        dlg = GameSettingsDialog(_jeu("hp3"), GameManager(config), lambda c: True)
        qtbot.addWidget(dlg)
        dlg.ouvrir_onglet("jeu")
        bascule = next(b for b in dlg.findChildren(ToggleSwitch) if b.accessibleName() == nom)
        assert not bascule.isChecked()
        bascule._basculer()
        assert getattr(Config.load(), champ) == {"hp3": True}


def test_le_ton_attend_le_nom_et_manque_a_hp1(qtbot, tmp_path):
    with patch("src.core.config.CONFIG_FILE_PATH", tmp_path / "config.json"):
        for ident in ("hp1", "hp2"):
            dlg = GameSettingsDialog(_jeu(ident), GameManager(Config(install_path=tmp_path)), lambda c: True)
            qtbot.addWidget(dlg)
            dlg.ouvrir_onglet("jeu")
            bascules = {b.accessibleName(): b for b in dlg.findChildren(ToggleSwitch)}
            assert ("Ton de la voix" in bascules) == (ident == "hp2")
        ton = bascules["Ton de la voix"]
        assert not ton.isEnabled()
        bascules["Nom de celui qui parle"]._basculer()
        assert ton.isEnabled()
        ton._basculer()
        assert Config.load().ton_dialogues == {"hp2": True}


def test_les_boutons_des_conseils_suivent_la_manette_sauf_choix_du_joueur(qtbot, tmp_path):
    with patch("src.core.config.CONFIG_FILE_PATH", tmp_path / "config.json"):
        config = Config(install_path=tmp_path, cache_path=tmp_path / ".cache")
        dlg = GameSettingsDialog(_jeu("hp3"), GameManager(config), lambda c: True)
        qtbot.addWidget(dlg)
        dlg.ouvrir_onglet("jeu")
        liste = next(c for c in dlg.findChildren(QComboBox)
                     if c.accessibleName() == "Boutons de la manette dans les conseils")
        assert liste.currentData() is None
        for rang, attendu in ((1, {"hp3": True}), (2, {"hp3": False}), (0, {})):
            liste.setCurrentIndex(rang)
            assert Config.load().boutons_dialogues == attendu


def test_une_course_se_joue_avec_la_visee_du_jeu(pose):
    game, config, ini = pose("hp3")
    config.visee_d_un_clic["hp3"] = True
    assert visee.appliquer(game, config)
    with patch("src.core.mode_course.en_cours", return_value=[object()]):
        assert visee.appliquer(game, config)
    assert ini.read_bytes().decode(pre_launch._INI_ENCODING) == INI
