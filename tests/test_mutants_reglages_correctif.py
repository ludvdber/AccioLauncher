"""Tests qui tuent les mutants SURVIVANTS de `reglages_correctif` (audit du 2026-11-18).

`reglages_correctif` écrit le `d3d9.ini` du correctif (HP4 à HP7b). La mutation a
montré des bornes jamais touchées : la place d'un cran « réglé à la main », les
bords d'un curseur, la tolérance d'égalité, les codes de touche de capture (F1 à
F24, 0-9 et A-Z), la ligne où une clé ajoutée tombe, et le plafond d'images/s
qui suit la limite.
"""

from pathlib import Path

import pytest

from src.core import reglages_correctif as rc
from src.core.reglages_table import Reglage


def _reglage(*choix, ident="essai") -> Reglage:
    return Reglage(ident, "S", "K", "", "", choix=tuple(choix))


class TestRangALaMain:
    """L169-177 : où ranger une valeur réglée à la main entre les crans."""

    def test_croissant_valeur_sur_un_cran(self):
        """`valeur < c` strict : 30 se range APRÈS le cran 30, avant 60."""
        assert rc.rang_a_la_main(_reglage(0, 30, 60, 120), 30) == 2

    def test_croissant_entre_deux_crans(self):
        assert rc.rang_a_la_main(_reglage(0, 30, 60, 120), 45) == 2

    def test_decroissant_valeur_sur_un_cran(self):
        """`valeur > c` strict."""
        assert rc.rang_a_la_main(_reglage(4, 2, 1), 2) == 2

    def test_deux_crans_suffisent(self):
        """`fin < 2` : avec deux crans, on range entre eux."""
        assert rc.rang_a_la_main(_reglage(0, 60), 30) == 1

    @pytest.mark.parametrize("reglage,valeur", [(_reglage(60), 30), (_reglage(0, "x", 60), 30),
                                                (_reglage(0, 30, 60), True), (_reglage(0, 30, 60), "45"),
                                                (_reglage(0, 60, 30), 45)])
    def test_sinon_a_la_fin(self, reglage, valeur):
        assert rc.rang_a_la_main(reglage, valeur) == len(reglage.choix)


class TestCurseurs:
    """L201-221, sur un curseur qui ne commence PAS à 0 (`textures_lointaines` : -1,5 à 0 par 0,1)."""

    REGLAGE = rc.REGLAGES["textures_lointaines"] if "textures_lointaines" in rc.REGLAGES else None

    @pytest.fixture
    def reglage(self):
        if self.REGLAGE is None:
            pytest.skip("réglage absent de la table")
        return self.REGLAGE

    @pytest.mark.parametrize("valeur", [-1.5, -0.7, 0, 0.0])
    def test_sur_le_curseur(self, reglage, valeur):
        assert rc.sur_le_curseur(reglage, valeur)

    @pytest.mark.parametrize("valeur", [-1.6, 0.1, -0.75, True, "0"])
    def test_hors_du_curseur(self, reglage, valeur):
        assert not rc.sur_le_curseur(reglage, valeur)

    def test_arrondi_au_pas_depuis_le_bas(self, reglage):
        """L201 : `bas + round((valeur - bas) / pas) * pas`, bornes comprises."""
        assert rc.arrondir(reglage, -0.73) == -0.7
        assert rc.arrondir(reglage, -9) == -1.5
        assert rc.arrondir(reglage, 3) == 0

    def test_tolerance_d_egalite(self):
        """L221 : égales à moins de 1e-6 près, pas à 1e-6 tout rond."""
        assert rc.meme_valeur(0.3, 0.30000000000000004)
        assert not rc.meme_valeur(0, 1e-6)
        assert rc.meme_valeur("a", "a") and not rc.meme_valeur(True, 1.0 + 1e-3)


def _ini(tmp_path, texte: str) -> Path:
    ini = tmp_path / "d3d9.ini"
    ini.write_text(texte, encoding="utf-8")
    return ini


class TestToucheDeCapture:
    """L478-482 : F1 = 0x70 … F24 = 0x87 ; 0-9 et A-Z = 0x30 … 0x5A."""

    @pytest.mark.parametrize("code,touche", [(0x70, "F1"), (0x7B, "F12"), (0x87, "F24"), (0x88, ""),
                                             (0x30, "0"), (0x5A, "Z"), (0x2F, ""), (0x5B, ""), (0x6F, "")])
    def test_codes(self, tmp_path, code, touche):
        ini = _ini(tmp_path, f"[Accio.Window]\nScreenshotKey={code}\n")
        assert rc.touche_capture(ini) == touche

    def test_absente_f12(self, tmp_path):
        assert rc.touche_capture(_ini(tmp_path, "[Accio.Window]\nFPSLimit=60\n")) == "F12"

    def test_ancien_correctif_aucune(self, tmp_path):
        assert rc.touche_capture(_ini(tmp_path, "[MAIN]\nFPSLimit=60\n")) == ""


class TestOuTombeUneCleAjoutee:
    """L362-374 : après la dernière ligne NON vide de la section ; section absente → faux."""

    def test_apres_la_derniere_ligne_non_vide(self):
        lignes = ["[S]", "A=1", "", "[T]"]
        assert rc._poser(lignes, "S", "K", "2")
        assert lignes == ["[S]", "A=1", "K=2", "", "[T]"]

    def test_section_vide(self):
        lignes = ["[S]", "", "", "[T]"]
        assert rc._poser(lignes, "S", "K", "2")
        assert lignes == ["[S]", "K=2", "", "", "[T]"]

    def test_section_absente(self):
        lignes = ["[T]", "B=1"]
        assert rc._poser(lignes, "S", "K", "2") is False and lignes == ["[T]", "B=1"]

    def test_commenter_une_cle_absente_ne_change_rien(self):
        lignes = ["[S]", "A=1"]
        assert rc._poser(lignes, "S", "K", None) is True and lignes == ["[S]", "A=1"]

    def test_l_ancienne_valeur_gardee_en_commentaire(self):
        """L380 : « ;K=60 » garde la valeur d'avant, même avec un « = » dedans."""
        lignes = ["[S]", "K=a=b"]
        rc._poser(lignes, "S", "K", None)
        assert lignes == ["[S]", ";K=a=b"]


class TestPlafondDImages:
    """L583-607, L638 : le plafond `[Accio.Game] FrameRateCap` suit la limite."""

    def test_aligne_sur_la_limite(self, tmp_path):
        ini = _ini(tmp_path, "[Accio.Window]\nFPSLimit=60\n[Accio.Game]\nFrameRateCap=120\n")
        assert rc.aligner_plafond(ini) is True
        assert "FrameRateCap=60" in ini.read_text(encoding="utf-8")

    @pytest.mark.parametrize("texte", [
        "[Accio.Window]\nFPSLimit=60\n[Accio.Game]\nFrameRateCap=60\n",     # déjà égaux
        "[Accio.Window]\nFPSLimit=0\n[Accio.Game]\nFrameRateCap=120\n",     # pas de limite
        "[Accio.Window]\nFPSLimit=60\n[Accio.Game]\nFrameRateCap=0\n",      # pas de plafond tenu (HP3)
        "[Accio.Window]\nFPSLimit=-1\n[Accio.Game]\nFrameRateCap=120\n",
        "[Accio.Window]\nFPSLimit=60\n[Accio.Game]\nFrameRateCap=-5\n",
    ])
    def test_rien_a_faire(self, tmp_path, texte):
        ini = _ini(tmp_path, texte)
        assert rc.aligner_plafond(ini) is False
        assert ini.read_text(encoding="utf-8") == texte

    def test_limite_otee_le_plafond_revient_a_celui_d_origine(self, tmp_path):
        """L587-591 : limite à 0 → le plafond d'ORIGINE, ou 120 sans origine lisible."""
        reglage = rc.REGLAGES["limite_fps"]
        ini = _ini(tmp_path, "[Accio.Window]\nFPSLimit=60\n[Accio.Game]\nFrameRateCap=60\n")
        rc.chemin_origine(ini).write_text("[Accio.Window]\nFPSLimit=0\n[Accio.Game]\nFrameRateCap=90\n",
                                          encoding="utf-8")
        rc.ecrire(ini, reglage, 0)
        assert "FrameRateCap=90" in ini.read_text(encoding="utf-8")

    def test_sans_origine_120(self, tmp_path):
        reglage = rc.REGLAGES["limite_fps"]
        ini = _ini(tmp_path, "[Accio.Window]\nFPSLimit=60\n[Accio.Game]\nFrameRateCap=60\n")
        rc.chemin_origine(ini).write_text("[Accio.Game]\nFrameRateCap=0\n", encoding="utf-8")
        rc.ecrire(ini, reglage, 0)
        assert "FrameRateCap=120" in ini.read_text(encoding="utf-8")

    def test_remettre_l_origine_remet_aussi_le_plafond(self, tmp_path):
        """L638 : la limite d'images remise → le plafond aussi."""
        reglage = rc.REGLAGES["limite_fps"]
        ini = _ini(tmp_path, "[Accio.Window]\nFPSLimit=60\n[Accio.Game]\nFrameRateCap=60\n")
        rc.chemin_origine(ini).write_text("[Accio.Window]\nFPSLimit=144\n[Accio.Game]\nFrameRateCap=144\n",
                                          encoding="utf-8")
        rc.remettre_origine(ini, [reglage])
        texte = ini.read_text(encoding="utf-8")
        assert "FPSLimit=144" in texte and "FrameRateCap=144" in texte
