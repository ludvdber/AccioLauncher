"""Les joueurs de la Coupe du Monde de Quidditch : le modèle assemblé, ses mouvements, ses fiches."""

import pytest

from src.core import encyclopedie, maillages_qwc, mouvements
from src.core.maillages_ue1 import PF_MASQUE, pose

_IMMOBILE = (0.0, 0.0, 0.0, 1.0)


@pytest.fixture
def lecteurs(monkeypatch):
    """Un triangle porté par l'os 1, que son mouvement avance de X = 1 à X = 3 en deux images."""
    influences = [(k, 1, 1.0, (float(k), 0.0, 0.0)) for k in range(3)]
    faces = [((0, 1, 2), ((0.0, 0.0), (1.0, 0.0), (0.0, 1.0)), 0)]
    images = [("peau", 1, 1, bytes(4))]
    cles = ((_IMMOBILE, _IMMOBILE), ((1.0, 0.0, 0.0), (3.0, 0.0, 0.0)), (0.0, 0.1))
    monkeypatch.setattr(maillages_qwc.accio_lecteurs, "modele_qwc",
                        lambda _d, rang: (["peau"], faces, influences, images) if rang < 7 else None, raising=False)
    monkeypatch.setattr(maillages_qwc.accio_lecteurs, "mouvements_qwc", lambda _d, _n, noms: (
        [("World", 0), ("Root", 0)], [(noms[0], 3, 30.0, [(1, cles)])] if noms else []), raising=False)


class TestAssembler:
    def test_la_pose_de_repos_est_le_debut_du_premier_mouvement(self, lecteurs):
        modele, textures, animation = maillages_qwc.assembler(b"", 6, b"", ("vole",))
        assert modele.points == ((1.0, 0.0, 0.0), (2.0, 0.0, 0.0), (3.0, 0.0, 0.0))
        assert modele.materiaux[0].drapeaux & PF_MASQUE and textures["peau"] == (1, 1, bytes(4))
        assert animation.mouvements[0].duree == pytest.approx(0.1)
        # le cadre : le joueur (de 1 à 3) et deux cinquièmes d'air
        assert modele.cadre is not None and sum(modele.cadre, ()) == pytest.approx((0.6, -1.4, -1.4, 3.4, 1.4, 1.4))
        assert pose(modele, animation.mouvements[0], 0.05)[0] == pytest.approx((2.0, 0.0, 0.0))

    def test_un_rang_absent_ou_aucun_mouvement(self, lecteurs):
        assert maillages_qwc.assembler(b"", 7, b"", ("vole",)) is None
        with pytest.raises(ValueError, match="mouvement"):
            maillages_qwc.assembler(b"", 0, b"", ())


class TestFiches:
    def test_lue_dans_le_jeu(self, lecteurs, tmp_path):
        from src.core import maillages_ue1
        harry = encyclopedie.fiches(encyclopedie.PERSONNAGES, "qwc")[0]
        assert maillages_ue1.de_la_fiche(tmp_path, harry) is None
        (tmp_path / "Teams").mkdir()
        (tmp_path / "Teams" / "gryff.CCD").write_bytes(b"")
        assert maillages_ue1.de_la_fiche(tmp_path, harry) is None        # sans `root/Anims.ccd`
        (tmp_path / "Root").mkdir()
        (tmp_path / "Root" / "anims.ccd").write_bytes(b"")
        lu = maillages_ue1.de_la_fiche(tmp_path, harry)
        assert lu is not None and lu[2].mouvements[0].nom == "sml_na_sk_flypose_c"

    def test_chaque_mouvement_a_son_libelle(self):
        for f in encyclopedie.fiches(encyclopedie.PERSONNAGES, "qwc"):
            poste = maillages_qwc.mouvements_du_poste(f.modele.fichier.split("/")[1], int(f.modele.nom))
            noms = [n for n in poste if n != "sml_na_sk_flypose_c"]     # la pose de repos ne se joue pas
            for langue in ("fr", "en", "es"):
                libelles = [mouvements.libelle(n, langue) for n in noms]
                assert len(set(libelles)) == len(noms), (f.cle, langue)
                assert not any("_" in lib or "qf" in lib for lib in libelles), (f.cle, langue)
