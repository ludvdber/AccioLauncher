"""Un fichier en plusieurs volumes : nommage, volumes gardés dans le cache, empreintes.

Le 2026-08-21, la part était rangée sous le nom de son asset (« hp5.7z.001 »), qui ne porte pas la version : une part de
la v1.0 restée en cache était servie pour la v1.1. Les volumes portent depuis le nom de la destination.

Le faux httpx sert un corps DIFFÉRENT par URL, sans quoi on ne verrait pas la différence entre l'ancienne et la nouvelle
version : c'est tout l'enjeu.
"""

import hashlib
import sys
import types
from pathlib import Path

import pytest

pytest.importorskip("pytestqt")

from src.core.downloader import Downloader, _numero_volume  # noqa: E402

BASE = "https://exemple.test/releases/download"
V1 = [f"{BASE}/hp7a-v1.0/hp7a.7z.001", f"{BASE}/hp7a-v1.0/hp7a.7z.002"]
V2 = [f"{BASE}/hp7a-v1.1/hp7a.7z.001", f"{BASE}/hp7a-v1.1/hp7a.7z.002"]
CORPS_V1 = {V1[0]: b"ANCIENNE-001-" * 200, V1[1]: b"ANCIENNE-002-" * 200}
CORPS_V2 = {V2[0]: b"NOUVELLE-001-" * 200, V2[1]: b"NOUVELLE-002-" * 200}


class _URL:
    def __init__(self, s: str):
        self._s = s
        self.scheme = s.split(":", 1)[0]

    def __str__(self):
        return self._s


def _installer_httpx(monkeypatch, corps_par_url: dict):
    """Faux httpx rejouant un corps par URL — le vrai code de streaming tourne."""
    mod = types.ModuleType("httpx")

    class HTTPError(Exception):
        pass

    class HTTPStatusError(HTTPError):
        def __init__(self, response):
            super().__init__("status")
            self.response = response

    class Timeout:
        def __init__(self, **kw):
            pass

    class _Response:
        def __init__(self, url, headers_in):
            corps = corps_par_url[url]
            plage = (headers_in or {}).get("Range")
            if plage:
                debut = int(plage.split("=")[1].rstrip("-"))
                self._body, self.status_code = corps[debut:], 206
            else:
                self._body, self.status_code = corps, 200
            self.headers = {"content-length": str(len(self._body))}
            self.url = _URL(url)

        def raise_for_status(self):
            pass

        def iter_bytes(self, chunk_size):
            for i in range(0, len(self._body), chunk_size):
                yield self._body[i:i + chunk_size]

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class Client:
        def __init__(self, **kw):
            pass

        def stream(self, method, url, headers=None):
            return _Response(url, headers or {})

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    mod.Client, mod.Timeout = Client, Timeout
    mod.HTTPError, mod.HTTPStatusError = HTTPError, HTTPStatusError
    monkeypatch.setitem(sys.modules, "httpx", mod)


def _telecharger(cache, nom_archive, parts, **kw):
    """Lance un vrai Downloader et retourne le chemin livré."""
    recu = []
    dl = Downloader(url=None, destination=cache / nom_archive, parts=parts,
                    expected_size_mb=0, **kw)
    dl.download_finished.connect(recu.append)
    dl.run()
    return recu[0] if recu else None


class TestNumeroDeVolume:
    def test_le_numero_de_l_asset_est_conserve(self):
        assert _numero_volume("https://x.test/jeu.7z.002", 0) == ".002"

    def test_une_url_sans_numero_retombe_sur_le_rang(self):
        """Il faut bien produire quelque chose de séquentiel : 7z.exe l'exige."""
        assert _numero_volume("https://x.test/archive", 0) == ".001"
        assert _numero_volume("https://x.test/archive.zip", 1) == ".002"


class TestPartsDansLeDesordre:
    def test_le_volume_001_est_livre(self, tmp_path, qtbot, monkeypatch):
        """Audit du 2026-11-16 : la première URL listée était livrée à
        l'installeur, `.002` ici, et 7z.exe n'ouvre un multi-volumes que par
        son premier volume."""
        _installer_httpx(monkeypatch, CORPS_V2)
        livre = _telecharger(tmp_path, "hp7a_v1.1.7z", list(reversed(V2)))
        assert livre is not None and Path(livre).name == "hp7a_v1.1.7z.001"


class TestVersionPerimee:
    """Le cœur du défaut : demander la v1.1 doit livrer la v1.1."""

    def test_les_parts_portent_la_version_dans_leur_nom(self, tmp_path, qtbot, monkeypatch):
        _installer_httpx(monkeypatch, CORPS_V1)
        _telecharger(tmp_path, "hp7a_v1.0.7z", V1)
        assert sorted(p.name for p in tmp_path.iterdir()) == [
            "hp7a_v1.0.7z.001", "hp7a_v1.0.7z.002"]

    def test_la_version_precedente_n_est_jamais_servie(self, tmp_path, qtbot, monkeypatch):
        """Sans empreinte disponible — le cas où rien d'autre ne rattrape l'erreur."""
        _installer_httpx(monkeypatch, CORPS_V1)
        _telecharger(tmp_path, "hp7a_v1.0.7z", V1)

        _installer_httpx(monkeypatch, CORPS_V2)
        livre = _telecharger(tmp_path, "hp7a_v1.1.7z", V2)

        assert livre is not None
        contenu = Path(livre).read_bytes()
        assert contenu.startswith(b"NOUVELLE-001-"), (
            "la part de la version précédente a été servie pour la nouvelle")


class TestEmpreinteDesParts:
    """Audit des tests, 2026-11-15 : la vérification part par part (HP5 : huit parts,
    4,6 Go) n'était exécutée par aucun test, ni une part corrompue en route, ni une
    part en cache abîmée."""

    EMPREINTES = [hashlib.sha256(CORPS_V2[u]).hexdigest() for u in V2]

    @pytest.fixture(autouse=True)
    def _sans_attente(self, monkeypatch):
        monkeypatch.setattr("src.core.downloader.time.sleep", lambda _s: None)

    def test_une_part_corrompue_en_route_echoue_et_garde_les_autres(self, tmp_path, qtbot, monkeypatch):
        corrompu = {V2[0]: CORPS_V2[V2[0]], V2[1]: b"X" + CORPS_V2[V2[1]][1:]}
        _installer_httpx(monkeypatch, corrompu)
        erreurs = []
        dl = Downloader(url=None, destination=tmp_path / "hp7a_v1.1.7z", parts=V2,
                        expected_size_mb=0, expected_sha256_parts=self.EMPREINTES)
        dl.error.connect(lambda msg, echec: erreurs.append((msg, echec)))
        livres = []
        dl.download_finished.connect(livres.append)
        dl.run()
        assert livres == [], "une archive à la part corrompue a été livrée"
        assert len(erreurs) == 1 and "2/2" in erreurs[0][0]
        assert erreurs[0][1].cause == "empreinte", "la part 1, juste, est gardée"
        assert sorted(p.name for p in tmp_path.iterdir()) == ["hp7a_v1.1.7z.001"]

    def test_une_part_abimee_en_cache_est_retelechargee(self, tmp_path, qtbot, monkeypatch):
        (tmp_path / "hp7a_v1.1.7z.001").write_bytes(b"abime" * 100)
        _installer_httpx(monkeypatch, CORPS_V2)
        livre = _telecharger(tmp_path, "hp7a_v1.1.7z", V2, expected_sha256_parts=self.EMPREINTES)
        assert livre is not None
        assert (tmp_path / "hp7a_v1.1.7z.001").read_bytes() == CORPS_V2[V2[0]]
