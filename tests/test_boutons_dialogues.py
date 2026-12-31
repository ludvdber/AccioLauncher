"""Le bouton de la manette à côté de la touche nommée par les conseils (HP1 à HP3, issue #67)."""

from types import SimpleNamespace

import pytest

from src.core import boutons_dialogues as b
from src.core import manette_lecture, noms_dialogues
from src.core.config import Config


# Des phrases inventées, avec les formules des jeux.
@pytest.mark.parametrize("jeu, langue, avant, apres", [
    ("hp3", "fr", "Le bouton gauche de la souris, puis relâche le bouton de la souris.",
     "Le bouton gauche de la souris [R2/RT], puis relâche le bouton de la souris."),
    ("hp3", "fr", "Le bouton droit de la souris saute.", "Le bouton droit de la souris [croix/A] saute."),
    ("hp3", "en", "Click the RIGHT MOUSE BUTTON.", "Click the RIGHT MOUSE BUTTON [Cross/A]."),
    ("hp1", "en", "Hold the mouse button. Press <ESC>.", "Hold the mouse button [R2/RT]. Press <ESC> [Options/Start]."),
    ("hp2", "es", "Pulsa el botón izquierdo del ratón.", "Pulsa el botón izquierdo del ratón [R2/RT]."),
    ("hp1", "fr", "Les touches fléchées.", "Les touches fléchées [stick droit]."),
    ("hp2", "fr", "Les touches fléchées.", "Les touches fléchées [stick gauche]."),
    ("hp3", "fr", "Les touches fléchées.", "Les touches fléchées."),
    ("hp2", "fr", "La touche fléchée correspondante.", "La touche fléchée correspondante."),
    ("hp2", "en", "You will not escape me.", "You will not escape me."),
])
def test_le_bouton_suit_sa_touche(jeu, langue, avant, apres):
    avant, apres = f"[all]\r\nPC_Ron_a_1=[Joy]{avant}\r\n", f"[all]\r\nPC_Ron_a_1=[Joy]{apres}\r\n"
    assert b.transformer(jeu, avant, langue, True) == apres
    assert b.transformer(jeu, apres, langue, True) == apres, "posé une seule fois"
    assert b.transformer(jeu, apres, langue, False) == avant


def test_une_consigne_fausse_a_la_manette_garde_son_texte():
    ligne = "PC_Owd_QuidIntro_07=[Normal]Le bouton droit de la souris accélère.\r\n"
    assert b.transformer("hp2", ligne, "fr", True) == ligne


def test_les_deux_aides_se_posent_et_se_retirent_ensemble(tmp_path):
    fichier = tmp_path / "HP2" / "system" / "HpDialog.fre"
    fichier.parent.mkdir(parents=True)
    d_origine = "[All]\r\nPC_Ron_a_1=[Normal]Le bouton gauche de la souris !\r\n".encode("latin-1")
    fichier.write_bytes(d_origine)
    game, config = SimpleNamespace(id="hp2", executable="HP2/system/Game.exe"), Config(install_path=tmp_path)
    config.boutons_dialogues["hp2"] = config.noms_dialogues["hp2"] = True
    assert noms_dialogues.appliquer(game, config) == 1
    assert fichier.read_bytes() == (
        "[All]\r\nPC_Ron_a_1=[Normal]Ron : Le bouton gauche de la souris [R2/RT] !\r\n".encode("latin-1"))
    config.boutons_dialogues["hp2"] = config.noms_dialogues["hp2"] = False
    noms_dialogues.appliquer(game, config)
    assert fichier.read_bytes() == d_origine


def test_sans_choix_les_boutons_suivent_la_manette_branchee(tmp_path, monkeypatch):
    fichier = tmp_path / "HP3" / "system" / "HpDialog.fre"
    fichier.parent.mkdir(parents=True)
    d_origine = "PC_Ron_a_1=[Joy]Le bouton gauche de la souris.\r\n".encode("latin-1")
    fichier.write_bytes(d_origine)
    game, config = SimpleNamespace(id="hp3", executable="HP3/system/hppoa.exe"), Config(install_path=tmp_path)
    for branchee in (False, True, False):
        monkeypatch.setattr(manette_lecture, "manette_branchee", lambda b=branchee: b)
        noms_dialogues.appliquer(game, config)
        assert (b"[R2/RT]" in fichier.read_bytes()) is branchee
    assert fichier.read_bytes() == d_origine


def test_linux_voit_la_manette_dans_dev_input(tmp_path, monkeypatch):
    monkeypatch.setattr(manette_lecture.sys, "platform", "linux")
    assert not manette_lecture.manette_branchee(tmp_path)
    (tmp_path / "js0").touch()
    assert manette_lecture.manette_branchee(tmp_path)
