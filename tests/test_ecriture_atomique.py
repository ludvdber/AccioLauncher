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
