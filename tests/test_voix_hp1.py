"""Les voix de HP1 à 44 100 Hz : une clé de `HP.ini`, posée au lancement."""

from unittest.mock import patch

from src.core import pre_launch, voix_hp1
from src.core.config import Config
from src.core.game_data import load_catalog
from src.core.game_manager import GameManager
from src.ui.game_settings_dialog import GameSettingsDialog
from src.ui.toggle_switch import ToggleSwitch

INI = ("[Audio.GenericAudioSubsystem]\r\nOutputRate=22050Hz\r\n"
       "[Galaxy.GalaxyAudioSubsystem]\r\nUseFilter=True\r\nOutputRate=22050Hz\r\nMusicVolume=128\r\n")


def _jeu(ident):
    return next(g for g in load_catalog().games if g.id == ident)


def test_la_frequence_change_et_revient(tmp_path, monkeypatch):
    docs = (tmp_path / "Documents").resolve()
    monkeypatch.setattr(pre_launch, "get_documents_dir", lambda: docs)
    ini = docs / "Harry Potter" / "HP.ini"
    ini.parent.mkdir(parents=True)
    ini.write_bytes(INI.encode("ascii"))
    game, config = _jeu("hp1"), Config(install_path=tmp_path / "Jeux")
    assert not voix_hp1.appliquer(game, config), "jamais réglé : rien n'est écrit"
    config.voix_claires = True
    assert voix_hp1.appliquer(game, config)
    assert ini.read_bytes().decode("ascii") == INI.replace(
        "UseFilter=True\r\nOutputRate=22050Hz", "UseFilter=True\r\nOutputRate=44100Hz")
    config.voix_claires = False
    assert voix_hp1.appliquer(game, config)
    assert ini.read_bytes().decode("ascii") == INI
    assert not voix_hp1.appliquer(_jeu("hp2"), config)


def test_le_reglage_est_dans_hp1_seul_et_s_enregistre(qtbot, tmp_path):
    with patch("src.core.config.CONFIG_FILE_PATH", tmp_path / "config.json"):
        config = Config(install_path=tmp_path, cache_path=tmp_path / ".cache")
        for ident in ("hp2", "hp1"):
            dlg = GameSettingsDialog(_jeu(ident), GameManager(config), lambda c: True)
            qtbot.addWidget(dlg)
            dlg.ouvrir_onglet("jeu")
            trouves = [b for b in dlg.findChildren(ToggleSwitch) if b.accessibleName() == "Voix plus claires"]
            assert len(trouves) == (ident == "hp1")
        assert not trouves[0].isChecked()
        trouves[0]._basculer()
        assert Config.load().voix_claires is True
