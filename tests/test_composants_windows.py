"""Composants Windows installés d'un clic (ACT-054, audit du 2026-10-07).

Aucun test n'exécute un installeur ni n'ouvre d'invite : `executer_programme_eleve` est
interdit par `conftest`, le réseau et la signature sont bouchonnés ici.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core import composants_windows as cw
from src.core import system_checks
from tests.test_preparation_wine import _boite_espion, _Vue


@pytest.fixture
def jeu_hp7a():
    from src.core.game_data import GameData
    return GameData.from_dict({
        "id": "hp7a", "name": "HP7", "year": 2010, "description": "d", "developer": "EA",
        "executable": "HP7/pc/hp7.exe", "cover_image": "c.jpg",
        "requires": ["vcredist2005_x86"], "versions": []})


class TestPaquets:
    def test_un_installeur_par_famille_dans_l_ordre(self):
        paquets = cw.paquets_pour(["xinput1_3", "vcredist_x86", "d3dx9_43",
                                   "vcredist2005_x86", "d3dcompiler_43", "inconnu"])
        assert [p.cle for p in paquets] == ["vc2005", "vc2022", "directx"]

    def test_tout_prerequis_declarable_a_son_installeur(self):
        """Un identifiant que le catalogue peut déclarer sans installeur ici
        retomberait en silence sur la page : la table doit rester complète."""
        assert set(system_checks.PREREQUIS) == set(cw.PAQUET_DU_PREREQUIS)

    def test_tout_vient_de_chez_microsoft_en_https(self):
        for p in cw.PAQUETS.values():
            assert p.url.startswith(("https://download.microsoft.com/", "https://aka.ms/"))


class TestCommande:
    """Audit du 2026-10-29 : rien de modifiable par l'utilisateur ne doit être lancé élevé. 2026-12-13 : plus de
    PowerShell élevé, que Defender a classé cheval de Troie (règle 133) ; un `cmd` enchaîne les installeurs,
    verrouillés par le launcher (`verrouiller`)."""

    _SOURCE = Path("C:/Users/Frédéric O'Brien (&)/AppData/Local/Temp/accio_composants_x")

    def test_un_seul_cmd_par_son_chemin_systeme_enchaine_les_installeurs(self):
        programme, parametres = cw.commande_d_installation(
            cw.paquets_pour(("vcredist2005_x86", "xinput1_3")), self._SOURCE)
        assert programme.replace("/", "\\").lower().endswith("\\system32\\cmd.exe")
        vc2005, directx = self._SOURCE / "vc2005.exe", self._SOURCE / "directx.exe"
        assert parametres == f'/d /s /c ""{vc2005}" /q & "{directx}" /Q"'
        assert "powershell" not in parametres.lower() and "Bypass" not in parametres

    @pytest.mark.parametrize("piege", ['"', "%TEMP%", "\n"])
    def test_refuse_ce_que_cmd_lirait(self, piege):
        with pytest.raises(ValueError):
            cw.commande_d_installation(cw.paquets_pour(("vcredist_x86",)), Path(f"C:/T{piege}x"))

    @pytest.mark.skipif(sys.platform != "win32", reason="verrou Windows")
    def test_le_verrou_laisse_lancer_mais_rien_remplacer(self, tmp_path):
        """Le fichier verrouillé se lance et se lit ; il ne s'écrit, ne se renomme ni ne s'efface, et son dossier
        ne se renomme pas : un programme du même compte ne peut rien glisser à sa place pendant l'invite."""
        import os
        import shutil
        import subprocess
        from contextlib import ExitStack
        dossier = tmp_path / "accio_composants_x"
        dossier.mkdir()
        exe = dossier / "where.exe"
        shutil.copyfile(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "where.exe"), exe)
        with ExitStack() as pile:
            cw.verrouiller(exe, pile)
            assert subprocess.run([str(exe), "/?"], capture_output=True, timeout=30).returncode == 0  # nosec B603
            assert exe.read_bytes()[:2] == b"MZ"
            for geste in (lambda: exe.open("r+b"), lambda: exe.rename(dossier / "autre.exe"), exe.unlink,
                          lambda: dossier.rename(tmp_path / "ailleurs")):
                with pytest.raises(OSError):
                    geste()
        exe.unlink()        # le verrou tombé, tout redevient possible

    @pytest.mark.skipif(sys.platform != "win32", reason="verrou Windows")
    def test_un_fichier_deja_ouvert_en_ecriture_refuse_le_verrou(self, tmp_path):
        from contextlib import ExitStack
        exe = tmp_path / "vc.exe"
        exe.write_bytes(b"MZ")
        with exe.open("r+b"), ExitStack() as pile, pytest.raises(OSError):
            cw.verrouiller(exe, pile)


class TestSignature:
    SUJET = "CN=Microsoft Corporation, O=Microsoft Corporation, L=Redmond, S=Washington, C=US"

    def test_valide_et_microsoft(self):
        assert cw.est_signe_par_microsoft("Valid", self.SUJET)

    @pytest.mark.parametrize("statut, sujet", [
        ("HashMismatch", SUJET),     # le fichier a bougé après la signature
        ("NotSigned", ""),
        ("Valid", "CN=Microsoft Corporation Fake, O=Quelqu'un, C=US"),
        ("Valid", "CN=Autre, O=Microsoft Corporation"),
    ])
    def test_tout_le_reste_est_refuse(self, statut, sujet):
        assert not cw.est_signe_par_microsoft(statut, sujet)

    @pytest.mark.skipif(sys.platform != "win32", reason="Authenticode : Windows seulement")
    def test_la_vraie_lecture_par_powershell(self, monkeypatch, tmp_path):
        """Le script encodé, le fichier passé par l'environnement, la sortie
        « statut|sujet » : jamais exécutés pour de vrai avant le 2026-10-24.
        Lecture seule, aucune invite. explorer.exe est signé par catalogue au nom
        de « Microsoft Windows » : lu Valid, puis refusé (un installeur Visual C++
        est signé « Microsoft Corporation »)."""
        import os
        from pathlib import Path
        lus = []
        vraie = cw.est_signe_par_microsoft
        monkeypatch.setattr(cw, "est_signe_par_microsoft",
                            lambda statut, sujet: lus.append((statut, sujet)) or vraie(statut, sujet))
        explorer = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "explorer.exe")
        assert not cw.signature_microsoft(Path(explorer))
        assert lus[-1][0] == "Valid" and "O=Microsoft Corporation" in lus[-1][1]
        nu = tmp_path / "nu.exe"
        nu.write_bytes(b"MZ" + b"\0" * 64)
        assert not cw.signature_microsoft(nu)
        assert lus[-1][0] in ("NotSigned", "UnknownError")


    def test_powershell_7_ne_lui_passe_pas_ses_modules(self, monkeypatch, tmp_path):
        """Hérité d'un terminal PowerShell 7, PSModulePath fait échouer Windows
        PowerShell sans un mot : la CI était rouge, et un joueur lancé depuis ce
        terminal se voyait refuser les installeurs Microsoft."""
        import subprocess
        monkeypatch.setattr(cw.sys, "platform", "win32")
        monkeypatch.setattr("src.core.win_utils.dossier_systeme", lambda: r"C:\Windows\System32")
        monkeypatch.setenv("PSModulePath", r"C:\Program Files\PowerShell\7\Modules")
        vus = {}

        def run(args, **k):
            vus.update(k["env"])
            return subprocess.CompletedProcess(args, 0, b"Valid|" + self.SUJET.encode(), b"")
        monkeypatch.setattr(cw.subprocess, "run", run)
        assert cw.signature_microsoft(tmp_path / "vc.exe")
        assert not any(c.upper() == "PSMODULEPATH" for c in vus)
        assert vus["ACCIO_FICHIER"] == str(tmp_path / "vc.exe")


class _Fil(cw.InstallationComposants):
    """Le vrai fil, réseau et signature bouchonnés."""

    def __init__(self, prerequis, signe=True, code=0):
        super().__init__(prerequis)
        self.telecharges = []
        self._signe = signe
        self._code = code

    def _telecharger(self, paquet, fichier):
        fichier.write_bytes(b"MZ")
        self.telecharges.append(paquet.cle)
        return True


class TestLeFil:
    def _executer(self, monkeypatch, fil, code, restants=()):
        lances = []
        verrouilles = []
        monkeypatch.setattr(cw, "signature_microsoft", lambda f: f.name in verrouilles and fil._signe)
        monkeypatch.setattr(cw, "verrouiller", lambda f, _pile: verrouilles.append(f.name))

        def eleve(programme, parametres, _abandon=None, couper=False):
            assert couper, "fermer le launcher arrête la chaîne : ses verrous tombent avec lui"
            lances.append(parametres)
            return code
        monkeypatch.setattr(cw, "executer_programme_eleve", eleve)
        monkeypatch.setattr(system_checks, "prerequis_manquants", lambda _r: list(restants))
        fins = []
        fil.installation_terminee.connect(lambda ok, raison: fins.append((ok, raison)))
        fil.run()
        return fins[0], lances

    def test_tout_est_installe(self, monkeypatch):
        fil = _Fil(["vcredist2005_x86", "xinput1_3"])
        fin, lances = self._executer(monkeypatch, fil, 0)
        assert fin == (True, "")
        assert fil.telecharges == ["vc2005", "directx"]
        assert len(lances) == 1, "une seule invite pour tous les composants"

    def test_une_signature_refusee_n_execute_rien(self, monkeypatch):
        fil = _Fil(["vcredist2005_x86"], signe=False)
        fin, lances = self._executer(monkeypatch, fil, 0)
        assert fin == (False, cw.SIGNATURE) and lances == []

    def test_invite_refusee(self, monkeypatch):
        fin, _ = self._executer(monkeypatch, _Fil(["vcredist_x86"]), None)
        assert fin == (False, cw.REFUSEE)

    def test_la_relecture_fait_foi(self, monkeypatch):
        """Code 0 partout, mais la DLL n'est toujours pas là : c'est un échec."""
        fin, _ = self._executer(monkeypatch, _Fil(["vcredist_x86"]), 0, ["vcredist_x86"])
        assert fin == (False, cw.COMPOSANTS)

    def test_le_dossier_temporaire_ne_reste_pas(self, monkeypatch, tmp_path):
        crees = []
        vrai = cw.tempfile.mkdtemp

        def mkdtemp(**k):
            crees.append(vrai(dir=tmp_path, **k))
            return crees[-1]
        monkeypatch.setattr(cw.tempfile, "mkdtemp", mkdtemp)
        self._executer(monkeypatch, _Fil(["vcredist_x86"]), 0)
        assert crees and not any(tmp_path.iterdir())


@pytest.fixture
def windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")


class TestLesBoites:
    def test_la_question_nomme_tout_annonce_l_invite_et_le_poids(self, monkeypatch, windows,
                                                                  jeu_hp7a):
        from src.ui import game_detail_handlers as gdh
        monkeypatch.setattr(gdh, "prerequis_manquants",
                            lambda _r: ["vcredist2005_x86", "xinput1_3"])
        vus = _boite_espion(monkeypatch, 0)
        vue = _Vue(jeu_hp7a)
        gdh.proposer_preparation(vue, jeu_hp7a, puis_jouer=True)
        titre, texte, choix = vus[0]
        assert "Visual C++ 2005" in texte and "DirectX" in texte
        assert "administrateur" in texte and "Mo" in texte
        assert choix == ("Tout installer et lancer", "Ouvrir la page Microsoft", "Plus tard")
        assert vue.preparations == [("hp7a", ["vcredist2005_x86", "xinput1_3"], True)]

    def test_plus_tard_n_installe_rien(self, monkeypatch, windows, jeu_hp7a):
        from src.ui import game_detail_handlers as gdh
        monkeypatch.setattr(gdh, "prerequis_manquants", lambda _r: ["vcredist2005_x86"])
        _boite_espion(monkeypatch, 2)
        vue = _Vue(jeu_hp7a)
        gdh.proposer_preparation(vue, jeu_hp7a, puis_jouer=True)
        assert vue.preparations == []

    def test_un_refus_de_l_invite_n_ouvre_pas_de_boite(self, monkeypatch, windows, jeu_hp7a):
        """Règle 69 : un refus n'est pas une erreur."""
        from src.ui import game_detail_handlers as gdh
        vus = _boite_espion(monkeypatch, 0)
        vue = _Vue(jeu_hp7a)
        gdh.apres_preparation(vue, "hp7a", False, cw.REFUSEE, True)
        assert not vus and len(vue.notes) == 1

    def test_une_signature_refusee_le_dit_et_offre_la_page(self, monkeypatch, windows, jeu_hp7a):
        from src.ui import game_detail_handlers as gdh
        ouverts = []
        monkeypatch.setattr(gdh, "open_url", ouverts.append)
        monkeypatch.setattr(gdh, "prerequis_manquants", lambda _r: ["vcredist2005_x86"])
        vus = _boite_espion(monkeypatch, 0)
        gdh.apres_preparation(_Vue(jeu_hp7a), "hp7a", False, cw.SIGNATURE, True)
        assert "pas signé par Microsoft" in vus[0][1]
        assert ouverts == [system_checks.VCREDIST_2005_URL]

    def test_reussite_puis_jouer(self, monkeypatch, windows, jeu_hp7a):
        from src.ui import game_detail_handlers as gdh
        joues = []
        monkeypatch.setattr(gdh, "on_play", lambda vue, **k: joues.append(k))
        gdh.apres_preparation(_Vue(jeu_hp7a), "hp7a", True, "", True)
        assert joues == [{}]


def test_l_installateur_a_le_contrat_du_preparateur_wine():
    """La fiche et la barre du bas parlent à l'un ou à l'autre sans savoir lequel."""
    from src.ui.installateur_composants import InstallateurComposants
    from src.ui.preparateur_wine import PreparateurWine
    for nom in ("message", "commencee", "progression", "terminee", "en_cours", "journal",
                "demarrer", "annuler", "shutdown"):
        assert nom in dir(InstallateurComposants) and nom in dir(PreparateurWine), nom


def test_rien_a_installer_ne_demarre_rien(qtbot):
    from src.ui.installateur_composants import InstallateurComposants
    inst = InstallateurComposants()
    assert not inst.demarrer(SimpleNamespace(id="hpx"), ["inconnu"], False)
    assert not inst.en_cours


def test_annuler_pendant_l_installation_ne_dit_pas_annulee(qtbot):
    """Une fois l'invite acceptée, les installeurs de Microsoft vont au bout :
    « annulée » était faux à cette étape (audit du 2026-11-02)."""
    from src.ui.installateur_composants import InstallateurComposants
    inst = InstallateurComposants()
    messages = []
    inst.message.connect(messages.append)
    inst._fil = SimpleNamespace(annuler=lambda: None)
    inst.annuler()
    assert messages[-1] == "Installation des composants annulée."
    inst._on_etape("installation", "DirectX")
    inst.annuler()
    assert "vont au bout" in messages[-1]
    inst._fil = None


class TestLeVraiTelechargement:
    """`_telecharger` lui-même (audit des tests du 2026-12-18) : les autres tests du fil le remplacent."""

    @staticmethod
    def _fil(monkeypatch, reponse):
        import httpx
        monkeypatch.setattr("src.core.reseau.client",
                            lambda timeout: httpx.Client(transport=httpx.MockTransport(reponse)))
        fil = cw.InstallationComposants(())
        lignes: list[str] = []
        fil.avancement.connect(lignes.append)
        return fil, lignes

    _PAQUET = cw.Paquet("vc", "Visual C++ 2005", "https://download.microsoft.com/vc.exe", "/q", 3)

    def test_le_fichier_est_ecrit_et_le_poids_annonce(self, monkeypatch, tmp_path):
        import httpx
        fil, lignes = self._fil(monkeypatch, lambda r: httpx.Response(200, content=b"x" * 3000,
                                                                       headers={"Content-Length": "3000"}))
        assert fil._telecharger(self._PAQUET, tmp_path / "vc.exe")
        assert (tmp_path / "vc.exe").read_bytes() == b"x" * 3000
        assert lignes and lignes[-1].startswith("Visual C++ 2005")

    def test_une_erreur_du_serveur_rend_faux(self, monkeypatch, tmp_path):
        import httpx
        fil, _ = self._fil(monkeypatch, lambda r: httpx.Response(404))
        assert not fil._telecharger(self._PAQUET, tmp_path / "vc.exe")

    def test_une_annulation_arrete_l_ecriture(self, monkeypatch, tmp_path):
        import httpx
        fil, _ = self._fil(monkeypatch, lambda r: httpx.Response(200, content=b"x" * 300_000))
        monkeypatch.setattr(fil, "isInterruptionRequested", lambda: True)   # requestInterruption() : fil en marche seulement
        assert not fil._telecharger(self._PAQUET, tmp_path / "vc.exe")
        assert (tmp_path / "vc.exe").stat().st_size < 300_000
