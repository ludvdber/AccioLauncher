"""Tests qui tuent les mutants SURVIVANTS de `downloader` (audit du 2026-11-18).

La mutation a montré une famille de trous : le téléchargement ARRIVAIT au bon
fichier, donc les tests passaient, mais au prix d'un retéléchargement complet
(empreinte calculée de travers après une reprise, puis rattrapée par une nouvelle
tentative). Sur une archive de 4,6 Go, c'est la différence entre reprendre et tout
refaire. Ces tests comptent donc les REQUÊTES et les ATTENTES, pas seulement le
résultat.

Le faux réseau est celui de tests/test_downloader_stream.py (importé, pas recopié).
"""

import sys

import pytest

pytest.importorskip("pytestqt")

import src.core.downloader as dmod  # noqa: E402
from src.core.downloader import Downloader  # noqa: E402
from tests.test_downloader_stream import PAYLOAD, PAYLOAD_SHA, _make_fake_httpx  # noqa: E402


@pytest.fixture
def reseau(monkeypatch):
    """Le faux httpx, et les attentes entre tentatives relevées au lieu d'être dormies."""
    attentes: list[float] = []
    monkeypatch.setattr(dmod.time, "sleep", attentes.append)

    def installer(payload: bytes = PAYLOAD, **kw):
        mod = _make_fake_httpx(payload, **kw)
        monkeypatch.setitem(sys.modules, "httpx", mod)
        mod.attentes = attentes
        return mod
    return installer


class TestRepriseSansToutRetelecharger:
    def test_reprise_206_une_seule_requete(self, tmp_path, reseau, qtbot):
        """L486, L514-519 : un `.part` repris en 206 est haché préfixe + suite et accepté
        du PREMIER coup — une seule requête, avec Range."""
        httpx = reseau()
        dest = tmp_path / "a.7z"
        (tmp_path / "a.7z.part").write_bytes(PAYLOAD[:5000])
        dl = Downloader(url="https://x.test/a.7z", destination=dest, expected_sha256=PAYLOAD_SHA)
        with qtbot.waitSignal(dl.download_finished, timeout=5000):
            dl.run()
        assert dest.read_bytes() == PAYLOAD
        assert httpx.requetes == [{"Range": "bytes=5000-"}]

    def test_apres_un_416_l_empreinte_vaut_du_premier_coup(self, tmp_path, reseau, qtbot):
        """L497, L548 : après le 416, la seconde requête (sans Range) donne une empreinte
        juste : DEUX requêtes en tout, pas une troisième tentative complète."""
        httpx = reseau(range_416=True)
        dest = tmp_path / "a.7z"
        (tmp_path / "a.7z.part").write_bytes(b"z" * (len(PAYLOAD) + 4096))
        dl = Downloader(url="https://x.test/a.7z", destination=dest, expected_sha256=PAYLOAD_SHA)
        with qtbot.waitSignal(dl.download_finished, timeout=5000):
            dl.run()
        assert len(httpx.requetes) == 2 and "Range" in httpx.requetes[0] and httpx.requetes[1] == {}
        assert httpx.attentes == []


class TestTentatives:
    def test_trois_tentatives_attentes_doublees(self, tmp_path, reseau, qtbot):
        """L231, L254-255 : MAX_RETRIES requêtes, une attente ENTRE deux (pas après la
        dernière), doublée à chaque fois."""
        httpx = reseau(b"contenu corrompu" * 100)
        dl = Downloader(url="https://x.test/a.7z", destination=tmp_path / "a.7z",
                        expected_sha256=PAYLOAD_SHA)
        with qtbot.waitSignal(dl.error, timeout=5000):
            dl.run()
        assert len(httpx.requetes) == dmod.MAX_RETRIES
        assert httpx.attentes == [dmod.BACKOFF_BASE * 2 ** i for i in range(dmod.MAX_RETRIES - 1)]

    def test_multi_parts_memes_tentatives(self, tmp_path, reseau, qtbot):
        """L334, L364-365 : une part qui échoue a ses MAX_RETRIES tentatives, attentes doublées."""
        httpx = reseau(b"contenu corrompu" * 100)
        dl = Downloader(url=None, destination=tmp_path / "a.7z",
                        parts=["https://x.test/a.7z.001"], expected_sha256_parts=[PAYLOAD_SHA])
        with qtbot.waitSignal(dl.error, timeout=5000):
            dl.run()
        assert len(httpx.requetes) == dmod.MAX_RETRIES
        assert httpx.attentes == [dmod.BACKOFF_BASE * 2 ** i for i in range(dmod.MAX_RETRIES - 1)]


class TestPlafond:
    def test_exactement_au_plafond_accepte(self, tmp_path, reseau, qtbot):
        """L421, L452 : `>` et non `>=` : un fichier pile au plafond passe."""
        plafond = int(1 * dmod.SIZE_OVERHEAD_FACTOR * 1024 * 1024)
        reseau(b"x" * plafond)
        dest = tmp_path / "a.7z"
        dl = Downloader(url="https://x.test/a.7z", destination=dest, expected_size_mb=1)
        with qtbot.waitSignal(dl.download_finished, timeout=5000):
            dl.run()
        assert dest.stat().st_size == plafond

    def test_un_octet_de_plus_refuse(self, tmp_path, reseau, qtbot):
        plafond = int(1 * dmod.SIZE_OVERHEAD_FACTOR * 1024 * 1024)
        reseau(b"x" * (plafond + 1))
        dl = Downloader(url="https://x.test/a.7z", destination=tmp_path / "a.7z", expected_size_mb=1)
        with qtbot.waitSignal(dl.error, timeout=5000):
            dl.run()


class TestDossiers:
    def test_destination_dans_des_dossiers_absents(self, tmp_path, reseau, qtbot):
        """L212 : `parents=True` : le cache peut ne pas exister encore."""
        reseau()
        dest = tmp_path / "cache" / "hp1" / "a.7z"
        dl = Downloader(url="https://x.test/a.7z", destination=dest, expected_sha256=PAYLOAD_SHA)
        with qtbot.waitSignal(dl.download_finished, timeout=5000):
            dl.run()
        assert dest.read_bytes() == PAYLOAD

    def test_multi_parts_dans_des_dossiers_absents(self, tmp_path, reseau, qtbot):
        """L314."""
        reseau()
        dest = tmp_path / "cache" / "hp5" / "a.7z"
        dl = Downloader(url=None, destination=dest, parts=["https://x.test/a.7z.001"],
                        expected_sha256_parts=[PAYLOAD_SHA])
        with qtbot.waitSignal(dl.download_finished, timeout=5000):
            dl.run()
        assert (dest.parent / "a.7z.001").read_bytes() == PAYLOAD


class TestMultiParts:
    URLS = ["https://x.test/a.7z.001", "https://x.test/a.7z.002"]

    def test_deux_parts_annoncees_et_terminees(self, tmp_path, reseau, qtbot):
        """L326, L360 : « part 1/2 », « part 2/2 », puis la PREMIÈRE part émise."""
        reseau()
        dest = tmp_path / "a.7z"
        dl = Downloader(url=None, destination=dest, parts=self.URLS,
                        expected_sha256_parts=[PAYLOAD_SHA, PAYLOAD_SHA])
        annonces: list[tuple[int, int]] = []
        dl.part_info.connect(lambda i, n: annonces.append((i, n)))
        with qtbot.waitSignal(dl.download_finished, timeout=5000) as fin:
            dl.run()
        assert annonces == [(1, 2), (2, 2)]
        assert fin.args == [str(tmp_path / "a.7z.001")]

    def test_parts_deja_presentes_rien_a_telecharger(self, tmp_path, reseau, qtbot):
        """L341 : une part déjà là et conforme est GARDÉE (`break`), sans requête."""
        httpx = reseau()
        dest = tmp_path / "a.7z"
        for suffixe in (".001", ".002"):
            (tmp_path / f"a.7z{suffixe}").write_bytes(PAYLOAD)
        dl = Downloader(url=None, destination=dest, parts=self.URLS,
                        expected_sha256_parts=[PAYLOAD_SHA, PAYLOAD_SHA])
        with qtbot.waitSignal(dl.download_finished, timeout=5000):
            dl.run()
        assert httpx.requetes == []


class TestPetitesFonctions:
    @pytest.mark.parametrize("url,index,attendu", [("https://x/a.7z.002", 0, ".002"),
                                                   ("https://x/a.bin", 0, ".001"),
                                                   ("https://x/a.bin", 4, ".005")])
    def test_numero_de_volume(self, url, index, attendu):
        """L47 : le numéro que porte l'asset, sinon le rang + 1."""
        assert dmod._numero_volume(url, index) == attendu

    def test_message_d_echec_sans_rien_a_reprendre(self, tmp_path, qtbot):
        """L171-172 : rien de conservé → le message seul ; un octet → la phrase de reprise."""
        dl = Downloader(url="https://x/a.7z", destination=tmp_path / "a.7z")
        assert dl._message_echec("Échec.", 0) == "Échec."
        assert dl._message_echec("Échec.", 1) != "Échec."


class TestAnnulation:
    def test_verification_annulee_n_annonce_rien(self, tmp_path, reseau, qtbot, monkeypatch):
        """L138 : annulée pendant la relecture d'une archive DÉJÀ en cache, la vérification
        répond « non conforme » : jamais « téléchargement terminé » sur un fichier à moitié lu."""
        reseau()
        dest = tmp_path / "a.7z"
        dest.write_bytes(PAYLOAD)
        dl = Downloader(url="https://x.test/a.7z", destination=dest, expected_sha256=PAYLOAD_SHA)

        def lecture_interrompue(path, cancelled):
            dl.cancel()
            return "0" * 64
        monkeypatch.setattr(dmod, "file_sha256", lecture_interrompue)
        termine = []
        dl.download_finished.connect(termine.append)
        dl.run()
        assert termine == []
