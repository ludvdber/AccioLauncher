"""Tests qui tuent les mutants SURVIVANTS de `reglages_conserves` et `reglages_graphiques`
(audit du 2026-11-18).

`reglages_conserves` reporte les réglages du joueur dans le jeu RÉINSTALLÉ (changement
de version, réparation) : « les joueurs perdent leurs paramètres ? ça ne doit pas
arriver » (Ludo, 2026-11-13). La mutation a montré que rien ne vérifiait que la copie
d'ORIGINE n'est posée qu'une fois, qu'un fichier que la nouvelle version ne fournit
plus est remis dans un dossier qui n'existe pas encore, ni qu'une copie d'origine
gardée n'arrête pas le report des fichiers suivants.
"""


import pytest

from src.core import reglages_conserves, reglages_correctif, reglages_graphiques
from tests.fuzz import entrees


@pytest.fixture
def hp4(tmp_path):
    jeu = next(g for g in entrees.jeux() if g.id == "hp4")
    dossier = tmp_path / "jeux" / jeu.executable.rsplit("/", 1)[0]
    dossier.mkdir(parents=True)
    return jeu, tmp_path / "jeux", dossier


class TestCopieDOrigine:
    def test_posee_une_seule_fois(self, hp4):
        """L79 : la copie d'origine n'est posée que si le fichier existe ET qu'elle manque."""
        jeu, racine, dossier = hp4
        ini = reglages_correctif.chemin_ini(dossier)
        ini.write_text("[MAIN]\nFPSLimit=60\n", encoding="utf-8")
        reglages_conserves.garder_les_origines(jeu, racine)
        origine = reglages_correctif.chemin_origine(ini)
        assert origine.read_text(encoding="utf-8") == "[MAIN]\nFPSLimit=60\n"
        ini.write_text("[MAIN]\nFPSLimit=144\n", encoding="utf-8")
        reglages_conserves.garder_les_origines(jeu, racine)
        assert origine.read_text(encoding="utf-8") == "[MAIN]\nFPSLimit=60\n"

    def test_rien_sans_fichier(self, hp4):
        jeu, racine, dossier = hp4
        reglages_conserves.garder_les_origines(jeu, racine)
        assert not reglages_correctif.chemin_origine(reglages_correctif.chemin_ini(dossier)).exists()


class TestReposer:
    def test_un_fichier_disparu_est_remis_dans_un_dossier_neuf(self, hp4):
        """L166 : `parents=True` : la nouvelle version n'a même plus le dossier."""
        jeu, racine, dossier = hp4
        ini = reglages_correctif.chemin_ini(dossier)
        gardes = {ini: b"[MAIN]\nFPSLimit=144\n"}
        dossier.rmdir()
        assert reglages_conserves.reposer(jeu, racine, gardes) == 1
        assert ini.read_bytes() == b"[MAIN]\nFPSLimit=144\n"

    def test_une_copie_d_origine_gardee_n_arrete_pas_les_suivants(self, hp4):
        """L149 : `continue` sur la copie d'origine, puis le vrai fichier est reporté."""
        jeu, racine, dossier = hp4
        ini = reglages_correctif.chemin_ini(dossier)
        origine = reglages_correctif.chemin_origine(ini)
        ini.write_text("[MAIN]\nFPSLimit=60\n", encoding="utf-8")
        gardes = {origine: b"[MAIN]\nFPSLimit=60\n", ini: b"[MAIN]\nFPSLimit=144\n"}
        assert reglages_conserves.reposer(jeu, racine, gardes) == 1
        assert "FPSLimit=144" in ini.read_text(encoding="utf-8")

    def test_valeur_avec_un_egal(self):
        """L136 : « Clé=a=b » vaut « a=b » (on coupe au PREMIER « = »)."""
        assert reglages_conserves._valeur("Cle = a=b ") == "a=b"


class TestDgVoodoo:
    REGLAGE = next(iter(reglages_graphiques.REGLAGES.values()))

    def test_les_reglages_d_un_onglet(self):
        """L106."""
        onglet = self.REGLAGE.onglet
        assert self.REGLAGE in reglages_graphiques.du_onglet(onglet)
        assert all(r.onglet == onglet for r in reglages_graphiques.du_onglet(onglet))

    def test_cle_absente_le_premier_choix(self, tmp_path):
        """L153 : sans la clé, le PREMIER choix, non personnalisé."""
        conf = tmp_path / "dgVoodoo.conf"
        conf.write_text(f"[{self.REGLAGE.section}]\n", encoding="utf-8")
        etat = reglages_graphiques.lire(conf, self.REGLAGE)
        assert etat == reglages_graphiques.Etat(self.REGLAGE.choix[0], personnalise=False)

    def test_cle_ajoutee_apres_la_derniere_ligne_non_vide(self):
        """L140-141 : ni après les lignes vides, ni dans la section suivante."""
        lignes = ["[DirectX]", "Filtering = 4", "", "[Autre]"]
        reglages_graphiques._poser(lignes, "DirectX", "Antialiasing", "2x")
        assert lignes[:3] == ["[DirectX]", "Filtering = 4", "Antialiasing" + " " * 25 + "= 2x"]
        assert lignes[3:] == ["", "[Autre]"]

    def test_section_vide(self):
        lignes = ["[DirectX]", "", "[Autre]"]
        reglages_graphiques._poser(lignes, "DirectX", "Filtering", "4")
        assert lignes[1].startswith("Filtering") and lignes[2:] == ["", "[Autre]"]
