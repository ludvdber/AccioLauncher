"""Les langues des sous-titres de HP1 à HP3 : celle des voix ou une autre, et une deuxième à la suite."""

from pathlib import Path
from unittest.mock import patch

import pytest

from src.core import import_maj, manette_lecture, sous_titres
from src.core.config import Config
from src.core.game_data import load_catalog
from src.core.game_manager import GameManager
from src.ui.game_settings_dialog import GameSettingsDialog

# Des répliques inventées : les textes des jeux ne sont pas dans le dépôt.
TEXTES = {".Fre": ("Viens !", "Œuf"), ".int": ("Come on!", "Egg"), ".Dut": ("Kom op!", "Ei")}


@pytest.fixture
def hp3(tmp_path, monkeypatch):
    monkeypatch.setattr(manette_lecture, "manette_branchee", lambda: False)
    systeme = tmp_path / "HP3" / "system"
    sons = tmp_path / "HP3" / "sounds"
    systeme.mkdir(parents=True)
    sons.mkdir()
    game = next(g for g in load_catalog().games if g.id == "hp3")
    for suffixe, (un, deux) in TEXTES.items():
        for nom in ("HpDialog", "BumpDialog"):
            (systeme / (nom + suffixe)).write_bytes(
                f'\ufeff[All]\r\npc_ron_a_1=[Joy]{un}\r\nPC_Her_a_2="{deux}"\r\nPC_Emo_a=[Joy]\r\n'.encode("utf-16-le"))
    for langue in game.langues.languages:
        if sous_titres._suffixe(langue) in {s.lower() for s in TEXTES}:
            (tmp_path / langue.requires_file).write_bytes(b"x")
    config = Config(install_path=tmp_path, cache_path=tmp_path / ".cache")
    config.game_language["hp3"] = "fr"
    return game, config, systeme


def _contenu(dossier: Path) -> dict[str, bytes]:
    return {f.name: f.read_bytes() for f in dossier.iterdir()}


def _dialogue(fichier: Path) -> str:
    return fichier.read_bytes().decode("utf-16").split("\r\n[AccioOriginal]")[0]


def test_deux_langues_puis_retour_a_l_original(hp3):
    game, config, systeme = hp3
    avant = _contenu(systeme)
    config.sous_titres_deux["hp3"] = "nl"
    assert sous_titres.appliquer(game, config) == 2
    assert _dialogue(systeme / "HpDialog.Fre") == (
        '[All]\r\npc_ron_a_1=[Joy]Viens !|[NL] Kom op!\r\nPC_Her_a_2="Œuf|[NL] Ei"\r\nPC_Emo_a=[Joy]\r\n')
    assert sous_titres.appliquer(game, config) == 0, "rien à réécrire au lancement suivant"
    config.sous_titres_deux.clear()
    assert sous_titres.appliquer(game, config) == 2
    assert _contenu(systeme) == avant


def test_les_sous_titres_dans_d_autres_langues_que_la_voix(hp3):
    game, config, systeme = hp3
    avant = _contenu(systeme)
    config.sous_titres["hp3"], config.sous_titres_deux["hp3"] = "nl", "en"
    config.noms_dialogues["hp3"] = True
    sous_titres.appliquer(game, config)
    assert "[Joy]Kom op!|[EN] Come on!\r\n" in _dialogue(systeme / "HpDialog.Fre")
    # La voix passe à l'anglais : le français retrouve son texte, l'anglais prend les deux autres.
    config.game_language["hp3"] = "en"
    config.sous_titres["hp3"], config.sous_titres_deux["hp3"] = "fr", "nl"
    sous_titres.appliquer(game, config)
    assert "[Joy]Ron : Viens !|[NL] Kom op!\r\n" in _dialogue(systeme / "HpDialog.int")
    assert "AccioOriginal" not in (systeme / "HpDialog.Fre").read_bytes().decode("utf-16")
    config.sous_titres.clear()
    config.sous_titres_deux.clear()
    config.noms_dialogues["hp3"] = False
    sous_titres.appliquer(game, config)
    assert _contenu(systeme) == avant


def test_la_meme_langue_deux_fois_ne_double_rien(hp3):
    game, config, systeme = hp3
    avant = _contenu(systeme)
    config.sous_titres_deux["hp3"] = "fr"
    config.sous_titres["hp3"] = "es"  # pas sur le disque : la langue des voix
    assert sous_titres.appliquer(game, config) == 0
    assert _contenu(systeme) == avant


def test_une_reparation_ne_croit_pas_ces_fichiers_abimes(hp3):
    game, _, systeme = hp3
    for nom, attendu in (("HpDialog.Dut", True), ("BumpDialog.int", True), ("HGame.Fre", False)):
        assert sous_titres.concerne(game.id, systeme / nom) is attendu
    assert not sous_titres.concerne("hp1", Path("HPDialog.u")), "un paquet du moteur"
    assert import_maj.sous_titres is sous_titres


def test_les_listes_proposent_les_langues_installees(qtbot, hp3, tmp_path):
    game, config, _ = hp3
    with patch("src.core.config.CONFIG_FILE_PATH", tmp_path / "config.json"):
        dlg = GameSettingsDialog(game, GameManager(config), lambda c: True)
        qtbot.addWidget(dlg)
        dlg.ouvrir_onglet("langue")
        listes = {li.accessibleName(): li for li in dlg.findChildren(type(dlg._liste()))
                  if li.accessibleName() in ("Langue des sous-titres", "Deuxième langue")}
        une, deux = listes["Langue des sous-titres"], listes["Deuxième langue"]
        assert [une.itemData(i) for i in range(une.count())] == ["", "fr", "en", "nl"]
        deux.setCurrentIndex(deux.findData("nl"))
        assert Config.load().sous_titres_deux == {"hp3": "nl"}
        deux.setCurrentIndex(0)
        assert Config.load().sous_titres_deux == {}


def test_une_replique_trop_longue_reste_en_une_langue():
    def fichier(mot: str, combien: int) -> str:
        return f"[All]\r\nCourte={mot}\r\nLongue={mot * combien}\r\n"
    rendu = sous_titres.fondre(fichier("a", 251), "", fichier("b", 250), " / [EN] ")
    assert "Courte=a / [EN] b\r\n" in rendu
    assert f"Longue={'a' * 251}\r\n" in rendu, "le bas du texte sortirait de l'écran"


def test_les_noms_suivent_les_sous_titres_modernes(hp3):
    """Sans choix du joueur, le nom s'affiche avec les sous-titres du correctif et pas avec ceux du jeu."""
    game, config, systeme = hp3
    assert sous_titres.noms_montres(game, config) is None
    ini = systeme / "dinput8.ini"
    for moderne, attendu in (("1", True), ("0", False)):
        ini.write_text(f"[Accio.Window]\nScreenshotKey=123\n[Accio.Subtitles]\nModern={moderne}\n", "ascii")
        assert sous_titres.noms_montres(game, config) is attendu
        sous_titres.appliquer(game, config)
        assert ("Ron : Viens !" in _dialogue(systeme / "HpDialog.Fre")) is attendu
    config.noms_dialogues["hp3"] = True
    assert sous_titres.noms_montres(game, config)
