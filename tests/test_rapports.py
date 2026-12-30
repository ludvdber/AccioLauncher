"""Le dossier des rapports, la session du journal, l'état du launcher et le menu « Choisir un rapport… »."""
from datetime import datetime, timedelta
from types import SimpleNamespace

from src.core import config, etat_processus, rapports
from src.core.game_manager import GameState


def test_seuls_les_derniers_plantages_restent(tmp_path):
    debut = datetime(2026, 12, 30, 23, 59, 55)
    for i in range(rapports.PLANTAGES_GARDES + 3):
        rapports.ecrire_plantage(f"n{i}", debut + timedelta(seconds=i))
    gardes = rapports.plantages()
    assert len(gardes) == rapports.PLANTAGES_GARDES
    assert gardes[0].read_text(encoding="utf-8") == f"n{rapports.PLANTAGES_GARDES + 2}"
    assert rapports.dernier_plantage() == gardes[0]


def test_la_session_se_lit_a_travers_la_rotation(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LOG_DIR", tmp_path)
    (tmp_path / "accio_launcher.log.1").write_text(
        "avant\nh [root] INFO: ===== v · processus 7 =====\ndébut\n", encoding="utf-8")
    (tmp_path / "accio_launcher.log").write_text("suite\n", encoding="utf-8")
    assert rapports.journal_de_la_session(7).splitlines()[1:] == ["début", "suite"]
    assert rapports.journal_de_la_session(8).startswith("avant"), "en-tête inconnu : tout ce qu'on a"


def test_l_entete_se_retrouve():
    import os
    ligne = f"2026-12-30 14:53:39,726 [root] INFO: {rapports.entete_de_session()}"
    assert rapports.session_du_journal(f"x\n{ligne}\ny", os.getpid()) == f"{ligne}\ny"


def test_seuls_les_programmes_exterieurs():
    modules = [r"C:\Windows\System32\ntdll.dll", r"C:\Accio\_MEI1\Qt6Core.dll", r"C:\Program Files\RTSS\RTSSHooks64.dll"]
    assert etat_processus.etrangers(modules, [r"c:\windows", r"C:\Accio\_MEI1", ""]) == [modules[2]]


def test_noter_ne_repete_pas(monkeypatch, caplog):
    monkeypatch.setattr(etat_processus, "_deja_dits", frozenset())
    monkeypatch.setattr(etat_processus, "_dossiers_a_nous", lambda: [])
    monkeypatch.setattr(etat_processus, "modules_charges", lambda: [r"C:\x\accroche.dll"])
    with caplog.at_level("INFO"):
        etat_processus.noter("a")
        etat_processus.noter("b")
    assert caplog.text.count("accroche.dll") == 1


def test_le_menu_offre_le_launcher_son_plantage_et_les_jeux(qapp):
    from src.ui import menu_rapports
    jeux = [SimpleNamespace(id="a", name="Installé"), SimpleNamespace(id="b", name="Absent")]
    etats = {"a": GameState.INSTALLED, "b": GameState.NOT_INSTALLED}
    manager = SimpleNamespace(catalog=SimpleNamespace(games=jeux), get_state=etats.get)
    assert len(menu_rapports.choix(manager, lambda: ("", None))) == 2, "aucun plantage : aucune ligne"
    fichier = rapports.ecrire_plantage("boum")
    lignes = menu_rapports.choix(manager, lambda: ("", None))
    assert len(lignes) == 3 and lignes[1][1]()[1] == fichier and lignes[2][0] == "Installé"
