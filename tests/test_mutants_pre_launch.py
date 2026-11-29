"""Tests qui tuent les mutants SURVIVANTS de `pre_launch` (audit du 2026-11-18).

`pre_launch` écrit dans les INI du JOUEUR avant chaque partie. La mutation a montré
que la suite vérifiait qu'une clé était posée, pas OÙ, ni ce qui arrivait au reste
du fichier : une ligne finissant par « ] » prise pour une section, un doublon
remplacé deux fois, une clé ajoutée sous la mauvaise section. Ces tests comparent
le fichier écrit OCTET POUR OCTET. Et le repli D3D11 (« jamais un renderer que le
jeu ne livre pas », CLAUDE.md) n'avait aucun test qui le déclenche ou l'empêche.
"""

import dataclasses

import pytest

from src.core import pre_launch
from src.core.config import Config
from src.core.game_data import IniPatch, PreLaunch
from tests.fuzz import entrees


@pytest.fixture
def jeu(tmp_path):
    """HP1 du vrai catalogue, sans sauvegardes ni pré-lancement, et un dossier des jeux à soi."""
    base = next(g for g in entrees.jeux() if g.id == "hp1")
    config = Config()
    config.install_path = tmp_path / "jeux"
    ini = config.install_path / "HP1" / "System" / "HP.ini"
    ini.parent.mkdir(parents=True)
    return dataclasses.replace(base, sauvegardes=None, pre_launch=None), config, ini


def _ecrire(jeu, contenu: bytes, cle: str = "K", valeur: str = "2", section: str = "S") -> bytes:
    game, config, ini = jeu
    ini.write_bytes(contenu)
    patch = IniPatch(file=str(ini), section=section, key=cle, value=valeur)
    assert pre_launch.ecrire_cle_ini(patch, game, config)
    return ini.read_bytes()


class TestOuLaCleEstEcrite:
    def test_une_ligne_finissant_par_un_crochet_n_est_pas_une_section(self, jeu):
        """L221, L260 : une section, c'est « [ » ET « ] »."""
        assert _ecrire(jeu, b"[S]\r\nX=a]\r\nK=1\r\n") == b"[S]\r\nX=a]\r\nK=2\r\n"

    def test_lire_ne_change_pas_de_section_sur_un_crochet_final(self, jeu):
        game, config, ini = jeu
        ini.write_bytes(b"[S]\r\nX=a]\r\nK=1\r\n")
        patch = IniPatch(file=str(ini), section="S", key="K", value="2")
        assert pre_launch.lire_cle_ini(patch, game, config) == "1"

    def test_seule_la_premiere_occurrence_est_remplacee(self, jeu):
        """L268 : `break` après le premier remplacement."""
        assert _ecrire(jeu, b"[S]\r\nK=1\r\nK=9\r\n") == b"[S]\r\nK=2\r\nK=9\r\n"

    def test_fichier_vide(self, jeu):
        """L274 : un fichier vide reçoit sa section et sa clé, sans planter."""
        assert _ecrire(jeu, b"") == b"[S]\r\nK=2\r\n"

    def test_ajout_apres_la_derniere_ligne_non_vide_de_la_section(self, jeu):
        """L282-285 : ni après la ligne vide, ni dans la section suivante."""
        assert _ecrire(jeu, b"[S]\r\nA=1\r\n\r\n[T]\r\nB=1\r\n") == b"[S]\r\nA=1\r\nK=2\r\n\r\n[T]\r\nB=1\r\n"

    def test_section_vide_suivie_d_une_ligne_vide(self, jeu):
        assert _ecrire(jeu, b"[S]\r\n\r\n[T]\r\n") == b"[S]\r\nK=2\r\n\r\n[T]\r\n"

    def test_section_immediatement_suivie_d_une_autre(self, jeu):
        """L282 : la section suivante est cherchée dès la ligne d'après l'en-tête."""
        assert _ecrire(jeu, b"[S]\r\n[T]\r\nB=1\r\n") == b"[S]\r\nK=2\r\n[T]\r\nB=1\r\n"

    def test_une_valeur_finissant_par_un_crochet_ne_ferme_pas_la_section(self, jeu):
        """L283 : la fin de section, c'est une ligne « [ … ] », pas « B=x] »."""
        assert (_ecrire(jeu, b"[S]\r\nA=1\r\nB=x]\r\n[T]\r\n")
                == b"[S]\r\nA=1\r\nB=x]\r\nK=2\r\n[T]\r\n")


class TestRepliD3D11:
    """L197 : le repli ne vaut que si le patch EN A un, vise D3D11, et que la carte ne
    l'a pas. Sinon, la valeur demandée."""

    def _appliquer(self, jeu, monkeypatch, d3d11: bool, valeur: str, repli: str | None) -> bytes:
        game, config, ini = jeu
        ini.write_bytes(b"[Engine.Engine]\r\nGameRenderDevice=X\r\n")
        monkeypatch.setattr(pre_launch, "check_d3d11_feature_level", lambda: d3d11)
        patch = IniPatch(file=str(ini), section="Engine.Engine", key="GameRenderDevice",
                         value=valeur, fallback=repli)
        game = dataclasses.replace(game, pre_launch=PreLaunch(ini_patches=(patch,)))
        pre_launch.apply_ini_patches(game, config)
        return ini.read_bytes()

    def test_sans_d3d11_le_repli(self, jeu, monkeypatch):
        assert b"GameRenderDevice=D3DDrv.D3DRenderDevice" in self._appliquer(
            jeu, monkeypatch, False, "D3D11Drv.D3D11RenderDevice", "D3DDrv.D3DRenderDevice")

    def test_avec_d3d11_la_valeur(self, jeu, monkeypatch):
        assert b"GameRenderDevice=D3D11Drv.D3D11RenderDevice" in self._appliquer(
            jeu, monkeypatch, True, "D3D11Drv.D3D11RenderDevice", "D3DDrv.D3DRenderDevice")

    def test_une_valeur_qui_ne_vise_pas_d3d11_n_a_pas_de_repli(self, jeu, monkeypatch):
        assert b"GameRenderDevice=OpenGLDrv.OpenGLRenderDevice" in self._appliquer(
            jeu, monkeypatch, False, "OpenGLDrv.OpenGLRenderDevice", "D3DDrv.D3DRenderDevice")

    def test_sans_repli_declare_la_valeur(self, jeu, monkeypatch):
        assert b"GameRenderDevice=D3D11Drv.D3D11RenderDevice" in self._appliquer(
            jeu, monkeypatch, False, "D3D11Drv.D3D11RenderDevice", None)


class TestFichiersDuPreLancement:
    def test_un_chemin_refuse_n_arrete_pas_les_suivants(self, jeu):
        """L143 : `continue`, pas `break`."""
        game, config, ini = jeu
        ini.write_text("x", encoding="utf-8")
        refuse = str(config.install_path.parent / "ailleurs.ini")
        game = dataclasses.replace(game, pre_launch=PreLaunch(delete_files=(refuse, str(ini))))
        pre_launch.delete_pre_launch_files(game, config)
        assert not ini.exists()

    def test_fichier_cree_dans_un_dossier_absent(self, jeu):
        """L161 : `parents=True`."""
        game, config, _ini = jeu
        cible = config.install_path / "HP1" / "Neuf" / "Sous" / "Running.ini"
        game = dataclasses.replace(game, pre_launch=PreLaunch(create_files=(str(cible),)))
        pre_launch.create_pre_launch_files(game, config)
        assert cible.is_file()


class TestBesoinDeDocuments:
    """L52-54 : sans pré-lancement, non ; avec, seulement si un chemin vise %DOCUMENTS%."""

    def test_sans_rien(self, jeu):
        assert pre_launch.besoin_de_documents(jeu[0]) is False

    def test_un_chemin_dans_documents(self, jeu):
        game = dataclasses.replace(jeu[0], pre_launch=PreLaunch(
            create_files=("%DOCUMENTS%\\Harry Potter\\Running.ini",)))
        assert pre_launch.besoin_de_documents(game) is True

    def test_des_chemins_ailleurs(self, jeu):
        game = dataclasses.replace(jeu[0], pre_launch=PreLaunch(
            create_files=("%INSTALL_DIR%\\System\\Running.ini",)))
        assert pre_launch.besoin_de_documents(game) is False


class TestDocumentsInutilisable:
    def test_dossier_absent_cree_et_utilisable(self, tmp_path, monkeypatch):
        """L66 : `parents=True` : un Documents (ou un préfixe Wine) neuf n'est pas « inutilisable »."""
        docs = tmp_path / "pfx" / "drive_c" / "users" / "steamuser" / "Documents"
        monkeypatch.setattr(pre_launch, "get_documents_dir", lambda: docs)
        assert pre_launch.documents_inutilisable() is None
        assert docs.is_dir()


class TestCeQueRendEcrireCleIni:
    """L240, L248, L300 : `ecrire_cle_ini` dit la vérité à la difficulté, à la résolution
    et aux langues, qui annoncent « appliqué » sur sa foi."""

    def _patch(self, chemin, valeur="2"):
        return IniPatch(file=str(chemin), section="S", key="K", value=valeur)

    def test_fichier_absent_faux(self, jeu):
        game, config, ini = jeu
        assert pre_launch.ecrire_cle_ini(self._patch(ini.with_name("Absent.ini")), game, config) is False

    def test_chemin_refuse_faux(self, jeu):
        game, config, _ini = jeu
        assert pre_launch.ecrire_cle_ini(self._patch(config.install_path.parent / "x.ini"), game, config) is False

    def test_valeur_hors_de_la_page_ansi_faux(self, jeu):
        game, config, ini = jeu
        ini.write_bytes(b"[S]\r\nK=1\r\n")
        assert pre_launch.ecrire_cle_ini(self._patch(ini, "\u4e2d"), game, config) is False
        assert ini.read_bytes() == b"[S]\r\nK=1\r\n"

    def test_ecrit_vrai(self, jeu):
        game, config, ini = jeu
        ini.write_bytes(b"[S]\r\nK=1\r\n")
        assert pre_launch.ecrire_cle_ini(self._patch(ini), game, config) is True


class TestDeuxiemeFois:
    def test_documents_deja_existant(self, tmp_path, monkeypatch):
        """L66 : `exist_ok=True` : la sonde se rejoue à chaque lancement."""
        docs = tmp_path / "Documents"
        monkeypatch.setattr(pre_launch, "get_documents_dir", lambda: docs)
        assert pre_launch.documents_inutilisable() is None
        assert pre_launch.documents_inutilisable() is None

    def test_deux_fichiers_dans_un_meme_dossier_neuf(self, jeu):
        """L161 (`exist_ok=True`) et L159 (`continue` après un chemin refusé)."""
        game, config, _ini = jeu
        dossier = config.install_path / "HP1" / "Neuf"
        refuse = str(config.install_path.parent / "ailleurs.ini")
        cibles = (str(dossier / "a.ini"), refuse, str(dossier / "b.ini"))
        game = dataclasses.replace(game, pre_launch=PreLaunch(create_files=cibles))
        pre_launch.create_pre_launch_files(game, config)
        assert (dossier / "a.ini").is_file() and (dossier / "b.ini").is_file()
