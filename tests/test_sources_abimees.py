"""Import « Apportez votre copie » : une copie abîmée ou fabriquée finit par un refus clair ou un contenant signalé,
jamais par un fil mort, une boucle sans fin ou une mémoire vidée."""

import errno
import shutil
import struct
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core import cab_installshield as cab
from src.core import disque_iso, extractors, import_paquets, memoire_4go
from src.core.import_copie import FichierCible, ImportRefuse, Inventaire, planifier
from tests.test_import_copie import SECTEUR, _enreg, _exe_d_origine, faire_iso, sha, un_zip
from tests.test_import_fil import _fil, _image

# --- Un cabinet InstallShield 6 fabriqué ---------------------------------------------------------------------------

DESC, TABLE = 20, 0x300
MAILLON = 0x280        # après les deux fois 71 listes chaînées du descripteur


def deflate(donnees: bytes) -> bytes:
    c = zlib.compressobj(9, zlib.DEFLATED, -zlib.MAX_WBITS)
    return c.compress(donnees) + c.flush()


def bloc(donnees: bytes) -> bytes:
    return struct.pack("<H", len(donnees)) + donnees


def cabinet(dossier: Path, fichiers: list[dict], groupe: bytes = b"") -> Path:
    """`data1.hdr` et `data1.cab`. Un fichier : nom, stocke, taille, et au besoin drapeaux, lien (index)."""
    dossier.mkdir(parents=True, exist_ok=True)
    volume = bytearray(struct.pack("<I", cab.SIGNATURE).ljust(cab.TAILLE_COMMUN + 64, b"\0"))
    noms, entrees = bytearray(b"\0" * 8), b""
    debut_noms = 4 + len(fichiers) * cab.TAILLE_FICHIER      # une entrée de dossiers, puis les fichiers
    dossier_vide = debut_noms
    for f in fichiers:
        nom_pos = debut_noms + len(noms)
        noms += f["nom"].encode("cp1252") + b"\0"
        position = len(volume)
        volume += f["stocke"]
        e = bytearray(cab.TAILLE_FICHIER)
        struct.pack_into("<H3Q16s", e, 0, f.get("drapeaux", cab.DRAPEAU_COMPRESSE), f["taille"], len(f["stocke"]),
                         position, bytes(16))
        struct.pack_into("<IH", e, 0x3A, nom_pos, 0)
        struct.pack_into("<IIBH", e, 0x4C, f.get("lien", 0), 0, cab.LIEN_PRECEDENT if "lien" in f else 0, 1)
        entrees += bytes(e)
    desc = bytearray(TABLE)
    struct.pack_into("<9I", desc, 0x0C, TABLE, 0, 0, 0, 1, 0, 0, len(fichiers), 4)
    if groupe:
        struct.pack_into("<I", desc, 0x3E, MAILLON)
        desc[MAILLON:MAILLON + len(groupe)] = groupe
    tete = struct.pack("<5I", cab.SIGNATURE, 0x01006000, 0, DESC, len(desc))
    (dossier / "data1.hdr").write_bytes(tete + desc + struct.pack("<I", dossier_vide) + entrees + noms)
    (dossier / "data1.cab").write_bytes(volume)
    return dossier


BON = {"nom": "Core.u", "stocke": bloc(deflate(b"noyau" * 100)), "taille": 500}


def test_le_cabinet_fabrique_se_lit(tmp_path):
    c = cab.Cabinet(cabinet(tmp_path, [BON, {"nom": "Copie.u", "stocke": b"", "taille": 500, "lien": 0}]))
    assert [(f.chemin, b"".join(c.contenu(f))) for f in c.fichiers] == [
        ("Core.u", b"noyau" * 100), ("Copie.u", b"noyau" * 100)]


@pytest.mark.parametrize("fichiers", [
    [{"nom": "a", "stocke": b"x", "taille": 1, "lien": 0}],                         # lié à lui-même
    [{"nom": "a", "stocke": b"x", "taille": 1, "lien": 1}, {"nom": "b", "stocke": b"x", "taille": 1, "lien": 0}],
    [{"nom": "a", "stocke": b"x", "taille": 1, "lien": 99}],                        # lié à rien
    [{"nom": "a", "stocke": bloc(b"\xff" * 20), "taille": 1}],                      # flux deflate abîmé
    [{"nom": "a", "stocke": bloc(deflate(bytes(1 << 20))) * 8, "taille": 10}],      # bien plus gros qu'annoncé
], ids=["boucle", "boucle-a-deux", "lien-hors-table", "deflate-abime", "bombe"])
def test_un_cabinet_abime_se_signale_et_le_reste_se_lit(tmp_path, fichiers):
    cabinet(tmp_path / "copie", fichiers)
    (tmp_path / "copie" / "z.txt").write_bytes(b"lisible")
    with Inventaire(tmp_path / "copie") as inventaire:
        assert sha(b"lisible") in {p.sha256 for p in inventaire.pieces}
        assert len(inventaire.illisibles) == 1 and "data1" in inventaire.illisibles[0]


@pytest.mark.timeout(20)
def test_une_liste_chainee_qui_boucle_est_refusee(tmp_path):
    # Le maillon se désigne lui-même comme suivant ; son descripteur est lisible.
    maillon = struct.pack("<3I", 0, MAILLON + 16, MAILLON).ljust(64, b"\0")
    with pytest.raises(cab.CabinetIllisible):
        cab.Cabinet(cabinet(tmp_path, [BON], maillon))


def test_un_nom_de_cabinet_sans_fin_est_refuse(tmp_path):
    with pytest.raises(ValueError):
        cab._chaine(b"a" * (1 << 20) + b"\0", 0)


# --- Images de disque ----------------------------------------------------------------------------------------------

def _racine(iso: bytes, enregistrements: bytes) -> bytes:
    image = bytearray(iso)
    image[20 * SECTEUR:21 * SECTEUR] = enregistrements.ljust(SECTEUR, b"\0")[:SECTEUR]
    return bytes(image)


ISO = faire_iso({"a.txt": b"x" * 5000})


@pytest.mark.parametrize("racine", [
    bytes([5]) + bytes(40),                                        # plus court que son en-tête
    bytes([34]) + bytes(31) + b"\xff" + b"nom",                    # nom plus long que l'enregistrement
    _enreg(b"\1", 20, SECTEUR, True) * 60 + b"\x22" * 8,          # coupé par la fin du dossier
    _enreg("d".encode("utf-16-be"), 22, 0xFFFFFFFF, True),         # un dossier de 4 Go
], ids=["court", "nom-long", "coupe", "dossier-geant"])
def test_un_dossier_de_disque_abime_est_refuse(tmp_path, racine):
    iso = tmp_path / "x.iso"
    iso.write_bytes(_racine(ISO, racine))
    with disque_iso.ImageDisque(iso) as image, pytest.raises(disque_iso.ImageIllisible):
        image.fichiers()


def test_trop_d_entrees_est_refuse(tmp_path, monkeypatch):
    monkeypatch.setattr(disque_iso, "ENTREES_MAX", 3, raising=False)
    iso = tmp_path / "x.iso"
    iso.write_bytes(faire_iso({f"{i}.txt": b"x" for i in range(5)}))
    with disque_iso.ImageDisque(iso) as image, pytest.raises(disque_iso.ImageIllisible):
        image.fichiers()


def test_une_image_incomplete_donne_une_phrase_au_joueur(qtbot, tmp_path):
    """Un téléchargement ou une gravure interrompus : le fil doit rendre la main avec un message."""
    source = _image(tmp_path)
    entiere = source.read_bytes()
    source.write_bytes(entiere[:len(entiere) - 3 * SECTEUR])
    fil = _fil(tmp_path, source)
    with qtbot.waitSignal(fil.error, timeout=10_000) as recu:
        fil.start()
    fil.wait()
    assert source.name in recu.args[0]


def test_une_erreur_imprevue_du_fil_se_dit_aussi(qtbot, tmp_path, monkeypatch):
    fil = _fil(tmp_path, _image(tmp_path))
    monkeypatch.setattr(fil, "_ouvrir", lambda _source: {}["absent"])
    with qtbot.waitSignal(fil.error, timeout=10_000):
        fil.start()
    fil.wait()


# --- Zips, exécutables, paquets, archives --------------------------------------------------------------------------

def test_un_zip_a_mot_de_passe_ne_bloque_pas_la_copie(tmp_path):
    chiffre = bytearray(un_zip({"secret.txt": b"rien"}))
    for signature, decalage in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        chiffre[chiffre.index(signature) + decalage] |= 1      # drapeau « chiffré »
    (tmp_path / "sauvegarde.zip").write_bytes(chiffre)
    (tmp_path / "Core.u").write_bytes(b"noyau")
    with Inventaire(tmp_path) as inventaire:
        assert sha(b"noyau") in {p.sha256 for p in inventaire.pieces}
        assert "sauvegarde.zip" in inventaire.illisibles[0]


def test_un_gros_exe_n_est_jamais_lu_en_memoire(tmp_path, monkeypatch):
    exe = tmp_path / "setup.exe"
    exe.write_bytes(b"MZ" + bytes(5000))
    monkeypatch.setattr(memoire_4go, "_TAILLE_MAX", 1000)
    monkeypatch.setattr(Path, "read_bytes", lambda _s: pytest.fail("lu en entier"))
    with Inventaire(tmp_path) as inventaire:
        assert len(inventaire.pieces) == 1


def test_l_exe_d_avant_le_drapeau_se_relit_a_la_pose(tmp_path):
    origine = _exe_d_origine()
    exe = tmp_path / "Game.exe"
    exe.write_bytes(origine)
    assert memoire_4go.poser(exe)
    with Inventaire(tmp_path) as inventaire:
        ((_, piece),) = planifier([FichierCible("Game.exe", len(origine), sha(origine))], inventaire).du_joueur
        assert b"".join(piece.lire()) == b"".join(piece.lire()) == origine


@pytest.mark.parametrize("nom", ["", "..", "../dehors", "a/b", "a\\b", "C:x", "a" * 65])
def test_un_nom_de_paquet_reste_un_nom(nom):
    volume = {"nom": "p.7z", "url": "https://github.com/o/r/releases/download/v/p.7z", "taille": 1, "sha256": "a" * 64}
    table = {"archives": {"v": {"paquets": [{"nom": nom, "parts": [volume], "fichiers": ["b" * 64]}]}}}
    with pytest.raises(ImportRefuse):
        import_paquets.charger_paquets(table, "v")


def test_une_archive_trop_grosse_pour_le_disque_n_ecrit_rien(tmp_path, monkeypatch):
    archive = tmp_path / "copie.7z"
    archive.write_bytes(b"7z")
    monkeypatch.setattr(extractors, "find_7z_exe", lambda: "7z")
    monkeypatch.setattr(extractors, "_sortie_slt", lambda *_: "Path = a\nSize = 900\n\nPath = b\nSize = 200\n")
    monkeypatch.setattr(shutil, "disk_usage", lambda _d: SimpleNamespace(free=1000))
    monkeypatch.setattr(extractors.subprocess, "Popen", lambda *_a, **_k: pytest.fail("7-Zip lancé"))
    with pytest.raises(OSError) as leve:
        extractors.extract_7z(archive, tmp_path / "sortie", lambda _p: None, lambda: False)
    assert leve.value.errno == errno.ENOSPC
