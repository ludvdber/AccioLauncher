"""Les entrées trouvées par le fuzzing des lecteurs d'entrées non fiables (2026-11-18).

Deux sortes de tests :
- `TestInvariants` rejoue les invariants de `tests/fuzz/entrees.py` sur des entrées
  connues et vérifie qu'ils TIENNENT aujourd'hui ;
- chaque `TestBug…` rejoue un défaut trouvé par l'audit (docs/claude/AUDIT_MUTATIONS_FUZZ_2026-11.md), B1 à B9,
  tous corrigés le 2026-11-29 : ce sont désormais des tests de non-régression. Un défaut neuf se prouve d'abord
  par un `xfail(strict=True)` et une ligne de `CONNUS` (tests/fuzz/_commun.py), retirés avec son correctif.

Rien de lent : les campagnes longues tournent hors de pytest (tests/fuzz/fuzz_*.py).
"""

import copy
import io
import json
import zipfile
from pathlib import Path

import pytest

from src.core import compat, folio_hp3, i18n, partage_sauvegardes, pre_launch, reglages_conserves, version_utils
from src.core.config import Config
from src.core.game_data import IniPatch, _parse_catalog
from tests.fuzz import entrees

RACINE = Path(__file__).resolve().parent.parent


def _catalogue_brut() -> dict:
    return json.loads((RACINE / "src" / "data" / "games.json").read_text(encoding="utf-8"))


def _hp1(tmp_path):
    jeu = next(g for g in entrees.jeux() if g.id == "hp1")
    config = Config()
    config.install_path = tmp_path / "jeux"
    ini = config.install_path / "HP1" / "System" / "HP.ini"
    ini.parent.mkdir(parents=True)
    return jeu, config, ini


class TestInvariants:
    """Les invariants tiennent sur des entrées ordinaires et sur des entrées piégées
    que le fuzzing a parcourues sans défaut."""

    @pytest.mark.parametrize("contenu", [b"", bytes(range(256)) * 8, b"\xc1\x83\x2a\x9e" + bytes(400),
                                         b"PK\x03\x04" + bytes(64), b"HPOOTP\0\0" + bytes(0x1000)])
    def test_sauvegardes_abimees(self, contenu):
        entrees.sauvegarde(contenu)

    @pytest.mark.parametrize("texte", [
        "", "2026-11-08T14:03:09\tmort\tLev_Tut1\tbaseHarry\n",
        "2026-11-08T14:03:09\tmort\t\tx\n",              # mort sans carte : comptée, pas classée
        "pas\tune\tdate\tx\n2026-13-45T99:99\tmort\tA\tx\n", "\t\t\t\n" * 50])
    def test_compteur_de_morts(self, texte):
        entrees.compteur(texte)

    @pytest.mark.parametrize("contenu", [b"", b"PK\x05\x06" + bytes(18), b"\0" * 10, b"x" * 100])
    def test_paquets_partages_refuses_proprement(self, contenu):
        entrees.paquet(contenu)

    @pytest.mark.parametrize("contenu", [b"", b"PK\x05\x06" + bytes(18), b"ISc(" + b"\xff" * 200,
                                         bytes(16 * 2048) + b"\x01CD001" + b"\xff" * 4096])
    def test_copies_abimees(self, contenu):
        entrees.copie(contenu)

    def test_paquet_dont_le_manifeste_est_tres_imbrique(self):
        """`RecursionError` hérite de `RuntimeError`, que `_lire_zip` rattrape : refus propre."""
        tampon = io.BytesIO()
        with zipfile.ZipFile(tampon, "w") as z:
            z.writestr("Save1.usa", b"x" * 10)
            z.writestr(partage_sauvegardes.MANIFESTE, "[" * 200_000)
        entrees.paquet(tampon.getvalue())

    @pytest.mark.parametrize("contenu", [b"", b"[]", b"{\"strings\": []}", b"{\"strings\": {\"a\": 1}}",
                                         b"\xff\xfe", b"[" * 50_000])
    def test_fichiers_de_langue_aberrants(self, contenu):
        entrees.pack_de_langue(contenu)

    @pytest.mark.parametrize("brut", [
        [], {}, [1, "x", None], [{"assets": "pas une liste"}], [{"assets": [{"name": 3}]}],
        [{"assets": [{"name": "a.exe", "browser_download_url": "http://x/a.exe"}]}],
        [{"assets": [{"name": "a.AppImage", "browser_download_url": "https://x/a.AppImage",
                      "digest": "sha256:" + "G" * 64, "size": True}], "body": None}]])
    def test_reponses_github_tordues(self, brut):
        entrees.reponse_github(brut)

    @pytest.mark.parametrize("brut", [
        [], {}, 3, [1, {"version": 3}], [{"version": "1", "nom": [], "annonce": [], "points_forts": {}, "changements": 1}],
        [{"version": "1", "points_forts": [1, {"titre": {"fr": 3}, "texte": [], "jeux": "hp1"}]}],
        [{"version": "1", "changements": [{"genre": [], "texte": "a"}, {"genre": "nouveau", "texte": " . A. "}]}]])
    def test_nouveautes_tordues(self, brut):
        entrees.nouveautes_en_ligne(brut)

    @pytest.mark.parametrize("a,b", [("1.2.3", "1.10"), ("v1", "1.0.0"), ("", "."), ("1.beta.5", "1.0.5"),
                                     ("١.٢", "1.2"), ("-1", "1")])
    def test_versions(self, a, b):
        entrees.versions(a, b)

    @pytest.mark.parametrize("contenu", [b"", b"a\r\nb\nc\xff", b"\r\r\n\n", b"\xef\xbb\xbf[A]\r\n",
                                         "\ufeff[A]".encode("utf-16-le")])
    def test_aller_retour_de_lecture_ini(self, contenu):
        entrees.lignes_aller_retour(contenu)

    @pytest.mark.parametrize("contenu,section,cle,valeur", [
        (b"[FirstRun]\r\nReconfig=1\r\n", "FirstRun", "Reconfig", "0"),
        (b"", "FirstRun", "Reconfig", "0"),                                   # section absente : ajoutée
        (b"[A]\r\nK=1\r\n[A]\r\nK=2\r\n", "A", "K", "3"),                     # section en double
        (b"\xef\xbb\xbf[A]\r\nK=1\r\n", "A", "K", "3"),                       # BOM UTF-8
        (b"[A]\rK=1\r", "A", "K", "3"),                                       # fins CR seules
        (b"[A]\r\nK=" + b"x" * 100_000 + b"\r\n", "A", "K", "3"),             # ligne géante
        ("[A]\r\nNom=Frédéric\r\n".encode("cp1252"), "A", "Nom", "Hélène"),    # page ANSI
    ])
    def test_patch_ini_tordu(self, contenu, section, cle, valeur):
        entrees.patch_ini(contenu, section, cle, valeur)

    @pytest.mark.parametrize("texte,section,cle,valeur", [
        ("[MAIN]\nFPSLimit = 60 // max fps", "MAIN", "FPSLimit", "144"),
        ("[MAIN]\n;FPSLimit=60", "MAIN", "FPSLimit", "30"),
        ("[MAIN]\nA=1\n[MAIN]\nA=2", "main", "A", "3"),
        ("", "MAIN", "A", "1"),
    ])
    def test_reglages_du_correctif(self, texte, section, cle, valeur):
        entrees.reglage_correctif(texte, section, cle, valeur)

    @pytest.mark.parametrize("neuf,ancien,livre", [
        ("[S]\nA=1\nB=2", "[S]\nA=3", "[S]\nA=1"),
        ("[S]\r\nA=1\r\n", "[S]\nA=9\n", ""),
        ("", "", ""),
    ])
    def test_fusion_des_reglages(self, neuf, ancien, livre):
        entrees.fusion(neuf, ancien, livre)


# ─── Les bugs prouvés (non corrigés) ───

class TestBugB1VersionAvecUnChiffreUnicode:
    """B1 : `version_utils._parts` teste `isdigit()` puis appelle `int()`. « ² » est un
    chiffre pour `isdigit` mais pas pour `int` ; au-delà de 4300 chiffres, `int` refuse
    aussi. Le catalogue DISTANT accepte une telle version, et `GameManager.has_update`
    (appelé sans `try` par la fenêtre principale, `main_window.py:298`) plante alors à
    chaque démarrage pour qui a ce jeu installé."""

    @pytest.mark.parametrize("version", ["1.²", "1." + "9" * 5000])
    def test_le_catalogue_accepte_cette_version(self, version):
        brut = copy.deepcopy(_catalogue_brut())
        brut["games"][0]["recommended_version"] = version
        jeu = next(g for g in _parse_catalog(brut).games if g.id == brut["games"][0]["id"])
        assert jeu.recommended_version == version

    @pytest.mark.parametrize("version", ["1.²", "1." + "9" * 5000])
    def test_update_disponible_ne_leve_pas(self, version):
        assert isinstance(version_utils.update_disponible("1.0", version), bool)


class TestBugB2PaquetPartageCorrompu:
    """B2 : un zip de partage dont les données compressées sont abîmées fait lever une
    erreur de DÉCOMPRESSION dans `partage_sauvegardes._lire_zip` : `zlib.error` (deflate),
    `ZstdError` (Zstandard, lu par `zipfile` depuis Python 3.14 ; trouvé par le fuzzing),
    `EOFError`, `LZMAError`. Aucune n'est rattrapée, et « Importer » (copies_dialog.py:376)
    n'a pas de `try` : rapport de plantage au lieu de « Sauvegarde non importée »."""

    @pytest.mark.parametrize("methode", [zipfile.ZIP_DEFLATED, zipfile.ZIP_ZSTANDARD],
                             ids=["deflate", "zstd"])
    def test_zip_corrompu_refuse_proprement(self, tmp_path, methode):
        tampon = io.BytesIO()
        with zipfile.ZipFile(tampon, "w", methode) as z:
            z.writestr("Save1.usa", b"A" * 5000)
        octets = bytearray(tampon.getvalue())
        debut = octets.find(b"Save1.usa") + len("Save1.usa")
        for i in range(debut, debut + 6):      # les données compressées, CRC et en-têtes intacts
            octets[i] ^= 0xFF
        source = tmp_path / "partage.zip"
        source.write_bytes(bytes(octets))
        spec = next(g for g in entrees.jeux() if g.id == "hp1").sauvegardes
        assert partage_sauvegardes.lire(source, spec) == partage_sauvegardes.ILLISIBLE


class TestBugB3LangueTresImbriquee:
    """B3 : `i18n._read_pack` rattrape (OSError, ValueError) ; un JSON imbriqué très
    profond lève `RecursionError`. Déposé dans `_Launcher/i18n/`, il empêche le launcher
    de démarrer (`_discover` est appelé à la construction de l'interface). Le catalogue
    et la mise à jour, eux, rattrapent déjà `RecursionError` (`game_data.py:560`)."""

    def test_fichier_de_langue_tres_imbrique_ignore(self):
        entrees.pack_de_langue(b"[" * 200_000)


class TestBugB4ValeurDIniAvecUneFinDeLigneUnicode:
    """B4 : `ecrire_cle_ini` refuse \\r et \\n dans une valeur, mais pas \\x0b, \\x0c,
    \\x1c… que `str.splitlines` (utilisé par `lire_cle_ini`) prend pour des fins de ligne :
    la valeur est écrite, puis relue COUPÉE, et réécrite à chaque lancement."""

    @pytest.mark.parametrize("valeur", ["a\x0bb", "a\x0cb", "a\x1cb"])
    def test_ce_qui_est_ecrit_se_relit(self, tmp_path, valeur):
        jeu, config, ini = _hp1(tmp_path)
        ini.write_bytes(b"[A]\r\nK=1\r\n")
        patch = IniPatch(file=str(ini), section="A", key="K", value=valeur)
        ecrit = pre_launch.ecrire_cle_ini(patch, jeu, config)
        assert not ecrit or pre_launch.lire_cle_ini(patch, jeu, config) == valeur


class TestBugB5FusionAvecDesFinsDeLigneMelees:
    """B5 : `reglages_conserves.fusionner` découpe le fichier sur SA fin de ligne,
    `valeurs` sur `splitlines`. Fins mêlées (CRLF et LF) : une clé de [B] prend la valeur
    de [A]. \\r isolé : la fin de la ligne disparaît. Même en fusionnant un fichier avec
    lui-même."""

    @pytest.mark.parametrize("neuf", ["[A]\r\nK=1\n[B]\r\nK=2\r\n", "[S]\nA=1\rB=2\n"])
    def test_fusionner_un_fichier_avec_lui_meme_ne_change_rien(self, neuf):
        assert reglages_conserves.fusionner(neuf, neuf) == (neuf, 0)


class TestBugB6CleDuCatalogueAvecUneEspace:
    """B6 : le catalogue accepte une clé d'INI portant une espace (« Reconfig »
    suivi d'une espace) ; `ecrire_cle_ini` compare la clé du fichier, nettoyée, à la clé
    brute : jamais égales, et chaque lancement AJOUTE une ligne au HP.ini."""

    def test_le_catalogue_accepte_la_cle(self):
        brut = copy.deepcopy(_catalogue_brut())
        jeu = next(j for j in brut["games"] if j.get("pre_launch", {}).get("ini_patches"))
        jeu["pre_launch"]["ini_patches"][0]["key"] = "Reconfig "
        lu = next(g for g in _parse_catalog(brut).games if g.id == jeu["id"])
        assert lu.pre_launch.ini_patches[0].key == "Reconfig "

    def test_trois_lancements_une_seule_ligne(self, tmp_path):
        jeu, config, ini = _hp1(tmp_path)
        ini.write_bytes(b"[FirstRun]\r\nReconfig=1\r\n")
        patch = IniPatch(file=str(ini), section="FirstRun", key="Reconfig ", value="0")
        for _ in range(3):
            pre_launch.ecrire_cle_ini(patch, jeu, config)
        assert ini.read_bytes().count(b"Reconfig") == 1


class TestBugB7GabaritIncoherentDansUneLangueDuJoueur:
    """B7 : `test_i18n.test_placeholders_preserves` garde les fichiers LIVRÉS ; un
    fichier déposé dans `_Launcher/i18n/` n'est pas contrôlé. Une traduction
    « {n} games installed » pour « {} jeux installés » fait lever KeyError au
    `.format()` de l'appelant (`settings_panel.py:755`)."""

    @pytest.fixture
    def langue_du_joueur(self, tmp_path, monkeypatch):
        (tmp_path / "en.json").write_text(json.dumps(
            {"strings": {"{} jeux installés, {}": "{n} games installed, {}"}}), encoding="utf-8")
        monkeypatch.setattr(i18n, "USER_I18N_DIR", tmp_path)
        langue = i18n.get_language()
        i18n._reset_for_tests()
        i18n.set_language("en")
        yield
        i18n.set_language(langue)
        i18n._reset_for_tests()

    def test_le_format_de_l_appelant_tient(self, langue_du_joueur):
        assert "3" in i18n.tr("{} jeux installés, {}").format(3, "2 Go")


class TestBugB8DossierProtonAvecUnExposant:
    """B8 (trouvé par une propriété hypothesis) : même racine que B1, dans
    `compat._cle_version` : un dossier `GE-Proton10-34¹` (avec son fichier `proton`)
    dans `compatibilitytools.d` fait lever `proton_installe`, donc `compat.lanceur()`,
    appelé au démarrage sous Linux."""

    def test_le_dossier_bizarre_ne_bloque_pas(self, tmp_path):
        for nom in ("GE-Proton10-34", "GE-Proton10-34¹"):
            (tmp_path / nom).mkdir()
            (tmp_path / nom / "proton").write_text("", encoding="utf-8")
        # Ce que B8 cassait, c'est le démarrage (l'exception) ; lequel des deux l'emporte importe peu.
        assert compat.proton_installe([tmp_path]) in {str(tmp_path / "GE-Proton10-34"), str(tmp_path / "GE-Proton10-34¹")}


class TestBugB9SauvegardeHp3AuxStructuresEnTableau:
    """B9 (trouvé par fuzz_sauvegardes après 24 min et 10 millions d'entrées) : une
    sauvegarde de HP3 dont `FoundStatus` est un TABLEAU de structures (liste de listes)
    au lieu d'une structure. `_champs` et `_niveaux` déballaient chaque élément en
    (nom, indice, valeur) : ValueError, et la page Folio plantait à chaque ouverture.
    L'entrée de 741 octets du fuzzer n'a pas été gardée (`corpus/` est ignoré par git) :
    les propriétés lues sont fabriquées ici, telles que `textures_ue1` les rendrait."""

    ETOILES = [("FoundStatus", 0, [[("LevelID", 0, "CR"), ("NumInLevel", 0, 3)], [("Found", 0, 1)]]),
               ("FoundStatus", 1, [("LevelID", 0, "GH"), ("NumInLevel", 0, 2), ("Found", 0, 1), ("Found", 1, 1)])]

    class _Paquet:
        def __init__(self, _contenu):
            pass

        def lues(self, classe):
            if classe == "JellybeanCollection":
                return [("iNumItems", 0, 12)]
            if classe in ("ChallengeStarManager", "SecretManager"):
                return TestBugB9SauvegardeHp3AuxStructuresEnTableau.ETOILES
            return []

    @pytest.fixture(autouse=True)
    def _paquet(self, monkeypatch):
        monkeypatch.setattr(folio_hp3.textures_ue1, "Paquet", self._Paquet)
        folio_hp3._valeurs.cache_clear()
        yield
        folio_hp3._valeurs.cache_clear()

    def test_lire_ne_leve_pas(self):
        partie = folio_hp3.lire(b"\0" * 741)
        assert partie is not None and partie.dragees == 12
        # La structure en tableau est ignorée ; la bonne, à côté, est lue.
        assert [(n.ident, n.trouves, n.total) for n in partie.etoiles] == [("GH", 2, 2)]

    def test_les_emplacements_du_folio_ne_levent_pas(self, tmp_path):
        save = tmp_path / "Save0.usa"
        save.write_bytes(b"\0" * 741)
        assert [r.dragees for r in folio_hp3.emplacements({"Save0.usa": save})] == [12]

