"""Effets animés coupés selon le PC ou le joueur (`src/core/effets.py`, audit UI f116).

Chaque effet est vérifié dans les DEUX sens : coupé quand `animes()` dit non,
présent quand il dit oui. Sans l'autre moitié, un effet jamais lancé passerait.
"""

import pytest

from src.core import diagnostic, effets
from src.core.season import SANS_PARTICULES

_BASIQUE = "Microsoft Microsoft Basic Display Adapter — pilote 10.0.26100.1"
_NVIDIA = "NVIDIA NVIDIA GeForce RTX 4070 — pilote 32.0.15.6094"


# ─── La règle ───

@pytest.mark.parametrize(("mode", "animations", "pilote_absent", "lent", "attendu"), [
    ("auto", True, False, False, True),
    ("auto", True, False, True, False),       # le processeur ne suivrait pas
    ("auto", False, False, False, False),     # Windows a coupé ses animations
    ("auto", True, True, False, False),       # tout est dessiné par le processeur
    ("oui", False, True, True, True),         # le joueur force
    ("non", True, False, False, False),
    ("inconnu", True, False, False, True),    # config écrite à la main : comme « Selon ce PC »
])
def test_la_regle(mode, animations, pilote_absent, lent, attendu):
    assert effets.choisir(mode, animations, pilote_absent, lent) is attendu


@pytest.fixture
def vrai_processeur_lent(monkeypatch):
    """La fonction d'origine, que `conftest` remplace, sans son cache."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("effets_a_part", effets.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("plateforme, mesure, attendu", [
    ("linux", 1.3, False), ("linux", 10.0, True), ("win32", 10.0, False)])
def test_un_processeur_lent_ne_compte_que_la_ou_il_dessine(vrai_processeur_lent, monkeypatch, plateforme, mesure, attendu):
    monkeypatch.setattr(vrai_processeur_lent, "_ms_par_million", lambda: mesure)
    monkeypatch.setattr(vrai_processeur_lent.sys, "platform", plateforme)
    assert vrai_processeur_lent.processeur_lent() is attendu


def test_un_choix_du_joueur_ne_mesure_rien(monkeypatch):
    def jamais():
        raise AssertionError("mesure inutile")
    monkeypatch.setattr(effets, "processeur_lent", jamais)
    assert effets.selon("oui") is True and effets.selon("non") is False


def test_la_mesure_est_courte_et_plausible(qapp, vrai_processeur_lent):
    import time
    debut = time.perf_counter()
    mesure = vrai_processeur_lent._ms_par_million()
    assert 0.05 < mesure < 1000
    assert time.perf_counter() - debut < 2


def test_sans_pilote_seul_l_adaptateur_de_base():
    assert diagnostic.sans_pilote_graphique([_BASIQUE])
    assert not diagnostic.sans_pilote_graphique([_BASIQUE, _NVIDIA])   # la vraie carte compte
    assert not diagnostic.sans_pilote_graphique([_NVIDIA])
    assert not diagnostic.sans_pilote_graphique([])                    # sans savoir, on ne retire rien


def test_hors_windows_les_animations_comptent_comme_allumees(monkeypatch):
    monkeypatch.setattr(effets.sys, "platform", "linux")
    assert effets.animations_windows()


def test_decider_pose_la_session(monkeypatch):
    monkeypatch.setattr(effets, "animations_windows", lambda: False)
    assert effets.decider("auto") is False and effets.animes() is False
    assert effets.decider("oui") is True and effets.animes() is True


def test_sans_pilote_le_fond_reste_au_processeur(monkeypatch):
    from src.ui import fond_gpu
    if not fond_gpu.QUICK_DISPONIBLE or not fond_gpu._QML.exists():
        pytest.skip("Qt Quick absent")
    monkeypatch.delenv("ACCIO_FOND_GPU", raising=False)
    monkeypatch.setattr(fond_gpu.sys, "platform", "win32")
    assert fond_gpu.actif()
    monkeypatch.setattr(effets, "sans_pilote", lambda: True)
    assert not fond_gpu.actif()


# ─── Les widgets ───

pytest.importorskip("pytestqt")


@pytest.mark.parametrize("animes", [True, False])
def test_fenetre_zoom_parallaxe_particules_etoiles(make_window, monkeypatch, animes):
    from PyQt6.QtCore import QPointF
    monkeypatch.setattr(effets, "animations_windows", lambda: animes)
    win = make_window(season="halloween")   # une saison fixe : « auto » peut tomber sur « aucune »
    assert effets.animes() is animes
    assert (win._particles._season == "halloween") is animes
    detail, fond = win._detail, win._detail._bg
    fond._set_zoom_ticking(False)
    detail._apply_game(detail.game)
    assert fond._zoom_ticking is animes
    fond._set_parallax_ticking(False)
    detail.handle_mouse_move(QPointF(10, 10))
    assert fond._parallax_ticking is animes
    win._carousel.pause()
    win._carousel.resume()
    assert win._carousel._ticking is animes


@pytest.mark.parametrize("animes", [True, False])
def test_effets_coupes_aucune_particule_meme_ordinaire(make_window, monkeypatch, animes):
    """« aucune » saison garde les poussières dorées : effets coupés, il ne reste ni particule ni pas de Ticker."""
    monkeypatch.setattr(effets, "animations_windows", lambda: animes)
    particules = make_window(season="aucune")._particles
    particules._ensure_particles()
    assert bool(particules._particles) is animes
    assert particules._ticking is animes
    particules.pause()
    assert not particules._ticking
    particules.resume()
    assert particules._ticking is animes


def test_effets_coupes_la_scene_n_a_pas_de_particule(qtbot):
    from src.ui import fond_gpu
    fond = fond_gpu.FondGPU()
    qtbot.addWidget(fond)
    fond.resize(800, 500)
    particules = fond_gpu.ParticulesGPU(fond)
    particules.apply_season(SANS_PARTICULES)
    assert not particules._ticking
    assert not fond._racine.property("particules")
    particules.resume()
    assert not particules._ticking
    particules.apply_season("aucune")
    assert particules._ticking
    particules.pause()


def test_effets_coupes_le_jeu_se_pose_d_un_coup(make_window, monkeypatch, qtbot):
    """La même image à l'arrivée qu'avec les fondus, sans le trajet."""
    monkeypatch.setattr(effets, "animations_windows", lambda: False)
    win = make_window(season="aucune")
    detail, items = win._detail, win._carousel._items
    assert detail._jumeau is None                    # l'accueil dessiné par le processeur
    items[2].clicked.emit()
    assert detail.game.id == items[2].game.id
    assert detail._bg.bg_opacity == 1.0 and detail._info_opacity.opacity() == 1.0
    assert not any(a.state() == a.State.Running for a in (detail._fade_anim, detail._info_fade))
    assert all(i._scale_anim.state() == i._scale_anim.State.Stopped for i in items)
    pose = [v for i in items for v in (i._anim_scale, i._anim_opacity)]
    monkeypatch.setattr(effets, "_animes", True)
    items[1].clicked.emit()
    items[2].clicked.emit()
    assert detail._fade_anim.state() == detail._fade_anim.State.Running
    qtbot.waitUntil(lambda: all(i._scale_anim.state() == i._scale_anim.State.Stopped for i in items), timeout=3000)
    assert [v for i in items for v in (i._anim_scale, i._anim_opacity)] == pytest.approx(pose)


@pytest.mark.parametrize("animes", [True, False])
def test_le_modele_s_arrete_au_repos_quand_les_effets_sont_coupes(qtbot, monkeypatch, animes):
    from src.core import maillages_ue1 as mu
    from src.ui import modele_3d
    monkeypatch.setattr(effets, "_animes", animes)
    monkeypatch.setattr(modele_3d, "_application_active", lambda: True)   # règle 12 : dans le module
    points = ((0.0, -10.0, 0.0), (0.0, 10.0, 0.0), (0.0, 10.0, 20.0))
    carre = mu.Maillage(points, (mu.Face((0, 1, 2), ((0.0, 1.0), (1.0, 1.0), (1.0, 0.0)), 0),),
                        (mu.Materiau("rouge", mu.PF_DEUX_FACES),))
    v = modele_3d.Modele3D()
    qtbot.addWidget(v)
    v.show()
    v.poser(carre)
    v._repos = modele_3d._ATTENTE_REPOS
    avant = v.lacet
    v._avancer()
    assert v._minuteur.isActive() is animes
    assert (v.lacet != avant) is animes
    v.mouseReleaseEvent(None)   # le lâcher d'un geste remet le minuteur en route
    assert v._minuteur.isActive()


@pytest.mark.parametrize("animes", [True, False])
def test_parametres_effets_animes(qtbot, tmp_path, monkeypatch, animes):
    from src.core.config import Config
    from src.core.game_manager import GameManager
    from src.ui.settings_panel import SettingsDialog
    monkeypatch.setattr(effets, "animations_windows", lambda: animes)
    effets.decider("auto")   # la session telle que ce PC la donne
    monkeypatch.setattr("src.core.config.CONFIG_FILE_PATH", tmp_path / "config.json")
    cfg = Config(install_path=tmp_path / "jeux", cache_path=tmp_path / "cache", langue="fr")
    dlg = SettingsDialog(cfg, GameManager(cfg))
    qtbot.addWidget(dlg)
    dlg.construire_rubrique(1)   # Son et image
    combo = dlg._choix_effets
    assert [combo.itemData(i) for i in range(combo.count())] == list(effets.MODES)
    assert combo.currentData() == "auto"
    # Effets coupés, les ambiances de l'Almanach restent visibles mais grisées, leur choix intact.
    assert dlg._choix_ambiance.isEnabled() is animes
    assert dlg._effets_hint.isHidden()
    # Le choix qui changerait l'état de la session demande de redémarrer ; revenir n'en demande plus.
    combo.setCurrentIndex(effets.MODES.index("non" if animes else "oui"))
    assert cfg.effets_animes == ("non" if animes else "oui")
    assert not dlg._effets_hint.isHidden()
    combo.setCurrentIndex(0)
    assert dlg._effets_hint.isHidden()
    # Changer d'ambiance en direct ne rallume pas les particules quand les effets sont coupés.
    with qtbot.waitSignal(dlg.season_changed) as recu:
        dlg._choix_ambiance.setCurrentIndex(dlg._choix_ambiance.findData("halloween"))
    assert recu.args == ["halloween" if animes else SANS_PARTICULES]
    dlg._shutdown_scan()


def test_la_config_garde_le_choix(tmp_path, monkeypatch):
    from src.core import config
    monkeypatch.setattr(config, "CONFIG_FILE_PATH", tmp_path / "config.json")
    cfg = config.Config(install_path=tmp_path / "jeux", effets_animes="non")
    cfg.save()
    assert config.Config.load().effets_animes == "non"
