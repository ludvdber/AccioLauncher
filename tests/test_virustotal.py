"""Les scripts réseau de la construction : l'envoi à VirusTotal le téléchargement qui réessaie et la roue figée."""

import hashlib
import importlib.util
import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parent.parent


def _module(nom: str):
    spec = importlib.util.spec_from_file_location(f"_accio_build_{nom}", RACINE / "build" / f"{nom}.py")
    module = importlib.util.module_from_spec(spec)
    chemins = sys.path[:]
    spec.loader.exec_module(module)     # un script peut y ajouter `build/` pour lui seul
    sys.path[:] = chemins
    return module


vt = _module("virustotal")
telechargement = _module("telechargement")
module_rust = _module("module_rust")

CONTENU = b"MZ\r\n\x00contenu"


class _Serveur:
    """Un faux VirusTotal : chaque requête est notée, les réponses se règlent."""

    def __init__(self, dossier: Path) -> None:
        self.dossier = dossier
        self.fichier = str(dossier / "Accio.exe")
        self.requetes: list = []
        self.panne_envoi = False
        self.statuts = ["queued", "completed"]
        self.resultats = {"A": {"category": "undetected", "result": None}}

    def __call__(self, requete, timeout):
        self.requetes.append(requete)
        url = requete.full_url
        if url.endswith("/files/upload_url"):
            data = "https://www.virustotal.com/_ah/upload/x"
        elif "/_ah/upload/" in url:
            if self.panne_envoi:
                raise TimeoutError("trop long")
            data = {"type": "analysis", "id": "abc=="}
        else:
            statut = self.statuts.pop(0) if len(self.statuts) > 1 else self.statuts[0]
            data = {"attributes": {"status": statut, "results": self.resultats}}
        return io.BytesIO(json.dumps({"data": data}).encode())

    @property
    def resume(self) -> str:
        return (self.dossier / "resume.md").read_text(encoding="utf-8")


@pytest.fixture
def serveur(monkeypatch, tmp_path):
    s = _Serveur(tmp_path)
    (tmp_path / "Accio.exe").write_bytes(CONTENU)
    monkeypatch.setattr(vt.urllib.request, "urlopen", s)
    monkeypatch.setattr(vt.time, "sleep", lambda _s: None)
    monkeypatch.setenv("VT_API_KEY", "cle-secrete")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "resume.md"))
    return s


class TestVirusTotal:
    def test_envoi_attente_et_resume(self, serveur, capsys):
        assert vt.main([serveur.fichier]) == 0
        envoi = serveur.requetes[1]
        assert envoi.get_method() == "POST"
        assert b"\r\n\r\n" + CONTENU + b"\r\n--" in envoi.data
        assert len(serveur.requetes) == 4, "adresse, envoi, en cours, finie"
        assert "aucune alerte sur 1 antivirus" in serveur.resume
        assert vt.lien(hashlib.sha256(CONTENU).hexdigest()) in serveur.resume
        assert "cle-secrete" not in capsys.readouterr().out + serveur.resume

    def test_une_alerte_se_nomme_sans_faire_echouer(self, serveur):
        serveur.resultats = {"A": {"category": "undetected", "result": None},
                             "B": {"category": "malicious", "result": "Trojan.Gen"},
                             "C": {"category": "type-unsupported", "result": None}}
        assert vt.main([serveur.fichier]) == 0
        assert "1 alerte(s) sur 2 antivirus** : B (Trojan.Gen)" in serveur.resume

    def test_un_envoi_rate_se_dit(self, serveur):
        serveur.panne_envoi = True
        assert vt.main([serveur.fichier]) == 1
        assert "pas envoyé" in serveur.resume

    def test_une_analyse_trop_longue_ne_passe_pas_pour_propre(self, serveur):
        serveur.statuts = ["queued"]
        assert vt.main([serveur.fichier]) == 0
        assert "encore en cours" in serveur.resume

    def test_sans_avis_ne_passe_pas_pour_propre(self):
        assert "aucun avis" in vt.resumer("a", "0", {"status": "completed", "results": {}})

    def test_sans_cle_rien_ne_part(self, serveur, monkeypatch):
        monkeypatch.setenv("VT_API_KEY", "")
        assert vt.main([serveur.fichier]) == 2
        assert serveur.requetes == []

    @pytest.mark.parametrize("url", ["https://exemple.org/x", "http://www.virustotal.com/x",
                                     "https://virustotal.com.exemple.org/x"])
    def test_la_cle_ne_part_que_chez_virustotal(self, serveur, url):
        with pytest.raises(ValueError, match="inattendue"):
            vt._appel(url, "cle")
        assert serveur.requetes == []

    def test_le_workflow_et_les_notes_se_repondent(self):
        workflow = (RACINE / ".github/workflows/release.yml").read_text(encoding="utf-8")
        avant, job = workflow.split("\n  virustotal:\n")
        assert "secrets.VT_API_KEY" in job and "secrets.VT_API_KEY" not in avant, "la clé reste dans son job"
        assert "continue-on-error: true" in job, "une panne de VirusTotal ne bloque pas la release"
        assert "contents: read" in job and "write" not in job
        assert "build/virustotal.py dist/AccioLauncher.exe dist/AccioLauncher-x86_64.AppImage" in job
        notes = (RACINE / ".github/release-notes.md").read_text(encoding="utf-8")
        assert vt.lien("{SHA256}") in notes and vt.lien("{SHA256_LINUX}") in notes


class TestTelechargement:
    @staticmethod
    def _suite(monkeypatch, *reponses):
        restant = list(reponses)

        def urlopen(*_a, **_k):
            r = restant.pop(0)
            if isinstance(r, Exception):
                raise r
            return io.BytesIO(r)
        monkeypatch.setattr(telechargement.urllib.request, "urlopen", urlopen)
        monkeypatch.setattr(telechargement.time, "sleep", lambda _s: None)
        return restant

    def test_un_delai_depasse_se_rejoue(self, monkeypatch):
        self._suite(monkeypatch, TimeoutError("The read operation timed out"), b"ok")
        assert telechargement.telecharger("https://x/y") == b"ok"

    def test_abandon_apres_le_dernier_essai(self, monkeypatch):
        restant = self._suite(monkeypatch, *[TimeoutError("non")] * 6)
        with pytest.raises(TimeoutError):
            telechargement.telecharger("https://x/y")
        assert len(restant) == 6 - telechargement.ESSAIS

    def test_un_404_ne_se_rejoue_pas(self, monkeypatch):
        absent = urllib.error.HTTPError("https://x/y", 404, "absent", {}, None)
        restant = self._suite(monkeypatch, absent, b"ok")
        with pytest.raises(urllib.error.HTTPError):
            telechargement.telecharger("https://x/y")
        assert restant == [b"ok"]


class TestRoueFigee:
    @pytest.fixture
    def recus(self, tmp_path, monkeypatch):
        """Les adresses demandées ; la roue publiée est `b"roue"`."""
        demandes = []
        monkeypatch.setattr(module_rust, "ROUES", tmp_path / "rust")
        monkeypatch.setitem(module_rust.EMPREINTES, "win32", ("win_amd64", hashlib.sha256(b"roue").hexdigest()))
        monkeypatch.setattr(module_rust, "telecharger", lambda url: (demandes.append(url), b"roue")[1])
        return demandes

    def test_telechargee_une_fois_puis_reprise(self, recus):
        assert module_rust.roue("win32").read_bytes() == b"roue"
        module_rust.roue("win32")
        assert len(recus) == 1 and recus[0].startswith("https://github.com/ludvdber/accio-lecteurs/")

    def test_une_roue_abimee_sur_le_disque_se_retelecharge(self, recus):
        module_rust.roue("win32").write_bytes(b"autre")
        assert module_rust.roue("win32").read_bytes() == b"roue" and len(recus) == 2

    def test_une_autre_empreinte_n_ecrit_rien(self, recus, monkeypatch):
        monkeypatch.setattr(module_rust, "telecharger", lambda _url: b"autre")
        with pytest.raises(ValueError):
            module_rust.roue("win32")
        assert not module_rust.ROUES.exists()
