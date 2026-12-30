"""L'écriture atomique commune à la config, aux stats, aux succès, aux sauvegardes et à la discographie."""

import stat
import sys

import pytest

from src.core import ecriture_atomique as ea


def test_remplace_le_fichier_et_ne_laisse_rien(tmp_path):
    cible = tmp_path / "config.json"
    cible.write_text("ancien", encoding="utf-8")
    ea.ecrire_atomique(cible, '{"langue": "français"}')
    assert cible.read_text(encoding="utf-8") == '{"langue": "français"}'
    assert [p.name for p in tmp_path.iterdir()] == ["config.json"]


def test_un_echec_garde_l_ancien_et_efface_le_temporaire(tmp_path, monkeypatch):
    cible = tmp_path / "stats.json"
    cible.write_text("ancien", encoding="utf-8")

    def refuse(_src, _dst):
        raise PermissionError("fichier verrouillé")
    monkeypatch.setattr(ea.os, "replace", refuse)
    with pytest.raises(PermissionError):
        ea.ecrire_atomique(cible, "neuf")
    assert cible.read_text(encoding="utf-8") == "ancien"
    assert [p.name for p in tmp_path.iterdir()] == ["stats.json"]


def test_une_interruption_ne_laisse_pas_de_temporaire(tmp_path, monkeypatch):
    """Ctrl+C ou fermeture forcée en pleine écriture : les anciennes copies ne
    nettoyaient que sur `OSError`."""
    def coupe(_src, _dst):
        raise KeyboardInterrupt
    monkeypatch.setattr(ea.os, "replace", coupe)
    with pytest.raises(KeyboardInterrupt):
        ea.ecrire_atomique(tmp_path / "succes.json", "neuf", ".accio-tmp")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.skipif(sys.platform != "win32", reason="la lecture seule n'arrête le remplacement que sous Windows")
def test_un_fichier_en_lecture_seule_est_remplace_et_le_reste(tmp_path):
    """Le `User.ini` d'un joueur refusait chaque lancement (WinError 5, 2026-12-28)."""
    cible = tmp_path / "User.ini"
    cible.write_bytes(b"ancien")
    cible.chmod(stat.S_IREAD)
    ea.ecrire_octets_atomique(cible, b"neuf")
    assert cible.read_bytes() == b"neuf"
    assert not cible.stat().st_mode & stat.S_IWRITE
    assert [p.name for p in tmp_path.iterdir()] == ["User.ini"]
    cible.chmod(stat.S_IWRITE)


@pytest.mark.skipif(sys.platform != "win32", reason="un fichier ouvert ne bloque que sous Windows")
def test_un_fichier_tenu_un_instant_est_reessaye(tmp_path, monkeypatch):
    cible = tmp_path / "User.ini"
    cible.write_bytes(b"ancien")
    tenu = cible.open("rb")
    monkeypatch.setattr(ea.time, "sleep", lambda _s: tenu.close())
    ea.ecrire_octets_atomique(cible, b"neuf")
    assert cible.read_bytes() == b"neuf"


@pytest.mark.skipif(sys.platform != "win32", reason="un fichier ouvert ne bloque que sous Windows")
def test_un_fichier_toujours_tenu_garde_l_ancien(tmp_path, monkeypatch):
    cible = tmp_path / "User.ini"
    cible.write_bytes(b"ancien")
    monkeypatch.setattr(ea.time, "sleep", lambda _s: None)
    with cible.open("rb"), pytest.raises(PermissionError):
        ea.ecrire_octets_atomique(cible, b"neuf")
    assert cible.read_bytes() == b"ancien"
    assert [p.name for p in tmp_path.iterdir()] == ["User.ini"]


@pytest.mark.parametrize("ecrire, contenu", [(ea.ecrire_atomique, "neuf"), (ea.ecrire_octets_atomique, b"neuf")])
def test_le_contenu_est_sur_le_disque_avant_de_remplacer(tmp_path, monkeypatch, ecrire, contenu):
    """Une coupure de courant juste après le remplacement gardait le nom et perdait le contenu."""
    gestes, vrai = [], ea.os.replace
    monkeypatch.setattr(ea.os, "fsync", lambda _fd: gestes.append("disque"))
    monkeypatch.setattr(ea.os, "replace", lambda a, b: (gestes.append("remplacement"), vrai(a, b)))
    ecrire(tmp_path / "config.json", contenu)
    assert gestes == ["disque", "remplacement"]
    ecrire(tmp_path / "cache.json", contenu, jetable=True)
    assert gestes == ["disque", "remplacement", "remplacement"]


def test_un_disque_qui_refuse_la_synchronisation_enregistre_quand_meme(tmp_path, monkeypatch):
    def refuse(_fd):
        raise OSError(22, "non pris en charge")
    monkeypatch.setattr(ea.os, "fsync", refuse)
    ea.ecrire_atomique(tmp_path / "config.json", "neuf")
    assert (tmp_path / "config.json").read_text(encoding="utf-8") == "neuf"


def test_un_texte_impossible_a_encoder_ne_bloque_plus_la_configuration(tmp_path, monkeypatch):
    from src.core import config
    monkeypatch.setattr(config, "CONFIG_FILE_PATH", tmp_path / "config.json")
    (tmp_path / "config.json").write_text('{"theme": "\\ud800", "futur": "\\udfff", "langue": "es"}', encoding="utf-8")
    cfg = config.Config.load()
    assert cfg.save()
    relue = config.Config.load()
    assert (relue.langue, relue.theme, relue.inconnus) == ("es", "?", {"futur": "?"})
