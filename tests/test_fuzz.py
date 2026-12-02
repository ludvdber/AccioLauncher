"""Les invariants du fuzzing, rejoués sur des cas connus.

Atheris ne tourne que sous Linux (workflow `fuzz.yml`) : sans ce fichier, un
invariant devenu faux — ou une barrière qui aurait changé — ne se verrait
qu'en CI, et pas dans `build.bat`. Chaque cas ci-dessous est une attaque déjà
écrite quelque part dans ce projet, ou un défaut que le fuzzing a trouvé.
"""

import copy
import json

import pytest

from tests.fuzz import invariants
from src.core.config import GAMES_JSON_PATH


@pytest.fixture(scope="module")
def vrai_catalogue():
    return json.loads(GAMES_JSON_PATH.read_text(encoding="utf-8"))


class TestCatalogue:
    def test_le_vrai_catalogue(self, vrai_catalogue):
        invariants.catalogue(vrai_catalogue)

    @pytest.mark.parametrize("brut", [None, 42, "x", [], {}, {"games": "x"}, [1, "a", None]])
    def test_racines_absurdes(self, brut):
        invariants.catalogue(brut)

    def test_annee_infinie_ne_plante_pas(self, vrai_catalogue):
        """Trouvé en préparant le fuzzing : `1e999` est du JSON valide, et
        `int(inf)` lève OverflowError, qui traversait `load_catalog`."""
        brut = copy.deepcopy(vrai_catalogue)
        brut["games"][0]["year"] = float("inf")
        invariants.catalogue(brut)

    @pytest.mark.parametrize("champ, valeur", [
        ("executable", "../../evil.exe"),
        ("executable", "..\\..\\evil.exe"),
        ("executable", "C:/Windows/evil.exe"),
        ("warning_url", "javascript:alert(1)"),
        ("post_install", {"sous_dossier": "../pc"}),
        ("versions", [{"version": "1", "download_url": "http://x"}]),
        ("versions", [{"version": "1", "download_parts": ["https://a", "file:///b"]}]),
        ("dll_overrides", ["d3d9=;dxgi=b"]),
        ("dll_overrides", ["..\\d3d9"]),
        ("dll_overrides", "d3d9"),
        ("dll_overrides", [None, "d3d9"]),
        ("essential_files", ["..\\..\\Windows\\System32\\d3d11.dll"]),
        ("essential_files", ["HP1/System/HP.exe", "C:/x.dll"]),
        ("essential_files", "HP1/System/HP.exe"),
    ])
    def test_valeurs_hostiles(self, vrai_catalogue, champ, valeur):
        brut = copy.deepcopy(vrai_catalogue)
        brut["games"][0][champ] = valeur
        invariants.catalogue(brut)

    def test_schema_https_en_casse_mixte(self, vrai_catalogue):
        """Trouvé par le fuzzing en CI (2026-09-19) : « httPs:// » était gardé
        tel quel pour un contributeur et un avertissement, alors que les
        téléchargements exigent « https:// ». C'est bien du https — il est
        désormais rendu sous sa forme canonique."""
        from src.core.game_data import _parse_catalog
        brut = copy.deepcopy(vrai_catalogue)
        brut["contributors"] = [{"name": "X", "url": "httPs://github.com/ludvdber"}]
        brut["games"][0]["warning_url"] = "HTTPS://example.org/aide"
        invariants.catalogue(brut)
        cat = _parse_catalog(brut)
        assert cat.contributors[0].url == "https://github.com/ludvdber"
        assert cat.games[0].warning_url == "https://example.org/aide"

    def test_taille_infinie_garde_le_jeu(self, vrai_catalogue):
        """Grand audit du 2026-11-02 : `"size_mb": 1e999` levait OverflowError
        dans `_taille_mo` et faisait écarter le jeu ENTIER."""
        from src.core.game_data import _parse_catalog
        brut = copy.deepcopy(vrai_catalogue)
        brut["games"][0]["versions"][0]["size_mb"] = float("inf")
        invariants.catalogue(brut)
        cat = _parse_catalog(brut)
        assert cat.games[0].id == brut["games"][0]["id"]
        assert cat.games[0].versions[0].size_mb == 0

    @pytest.mark.parametrize("champ, valeur, attendu", [
        ("delete_files", "%DOCUMENTS%\\Jeu\\Detected.ini", ()),   # une phrase, pas une liste
        ("create_files", [5, None, "%DOCUMENTS%\\Jeu\\Running.ini"],
         ("%DOCUMENTS%\\Jeu\\Running.ini",)),
        ("delete_files", {"a": 1}, ()),
    ])
    def test_listes_de_chemins_mal_formees(self, vrai_catalogue, champ, valeur, attendu):
        """Grand audit du 2026-11-02 : une chaîne passait `tuple()` lettre par
        lettre, et une entrée non chaîne ne cassait qu'au clic sur JOUER."""
        from src.core.game_data import _parse_catalog
        brut = copy.deepcopy(vrai_catalogue)
        brut["games"][0]["pre_launch"] = {champ: valeur}
        invariants.catalogue(brut)
        jeu = _parse_catalog(brut).games[0]
        assert jeu.id == brut["games"][0]["id"]
        assert getattr(jeu.pre_launch, champ) == attendu

    def test_un_patch_ini_mal_forme_est_ecarte_seul(self, vrai_catalogue):
        from src.core.game_data import _parse_catalog
        brut = copy.deepcopy(vrai_catalogue)
        bon = {"file": "%DOCUMENTS%\\Jeu\\Jeu.ini", "section": "S", "key": "K", "value": "1"}
        brut["games"][0]["pre_launch"] = {"ini_patches": [bon, {**bon, "value": 1}, "x", {"file": "a"}]}
        brut["games"][0]["post_install"] = {"config_files": [{"source": 3, "destination": "~/x.ini"}]}
        invariants.catalogue(brut)
        jeu = _parse_catalog(brut).games[0]
        assert [p.value for p in jeu.pre_launch.ini_patches] == ["1"]
        assert jeu.post_install.config_files == ()

    @pytest.mark.parametrize("raw", [
        "%DOCUMENTS%\\..\\..\\Windows\\win.ini",
        "%DOCUMENTS%/../evil.ini",
        "%INSTALL_DIR%\\..\\..\\..\\evil.ini",
        "C:\\Windows\\win.ini",
        "/etc/evil.ini",
        "%DOCUMENTS%\\Jeu\\Save.sav",            # sauvegarde : pas un .ini
        "%DOCUMENTS%\\Jeu\\Jeu.ini",
        "%INSTALL_DIR%\\System\\Jeu.ini",
    ])
    def test_barriere_pre_lancement(self, vrai_catalogue, tmp_path, raw):
        """Grand audit du 2026-11-02 : la barrière qui décide ce que le
        catalogue distant peut SUPPRIMER n'avait aucun test de remontée."""
        from src.core.config import Config
        from src.core.game_data import _parse_catalog
        jeu = _parse_catalog(vrai_catalogue).games[0]
        invariants.chemin_pre_lancement(raw, jeu, Config(install_path=tmp_path / "jeux"))

    def test_barriere_pre_lancement_refuse_la_remontee(self, vrai_catalogue, tmp_path):
        from src.core.config import Config
        from src.core.game_data import _parse_catalog
        from src.core.pre_launch import resolve_safe_path
        jeu = _parse_catalog(vrai_catalogue).games[0]
        config = Config(install_path=tmp_path / "jeux")
        for raw in ("%DOCUMENTS%\\..\\..\\evil.ini", "%INSTALL_DIR%/../../evil.ini",
                    "%DOCUMENTS%\\Jeu\\Save.sav"):
            assert resolve_safe_path(raw, jeu, config) is None, raw
        assert resolve_safe_path("%DOCUMENTS%\\Jeu\\Jeu.ini", jeu, config) is not None

    def test_injection_reg_par_le_catalogue(self, vrai_catalogue):
        brut = copy.deepcopy(vrai_catalogue)
        jeu = next(j for j in brut["games"] if "language_registry" in j)
        langue = next(iter(jeu["language_registry"]["languages"].values()))
        langue["values"] = {"Locale": 'fr\r\n[HKEY_LOCAL_MACHINE\\x]\r\n"a"="b"'}
        invariants.catalogue(brut)


class TestRegistre:
    CLE = "Software\\Electronic Arts\\Jeu"

    @pytest.mark.parametrize("valeur", [
        "French\r\n[HKLM\\Software\\Microsoft\\Windows\\CurrentVersion\\Run]\r\n\"x\"=\"evil.exe\"",
        "fr\u0085[HKEY_LOCAL_MACHINE\\x]",      # NEL, un saut de ligne C1
        "fr\u2028x",                             # séparateur de ligne Unicode
        'fr"\\',
        "C:\\Jeux\\HP7\\",
    ])
    def test_valeurs(self, valeur):
        invariants.registre_ecrit("HKLM", self.CLE, {"Locale": valeur}, 32)

    @pytest.mark.parametrize("cle", [
        "Software\\a]\r\n[HKEY_LOCAL_MACHINE\\x",
        "Software\\Microsoft\\Windows\\CurrentVersion\\Run",
        "Software\\..\\..\\System",
        "Software\\Editeur\u2029Jeu",
    ])
    def test_cles(self, cle):
        invariants.registre_ecrit("HKLM", cle, {"Locale": "fr"}, 32)

    def test_les_separateurs_unicode_sont_refuses(self):
        """Durci en préparant le fuzzing : `_controle` ne voyait que le C0 et
        DEL ; NEL et les séparateurs Unicode passaient."""
        from src.core.game_registry import refus_de_valeur
        for c in ("\u0085", "\u2028", "\u2029", "\x9b"):
            assert refus_de_valeur("Locale", "fr" + c) is not None


class TestArchive:
    @pytest.mark.parametrize("nom", [
        "HP1/System/HP.exe", "../evil.dll", "..\\evil.dll", "a/../../x",
        "C:/x", "/etc/passwd", "//serveur/partage", " ../x", ".. /evil.dll",
        "a/.. /.. /x", "... /x", "./ok.txt", " ./x", "a/C:x", "HP.exe:flux",
    ])
    def test_noms(self, tmp_path, nom):
        destination = tmp_path / "jeu"
        destination.mkdir()
        invariants.entree_archive(destination, nom)

    @pytest.mark.parametrize("nom", [".. /evil.dll", "a/.. /.. /x", "... /x", "a/ ./b",
                                     " ./x", "a/C:x", "HP1/System/HP.exe:flux"])
    def test_points_et_espaces_refuses(self, nom):
        """Durci en préparant le fuzzing : Windows retire points et espaces en
        fin de nom, et `check_path_traversal` jugeait « .. /x » HORS du
        dossier quand `is_unsafe_entry` le jugeait sûr. Même désaccord sur un
        deux-points hors de la tête du nom, qui désigne sous NTFS un flux de
        données alternatif."""
        from src.core.extractors import is_unsafe_entry
        assert is_unsafe_entry(nom)


class TestCheminUnique:
    """Audit du 2026-10-07 (P1-006, ACT-007, M-10) : quatre gardes « chemin
    relatif sûr » qui ne refusaient pas la même chose. Une seule maintenant."""

    @pytest.mark.parametrize("nom", [
        "HP1/System/HP.exe", "game.exe", "../evil.dll", "a/C:x", "HP.exe:flux",
        ".. /evil.dll", "a/... /x", " ./x", "x/\x00.exe", "x" * 261, "HP1/CON",
        "HP1/nul.txt", "/etc/passwd", "\\\\srv\\p\\x", "", "   ", ".", "./", "Game/./x",
        # Trouvé par le fuzzing en CI (2026-10-09) : un nom BLANC, refusé par
        # le catalogue comme champ vide, pas comme chemin.
        "\n", "\t", "　", "\x85",
        # Trouvé par le fuzzing en CI (2026-10-29) : le catalogue refuse en plus
        # un exécutable sous les données du launcher, que « Désinstaller » effacerait.
        "_launcher", "_Launcher/x.exe",
    ])
    def test_les_trois_gardes_de_chemin_donnent_le_meme_verdict(self, nom):
        invariants.meme_verdict(nom)

    def test_aucune_garde_ne_redefinit_la_sienne(self):
        """Le motif « deux listes qu'aucun calcul ne relie » revient dès qu'un
        module se refait SA garde : chacun doit appeler `chemins`."""
        from src.core import catalogue_blocs, extractors, game_data, game_manager
        for module in (catalogue_blocs, extractors, game_data, game_manager):
            assert not hasattr(module, "_est_relatif_sur"), module.__name__
            assert not hasattr(module, "_is_safe_relative"), module.__name__
            assert not hasattr(module, "_PERIPHERIQUES"), module.__name__

    def test_un_executable_sans_nom_de_fichier_est_refuse(self):
        """Le manager tire le dossier du jeu du premier composant : « . »
        passait la barrière et `get_game_path` levait IndexError."""
        from src.core.game_data import GameData
        for exe in (".", "./", ".\\"):
            with pytest.raises(ValueError):
                GameData.from_dict({**invariants._JEU_MINIMAL, "executable": exe})


def _bigf(corps: bytes, entrees: list[tuple[int, int, bytes]], nombre: int | None = None) -> bytes:
    import struct
    taille_tete = 16 + sum(8 + len(nom) + 1 for _, _, nom in entrees)
    tete = b"BIGF" + struct.pack("<I", taille_tete + len(corps))
    tete += struct.pack(">II", len(entrees) if nombre is None else nombre, taille_tete)
    tete += b"".join(struct.pack(">II", taille_tete + d, t) + nom + b"\0" for d, t, nom in entrees)
    return tete + corps


class TestArchiveEA:
    """Les archives EA (HP4 à HP6) viennent du dossier du jeu, qu'un mod peut avoir changé."""

    @pytest.mark.parametrize("octets", [
        b"", b"BIGF", b"BIGF" + b"\xff" * 12, b"\0" * 64,
        _bigf(b"", [], nombre=2**31),                       # nombre d'entrées absurde
        _bigf(b"x" * 16, [(0, 10**9, b"loin.mus")]),        # entrée qui dépasse le fichier
        _bigf(b"SCHl\xff\xff\xff\xff" + b"\0" * 24, [(0, 32, b"a.mus")]),   # taille de bloc géante
        _bigf(b"SCHl\x00\x00\x00\x00" + b"\0" * 24, [(0, 32, b"a.mus")]),   # bloc de taille nulle
    ])
    def test_archives_abimees(self, tmp_path, octets):
        fichier = tmp_path / "music.big"
        fichier.write_bytes(octets)
        invariants.archive_ea(fichier)

    def test_un_flux_entier_est_trouve(self, tmp_path):
        from src.core import archives_ea
        flux = b"SCHl\x10\x00\x00\x00" + b"\0" * 8 + b"SCDl\x0c\x00\x00\x00" + b"\0" * 4 + b"SCEl\x08\x00\x00\x00"
        fichier = tmp_path / "music.big"
        fichier.write_bytes(_bigf(b"\0" * 5 + flux, [(0, 5 + len(flux), b"a.mus")]))
        invariants.archive_ea(fichier)
        entree = archives_ea.lister(fichier)[0]
        assert archives_ea.flux_schl(fichier, entree, en_tete=0) == [(entree.debut + 5, len(flux))]

    def test_les_modules_vises_sont_importes_en_tete(self):
        """Grand audit du 2026-11-02 : `archives_ea`, importé DANS `archive_ea()`,
        se chargeait après `atheris.instrument_imports()` et n'était pas
        instrumenté. Aucun module du launcher importé dans une fonction."""
        import ast
        from pathlib import Path
        arbre = ast.parse(Path(invariants.__file__).read_text(encoding="utf-8"))
        tardifs = [n.lineno for f in ast.walk(arbre) if isinstance(f, ast.FunctionDef)
                   for n in ast.walk(f) if isinstance(n, ast.Import | ast.ImportFrom)]
        assert not tardifs, tardifs
