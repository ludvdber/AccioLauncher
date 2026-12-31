"""La ligne « Pack de textures » sous « Textures HD » (issue #69)."""

import zipfile
from pathlib import Path

import pytest
from PyQt6.QtWidgets import QFileDialog

from src.core import pack_textures
from src.core.config import Config
from src.ui import pack_textures_ui
from src.ui.pack_textures_ui import PackTextures

A = "mur_0123456789abcdef.dds"


@pytest.fixture
def pose(qtbot, tmp_path, jeu_hp6):
    dits, allumes, ouvert = [], [], [""]
    w = PackTextures(jeu_hp6, Config(install_path=tmp_path), lambda: allumes.append(1), dits.append,
                     lambda: ouvert[0])
    qtbot.addWidget(w)
    w._ou.parent.mkdir(parents=True)
    return w, dits, allumes, ouvert


@pytest.fixture
def jeu_hp6():
    from src.core.game_data import load_catalog
    return next(g for g in load_catalog().games if g.id == "hp6")


def _pack(chemin: Path, contenu: bytes = b"DDS " + bytes(100)) -> Path:
    with zipfile.ZipFile(chemin, "w") as z:
        z.writestr(A, contenu)
    return chemin


def _actions(w):
    return [a.text() for a in w.menu().actions() if a.text()]


def test_installer_allume_le_reglage_puis_retirer(qtbot, tmp_path, pose, monkeypatch):
    w, dits, allumes, _ouvert = pose
    assert w.bouton.text() == "Installer un pack…" and "Retirer le pack" not in _actions(w)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_a: (str(_pack(tmp_path / "pack.zip")), ""))
    w.menu().actions()[0].trigger()
    qtbot.waitUntil(lambda: bool(allumes))
    assert w.bouton.text() == "1 texture installée" and dits == [""] and not pack_textures_ui._EN_COURS
    next(a for a in w.menu().actions() if a.text() == "Retirer le pack").trigger()
    assert w.bouton.text() == "Installer un pack…" and pack_textures.compter(w._ou) == 0


def test_un_pack_sans_texture_le_dit_et_n_allume_rien(qtbot, tmp_path, pose):
    w, dits, allumes, _ouvert = pose
    w.installer(_pack(tmp_path / "pack.zip", b"GIF89a"))
    qtbot.waitUntil(lambda: bool(dits))
    assert "Aucune texture reconnue" in dits[0] and not allumes and w.bouton.text() == "Installer un pack…"


def test_un_clic_pendant_la_pose_annule_et_la_page_rouverte_la_retrouve(qtbot, tmp_path, pose, jeu_hp6, monkeypatch):
    w, dits, allumes, _ouvert = pose

    def lent(_source, _ou, progres, annule):
        progres(420)
        while not annule():
            pass
        return 0
    monkeypatch.setattr(pack_textures, "installer", lent)
    w.installer(tmp_path)
    qtbot.waitUntil(lambda: w.bouton.text() == "42 %, annuler")
    rouverte = PackTextures(jeu_hp6, Config(install_path=tmp_path), lambda: None, dits.append, lambda: "")
    qtbot.addWidget(rouverte)
    assert "annuler" in rouverte.bouton.text()
    rouverte.bouton.click()
    qtbot.waitUntil(lambda: len(dits) == 2)
    assert dits == ["", ""] and not allumes and rouverte.bouton.text() == w.bouton.text() == "Installer un pack…"


def test_jeu_ouvert_rien_ne_change(pose):
    w, dits, _allumes, ouvert = pose
    ouvert[0] = "HP6"
    w.bouton.click()
    assert dits == ["Fermez HP6 avant de changer son pack de textures."]
