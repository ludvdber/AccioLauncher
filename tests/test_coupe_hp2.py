"""HP2 : la cérémonie de la Coupe et ses bannières suivent les vrais points (`coupe_hp2`)."""

import struct
from itertools import permutations
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from src.core import coupe_hp2, folio_hp2, mode_course
from src.core.config import Config
from src.core.coupe_hp2 import ORIGINE
from src.core.folio import GRYFFONDOR, POUFSOUFFLE, SERDAIGLE, SERPENTARD
from src.core.game_data import load_catalog
from src.core.game_manager import GameManager
from src.ui.game_settings_dialog import GameSettingsDialog
from src.ui.toggle_switch import ToggleSwitch

_LIGNES = coupe_hp2._ordres(ORIGINE)
SCENE = ("[Thread_0]\n" + "".join(f"line_{n}={_LIGNES.get(n, f'sleep {n}')}\n" for n in range(200))
         + "[Thread_1]\nline_75=Capture RK1\n").encode("ascii")


def _carte() -> bytes:
    noms = b"".join(bytes([len(n) + 1]) + n + b"\0" + struct.pack("<I", i) for i, n in enumerate(
        (b"None", b"GriffindorBanner", b"Harry", b"GriffindorHorizBanner", b"SlytherinBanner")))
    return struct.pack("<IIIII", 0x9E2A83C1, 79, 0, 5, 40) + b"x" * 20 + noms + b"le reste de la carte"


def _jeu(ident):
    return next(g for g in load_catalog().games if g.id == ident)


def test_le_classement_et_les_ex_aequo():
    assert coupe_hp2.classement({}) == ORIGINE
    assert coupe_hp2.classement({SERPENTARD: 43, POUFSOUFFLE: 18, SERDAIGLE: 17, GRYFFONDOR: 0}) == (
        SERPENTARD, POUFSOUFFLE, SERDAIGLE, GRYFFONDOR)
    assert coupe_hp2.classement({SERDAIGLE: 50, POUFSOUFFLE: 50})[:2] == (POUFSOUFFLE, SERDAIGLE)


def test_chaque_classement_s_annonce_et_l_original_revient():
    scene, carte = SCENE, _carte()
    for rang in permutations(ORIGINE):
        scene = coupe_hp2.ceremonie(scene, rang)
        for place, maison in enumerate(rang):
            assert f"PC_Dum_HouseCup_{coupe_hp2._VOIX[place][maison]:02}".encode() in scene
        lignes = scene.decode().splitlines()
        attendus = {x.split("*")[1] for x in lignes if x.count("*") and x.split("*")[1]}
        for ligne in lignes[:200]:
            if "=WaitFor" in ligne and "PC_" not in ligne:
                assert ligne.split()[-1] in attendus, f"{rang} : personne ne lève {ligne}"
        assert coupe_hp2.ceremonie(scene, ORIGINE) == SCENE
        carte = coupe_hp2.bannieres(carte, rang[0])
        assert coupe_hp2._BANNIERES[rang[0]] + b"HorizBanner" in carte[struct.unpack_from("<I", carte, 16)[0]:]
        assert coupe_hp2.bannieres(carte, GRYFFONDOR) == _carte()


def test_un_fichier_modifie_par_un_autre_reste_tel_quel():
    with pytest.raises(ValueError):
        coupe_hp2.ceremonie(SCENE.replace(b"PC_Dum_HouseCup_19", b"PC_Dum_Autre"), ORIGINE)
    with pytest.raises(ValueError):
        coupe_hp2.ceremonie(SCENE.replace(b"line_153=", b"line_900="), ORIGINE)
    with pytest.raises(ValueError):
        coupe_hp2.bannieres(_carte().replace(b"GriffindorBanner", b"AutreChose_Banne"), SERPENTARD)


def test_les_fichiers_suivent_la_partie_puis_reviennent(tmp_path, monkeypatch):
    game, config = _jeu("hp2"), Config(install_path=tmp_path)
    systeme = (tmp_path / game.executable).parent
    scene, carte = systeme / "cutscenes" / "18040HouseCup.int", systeme.parent / "maps" / "GreatHall_G.unr"
    for f, octets in ((scene, SCENE), (carte, _carte())):
        f.parent.mkdir(parents=True)
        f.write_bytes(octets)
    partie = SimpleNamespace(lu=True, points={SERDAIGLE: 90, GRYFFONDOR: 10})
    monkeypatch.setattr(folio_hp2, "emplacements", lambda _spec: [partie])
    monkeypatch.setattr(coupe_hp2, "la_derniere_jouee", lambda r: r[0] if r else None)
    assert not coupe_hp2.appliquer(game, config, None), "éteint : rien n'est touché"
    config.coupe_vrais_points = True
    assert coupe_hp2.appliquer(game, config, None)
    assert b"PC_Dum_HouseCup_33" in scene.read_bytes() and b"RavenclawBanner" in carte.read_bytes()
    assert not coupe_hp2.appliquer(game, config, None), "déjà à jour"
    monkeypatch.setattr(mode_course, "en_cours", lambda _id: True)
    assert coupe_hp2.appliquer(game, config, None)
    assert scene.read_bytes() == SCENE and carte.read_bytes() == _carte(), "en course : l'original"
    assert not coupe_hp2.appliquer(_jeu("hp3"), config, None)


def test_le_reglage_est_dans_hp2_seul_et_s_enregistre(qtbot, tmp_path):
    with patch("src.core.config.CONFIG_FILE_PATH", tmp_path / "config.json"):
        config = Config(install_path=tmp_path, cache_path=tmp_path / ".cache")
        for ident in ("hp1", "hp2"):
            dlg = GameSettingsDialog(_jeu(ident), GameManager(config), lambda c: True)
            qtbot.addWidget(dlg)
            dlg.ouvrir_onglet("jeu")
            trouves = [b for b in dlg.findChildren(ToggleSwitch) if b.accessibleName() == "La Coupe suit vos points"]
            assert len(trouves) == (ident == "hp2")
        assert not trouves[0].isChecked()
        trouves[0]._basculer()
        assert Config.load().coupe_vrais_points is True
