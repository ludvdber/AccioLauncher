"""Tests qui tuent les mutants SURVIVANTS de `config` (audit du 2026-11-18).

Un `config.json` écrit par une version PLUS ANCIENNE n'a pas les clés ajoutées
depuis : chacune doit prendre sa valeur par défaut. Aucun test ne le vérifiait
champ par champ : un défaut inversé (les bandes-annonces téléchargées sans
accord, le remerciement Ko-fi déjà « fait »…) laissait la suite verte.
"""

import dataclasses
import json

import pytest

from src.core import config
from src.core.config import Config


@pytest.fixture
def fichier(tmp_path, monkeypatch):
    chemin = tmp_path / "_Launcher" / "config.json"
    monkeypatch.setattr(config, "CONFIG_FILE_PATH", chemin)
    return chemin


class TestUneConfigDUneVersionAncienne:
    def test_chaque_champ_absent_prend_son_defaut(self, fichier):
        """L297-315 (et tous les `_as_…(…, défaut)`)."""
        fichier.parent.mkdir(parents=True)
        fichier.write_text("{}", encoding="utf-8")
        lu, neuf = Config.load(), Config()
        differents = [f.name for f in dataclasses.fields(Config)
                      if getattr(lu, f.name) != getattr(neuf, f.name)]
        # Voulus (config.py) : une config d'avant la 1.1.6 se charge SANS version lancée
        # ni étape d'assistant montrée, pour montrer une fois le Choixpeau aux anciens.
        assert differents == ["version_lancee", "etapes_assistant"]
        assert (lu.version_lancee, lu.etapes_assistant) == ("", [])

    def test_les_defauts_qui_engagent(self, fichier):
        """Ceux qui ne doivent JAMAIS s'inverser seuls : pas de bande-annonce sans accord,
        un seul remerciement Ko-fi, la visite guidée pas encore vue, le son actif."""
        fichier.parent.mkdir(parents=True)
        fichier.write_text("{}", encoding="utf-8")
        lu = Config.load()
        assert (lu.trailers_optin, lu.kofi_milestone_thanked, lu.visite_vue, lu.son_coupe) == (
            False, False, False, False)
        assert (lu.discord_presence, lu.autoplay_videos, lu.copies_sauvegardes) == (True, True, True)


class TestValeursBornees:
    @pytest.mark.parametrize("brut,volume", [(None, 35), (True, 35), ("50", 35), (0, 0), (100, 100),
                                             (150, 100), (-5, 0), (42, 42)])
    def test_volume(self, brut, volume):
        """L119-123 : de 0 à 100, 35 si absent ou mal typé."""
        assert config._as_volume(brut) == volume

    def test_reprise_ne_garde_que_les_vrais_choix(self):
        """L162 : clé texte ET valeur booléenne, les deux."""
        assert config._as_reprise({"reprise": {"hp1": True, 3: True, "hp2": "oui"}}) == {"hp1": True}

    def test_ancien_choix_demande_sans_reponse(self):
        """L164 : demandé avant le 2026-10-31 sans réponse enregistrée → « non » pour les trois."""
        assert config._as_reprise({"reprise_demandee": True}) == dict.fromkeys(("hp1", "hp2", "hp3"), False)


class TestEcriture:
    def test_dossier_cree_et_fichier_lisible_a_la_main(self, fichier):
        """L346 (`parents=True`) ; L383-384 : indenté de 4, accents gardés tels quels."""
        c = Config()
        c.install_path = fichier.parent.parent / "Jeux de Frédéric"
        c.save()
        texte = fichier.read_text(encoding="utf-8")
        assert "Frédéric" in texte and "\\u00e9" not in texte
        assert '\n    "install_path"' in texte
        assert json.loads(texte)["install_path"].endswith("Jeux de Frédéric")
        c.save()        # `exist_ok=True` : le dossier existe désormais
        assert json.loads(fichier.read_text(encoding="utf-8"))["install_path"].endswith("Jeux de Frédéric")


class TestMigrationDeLArborescence:
    def test_deja_range_n_arrete_pas_les_suivants(self, tmp_path):
        """L447 (`continue`) ; L449 (`parents=True` : `_Launcher/logs/` n'existe pas encore)."""
        racine = tmp_path / "AccioLauncher"
        (racine / config.LAUNCHER_DIR_NAME).mkdir(parents=True)
        (racine / "config.json").write_text("{}", encoding="utf-8")
        (racine / config.LAUNCHER_DIR_NAME / "config.json").write_text('{"deja": 1}', encoding="utf-8")
        (racine / "accio_launcher.log").write_text("journal", encoding="utf-8")
        (racine / "accio_launcher.log.1").write_text("ancien", encoding="utf-8")   # même dossier d'arrivée
        deplaces = config.migrer_arborescence(racine)
        assert (racine / config.LAUNCHER_DIR_NAME / "logs" / "accio_launcher.log").read_text(
            encoding="utf-8") == "journal"
        assert (racine / config.LAUNCHER_DIR_NAME / "config.json").read_text(encoding="utf-8") == '{"deja": 1}'
        assert (racine / "config.json").exists()
        assert (racine / config.LAUNCHER_DIR_NAME / "logs" / "accio_launcher.log.1").exists()
        assert deplaces == ["accio_launcher.log", "accio_launcher.log.1"]

    def test_un_fichier_verrouille_n_empeche_pas_le_reste(self, tmp_path, monkeypatch):
        """L455 : `continue` après un échec (journal tenu par une autre instance)."""
        racine = tmp_path / "AccioLauncher"
        racine.mkdir()
        (racine / "config.json").write_text("{}", encoding="utf-8")
        (racine / "catalog_cache.json").write_text("{}", encoding="utf-8")
        vrai_replace = config.os.replace

        def verrouille(source, cible):
            if str(source).endswith("config.json"):
                raise PermissionError("verrouillé")
            return vrai_replace(source, cible)
        monkeypatch.setattr(config.os, "replace", verrouille)
        assert config.migrer_arborescence(racine) == ["catalog_cache.json"]
        assert (racine / config.LAUNCHER_DIR_NAME / "catalog_cache.json").exists()
