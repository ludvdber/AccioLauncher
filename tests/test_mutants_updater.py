"""Tests qui tuent les mutants SURVIVANTS de `updater` (audit du 2026-11-18).

Ce que la mutation a montré non vérifié :
- le catalogue n'est récupéré QU'EN https (un `or` → `and` le laissait partir en clair) ;
- la page de release ouverte dans le navigateur n'est QUE sur github.com ;
- la même version que l'installée n'est pas proposée (`> 0`, pas `>= 0`), une version
  d'un seul cran plus récente l'est (`> 0`, pas `> 1`) ;
- « hors ligne » : une réponse d'un serveur suffit à prouver qu'on est en ligne,
  même si un autre échoue. Un faux « hors ligne » désactive le téléchargement d'un
  joueur connecté — « le seul échec inacceptable ici » (`is_online`) ;
- le plafond du catalogue, à l'octet ;
- la mise au propre des notes de release (blocs de code, traits).
"""

import json
import sys
import types
from pathlib import Path

import pytest

from src.core import liens, updater
from src.core.config import APP_VERSION
from src.core.updater import UpdateChecker, extract_release_notes

RACINE = Path(__file__).resolve().parent.parent


def _plus_un(version: str) -> str:
    parties = version.lstrip("v").split(".")
    parties[-1] = str(int(parties[-1]) + 1)
    return ".".join(parties)


class _Reseau:
    """Faux httpx : une réponse (ou une exception) par URL, requêtes relevées."""

    def __init__(self, monkeypatch, reponses: dict[str, object]):
        self.requetes: list[str] = []
        mod = types.ModuleType("httpx")

        class HTTPError(Exception):
            pass

        class TransportError(HTTPError):
            pass

        class HTTPStatusError(HTTPError):
            pass

        class Timeout:
            def __init__(self, *a, **kw):
                pass

        reseau = self

        class _Resp:
            def __init__(self, url):
                rep = reponses[url]
                self.status_code, self._corps = rep if isinstance(rep, tuple) else (200, rep)

            def raise_for_status(self):
                if self.status_code >= 400:
                    raise HTTPStatusError(str(self.status_code))

            def json(self):
                return self._corps

            def iter_bytes(self, taille):
                brut = self._corps if isinstance(self._corps, bytes) else json.dumps(self._corps).encode()
                for i in range(0, len(brut), taille):
                    yield brut[i:i + taille]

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

            def get(self, url, **kw):
                reseau.requetes.append(url)
                if isinstance(reponses.get(url), Exception):
                    raise reponses[url]
                return _Resp(url)

            def stream(self, methode, url, **kw):
                return self.get(url)

        for nom, val in (("HTTPError", HTTPError), ("TransportError", TransportError),
                         ("HTTPStatusError", HTTPStatusError), ("Timeout", Timeout), ("Client", Client)):
            setattr(mod, nom, val)
        self.mod = mod
        monkeypatch.setitem(sys.modules, "httpx", mod)


def _verificateur(catalogue: str = "", version: str = "0.0.1", urls=None) -> UpdateChecker:
    checker = UpdateChecker.__new__(UpdateChecker)
    UpdateChecker.__init__(checker, catalogue, version, {}, urls)
    checker._contact = False
    checker._transport_errors = 0
    return checker


def _release(tag: str, html_url: object = "https://github.com/ludvdber/AccioLauncher/releases/tag/x") -> dict:
    return {"tag_name": tag, "html_url": html_url, "assets": [], "body": ""}


class TestVersionDuLauncher:
    def _propose(self, monkeypatch, donnees) -> list:
        _Reseau(monkeypatch, {updater._LAUNCHER_API: donnees})
        checker = _verificateur()
        recu = []
        checker.launcher_update.connect(lambda *a: recu.append(a))
        checker._check_launcher()
        return recu

    def test_la_meme_version_n_est_pas_proposee(self, monkeypatch):
        """L523 : `> 0`, pas `>= 0`."""
        assert self._propose(monkeypatch, _release("v" + APP_VERSION)) == []

    def test_un_cran_de_plus_est_propose(self, monkeypatch):
        """L523 : `> 0`, pas `> 1` (« 1.3.6 » contre « 1.3.5 » vaut 1)."""
        (recu,) = self._propose(monkeypatch, _release("v" + _plus_un(APP_VERSION)))
        assert recu[0] == _plus_un(APP_VERSION)

    @pytest.mark.parametrize("html_url", ["https://evil.example/releases", 42, "http://github.com/x"])
    def test_page_de_release_hors_de_github_remplacee(self, monkeypatch, html_url):
        """L525 : on n'ouvre dans le navigateur qu'une page de github.com."""
        (recu,) = self._propose(monkeypatch, _release("v" + _plus_un(APP_VERSION), html_url))
        assert recu[1] == liens.DERNIERE_VERSION_URL

    def test_page_de_github_gardee(self, monkeypatch):
        url = "https://github.com/ludvdber/AccioLauncher/releases/tag/v9"
        (recu,) = self._propose(monkeypatch, _release("v" + _plus_un(APP_VERSION), url))
        assert recu[1] == url


class TestCatalogueDistant:
    def test_jamais_en_clair(self, monkeypatch):
        """L427 : une URL http n'est même pas demandée."""
        reseau = _Reseau(monkeypatch, {})
        _verificateur("http://raw.githubusercontent.com/x/games.json")._check_catalog()
        assert reseau.requetes == []

    def _catalogue(self, version: str, taille: int | None = None) -> bytes:
        brut = json.loads((RACINE / "src" / "data" / "games.json").read_text(encoding="utf-8"))
        brut["catalog_version"] = version
        octets = json.dumps(brut).encode()
        return octets + b" " * (taille - len(octets)) if taille else octets

    def test_pile_au_plafond_accepte_et_range(self, monkeypatch, tmp_path):
        """L444 (`>` et non `>=`) ; L461 (le dossier du cache est créé)."""
        url = "https://x.test/games.json"
        _Reseau(monkeypatch, {url: self._catalogue("9.0", updater._CATALOG_MAX_BYTES)})
        cache = tmp_path / "neuf" / "_Launcher" / "catalog_cache.json"
        monkeypatch.setattr(updater, "_LOCAL_CATALOG_PATH", cache)
        checker = _verificateur(url, "0.1")
        recu = []
        checker.catalog_updated.connect(recu.append)
        checker._check_catalog()
        assert recu and cache.stat().st_size == updater._CATALOG_MAX_BYTES

    def test_un_octet_de_trop_refuse(self, monkeypatch, tmp_path):
        url = "https://x.test/games.json"
        _Reseau(monkeypatch, {url: self._catalogue("9.0", updater._CATALOG_MAX_BYTES + 1)})
        monkeypatch.setattr(updater, "_LOCAL_CATALOG_PATH", tmp_path / "c.json")
        checker = _verificateur(url, "0.1")
        recu = []
        checker.catalog_updated.connect(recu.append)
        checker._check_catalog()
        assert recu == [] and not (tmp_path / "c.json").exists()


class TestEnLigne:
    """`is_online` : une réponse suffit, même si un autre serveur est injoignable."""

    def test_le_catalogue_a_repondu(self, monkeypatch, tmp_path):
        """L438 : le catalogue a répondu (même sans nouveauté) ; le launcher est injoignable."""
        url = "https://x.test/games.json"
        reponses: dict[str, object] = {url: (200, b"{}")}
        reseau = _Reseau(monkeypatch, reponses)
        reponses[updater._LAUNCHER_API] = reseau.mod.TransportError("injoignable")
        monkeypatch.setattr(updater, "_LOCAL_CATALOG_PATH", tmp_path / "c.json")
        checker = _verificateur(url, "0.1")
        checker._check_catalog()
        checker._check_launcher()
        assert checker._transport_errors == 1
        assert checker.is_online is True

    def test_le_launcher_a_repondu(self, monkeypatch):
        """L502 et L388 : le launcher a répondu ; les compteurs, eux, sont demandés et injoignables."""
        reponses = {updater._LAUNCHER_API: _release("v" + APP_VERSION)}
        reseau = _Reseau(monkeypatch, reponses)
        reponses[updater._GAMES_RELEASES_API] = reseau.mod.TransportError("injoignable")
        checker = _verificateur(urls={"hp1": [["https://x/hp1.7z"]]})
        checker._check_launcher()
        checker._check_download_counts()
        assert updater._GAMES_RELEASES_API in reseau.requetes
        assert checker._transport_errors == 1
        assert checker.is_online is True

    def test_sans_aucune_reponse_hors_ligne(self, monkeypatch):
        """La contre-épreuve : rien n'a répondu, une tentative a échoué → hors ligne."""
        reponses: dict[str, object] = {}
        reseau = _Reseau(monkeypatch, reponses)
        reponses[updater._LAUNCHER_API] = reseau.mod.TransportError("injoignable")
        checker = _verificateur()
        checker._check_launcher()
        assert checker.is_online is False


class TestNotesDeRelease:
    def test_un_bloc_de_code_disparait_en_entier(self):
        """L114 : dans un bloc de code, même une ligne non vide est écartée."""
        corps = "Nouveau\n```\nsha256 abcdef\n```\nFin"
        assert extract_release_notes({"body": corps}) == "Nouveau\nFin"

    def test_un_trait_fait_des_trois_signes_termine_les_notes(self):
        """`<=` et non `<` : « -*_ » (les trois signes d'un trait) en est un. « = » n'en fait plus partie depuis le
        2026-11-22 : « === » souligne un titre en Markdown, et coupait toutes les notes sous ce titre."""
        assert extract_release_notes({"body": "A\n-*_\nB"}) == "A"
        assert extract_release_notes({"body": "A\n-=*_\nB"}) == "A\nB"


class TestAssetsPublies:
    def test_une_release_ou_un_asset_douteux_n_arrete_pas_la_lecture(self):
        """L58, L61, L183 : `continue`, pas `break`."""
        bon = {"browser_download_url": "https://x/a.7z", "digest": "sha256:" + "ab" * 32, "size": 1}
        releases = ["pas une release", {"assets": ["pas un asset",
                                                   {"browser_download_url": "https://x/b.7z", "digest": "md5:x"},
                                                   bon]}]
        assert updater.extract_asset_digests(releases) == {"https://x/a.7z": "ab" * 32}
        assert updater.extract_asset_sizes(releases) == {"https://x/a.7z": 1}      # L211 : 1 octet compte

    def test_asset_de_la_plateforme_apres_un_asset_douteux(self):
        """L285."""
        assets = ["x", {"name": "AccioLauncher.exe", "browser_download_url": "https://x/AccioLauncher.exe"}]
        assert updater.asset_de_la_plateforme(assets, "win32")["name"] == "AccioLauncher.exe"

    def test_compteur_absent_vaut_zero(self):
        """L229 : sans `download_count`, 0 (et le jeu n'apparaît pas)."""
        releases = [{"assets": [{"browser_download_url": "https://x/hp1.7z"}]}]
        assert updater.aggregate_download_counts(releases, {"hp1": [["https://x/hp1.7z"]]}) == {}

    def test_compteurs_sommes(self):
        releases = [{"assets": [{"browser_download_url": "https://x/hp1.7z", "download_count": 3}]}]
        assert updater.aggregate_download_counts(releases, {"hp1": [["https://x/hp1.7z"]]}) == {"hp1": 3}


class TestEncorePlus:
    def test_meme_version_du_catalogue_pas_rechargee_par_defaut(self, monkeypatch, tmp_path):
        """L321 : `force=False` par défaut : la MÊME version ne se recharge qu'à la demande."""
        url = "https://x.test/games.json"
        brut = json.loads((RACINE / "src" / "data" / "games.json").read_text(encoding="utf-8"))
        brut["catalog_version"] = "0.58"
        _Reseau(monkeypatch, {url: json.dumps(brut).encode()})
        monkeypatch.setattr(updater, "_LOCAL_CATALOG_PATH", tmp_path / "c.json")
        checker = _verificateur(url, "0.58")
        recu = []
        checker.catalog_updated.connect(recu.append)
        checker._check_catalog()
        assert recu == [] and not (tmp_path / "c.json").exists()

    def test_les_compteurs_d_une_vraie_liste_sont_emis(self, monkeypatch):
        """L399 (une liste valide n'est pas écartée) ; L258 (un seul téléchargement compte)."""
        releases = [{"assets": [{"browser_download_url": "https://x/hp1.7z", "download_count": 1}]}]
        _Reseau(monkeypatch, {updater._GAMES_RELEASES_API: releases, liens.RELEASES_PAQUETS_API: [
            {"assets": [{"browser_download_url": "https://x/ambre-noyau-1.10.7z", "download_count": 4}]}]})
        checker = _verificateur(urls={"hp1": [["https://x/hp1.7z"]]})
        recu = []
        checker.download_counts.connect(recu.append)
        checker._check_download_counts()
        assert recu == [{"hp1": 5}]     # l'archive, et le paquet de l'import

    def test_un_double_tiret_n_arrete_pas_les_notes(self):
        """L131 : « -- » est trop court pour un trait : sauté, la suite reste."""
        assert extract_release_notes({"body": "A\n--\nB"}) == "A\nB"
