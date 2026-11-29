"""Tests qui tuent les mutants SURVIVANTS de `extractors` (audit du 2026-11-18).

La barrière des LIENS : 7-Zip et `zipfile` écrivent À TRAVERS un lien déjà présent
dans le dossier du jeu. `liens_sortants` les trouve, l'extraction refuse. La
mutation a montré quatre cas que rien ne vérifiait : le zip (le contrôle pouvait
sauter sans qu'un test le voie), le dossier du jeu qui est LUI-MÊME un lien, un
lien cassé, et `followlinks=False` (descendre dans un lien sortant, c'est lister
ce qu'il y a AILLEURS).
"""

import io
import os
import sys
import zipfile

import pytest

from src.core import extractors

LIENS = pytest.mark.skipif(sys.platform == "win32", reason="liens symboliques sans droit spécial : Linux")


def _zip(chemin, *noms: str) -> None:
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as z:
        for nom in noms:
            z.writestr(nom, b"x")
    chemin.write_bytes(tampon.getvalue())


@LIENS
class TestLiensSortants:
    def test_dossier_absent(self, tmp_path):
        """L254-255 : rien à lister → une liste vide (pas None)."""
        assert extractors.liens_sortants(tmp_path / "absent") == []

    def test_le_dossier_du_jeu_est_lui_meme_un_lien(self, tmp_path):
        """L263 : `chemin == dossier` : un dossier de jeu qui est un lien est signalé,
        même si sa cible, résolue, « contient » tout ce qu'il y a dedans."""
        ailleurs = tmp_path / "ailleurs"
        ailleurs.mkdir()
        jeu = tmp_path / "jeux" / "HP1"
        jeu.parent.mkdir()
        jeu.symlink_to(ailleurs, target_is_directory=True)
        assert extractors.liens_sortants(jeu) == [jeu]

    def test_un_dossier_de_jeu_lien_casse(self, tmp_path):
        """L254 : un lien CASSÉ n'« existe » pas, mais 7-Zip créerait sa cible en écrivant."""
        jeu = tmp_path / "HP1"
        jeu.symlink_to(tmp_path / "pas_encore_la", target_is_directory=True)
        assert extractors.liens_sortants(jeu) == [jeu]

    def test_on_ne_descend_pas_dans_un_lien_sortant(self, tmp_path):
        """L259 : `followlinks=False` : seul le lien est signalé, pas ce qu'il y a derrière."""
        ailleurs = tmp_path / "ailleurs"
        ailleurs.mkdir()
        (ailleurs / "plus_loin").symlink_to(tmp_path)
        jeu = tmp_path / "jeux" / "HP1"
        jeu.mkdir(parents=True)
        (jeu / "System").symlink_to(ailleurs, target_is_directory=True)
        assert extractors.liens_sortants(jeu) == [jeu / "System"]

    def test_un_lien_interne_n_est_pas_signale(self, tmp_path):
        jeu = tmp_path / "HP1"
        (jeu / "System").mkdir(parents=True)
        (jeu / "Alias").symlink_to(jeu / "System", target_is_directory=True)
        assert extractors.liens_sortants(jeu) == []


@LIENS
class TestZipALaTraverseDUnLien:
    def test_zip_refuse_si_le_dossier_du_jeu_porte_un_lien_sortant(self, tmp_path):
        """L468 : le contrôle des liens vaut AUSSI pour un zip. Sans lui, `HP1/System/x.dll`
        s'écrivait dans le dossier que vise le lien."""
        ailleurs = tmp_path / "ailleurs"
        ailleurs.mkdir()
        destination = tmp_path / "jeux"
        (destination / "HP1").mkdir(parents=True)
        (destination / "HP1" / "System").symlink_to(ailleurs, target_is_directory=True)
        archive = tmp_path / "hp1.zip"
        _zip(archive, "HP1/System/x.dll")
        with pytest.raises(extractors.ArchiveRefusee):
            extractors.extract_zip(archive, destination, lambda p: None, lambda: False, dossier_du_jeu="HP1")
        assert not (ailleurs / "x.dll").exists()


class TestProgressionDuZip:
    def test_pourcentages(self, tmp_path):
        """L478-482 : 1 entrée sur 4 = 25 %, …, la dernière = 100 %."""
        archive = tmp_path / "a.zip"
        _zip(archive, "HP1/a", "HP1/b", "HP1/c", "HP1/d")
        vus: list[int] = []
        extractors.extract_zip(archive, tmp_path / "jeux", vus.append, lambda: False, dossier_du_jeu="HP1")
        assert vus == [25, 50, 75, 100]
        assert sorted(os.listdir(tmp_path / "jeux" / "HP1")) == ["a", "b", "c", "d"]
