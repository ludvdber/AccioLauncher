"""Tests qui tuent les mutants SURVIVANTS de `catalogue_blocs` (audit du 2026-11-18).

Le catalogue est DISTANT : chaque bloc passe par un validateur « tout ou rien ».
La mutation a montré que la suite vérifiait surtout que les blocs VALIDES du vrai
catalogue passent, beaucoup moins que les blocs DOUTEUX sont refusés : un `or`
changé en `and` dans une condition de refus, ou une borne décalée d'un cran,
laissait toute la suite verte. Ici, pour chaque refus, une entrée où UNE SEULE
raison de refuser est vraie, et chaque borne essayée À la limite et juste après.
"""

import copy
import json
from pathlib import Path

import pytest

from src.core import catalogue_blocs as cb

RACINE = Path(__file__).resolve().parent.parent


def _jeux() -> list[dict]:
    return json.loads((RACINE / "src" / "data" / "games.json").read_text(encoding="utf-8"))["games"]


def _bloc(cle: str) -> dict:
    return copy.deepcopy(next(j[cle] for j in _jeux() if cle in j))


# ─── URL, empreintes, nombres ───

class TestUrlEtEmpreintes:
    def test_liste_de_parts_tout_ou_rien(self):
        """L32 : une part non-https → la liste entière est écartée ; liste vide → None."""
        assert cb._https_ou_rien(["https://a/1", "https://a/2"]) == ["https://a/1", "https://a/2"]
        assert cb._https_ou_rien(["https://a/1", "http://a/2"]) is None
        assert cb._https_ou_rien([]) is None

    @pytest.mark.parametrize("valeur", ["a" * 63, "a" * 65, "g" * 64, " " * 64])
    def test_empreinte_mal_formee(self, valeur):
        """L42 : 64 caractères ET hexadécimaux, les deux."""
        assert cb._sha256_valide(valeur) is None

    def test_empreinte_valide_normalisee(self):
        assert cb._sha256_valide("  " + "AB" * 32 + " ") == "ab" * 32

    @pytest.mark.parametrize("brut,attendu", [(1, 1), (7, 7), (0, 0), (8, 0), (True, 0), ("3", 0)])
    def test_annee(self, brut, attendu):
        """L526-527 : de 1 à 7, booléens refusés (`True` vaudrait 1)."""
        assert cb._annee_valide(brut) == attendu

    @pytest.mark.parametrize("brut,attendu", [(1, 1), (1000, 1000), (0, 0), (1001, 0), (True, 0), (60.0, 0)])
    def test_plafond_d_images(self, brut, attendu):
        """L536-537 : de 1 à 1000 images/s, entier seulement."""
        assert cb._ips_max_valide(brut) == attendu

    @pytest.mark.parametrize("brut,attendu", [("https://x", "https://x"), ("https://", ""),
                                              ("HTTPS://x", "https://x"), ("http://x", "")])
    def test_url_d_aide(self, brut, attendu):
        """L549 : « https:// » seul n'est pas une URL."""
        assert cb._url_aide_valide(brut) == attendu

    @pytest.mark.parametrize("brut,attendu", [("pc", "pc"), ("", ""), (3, ""), (".", ""), ("..", ""),
                                              ("a/b", "")])
    def test_sous_dossier(self, brut, attendu):
        """L564-567 : un seul composant, jamais « . » ni « .. »."""
        assert cb._sous_dossier_valide(brut) == attendu


# ─── Listes bornées ───

class TestListesBornees:
    def test_surcharges_dll_au_plus_16(self):
        """L587 : 16 passent, 17 non (`>` et non `>=`)."""
        seize = [f"dll{i}" for i in range(cb._MAX_SURCHARGES_DLL)]
        assert len(cb._surcharges_dll_valides(seize)) == 16
        assert cb._surcharges_dll_valides([*seize, "encore"]) == ()

    def test_nom_de_dll_au_plus_64(self):
        """L598 : 64 caractères passent, 65 non."""
        assert cb._surcharges_dll_valides(["a" * 64]) == ("a" * 64,)
        assert cb._surcharges_dll_valides(["a" * 65]) == ()

    def test_fichiers_essentiels_au_plus_64(self):
        """L621."""
        chemins = [f"HP1/System/f{i}.dll" for i in range(cb._MAX_FICHIERS_ESSENTIELS)]
        assert len(cb._fichiers_essentiels_valides(chemins)) == 64
        assert cb._fichiers_essentiels_valides([*chemins, "HP1/x.dll"]) == ()

    def test_motifs_de_captures_au_plus_8(self):
        """L728."""
        huit = [f"HP1/Captures{i}/*.bmp" for i in range(8)]
        assert len(cb._motifs_captures({"collect": huit})) == 8
        assert cb._motifs_captures({"collect": [*huit, "HP1/x/*.bmp"]}) == ()


class TestToucheDeCapture:
    @pytest.mark.parametrize("touche,attendu", [("F12", "F12"), ("a" * 24, "a" * 24), ("a" * 25, ""),
                                                ("", ""), ("   ", ""), ("F\x1f2", ""), ("F 12", "F 12")])
    def test_bornes(self, touche, attendu):
        """L715-716 : 1 à 24 caractères, aucun contrôle (`< 32`, l'espace passe)."""
        assert cb._touche_capture({"key": touche}) == attendu


class TestNomsDuJeu:
    def test_noms_vides_ou_non_textes_ignores(self):
        """L707 : chaque nom doit être une chaîne non vide (et pas déjà vue)."""
        data = {"name": "Nom", "i18n": {"en": {"name": "  "}, "es": {"name": 3}, "de": {"name": "Nom"}}}
        assert cb._tous_les_noms(data) == ("Nom",)


# ─── Registre de la manette et choix de résolution ───

MANETTE = {"root": "HKCU", "key": "Software\\Accio\\Manette", "view": 32, "value": "Pad", "on": 1, "off": 0}


class TestRegistreDeLaManette:
    def test_bloc_valide_lu(self):
        """L312 : un bloc valide DONNE un ManetteRegistre (aucun test ne le lisait)."""
        m = cb._parse_manette_registre(dict(MANETTE))
        assert m == cb.ManetteRegistre(root="HKCU", key="Software\\Accio\\Manette", view=32,
                                       value="Pad", on=1, off=0)

    def test_vue_64(self):
        assert cb._parse_manette_registre({**MANETTE, "view": 64}).view == 64

    def test_vue_par_defaut_32(self):
        """L294."""
        bloc = dict(MANETTE)
        del bloc["view"]
        assert cb._parse_manette_registre(bloc).view == 32

    @pytest.mark.parametrize("changement", [
        {"view": 33}, {"view": 65}, {"key": ""}, {"value": 3}, {"on": "1"}, {"off": "0"},
        {"on": True}, {"off": False}, {"on": 1, "off": 1}, {"value": "a\nb"}])
    def test_un_seul_defaut_suffit_a_refuser(self, changement):
        """L297-309 : chaque raison de refuser, seule."""
        assert cb._parse_manette_registre({**MANETTE, **changement}) is None


CHOIX = {"root": "HKCU", "key": "Software\\EA\\HP5\\GameSettings", "value": "OptionResolution", "set": 0}


class TestChoixDeResolution:
    def test_bloc_valide_lu_avec_ses_defauts(self):
        """L424 : `set` vaut 0 par défaut ; vue 32."""
        bloc = dict(CHOIX)
        del bloc["set"]
        assert cb._parse_choix_registre(bloc) == cb.ChoixRegistre(
            root="HKCU", key=CHOIX["key"], value="OptionResolution", valeur=0, view=32)

    @pytest.mark.parametrize("changement", [{"view": 65}, {"view": 33}, {"value": 1}, {"set": "0"},
                                            {"set": True}, {"key": ""}])
    def test_refus(self, changement):
        """L429-432."""
        assert cb._parse_choix_registre({**CHOIX, **changement}) is None

    def test_vue_64_acceptee(self):
        assert cb._parse_choix_registre({**CHOIX, "view": 64}).view == 64


# ─── Registre des langues (HP7) ───

class TestRegistreDesLangues:
    def test_le_vrai_bloc_passe(self):
        assert cb._parse_language_registry(_bloc("language_registry")) is not None

    @pytest.mark.parametrize("changement", [{"view": 65}, {"view": 33}, {"languages": {}},
                                            {"languages": []}, {"values": []}])
    def test_refus_du_bloc(self, changement):
        """L325-343."""
        assert cb._parse_language_registry({**_bloc("language_registry"), **changement}) is None

    def test_vue_par_defaut_32(self):
        bloc = _bloc("language_registry")
        del bloc["view"]
        assert cb._parse_language_registry(bloc).view == 32

    def _langue(self) -> tuple[dict, str]:
        bloc = _bloc("language_registry")
        return bloc, next(iter(bloc["languages"]))

    @pytest.mark.parametrize("champ,valeur", [("values", {}), ("values", []), ("requires_file", 3),
                                              ("saves_folder", "../x"), ("saves_folder", "Save*"),
                                              ("saves_folder", 3)])
    def test_refus_d_une_langue(self, champ, valeur):
        """L343, L357-366 : une langue douteuse fait écarter le bloc entier."""
        bloc, code = self._langue()
        bloc["languages"][code][champ] = valeur
        assert cb._parse_language_registry(bloc) is None

    def test_cle_de_langue_non_texte(self):
        """L340."""
        bloc, code = self._langue()
        bloc["languages"] = {1: bloc["languages"][code]}
        assert cb._parse_language_registry(bloc) is None

    @pytest.mark.parametrize("label", ["   ", 3, None])
    def test_libelle_absent_devient_le_code(self, label):
        """L353 : pas de libellé exploitable → le code de la langue."""
        bloc, code = self._langue()
        bloc["languages"][code]["label"] = label
        lu = cb._parse_language_registry(bloc)
        assert next(lg for lg in lu.languages if lg.code == code).label == code

    def test_un_dossier_de_sauvegarde_exact_passe(self):
        bloc, code = self._langue()
        bloc["languages"][code]["saves_folder"] = "Electronic Arts/HP7"
        lu = cb._parse_language_registry(bloc)
        assert next(lg for lg in lu.languages if lg.code == code).saves_folder == "Electronic Arts/HP7"


# ─── Fichiers de langue (HP1 à HP3) ───

class TestFichiersDeLangue:
    def _bloc(self) -> tuple[dict, str]:
        bloc = _bloc("language_files")
        return bloc, next(iter(bloc["languages"]))

    def test_le_vrai_bloc_passe(self):
        assert cb._parse_language_files(self._bloc()[0]) is not None

    @pytest.mark.parametrize("languages", [{}, [], None])
    def test_sans_langue(self, languages):
        """L233."""
        assert cb._parse_language_files({"languages": languages}) is None

    @pytest.mark.parametrize("ini", [[], "x", None])
    def test_langue_sans_patch(self, ini):
        """L240."""
        bloc, code = self._bloc()
        bloc["languages"][code]["ini"] = ini
        assert cb._parse_language_files(bloc) is None

    def test_code_de_langue_impropre(self):
        """L237."""
        bloc, code = self._bloc()
        bloc["languages"] = {"../x": bloc["languages"][code]}
        assert cb._parse_language_files(bloc) is None

    @pytest.mark.parametrize("fichier", ["C:\\HP.ini", "HP.ini", "%DOCUMENTS%\\..\\HP.ini"])
    def test_patch_hors_des_dossiers_permis(self, fichier):
        """L250 : %DOCUMENTS% ou %INSTALL_DIR% en tête, jamais « .. »."""
        bloc, code = self._bloc()
        bloc["languages"][code]["ini"][0]["file"] = fichier
        assert cb._parse_language_files(bloc) is None

    @pytest.mark.parametrize("copie", ["x", {"from": "a.int", "to": 3}, {"from": 3, "to": "b.int"},
                                       {"from": "../a.int", "to": "b.int"}])
    def test_copie_douteuse(self, copie):
        """L263-266."""
        bloc, code = self._bloc()
        bloc["languages"][code]["copy"] = [copie]
        assert cb._parse_language_files(bloc) is None

    def test_copie_valide_gardee(self):
        bloc, code = self._bloc()
        bloc["languages"][code]["copy"] = [{"from": "HP1/System/a.int", "to": "HP1/System/b.int"}]
        lu = cb._parse_language_files(bloc)
        langue = next(lg for lg in lu.languages if lg.code == code)
        assert langue.copies == (("HP1/System/a.int", "HP1/System/b.int"),)

    @pytest.mark.parametrize("temoin", [3, "../x"])
    def test_fichier_temoin_douteux(self, temoin):
        """L272."""
        bloc, code = self._bloc()
        bloc["languages"][code]["requires_file"] = temoin
        assert cb._parse_language_files(bloc) is None

    @pytest.mark.parametrize("label", ["  ", 3])
    def test_libelle_absent_devient_le_code(self, label):
        """L275."""
        bloc, code = self._bloc()
        bloc["languages"][code]["label"] = label
        lu = cb._parse_language_files(bloc)
        assert next(lg for lg in lu.languages if lg.code == code).label == code


# ─── Sauvegardes ───

class TestBlocDesSauvegardes:
    def _bloc(self) -> dict:
        return _bloc("saves")

    def test_le_vrai_bloc_passe(self):
        assert cb._parse_sauvegardes(self._bloc()) is not None

    def test_premier_par_defaut_0(self):
        """L745."""
        bloc = self._bloc()
        bloc.pop("first", None)
        assert cb._parse_sauvegardes(bloc).premier == 0

    @pytest.mark.parametrize("premier,lu", [(0, 0), (9, 9)])
    def test_premier_de_0_a_9(self, premier, lu):
        """L759."""
        assert cb._parse_sauvegardes({**self._bloc(), "first": premier}).premier == lu

    @pytest.mark.parametrize("changement", [
        {"first": 10}, {"first": -1}, {"first": True}, {"first": "1"},
        {"folders": []}, {"folders": [f"D{i}" for i in range(9)]}, {"folders": "x"},
        {"files": "a/b/c.usa"}, {"exclude": "x"}, {"exclude": [3]},
        {"with": [f"c{i}" for i in range(9)]}, {"with": ["dossier/x"]}, {"with": "x"}])
    def test_un_seul_defaut_suffit_a_refuser(self, changement):
        """L750-766."""
        bloc = {**self._bloc(), **changement}
        if changement == {"folders": "x"}:     # une chaîne seule est acceptée comme liste d'un dossier
            assert cb._parse_sauvegardes(bloc).dossiers == ("x",)
            return
        assert cb._parse_sauvegardes(bloc) is None

    def test_huit_dossiers_et_huit_compagnons_passent(self):
        """L750, L765 : `> 8` et non `>= 8`."""
        bloc = {**self._bloc(), "folders": [f"D{i}" for i in range(8)], "with": [f"c{i}" for i in range(8)]}
        lu = cb._parse_sauvegardes(bloc)
        assert lu is not None and len(lu.dossiers) == 8 and len(lu.compagnons) == 8

    def test_fichiers_un_niveau_de_dossier_passe(self):
        """L754 : `Slot*/Save0.usa` (HP2) passe, deux niveaux non."""
        assert cb._parse_sauvegardes({**self._bloc(), "files": "Slot*/Save0.usa"}) is not None

    def test_format_d_emplacements_inconnu_ignore(self):
        """L762 : inconnu → « » ; connu → gardé."""
        connu = cb.FORMATS_EMPLACEMENTS[0]
        assert cb._parse_sauvegardes({**self._bloc(), "slots": "inconnu"}).emplacements == ""
        assert cb._parse_sauvegardes({**self._bloc(), "slots": connu}).emplacements == connu


# ─── Bandes-annonces ───

class TestBandesAnnonces:
    @pytest.mark.parametrize("valeur,ms", [(None, 0), (0, 0), (4.3, 4300), (30, 30000), (30.001, 0),
                                           (-0.1, 0), (True, 0), ("4", 0)])
    def test_debut(self, valeur, ms):
        """L806-811 : de 0 à 30 s inclus, en millisecondes."""
        assert cb._debut_ms("hp6", valeur) == ms

    def _entree(self, **changes) -> dict:
        return {"hp1": {"version": "2", "url": "https://x/hp1.mp4", "size_mb": 12, **changes}}

    def test_entree_valide(self):
        (t,) = cb._parse_trailers(self._entree(debut_s=2))
        assert (t.game_id, t.version, t.size_mb, t.debut_ms) == ("hp1", "2", 12, 2000)

    @pytest.mark.parametrize("changes", [{"version": 2}, {"url": "http://x"}, {"url": ["https://x"]},
                                         {"version": "../2"}])
    def test_entree_refusee(self, changes):
        """L831-835."""
        assert cb._parse_trailers(self._entree(**changes)) == ()

    def test_une_entree_refusee_n_arrete_pas_les_suivantes(self):
        """L838 : `continue`, pas `break`."""
        raw = {"hp0": {"version": 3}, **self._entree()}
        assert [t.game_id for t in cb._parse_trailers(raw)] == ["hp1"]

    @pytest.mark.parametrize("taille,lue", [(0, 0), (12, 12), (-1, 0), ("12", 0)])
    def test_taille(self, taille, lue):
        """L839-844 : entier positif ou nul, 0 par défaut."""
        assert cb._parse_trailers(self._entree(size_mb=taille))[0].size_mb == lue

    def test_taille_absente(self):
        entree = self._entree()
        del entree["hp1"]["size_mb"]
        assert cb._parse_trailers(entree)[0].size_mb == 0


# ─── Résolution et difficulté ───

class TestResolutionEtDifficulte:
    def test_une_cle_blanche_fait_refuser(self):
        """L449 : `strip=True` dans `_chaines` = une valeur faite d'espaces fait REFUSER le bloc
        (les espaces autour d'une clé, eux, sont gardés : même fragilité que le bug B6)."""
        bloc = {"file": "%DOCUMENTS%\\x.ini", "section": "S", "width": "W", "height": "H"}
        assert cb._parse_resolution(bloc) is not None
        assert cb._parse_resolution({**bloc, "width": "   "}) is None

    def test_difficulte_valeurs_nettoyees(self):
        """L491-495 : une clé blanche fait refuser ; les valeurs sont nettoyées ; une valeur
        vide fait refuser."""
        bloc = {"file": "%DOCUMENTS%\\User.ini", "section": "Engine.PlayerPawn", "key": "Difficulty",
                "values": [" Easy ", "Medium", "Hard"]}
        assert cb._parse_difficulte(bloc).values == ("Easy", "Medium", "Hard")
        assert cb._parse_difficulte({**bloc, "key": "   "}) is None
        assert cb._parse_difficulte({**bloc, "values": ["Easy", "  ", "Hard"]}) is None


class TestDerniersSurvivants:
    def test_sans_surcharges_un_tuple_vide(self):
        """L586 : `None` → () ; un None ferait lever `compat.composer_surcharges` au lancement."""
        assert cb._surcharges_dll_valides(None) == ()

    def test_patch_ini_chaque_champ_a_sa_place(self):
        """L114."""
        p = cb.IniPatch.from_dict({"file": "f.ini", "section": "S", "key": "K", "value": "V"})
        assert (p.file, p.section, p.key, p.value, p.fallback) == ("f.ini", "S", "K", "V", None)

    def test_un_identifiant_impropre_n_arrete_pas_les_suivantes(self):
        """L838 : `continue` après un identifiant refusé."""
        raw = {"../hp0": {"version": "1", "url": "https://x/a.mp4"},
               "hp1": {"version": "2", "url": "https://x/hp1.mp4"}}
        assert [t.game_id for t in cb._parse_trailers(raw)] == ["hp1"]

    def test_touche_d_un_caractere(self):
        """L715 : `0 < longueur`, pas `1 < longueur`."""
        assert cb._touche_capture({"key": "A"}) == "A"

    def test_debut_d_une_demi_seconde(self):
        """L808 : `0 <= valeur`, pas `1 <= valeur`."""
        assert cb._debut_ms("hp6", 0.5) == 500
