"""Un pack de textures pris par le joueur : un zip ou un dossier posé à côté de l'exe (issue #69)."""

import zipfile

import pytest

from src.core import pack_textures as p

A, B = "mur_0123456789abcdef.dds", "sol_FEDCBA9876543210.dds"
DDS = b"DDS " + bytes(2_000_000)


def _zip(chemin, fichiers):
    with zipfile.ZipFile(chemin, "w") as z:
        for nom, octets in fichiers.items():
            z.writestr(nom, octets)
    return chemin


@pytest.fixture
def ou(tmp_path):
    (tmp_path / "HP6").mkdir()
    return tmp_path / "HP6" / p.DOSSIER


def _noms(dossier):
    return sorted(f.name for f in dossier.iterdir())


def test_un_zip_se_pose_a_plat_et_ne_garde_que_les_textures(tmp_path, ou):
    source = _zip(tmp_path / "pack.zip", {
        f"Mon pack/murs/{A}": DDS, f"../../{B}": DDS, "lisez-moi.txt": b"x", "virus.exe": b"MZ", "sans_empreinte.dds": DDS})
    vus = []
    assert p.installer(source, ou, vus.append) == 2
    assert _noms(ou) == [A, B] and (ou / A).read_bytes() == DDS
    assert vus[-1] == 1000 and vus == sorted(vus)
    assert _noms(tmp_path) == ["HP6", "pack.zip"] and _noms(ou.parent) == [p.DOSSIER], "rien ailleurs, rien de côté"


def test_un_dossier_remplace_le_pack_deja_pose(tmp_path, ou):
    ou.mkdir()
    (ou / B).write_bytes(DDS)
    source = tmp_path / "a_moi" / "decor"
    source.mkdir(parents=True)
    (source / A).write_bytes(DDS)
    assert p.installer(source.parent, ou) == 1
    assert _noms(ou) == [A]
    assert (source / A).exists(), "le dossier du joueur reste à lui"


@pytest.mark.parametrize("faire, attendu", [
    (lambda c: _zip(c, {"photo.png": b"x"}), p.SansTexture),
    (lambda c: _zip(c, {A: b"PNG, pas DDS"}), p.SansTexture),
    (lambda c: c.write_bytes(b"pas un zip"), p.SourceIllisible),
    (lambda c: None, p.SourceIllisible),
])
def test_un_refus_laisse_le_pack_en_place(tmp_path, ou, faire, attendu):
    ou.mkdir()
    (ou / B).write_bytes(DDS)
    source = tmp_path / "pack.zip"
    faire(source)
    with pytest.raises(attendu):
        p.installer(source, ou)
    assert _noms(ou) == [B] and _noms(ou.parent) == [p.DOSSIER]


def test_un_zip_abime_en_route_laisse_le_pack_en_place(tmp_path, ou):
    source = _zip(tmp_path / "pack.zip", {A: DDS})
    octets = bytearray(source.read_bytes())
    octets[1_000_000] ^= 0xFF
    source.write_bytes(octets)
    with pytest.raises(p.SourceIllisible):
        p.installer(source, ou)
    assert not ou.exists() and _noms(ou.parent) == []


def test_annuler_laisse_le_pack_en_place(tmp_path, ou):
    ou.mkdir()
    (ou / B).write_bytes(DDS)
    source = _zip(tmp_path / "pack.zip", {A: DDS})
    avancees = []
    assert p.installer(source, ou, avancees.append, lambda: bool(avancees)) == 0
    assert _noms(ou) == [B] and _noms(ou.parent) == [p.DOSSIER]


def test_disque_plein_se_dit_avant_d_ecrire(tmp_path, ou, monkeypatch):
    monkeypatch.setattr("src.core.extractors.shutil.disk_usage", lambda _d: type("U", (), {"free": 10})())
    with pytest.raises(OSError):
        p.installer(_zip(tmp_path / "pack.zip", {A: DDS}), ou)
    assert _noms(ou.parent) == []


def test_retirer_ne_prend_que_les_textures_du_pack(ou):
    ou.mkdir()
    (ou / A).write_bytes(DDS)
    (ou / "mes notes.txt").write_text("à moi", encoding="utf-8")
    assert p.compter(ou) == 1
    p.retirer(ou)
    assert _noms(ou) == ["mes notes.txt"] and p.compter(ou) == 0
    (ou / "mes notes.txt").unlink()
    p.retirer(ou)
    assert not ou.exists()
    p.retirer(ou)
