"""Bloc `import` du catalogue (1.6) : table épinglée par son SHA-256, paquets à adresse complète, tables en ligne.

Atelier `notes/doc/import/DISTRIBUTION_PAQUETS.md` § 2 : une version par paquets a son entrée sans archive dans `versions`, jamais recommandée
(la 1.5.x en proposerait la mise à jour sans archive) ; la préparation d'un import ne lit jamais le réseau.
"""
import hashlib
import json
import sys
import types

import pytest

from src.core import import_preparation as ip
from src.core.catalogue_blocs import _parse_import
from src.core.game_data import GameData
from src.core.import_copie import ImportRefuse
from src.core.import_paquets import charger_paquets
from src.core.updater import UpdateChecker

SHA = "a" * 64
TABLE_URL = "https://raw.githubusercontent.com/o/catalogue/main/tables/hpx-1.5.json"
BLOC = {"version": "1.5", "cible": "hpx-v1.5", "code": "grenat", "table": TABLE_URL, "table_sha256": SHA}
NOYAU = "https://github.com/org/ressources/releases/download/grenat-1.5/grenat-noyau-1.5.7z"


def _jeu(bloc: object = BLOC) -> GameData:
    return GameData.from_dict({
        "id": "hpx", "name": "X", "year": 2002, "description": "d", "developer": "d",
        "executable": "HPX/x.exe", "cover_image": "c.jpg", "recommended_version": "1.4",
        "versions": [{"version": "1.4", "download_url": "https://exemple.org/releases/download/hpx-v1.4/hpx.7z"}],
        "import": bloc})


def _table(part: dict) -> dict:
    return {"archives": {"hpx-v1.5": {
        "fichiers": [{"chemin": "HPX/x.exe", "taille": 3, "sha256": "b" * 64}],
        "paquets": [{"nom": "noyau", "parts": [part], "fichiers": ["b" * 64]}]}}}


class TestBloc:
    def test_un_bloc_complet_est_lu(self):
        imp = _jeu().import_
        assert imp is not None
        assert (imp.version, imp.cible, imp.code, imp.table, imp.table_sha256) == (
            "1.5", "hpx-v1.5", "grenat", TABLE_URL, SHA)

    @pytest.mark.parametrize("faute", [
        {"table": "http://raw.githubusercontent.com/o/r/t.json"},       # pas HTTPS
        {"table": "https://exemple.org/t.json"},                        # hôte inconnu
        {"table_sha256": "zz"},                                         # empreinte fausse
        {"cible": "../x"},                                              # jeton non sûr
        {"code": None},
    ])
    def test_un_bloc_faux_est_ecarte_sans_ecarter_le_jeu(self, faute):
        jeu = _jeu(BLOC | faute)
        assert jeu.import_ is None
        assert jeu.recommended_version == "1.4"

    def test_sans_bloc_rien(self):
        assert _parse_import(None) is None
        assert _parse_import(["x"]) is None


class TestTable:
    def test_avec_bloc_la_cible_est_celle_du_bloc(self):
        assert ip._version_cible(_jeu()) == ("hpx-v1.5", "")

    def test_la_table_en_cache_d_abord(self, tmp_path, monkeypatch):
        monkeypatch.setattr(ip, "DOSSIER_TABLES", tmp_path / "tables")
        monkeypatch.setattr(ip, "IMPORT_DIR", tmp_path / "embarquees")
        assert ip.chemin_table(_jeu()) is None
        cache = ip.chemin_en_cache(SHA)
        cache.parent.mkdir()
        cache.write_text("{}", encoding="utf-8")
        assert ip.chemin_table(_jeu()) == cache

    def test_l_embarquee_seulement_si_elle_est_celle_du_catalogue(self, tmp_path, monkeypatch):
        monkeypatch.setattr(ip, "DOSSIER_TABLES", tmp_path / "tables")
        monkeypatch.setattr(ip, "IMPORT_DIR", tmp_path)
        brut = b'{"archives": {}}'
        (tmp_path / "hpx_empreintes.json").write_bytes(brut)
        assert ip.chemin_table(_jeu()) is None
        bon = _jeu(BLOC | {"table_sha256": hashlib.sha256(brut).hexdigest()})
        assert ip.chemin_table(bon) == tmp_path / "hpx_empreintes.json"

    def test_sans_bloc_l_embarquee(self, tmp_path, monkeypatch):
        monkeypatch.setattr(ip, "IMPORT_DIR", tmp_path)
        assert ip.chemin_table(_jeu(None)) == tmp_path / "hpx_empreintes.json"


class TestAdresses:
    def test_un_volume_a_son_adresse_complete(self):
        part = {"nom": "grenat-noyau-1.5.7z", "url": NOYAU, "taille": 10, "sha256": "c" * 64}
        (paquet,) = charger_paquets(_table(part), "hpx-v1.5", "")
        assert paquet.urls == (NOYAU,)

    @pytest.mark.parametrize("url", [
        "http://github.com/org/r/releases/download/t/grenat-noyau-1.5.7z",
        "https://exemple.org/grenat-noyau-1.5.7z",
        "https://github.com/org/r/releases/download/t/autre-nom.7z",     # l'adresse ne nomme pas le volume
        7,
    ])
    def test_une_adresse_douteuse_est_refusee(self, url):
        part = {"nom": "grenat-noyau-1.5.7z", "url": url, "taille": 10, "sha256": "c" * 64}
        with pytest.raises(ImportRefuse):
            charger_paquets(_table(part), "hpx-v1.5", "")

    def test_sans_adresse_ni_release_refus(self):
        part = {"nom": "grenat-noyau-1.5.7z", "taille": 10, "sha256": "c" * 64}
        with pytest.raises(ImportRefuse):
            charger_paquets(_table(part), "hpx-v1.5", "")


@pytest.mark.tables_embarquees
class TestCatalogueEmbarque:
    def test_chaque_version_par_paquets_dit_ses_nouveautes(self):
        """La mise à jour de HP7 du 2026-12-17 est partie sans rien dire au joueur. Son entrée n'a pas d'archive et
        n'est pas la version recommandée : la 1.5.x ne la propose pas."""
        from src.core.game_data import GAMES_JSON_PATH, load_catalog
        for g in load_catalog(GAMES_JSON_PATH).games:
            if g.import_ is None:
                continue
            version = g.get_version(g.import_.version)
            assert version is not None and version.changes, g.id
            assert g.is_downloadable, g.id

    def test_chaque_table_embarquee_est_a_l_octet_celle_du_catalogue(self):
        """Hors ligne, l'import ne vit que de la table embarquée : son SHA-256 doit être celui du bloc (`-text`
        dans `.gitattributes` : aucune conversion de fin de ligne)."""
        from src.core.game_data import GAMES_JSON_PATH, load_catalog
        jeux = [g for g in load_catalog(GAMES_JSON_PATH).games if g.import_ is not None]
        assert jeux
        for g in jeux:
            embarquee = ip.chemin_embarque(g.id)
            assert hashlib.sha256(embarquee.read_bytes()).hexdigest() == g.import_.table_sha256, g.id
            assert ip.disponible(g), g.id


class TestTablesEnLigne:
    @staticmethod
    def _reseau(monkeypatch, corps: bytes) -> list[str]:
        demandes: list[str] = []

        class HTTPError(Exception):
            pass

        class _Resp:
            def raise_for_status(self):
                pass

            def iter_bytes(self, taille=None):
                yield corps

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        class Client:
            def __init__(self, *a, **kw):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def stream(self, methode, url, **kw):
                demandes.append(url)
                return _Resp()

        mod = types.ModuleType("httpx")
        mod.HTTPError = HTTPError
        mod.TransportError = HTTPError
        mod.Timeout = lambda *a, **kw: None
        mod.Client = Client
        monkeypatch.setitem(sys.modules, "httpx", mod)
        return demandes

    @staticmethod
    def _verifier(monkeypatch, tmp_path, jeu: GameData) -> None:
        monkeypatch.setattr(ip, "DOSSIER_TABLES", tmp_path / "tables")
        monkeypatch.setattr(ip, "IMPORT_DIR", tmp_path / "embarquees")
        checker = UpdateChecker(catalog_url="", current_catalog_version="0", installed_versions={})
        checker._catalogue_lu = types.SimpleNamespace(games=(jeu,))
        checker._check_tables()

    def test_la_table_du_catalogue_est_gardee(self, monkeypatch, tmp_path):
        brut = json.dumps({"archives": {}}).encode()
        sha = hashlib.sha256(brut).hexdigest()
        demandes = self._reseau(monkeypatch, brut)
        self._verifier(monkeypatch, tmp_path, _jeu(BLOC | {"table_sha256": sha}))
        assert demandes == [TABLE_URL]
        assert ip.chemin_en_cache(sha).read_bytes() == brut

    def test_une_table_qui_n_est_pas_celle_du_catalogue_est_jetee(self, monkeypatch, tmp_path):
        self._reseau(monkeypatch, b'{"archives": {"pirate": {}}}')
        self._verifier(monkeypatch, tmp_path, _jeu())
        assert not (tmp_path / "tables").exists() or not any((tmp_path / "tables").iterdir())

    def test_une_table_deja_la_ne_se_retelecharge_pas(self, monkeypatch, tmp_path):
        demandes = self._reseau(monkeypatch, b"")
        monkeypatch.setattr(ip, "DOSSIER_TABLES", tmp_path / "tables")
        ip.chemin_en_cache(SHA).parent.mkdir(parents=True)
        ip.chemin_en_cache(SHA).write_text("{}", encoding="utf-8")
        self._verifier(monkeypatch, tmp_path, _jeu())
        assert demandes == []


@pytest.mark.parametrize("chemin", sorted(ip.IMPORT_DIR.glob("*_empreintes.json")), ids=lambda p: p.stem)
def test_une_copie_sans_les_autres_langues_reste_reconnue(chemin):
    """Ce qui reconnaît le jeu (`commun`) ne peut pas être un fichier qu'un paquet de langues apporte : une copie
    anglaise seule serait refusée comme « autre jeu » (HP7 partie 1, essai de bout en bout du 2026-12-12)."""
    table = json.loads(chemin.read_text(encoding="utf-8"))
    commun = {f["sha256"] for f in table.get("commun", [])}
    for version in table["archives"]:
        for paquet in charger_paquets(table, version, "https://exemple.org"):
            if "langues" in paquet.nom:
                assert not commun & paquet.contenu, f"{chemin.name} {version} {paquet.nom}"
