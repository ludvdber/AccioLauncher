"""Chaque jeu du VRAI catalogue traverse sa vie de jeu installé, pas un jeu inventé.

Audit des tests du 2026-12-18. Dans la 1.6.0 publiée, les réglages de HP1 à HP3 se perdaient à la
réparation et au changement de version, parce que `reglages_conserves.fichiers()` ne connaissait que
`d3d9.ini` et que ses tests n'essayaient que HP4. Le défaut a été trouvé par hasard, en ajoutant Quidditch.
Ici, chaque opération qui touche aux fichiers d'un jeu passe sur CHACUN des jeux du catalogue
embarqué, avec le fichier de réglages que SA DLL lit. Un jeu ajouté au catalogue y passe sans
qu'on ait à y penser.
"""

import shutil
from pathlib import Path
from unittest.mock import patch

import pytest

from src.core import (
    captures, copies_sauvegardes, game_language, journaux_jeux, partage_sauvegardes, reglages_conserves,
    reglages_correctif, sauvegardes)
from src.core.config import Config
from src.core.game_data import Catalog, GameData, load_catalog
from src.core.game_manager import GameManager
from tests.test_game_manager import desinstaller
from src.core.pre_launch import resolve_safe_path

_JEUX = load_catalog().games
_CORRIGES = [g for g in _JEUX if g.fix_settings]


def _ini_du_jeu(game: GameData) -> str | None:
    """Le nom de l'ini que lit la DLL du correctif livrée avec ce jeu : `<dll>.ini`, à côté de l'exe."""
    dossier_exe = Path(game.executable).parent
    for f in game.fichiers_essentiels:
        chemin = Path(f)
        if chemin.parent == dossier_exe and chemin.suffix.lower() == ".dll":
            nom = chemin.stem.lower() + ".ini"
            if nom in reglages_correctif.NOMS_INI:
                return nom
    return None


def _installer(game: GameData, racine: Path, texte: str) -> Path:
    ini = racine / Path(game.executable).parent / str(_ini_du_jeu(game))
    ini.parent.mkdir(parents=True, exist_ok=True)
    ini.write_bytes(texte.encode("utf-8"))
    return ini


LIVRE = "[Accio.Window]\r\nFPSLimit=60\r\nLog=0\r\n\r\n[Accio.Game]\r\nAncienne=1\r\n"
DU_JOUEUR = LIVRE.replace("FPSLimit=60", "FPSLimit=144")
NEUF = "; version suivante\r\n[Accio.Window]\r\nFPSLimit=60\r\nLog=1\r\n\r\n[Accio.Game]\r\nNouvelle=1\r\n"


def test_chaque_jeu_regle_a_un_correctif_dont_l_ini_est_connu():
    """Un jeu dont le launcher règle le correctif (`fix_settings`) livre une DLL dont l'ini est connu."""
    inconnus = [g.id for g in _CORRIGES if _ini_du_jeu(g) is None]
    assert not inconnus, f"ini du correctif inconnu de reglages_correctif.NOMS_INI : {inconnus}"


@pytest.mark.parametrize("jeu", _CORRIGES, ids=[g.id for g in _CORRIGES])
class TestReglagesDuJoueur:
    def test_trouve_par_ini_du_correctif(self, tmp_path, jeu):
        ini = _installer(jeu, tmp_path, LIVRE)
        assert reglages_correctif.ini_du_correctif(ini.parent) == ini

    def test_gardes_au_changement_de_version(self, tmp_path, jeu):
        """La version change : le dossier du jeu part, la nouvelle arrive, le réglage du joueur reste."""
        ini = _installer(jeu, tmp_path, LIVRE)
        reglages_conserves.garder_les_origines(jeu, tmp_path)
        ini.write_bytes(DU_JOUEUR.encode("utf-8"))
        gardes = reglages_conserves.mettre_de_cote(jeu, tmp_path)
        shutil.rmtree(tmp_path / Path(jeu.executable).parts[0])
        _installer(jeu, tmp_path, NEUF)
        assert reglages_conserves.reposer(jeu, tmp_path, gardes) == 1
        texte = ini.read_text(encoding="utf-8")
        assert "FPSLimit=144" in texte, "le réglage du joueur est perdu"
        assert "Log=1" in texte and "Nouvelle=1" in texte, "le défaut de la nouvelle version est perdu"

    def test_gardes_a_la_reparation(self, tmp_path, jeu):
        """Réparer réextrait l'archive par-dessus : le fichier livré écrase celui du joueur, qui revient."""
        ini = _installer(jeu, tmp_path, LIVRE)
        reglages_conserves.garder_les_origines(jeu, tmp_path)
        ini.write_bytes(DU_JOUEUR.encode("utf-8"))
        gardes = reglages_conserves.mettre_de_cote(jeu, tmp_path)
        ini.write_bytes(LIVRE.encode("utf-8"))
        reglages_conserves.reposer(jeu, tmp_path, gardes)
        assert "FPSLimit=144" in ini.read_text(encoding="utf-8")

    def test_les_captures_vont_dans_son_ini(self, tmp_path, jeu):
        ini = _installer(jeu, tmp_path, LIVRE)
        assert captures.preparer(jeu, tmp_path)
        assert "ScreenshotFolder=" in ini.read_text(encoding="utf-8")

    def test_le_rapport_montre_son_ini(self, tmp_path, jeu):
        _installer(jeu, tmp_path, DU_JOUEUR)
        texte = journaux_jeux.parametres(jeu, Config(install_path=tmp_path))
        assert "FPSLimit=144" in texte, f"le rapport de {jeu.id} ne montre pas les réglages de son correctif"


_PAR_FICHIERS = [g for g in _JEUX if g.langue_par_fichiers]


@pytest.mark.parametrize("jeu", _PAR_FICHIERS, ids=[g.id for g in _PAR_FICHIERS])
def test_chaque_langue_se_pose_et_se_relit(tmp_path, jeu):
    """Pour chaque langue que le jeu déclare : posée, puis relue telle quelle depuis ses fichiers.

    Toutes les langues sont présentes sur le disque (un jeu complet) ; on passe de l'une à l'autre
    dans l'ordre du catalogue, comme un joueur qui fait le tour du menu.
    """
    config = Config(install_path=tmp_path)
    assert jeu.language_files is not None
    langues = jeu.langues.languages if jeu.langues is not None else ()
    assert langues, f"{jeu.id} : aucune langue déclarée"
    for langue in langues:
        if langue.requires_file:
            requis = tmp_path / langue.requires_file.replace("\\", "/")
            requis.parent.mkdir(parents=True, exist_ok=True)
            requis.write_bytes(b"x")
        for source, _destination in jeu.language_files.get(langue.code).copies:
            src = tmp_path / source.replace("\\", "/")
            src.parent.mkdir(parents=True, exist_ok=True)
            src.write_bytes(b"x")
        for reglage in jeu.language_files.get(langue.code).ini:
            chemin = resolve_safe_path(reglage.file, jeu, config)
            assert chemin is not None, (jeu.id, reglage.file)
            if not chemin.exists():
                chemin.parent.mkdir(parents=True, exist_ok=True)
                chemin.write_text(f"[{reglage.section}]\n", encoding="utf-8")
    assert [lg.code for lg in game_language.langues_disponibles(jeu, config)] == [lg.code for lg in langues]
    for langue in langues:
        assert game_language.appliquer(jeu, config, langue.code), (jeu.id, langue.code)
        assert game_language.detecter(jeu, config) == langue.code, (jeu.id, langue.code)


def test_chaque_jeu_a_son_propre_dossier():
    """Désinstaller un jeu efface son dossier racine : deux jeux ne le partagent jamais."""
    racines = [Path(g.executable).parts[0].casefold() for g in _JEUX]
    assert len(set(racines)) == len(racines), racines


@pytest.mark.parametrize("jeu", _JEUX, ids=[g.id for g in _JEUX])
def test_installe_detecte_puis_desinstalle_sans_toucher_aux_autres(tmp_path, jeu):
    """Tous les jeux posés côte à côte ; on en retire un, les autres restent installés."""
    catalogue = Catalog(catalog_version="1.0", catalog_url="", games=tuple(_JEUX))
    config = Config(install_path=tmp_path, cache_path=tmp_path / ".cache")
    for g in _JEUX:
        for rel in (g.executable, *g.fichiers_essentiels):
            f = tmp_path / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"x")
    with patch("src.core.config.CONFIG_FILE_PATH", tmp_path / "config.json"), \
            patch("src.core.game_manager.load_catalog", return_value=catalogue):
        manager = GameManager(config)
        assert all(manager.is_installed(g.id) for g in _JEUX)
        assert desinstaller(manager, jeu.id)
        assert not manager.is_installed(jeu.id)
        assert not (tmp_path / Path(jeu.executable).parts[0]).exists()
        for autre in _JEUX:
            if autre.id != jeu.id:
                assert (tmp_path / autre.executable).is_file(), f"{autre.id} touché en désinstallant {jeu.id}"
                assert manager.is_installed(autre.id)


_AVEC_SAUVEGARDES = [g for g in _JEUX if g.sauvegardes is not None]


def _une_sauvegarde(jeu: GameData) -> tuple[Path, str]:
    """Une sauvegarde au nom que le jeu écrirait, dans le premier dossier que déclare le catalogue."""
    spec = jeu.sauvegardes
    assert spec is not None
    base = sauvegardes.racines()[spec.racine]
    assert base is not None
    rel = spec.fichiers.replace("*", "1").replace("?", "1")
    chemin = base / spec.dossiers[0].replace("*", "1").replace("?", "1") / rel
    chemin.parent.mkdir(parents=True, exist_ok=True)
    return chemin, rel


@pytest.mark.parametrize("jeu", _AVEC_SAUVEGARDES, ids=[g.id for g in _AVEC_SAUVEGARDES])
def test_une_partie_mise_a_l_abri_revient_et_se_partage(tmp_path, jeu):
    spec = jeu.sauvegardes
    assert spec is not None
    chemin, rel = _une_sauvegarde(jeu)
    chemin.write_bytes(b"partie A")
    assert list(sauvegardes.fichiers(spec)) == [rel], f"{jeu.id} : la sauvegarde n'est pas reconnue"
    assert copies_sauvegardes.avant_partie(jeu.id, spec) == 1
    chemin.write_bytes(b"partie B, plus loin")
    (version,) = copies_sauvegardes.versions(jeu.id)[rel]
    assert copies_sauvegardes.revenir(jeu.id, spec, version)
    assert chemin.read_bytes() == b"partie A"

    paquet_zip = tmp_path / "partage.zip"
    assert partage_sauvegardes.exporter(jeu.id, spec, rel, paquet_zip)
    chemin.unlink()
    paquet = partage_sauvegardes.lire(paquet_zip, spec)
    assert not isinstance(paquet, str), f"{jeu.id} : {paquet}"
    assert partage_sauvegardes.importer(jeu.id, spec, paquet, rel)
    assert chemin.read_bytes() == b"partie A"
