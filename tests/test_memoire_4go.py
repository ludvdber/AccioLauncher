"""Le drapeau « Large Address Aware » des exes 32 bits (`memoire_4go`, 2026-10-26)."""

import os
import struct
import sys
from pathlib import Path

import pytest

from src.core import memoire_4go as m


def _exe(machine: int = 0x14C, caract: int = 0x010F, taille: int = 2048) -> bytes:
    """Un en-tête PE minimal : MZ, e_lfanew = 0x80, COFF, en-tête optionnel."""
    d = bytearray(taille)
    d[:2] = b"MZ"
    struct.pack_into("<I", d, 0x3C, 0x80)
    d[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<H", d, 0x84, machine)
    struct.pack_into("<H", d, 0x80 + 22, caract)
    for i in range(0x200, taille, 7):
        d[i] = i & 0xFF
    return bytes(d)


class TestDrapeau:
    def test_pose_puis_retire_le_bit_et_rien_d_autre(self, tmp_path):
        exe = tmp_path / "jeu.exe"
        exe.write_bytes(_exe())
        assert m.a_le_drapeau(exe) is False
        assert m.poser(exe) and m.a_le_drapeau(exe) is True
        avant, apres = _exe(), exe.read_bytes()
        differences = [i for i in range(len(avant)) if avant[i] != apres[i]]
        # Le bit (octet bas des caractéristiques) et les 4 octets de la somme.
        somme = 0x80 + 24 + 64
        assert set(differences) <= {0x80 + 22, *range(somme, somme + 4)}
        assert m.poser(exe, oui=False) and m.a_le_drapeau(exe) is False
        assert exe.read_bytes()[:somme] == avant[:somme]

    def test_la_somme_est_celle_du_fichier_modifie(self, tmp_path):
        exe = tmp_path / "jeu.exe"
        exe.write_bytes(_exe())
        m.poser(exe)
        d = exe.read_bytes()
        pos = 0x80 + 24 + 64
        assert struct.unpack_from("<I", d, pos)[0] == m.somme_de_controle(d, pos)

    @pytest.mark.parametrize("taille", [0, 1, 2, 3, 7, 64, 4097])
    def test_la_somme_rapide_vaut_la_somme_repliee(self, taille):
        """Grand audit du 2026-11-02 : la somme passe par un seul entier modulo
        0xFFFF au lieu d'un tuple de 9 millions d'entiers ; même résultat que
        l'algorithme de `CheckSumMappedFile`, mot par mot."""
        import random
        rng = random.Random(taille)
        for _ in range(50):
            d = bytes(rng.randrange(256) for _ in range(taille))
            pos = taille // 3 if taille >= 8 else 0
            t = bytearray(d)
            t[pos:pos + 4] = b"\0" * len(t[pos:pos + 4])
            t += b"\0" * (len(t) % 2)
            total = sum(struct.unpack(f"<{len(t) // 2}H", t))
            while total >> 16:
                total = (total & 0xFFFF) + (total >> 16)
            assert m.somme_de_controle(d, pos) == (total + taille) & 0xFFFFFFFF

    @pytest.mark.skipif(sys.platform != "win32", reason="un exe signé de Windows")
    def test_la_somme_d_un_vrai_exe_de_windows(self):
        """La somme que Windows a écrite dans un de ses exes signés."""
        d = (Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "notepad.exe").read_bytes()
        pos = struct.unpack_from("<I", d, 0x3C)[0] + 24 + 64
        assert struct.unpack_from("<I", d, pos)[0] == m.somme_de_controle(d, pos)

    def test_deja_pose_le_fichier_n_est_pas_reecrit(self, tmp_path):
        exe = tmp_path / "jeu.exe"
        exe.write_bytes(_exe(caract=0x012F))
        date = exe.stat().st_mtime_ns
        assert m.poser(exe)
        assert exe.stat().st_mtime_ns == date

    def test_un_exe_64_bits_ou_pas_un_exe_n_est_pas_touche(self, tmp_path):
        exe64 = tmp_path / "x64.exe"
        exe64.write_bytes(_exe(machine=0x8664))
        texte = tmp_path / "lisez-moi.exe"
        texte.write_bytes(b"pas un programme")
        assert not m.poser(exe64) and exe64.read_bytes() == _exe(machine=0x8664)
        assert not m.poser(texte) and m.a_le_drapeau(texte) is None
        assert not m.poser(tmp_path / "absent.exe")

    def test_seulement_les_jeux_vus_avec(self, tmp_path, monkeypatch):
        exe = tmp_path / "jeu.exe"
        exe.write_bytes(_exe())
        monkeypatch.setattr(m, "JEUX", frozenset({"essaye"}))
        m.appliquer("autre", exe)
        assert m.a_le_drapeau(exe) is False
        m.appliquer("essaye", exe)
        assert m.a_le_drapeau(exe) is True


def _exe_deplacable(caract: int = 0x010E) -> bytes:
    """HP.exe : une table de relocation (sixième entrée du répertoire de données)."""
    d = bytearray(_exe(caract=caract))
    struct.pack_into("<2I", d, 0x80 + 24 + 96 + 5 * 8, 0x65000, 0x2E54)
    return bytes(d)


class TestExeANePasDeplacer:
    """HP1 meurt en 0xC0000005 quand Windows force la randomisation des images : son exe est marqué
    sans relocation, Windows le laisse à son adresse (reproduit et mesuré le 2026-12-27)."""

    def _caract(self, exe: Path) -> int:
        return struct.unpack_from("<H", exe.read_bytes(), 0x80 + 22)[0]

    def test_hp1_est_marque_les_autres_non(self, tmp_path):
        for jeu, attendu in (("hp1", 0x012F), ("hp2", 0x012E)):
            exe = tmp_path / f"{jeu}.exe"
            exe.write_bytes(_exe_deplacable())
            m.appliquer(jeu, exe)
            assert self._caract(exe) == attendu

    def test_un_exe_qui_avait_deja_le_drapeau_recoit_la_marque(self, tmp_path):
        """Les joueurs d'avant : le drapeau 4 Go est posé depuis longtemps, la marque manque."""
        exe = tmp_path / "HP.exe"
        exe.write_bytes(_exe_deplacable())
        m.poser(exe)
        m.appliquer("hp1", exe)
        assert self._caract(exe) == 0x012F
        date = exe.stat().st_mtime_ns
        m.appliquer("hp1", exe)
        assert exe.stat().st_mtime_ns == date

    def test_l_exe_d_origine_se_retrouve_a_l_octet(self, tmp_path):
        """Sinon « Réparer » et l'import croiraient HP.exe abîmé."""
        exe = tmp_path / "HP.exe"
        exe.write_bytes(_exe_deplacable())
        m.appliquer("hp1", exe)
        assert m.avant_le_drapeau(exe.read_bytes())[0] == _exe_deplacable()
        assert m.poser(exe, oui=False) and self._caract(exe) == 0x010E

    def test_un_exe_sans_table_d_origine_garde_son_bit(self, tmp_path):
        """Game.exe et les autres : le bit est celui de l'éditeur, il reste."""
        exe = tmp_path / "Game.exe"
        exe.write_bytes(_exe())
        m.poser(exe)
        assert m.avant_le_drapeau(exe.read_bytes())[0] == _exe()


class TestPasDeRelectureInutile:
    def test_un_exe_qui_a_deja_le_drapeau_n_est_pas_relu(self, tmp_path, monkeypatch):
        """Audit du 2026-10-29 : `poser` lisait l'exe entier à chaque lancement,
        même quand le drapeau était déjà là."""
        from pathlib import Path
        exe = tmp_path / "hp.exe"
        exe.write_bytes(_exe())
        m.poser(exe)

        def interdit(self):
            raise AssertionError("exe relu en entier")
        monkeypatch.setattr(Path, "read_bytes", interdit)
        m.appliquer("hp1", exe)
        assert m.a_le_drapeau(exe) is True


@pytest.mark.skipif(sys.platform == "win32", reason="droits POSIX et liens symboliques : Linux")
class TestDroitsEtLiensGardes:
    """`poser` réécrit l'exe par `ecrire_octets_atomique` : avant l'audit Linux du
    2026-11-17 (C2), un exe 0755 ressortait en 0600, et un lien symbolique était
    remplacé par un fichier tandis que sa cible restait sans le drapeau."""

    def test_0755_reste_0755(self, tmp_path):
        exe = tmp_path / "hp1.exe"
        exe.write_bytes(_exe())
        os.chmod(exe, 0o755)
        assert m.poser(exe) is True
        assert m.a_le_drapeau(exe) is True
        assert exe.stat().st_mode & 0o7777 == 0o755

    def test_0644_reste_0644(self, tmp_path):
        exe = tmp_path / "hp1.exe"
        exe.write_bytes(_exe())
        os.chmod(exe, 0o644)
        assert m.poser(exe) is True
        assert exe.stat().st_mode & 0o7777 == 0o644

    def test_le_lien_reste_un_lien_et_sa_cible_est_patchee(self, tmp_path):
        ailleurs = tmp_path / "disque" / "hp1.exe"
        ailleurs.parent.mkdir()
        ailleurs.write_bytes(_exe())
        os.chmod(ailleurs, 0o755)
        lien = tmp_path / "jeux" / "hp1.exe"
        lien.parent.mkdir()
        lien.symlink_to(ailleurs)
        assert m.poser(lien) is True
        assert lien.is_symlink()
        assert os.readlink(lien) == str(ailleurs)
        assert m.a_le_drapeau(ailleurs) is True
        assert ailleurs.stat().st_mode & 0o7777 == 0o755
        # Aucun temporaire laissé, ni à côté du lien ni à côté de la cible.
        assert sorted(p.name for p in lien.parent.iterdir()) == ["hp1.exe"]
        assert sorted(p.name for p in ailleurs.parent.iterdir()) == ["hp1.exe"]
