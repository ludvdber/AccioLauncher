"""Import 1.6 : choix des paquets à télécharger et service des fichiers extraits (`src/core/import_paquets.py`)."""

import hashlib
from pathlib import Path

import pytest

from src.core.import_copie import FichierCible, ImportRefuse, Plan, poser
from src.core.import_paquets import DepuisPaquets, Paquet, charger_paquets, choisir


def _f(chemin: str, contenu: bytes) -> FichierCible:
    return FichierCible(chemin, len(contenu), hashlib.sha256(contenu).hexdigest())


A, B, C = _f("HP2/System/Game.exe", b"exe" * 100), _f("HP2/System/Core.u", b"core" * 50), _f("HP2/Music/m.ogg", b"m" * 9)


def _p(nom: str, taille: int, *fichiers: FichierCible) -> Paquet:
    return Paquet(nom, (f"https://x/{nom}.7z",), taille, frozenset(f.sha256 for f in fichiers))


class TestChoisir:
    def test_rien_a_telecharger_rien_a_choisir(self) -> None:
        assert choisir([], [_p("complement", 10, A)]) == []

    def test_le_complement_suffit(self) -> None:
        complement, langue = _p("complement", 100, A, B), _p("langue-fr", 50, C)
        assert choisir([A, B], [complement, langue]) == [complement]

    def test_complement_et_langue_ensemble(self) -> None:
        complement, langue = _p("complement", 100, A), _p("langue-fr", 50, B)
        assert set(choisir([A, B], [complement, langue])) == {complement, langue}

    def test_un_seul_paquet_moins_lourd_que_le_glouton(self) -> None:
        petit_a, petit_b, les_deux = _p("a", 60, A), _p("b", 60, B), _p("ab", 100, A, B)
        assert choisir([A, B], [petit_a, petit_b, les_deux]) == [les_deux]

    def test_refus_si_rien_ne_couvre(self) -> None:
        with pytest.raises(ImportRefuse, match="aucun paquet"):
            choisir([A, C], [_p("complement", 10, A)])


class TestChargerPaquets:
    def _table(self, paquets: list[dict[str, object]]) -> dict[str, object]:
        return {"archives": {"hp2-v1.7": {"paquets": paquets}}}

    def test_lit_les_paquets_et_leurs_volumes(self) -> None:
        table = self._table([{"nom": "complement", "fichiers": [A.sha256],
                              "parts": [{"nom": "hp2_complement.7z", "taille": 123, "sha256": B.sha256}]}])
        (p,) = charger_paquets(table, "hp2-v1.7", "https://h/rel")
        assert p.urls == ("https://h/rel/hp2_complement.7z",) and p.taille == 123 and p.contenu == {A.sha256}
        assert p.sha256_volumes == (B.sha256,)

    def test_volume_sans_empreinte_refuse(self) -> None:
        table = self._table([{"nom": "c", "fichiers": [], "parts": [{"nom": "c.7z", "taille": 1}]}])
        with pytest.raises(ImportRefuse, match="SHA-256"):
            charger_paquets(table, "hp2-v1.7", "https://h")

    def test_sans_paquets_zero(self) -> None:
        assert charger_paquets({"archives": {"hp2-v1.7": {}}}, "hp2-v1.7", "https://h") == []

    @pytest.mark.parametrize("nom", ["../x.7z", "a/b.7z", "", ".cache"])
    def test_volume_mal_nomme_refuse(self, nom: str) -> None:
        table = self._table([{"nom": "c", "fichiers": [], "parts": [{"nom": nom, "taille": 1, "sha256": A.sha256}]}])
        with pytest.raises(ImportRefuse):
            charger_paquets(table, "hp2-v1.7", "https://h")

    def test_sha_invalide_refuse(self) -> None:
        table = self._table([{"nom": "c", "fichiers": ["zz"], "parts": [{"nom": "c.7z", "taille": 1, "sha256": A.sha256}]}])
        with pytest.raises(ImportRefuse, match="SHA-256"):
            charger_paquets(table, "hp2-v1.7", "https://h")

    def test_adresse_http_refusee(self) -> None:
        paquet = {"nom": "c", "fichiers": [A.sha256], "parts": [{"nom": "c.7z", "taille": 1, "sha256": A.sha256}]}
        with pytest.raises(ImportRefuse, match="HTTPS"):
            charger_paquets(self._table([paquet]), "hp2-v1.7", "http://h")

    def test_version_absente(self) -> None:
        with pytest.raises(ImportRefuse, match="pas d'archive"):
            charger_paquets(self._table([]), "hp2-v9", "https://h")


class TestDepuisPaquets:
    def test_sert_par_le_contenu_et_pose_le_jeu(self, tmp_path: Path) -> None:
        extrait = tmp_path / "paquet"
        (extrait / "ailleurs").mkdir(parents=True)
        (extrait / "ailleurs" / "nom_quelconque").write_bytes(b"exe" * 100)
        (extrait / "Core.u").write_bytes(b"core" * 50)
        (extrait / "inutile.bin").write_bytes(b"?" * 7)
        servir = DepuisPaquets([extrait], [A, B])
        assert A in servir and B in servir and C not in servir
        destination = tmp_path / "jeux" / "HP2"
        destination.parent.mkdir()
        poser(Plan([], [A, B]), destination, servir)
        assert (destination / "HP2" / "System" / "Game.exe").read_bytes() == b"exe" * 100
        assert (destination / "HP2" / "System" / "Game.exe").samefile(extrait / "ailleurs" / "nom_quelconque"), \
            "un paquet extrait dans le cache est lié, pas recopié"

    def test_sans_lien_possible_recopie_et_verifie(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Un disque FAT ou exFAT refuse le lien dur : la copie de secours vérifie le SHA-256 au fil de l'eau."""
        monkeypatch.setattr("src.core.import_paquets.lier", lambda *_: False)
        source = tmp_path / "a"
        source.write_bytes(b"exe" * 100)
        servir = DepuisPaquets([tmp_path], [A])
        servir(A, tmp_path / "copie")
        assert not (tmp_path / "copie").samefile(source)
        source.write_bytes(b"EXE" * 100)
        with pytest.raises(ImportRefuse, match="a changé"):
            servir(A, tmp_path / "copie2")

    def test_fichier_absent_refuse(self, tmp_path: Path) -> None:
        servir = DepuisPaquets([tmp_path], [A])
        with pytest.raises(ImportRefuse, match="aucun paquet"):
            servir(A, tmp_path / "x")

    def test_fichier_change_apres_le_releve_refuse(self, tmp_path: Path) -> None:
        source = tmp_path / "a"
        source.write_bytes(b"exe" * 100)
        servir = DepuisPaquets([tmp_path], [A])
        source.write_bytes(b"EXE" * 100)
        (tmp_path / "jeux").mkdir()
        with pytest.raises(ImportRefuse, match="contenu différent"):
            poser(Plan([], [A]), tmp_path / "jeux" / "HP2", servir)
        assert not (tmp_path / "jeux" / "HP2").exists()
