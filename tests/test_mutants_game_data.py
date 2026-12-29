"""Tests qui tuent les mutants SURVIVANTS de `game_data` (audit du 2026-11-18).

Chaque test nomme la ligne et la mutation qui passaient inaperçues : sans lui, ce
petit bug introduit dans le code laissait toute la suite verte. Le catalogue est
DISTANT : ce qu'il déclare décide de la façon dont on lance un exe (`dpi_aware`), de
ce qu'on affiche, et du catalogue qu'on garde au démarrage.
"""

import copy
import json
from pathlib import Path

import pytest

from src.core import config, game_data
from src.core.game_data import GameData, _niveau_manette

RACINE = Path(__file__).resolve().parent.parent


def _brut() -> dict:
    return json.loads((RACINE / "src" / "data" / "games.json").read_text(encoding="utf-8"))


def _jeu(**changes) -> dict:
    jeu = copy.deepcopy(_brut()["games"][0])
    for cle, valeur in changes.items():
        if valeur is ...:
            jeu.pop(cle, None)
        else:
            jeu[cle] = valeur
    return jeu


class TestNiveauDeManette:
    """L77-81 : `yes` / `partial` / `no` gardés, tout le reste devient « » (jamais None)."""

    @pytest.mark.parametrize("valeur", sorted(game_data.NIVEAUX_MANETTE))
    def test_un_niveau_connu_est_garde(self, valeur):
        assert _niveau_manette(valeur) == valeur

    @pytest.mark.parametrize("valeur", ["oui", "YES", 1, None, "", ["yes"]])
    def test_le_reste_devient_une_chaine_vide(self, valeur):
        assert _niveau_manette(valeur) == ""


class TestDrapeauxDuLancement:
    """L472 : `dpi_aware` change la façon de lancer l'exe : seul `true` (JSON) l'active."""

    def test_true_active(self):
        assert GameData.from_dict(_jeu(dpi_aware=True)).dpi_aware is True

    @pytest.mark.parametrize("valeur", ["true", 1, "yes", ...])
    def test_tout_le_reste_n_active_rien(self, valeur):
        assert GameData.from_dict(_jeu(dpi_aware=valeur)).dpi_aware is False


class TestChampsObligatoires:
    """L407 : un nom fait d'espaces n'est pas un nom ; le jeu est écarté, pas affiché vide."""

    @pytest.mark.parametrize("champ", ["name", "developer", "cover_image"])
    def test_espaces_seuls_refuses(self, champ):
        with pytest.raises(ValueError):
            GameData.from_dict(_jeu(**{champ: "   "}))


class TestBlocsDuCatalogue:
    def test_pre_launch_vide_ou_mal_forme_donne_none(self):
        """L437 : `{}` ou une chaîne en `pre_launch` : rien à faire avant le lancement."""
        assert GameData.from_dict(_jeu(pre_launch={})).pre_launch is None
        assert GameData.from_dict(_jeu(pre_launch="x")).pre_launch is None

    def test_patchs_mal_formes_donnent_un_tuple_vide(self):
        """L187 : `ini_patches` qui n'est pas une liste → (), que le lancement parcourt."""
        jeu = GameData.from_dict(_jeu(pre_launch={"ini_patches": "pas une liste", "delete_files": ["a.ini"]}))
        assert jeu.pre_launch is not None and jeu.pre_launch.ini_patches == ()

    def test_aide_d_avertissement_inconnue_ignoree(self):
        """L459 : une aide que ce launcher ne connaît pas → pas de lien."""
        assert GameData.from_dict(_jeu(warning_help="inconnue")).warning_help == ""
        assert GameData.from_dict(_jeu(warning_help="antivirus")).warning_help == "antivirus"


class TestLanguesDuCatalogue:
    """L465-466 : `language_registry` l'emporte ; `language_files_v2` avant `language_files`."""

    def _registre(self) -> dict:
        return next(j for j in _brut()["games"] if "language_registry" in j)["language_registry"]

    def test_le_registre_l_emporte_sur_les_fichiers(self):
        jeu = GameData.from_dict(_jeu(language_registry=self._registre()))
        assert jeu.language_registry is not None and jeu.language_files is None

    def test_v2_avant_v1(self):
        brut = _jeu()
        v1 = copy.deepcopy(brut["language_files"])
        v2 = copy.deepcopy(v1)
        premiere = next(iter(v2["languages"]))
        v2["languages"] = {premiere: v2["languages"][premiere]}
        jeu = GameData.from_dict(_jeu(language_files=v1, language_files_v2=v2))
        assert jeu.language_files is not None
        assert [lf.code for lf in jeu.language_files.languages] == [premiere]

    def test_v1_seule_reste_lue(self):
        jeu = GameData.from_dict(_jeu(language_files_v2=...))
        assert jeu.language_files is not None and len(jeu.language_files.languages) > 1


class TestVersionRecommandee:
    """Version recommandée absente de la liste → la plus RÉCENTE par numéro, pas la dernière par position (le
    catalogue distant n'ordonne pas ses versions) ; aucune → None."""

    def test_recommandee_absente_donne_la_plus_recente(self):
        brut = _jeu()
        jeu = GameData.from_dict(_jeu(recommended_version="99.9", versions=list(reversed(brut["versions"]))))
        assert jeu.version_recommandee is not None
        plus_recente = max((v["version"] for v in brut["versions"]), key=lambda s: [int(x) for x in s.split(".")])
        assert jeu.version_recommandee.version == plus_recente

    def test_sans_version_rien(self):
        jeu = GameData.from_dict(_jeu(versions=[]))
        assert jeu.version_recommandee is None


class TestCatalogueEntier:
    def test_une_entree_mal_formee_n_arrete_pas_la_lecture(self):
        """L537 : `continue` et non `break` : les jeux APRÈS une entrée invalide restent."""
        brut = _brut()
        brut["games"] = ["pas un jeu", *brut["games"]]
        assert len(game_data._parse_catalog(brut).games) == len(_brut()["games"])

    @pytest.fixture
    def catalogues(self, tmp_path, monkeypatch):
        embarque = tmp_path / "games.json"
        cache = tmp_path / "cache.json"
        monkeypatch.setattr(game_data, "GAMES_JSON_PATH", embarque)
        monkeypatch.setattr(config, "LOCAL_CATALOG_PATH", cache)

        def poser(version_embarquee: str, version_cache: str | None, jeux_en_cache: bool = True):
            brut = _brut()
            brut["catalog_version"] = version_embarquee
            embarque.write_text(json.dumps(brut), encoding="utf-8")
            if version_cache is not None:
                autre = _brut()
                autre["catalog_version"] = version_cache
                # Un jeu de moins dans le cache : on voit lequel des deux a été GARDÉ,
                # même à versions égales.
                autre["games"] = autre["games"][:-1] if jeux_en_cache else []
                cache.write_text(json.dumps(autre), encoding="utf-8")
        return poser

    @pytest.mark.parametrize("cache", ["0.59", "0.60"])
    def test_le_cache_plus_recent_l_emporte(self, catalogues, cache):
        """L573 : un cache plus récent, même d'un seul cran (`> 0`, pas `> 1`), l'emporte."""
        catalogues("0.58", cache)
        catalogue = game_data.load_catalog()
        assert catalogue.catalog_version == cache
        assert len(catalogue.games) == len(_brut()["games"]) - 1

    @pytest.mark.parametrize("cache", ["0.58", "0.57"])
    def test_un_cache_pas_plus_recent_est_ignore(self, catalogues, cache):
        """L573 : à égalité ou plus vieux, l'embarqué (le `> 0` n'est pas `>= 0`)."""
        catalogues("0.58", cache)
        assert len(game_data.load_catalog().games) == len(_brut()["games"])

    def test_un_cache_sans_jeux_est_ignore(self, catalogues):
        """L573 : `cached.games and …` : un cache vide ne remplace jamais l'embarqué."""
        catalogues("0.58", "0.99", jeux_en_cache=False)
        catalogue = game_data.load_catalog()
        assert catalogue.catalog_version == "0.58" and catalogue.games
