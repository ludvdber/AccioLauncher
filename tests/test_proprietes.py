"""Propriétés des fonctions pures (hypothesis) : allers-retours et invariants.

Ajoutées par l'audit mutations et fuzzing du 2026-11-18 : une propriété vérifie
des centaines d'entrées générées là où un test à exemple n'en vérifie qu'une.
BORNÉES (`max_examples`) : ce fichier tourne en quelques secondes dans la suite.

hypothesis n'est pas (encore) une dépendance du projet : sans lui, ce fichier est
sauté en entier (un seul « s »). Pour l'activer en CI, ajouter `hypothesis` à
.github/requirements/tests.in et regénérer tests.txt (voir le rapport).
"""

import string
import sys
import tempfile
from pathlib import Path

import pytest

hypothesis = pytest.importorskip("hypothesis")
from hypothesis import HealthCheck, assume, given, settings  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

from src.core import (compat, compteur_morts, lecture_ini, reglages_correctif,  # noqa: E402
                      reglages_graphiques, version_utils)

BORNE = settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])
# Pour les propriétés qui créent des fichiers : moins d'exemples, même garantie de forme.
BORNE_DISQUE = settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])

CHIFFRES = st.text(alphabet=string.digits, min_size=1, max_size=4)
VERSIONS = st.lists(CHIFFRES, min_size=1, max_size=4).map(".".join)
NOM_INI = st.text(alphabet=string.ascii_letters + string.digits + "_.", min_size=1, max_size=12)
# Une valeur d'INI ordinaire : pas de fin de ligne, pas de commentaire, pas d'espace autour.
VALEUR_INI = st.text(alphabet=string.ascii_letters + string.digits + " _.-:\\/,", max_size=20) \
    .map(str.strip).filter(lambda v: "//" not in v)
LIGNE_INI = st.text(alphabet=st.characters(blacklist_characters="\r\n", blacklist_categories=("Cs",)),
                    max_size=30)


# ─── Comparaison de versions ───

class TestVersions:
    @BORNE
    @given(VERSIONS)
    def test_reflexive(self, a):
        assert version_utils.compare_versions(a, a) == 0

    @BORNE
    @given(VERSIONS, VERSIONS)
    def test_antisymetrique(self, a, b):
        ab, ba = version_utils.compare_versions(a, b), version_utils.compare_versions(b, a)
        assert (ab > 0) == (ba < 0) and (ab == 0) == (ba == 0)

    @BORNE
    @given(VERSIONS, VERSIONS, VERSIONS)
    def test_transitive(self, a, b, c):
        cmp = version_utils.compare_versions
        if cmp(a, b) <= 0 and cmp(b, c) <= 0:
            assert cmp(a, c) <= 0

    @BORNE
    @given(st.lists(st.integers(0, 999), min_size=1, max_size=4), st.lists(st.integers(0, 999), min_size=1, max_size=4))
    def test_meme_ordre_que_les_nombres(self, a, b):
        """Comparer « 1.10 » et « 1.9 », c'est comparer (1, 10) et (1, 9), zéros de fin ignorés."""
        n = max(len(a), len(b))
        ta, tb = tuple(a) + (0,) * (n - len(a)), tuple(b) + (0,) * (n - len(b))
        attendu = (ta > tb) - (ta < tb)
        ab = version_utils.compare_versions(".".join(map(str, a)), ".".join(map(str, b)))
        assert (ab > 0) - (ab < 0) == attendu

    @BORNE
    @given(VERSIONS, VERSIONS)
    def test_update_disponible_suit_la_comparaison(self, installee, recommandee):
        assert version_utils.update_disponible(installee, recommandee) == (
            version_utils.compare_versions(recommandee, installee) > 0)

    @BORNE
    @given(VERSIONS)
    def test_rien_d_installe_rien_a_mettre_a_jour(self, recommandee):
        assert version_utils.update_disponible(None, recommandee) is False


# ─── Tri des Proton ───

class TestTriDesProton:
    @BORNE
    @given(st.lists(st.tuples(st.integers(1, 30), st.integers(0, 99)), min_size=1, max_size=8, unique=True))
    def test_ge_proton_trie_en_nombres(self, versions):
        noms = [f"GE-Proton{a}-{b}" for a, b in versions]
        assert sorted(noms, key=compat._cle_version) == [f"GE-Proton{a}-{b}" for a, b in sorted(versions)]

    @BORNE_DISQUE
    @given(st.lists(st.tuples(st.integers(1, 30), st.integers(0, 99)), min_size=1, max_size=6, unique=True),
           st.lists(st.integers(1, 30), max_size=3))
    def test_proton_installe_prend_le_plus_recent_des_ge(self, ge, umu):
        with tempfile.TemporaryDirectory() as d:
            racine = Path(d)
            for a, b in ge:
                (racine / f"GE-Proton{a}-{b}").mkdir()
                (racine / f"GE-Proton{a}-{b}" / "proton").write_text("", encoding="utf-8")
            for n in umu:
                (racine / f"UMU-Proton-{n}").mkdir(exist_ok=True)
                (racine / f"UMU-Proton-{n}" / "proton").write_text("", encoding="utf-8")
            a, b = max(ge)
            assert compat.proton_installe([racine]) == str(racine / f"GE-Proton{a}-{b}")

    @BORNE
    @given(st.text(max_size=30))
    def test_la_cle_de_tri_se_compare_toujours(self, nom):
        """Chaînes et nombres alternent toujours au même rang : jamais `str < int`.

        Hors « chiffres » qui ne sont pas décimaux (« ¹ », « ² ») : c'est le bug B8,
        prouvé de façon déterministe dans tests/test_fuzz_entrees.py."""
        assume(not any(c.isdigit() and not c.isdecimal() for c in nom))
        assert sorted([compat._cle_version(nom), compat._cle_version("GE-Proton9-1")]) is not None


# ─── Chemins hôte ↔ Wine ───

SEGMENT = st.text(alphabet=string.ascii_letters + string.digits + " ._-éàç", min_size=1, max_size=10) \
    .filter(lambda s: s not in (".", ".."))


@pytest.mark.skipif(sys.platform == "win32", reason="chemins de l'hôte Linux (Wine) : sous Windows, Path ôte le point final et ajoute le lecteur")
class TestCheminsWine:
    @BORNE
    @given(st.lists(SEGMENT, min_size=1, max_size=5))
    def test_dans_drive_c_un_chemin_c(self, segments):
        with tempfile.TemporaryDirectory() as d:
            pfx = Path(d) / "pfx"
            chemin = pfx / "drive_c" / Path(*segments)
            assert compat.chemin_windows(chemin, pfx) == "C:\\" + "\\".join(segments)

    @BORNE
    @given(st.lists(SEGMENT, min_size=1, max_size=5))
    def test_hors_du_prefixe_z_et_retour(self, segments):
        """Hors de `drive_c`, sans lecteur plus proche : `Z:` + le chemin, et l'inverse
        retrouve exactement le chemin de l'hôte."""
        with tempfile.TemporaryDirectory() as d:
            pfx = Path(d) / "pfx"
            chemin = Path("/hors_du_prefixe_accio", *segments)
            windows = compat.chemin_windows(chemin, pfx)
            assert windows.startswith("Z:\\") and "/" not in windows
            assert Path(windows[2:].replace("\\", "/")) == chemin


# ─── INI : allers-retours ───

class TestIni:
    @BORNE
    @given(st.binary(max_size=400))
    def test_lecture_puis_reecriture_a_l_octet(self, contenu):
        with tempfile.TemporaryDirectory() as d:
            chemin = Path(d) / "x.ini"
            chemin.write_bytes(contenu)
            lignes, fin = lecture_ini.lire_lignes(chemin)
            assert fin.join(lignes).encode("utf-8", errors="surrogateescape") == contenu

    @BORNE
    @given(st.lists(LIGNE_INI, max_size=12), NOM_INI, NOM_INI, VALEUR_INI)
    def test_correctif_pose_puis_relit(self, lignes, section, cle, valeur):
        assume(";" not in valeur)
        lignes = [f"[{section}]", *lignes]
        assert reglages_correctif._poser(lignes, section, cle, valeur)
        assert reglages_correctif._valeur(lignes, section, cle) == valeur

    @BORNE
    @given(st.lists(LIGNE_INI, max_size=12), NOM_INI, NOM_INI, VALEUR_INI)
    def test_correctif_poser_deux_fois_ne_change_plus_rien(self, lignes, section, cle, valeur):
        assume(";" not in valeur)
        lignes = [f"[{section}]", *lignes]
        reglages_correctif._poser(lignes, section, cle, valeur)
        apres_une = list(lignes)
        reglages_correctif._poser(lignes, section, cle, valeur)
        assert lignes == apres_une

    @BORNE
    @given(st.lists(LIGNE_INI, max_size=12), NOM_INI, NOM_INI, VALEUR_INI)
    def test_dgvoodoo_pose_puis_relit(self, lignes, section, cle, valeur):
        lignes = [f"[{section}]", *lignes]
        reglages_graphiques._poser(lignes, section, cle, valeur)
        assert reglages_graphiques._valeur(lignes, section, cle) == valeur

    @BORNE
    @given(st.lists(LIGNE_INI, max_size=12), NOM_INI, NOM_INI)
    def test_commenter_une_cle_la_fait_disparaitre(self, lignes, section, cle):
        lignes = [f"[{section}]", *lignes, f"{cle}=1"]
        reglages_correctif._poser(lignes, section, cle, None)
        assert reglages_correctif._valeur(lignes, section, cle) is None


# ─── Compteur de morts ───

EVENEMENTS = st.lists(st.tuples(st.sampled_from(["mort", "chute_balai", "une_vie_fin", "autre"]),
                                st.sampled_from(["Lev_Tut1", "Lev_Quid", "", "Château"])), max_size=30)


class TestCompteurDeMorts:
    @BORNE
    @given(EVENEMENTS, st.lists(st.text(max_size=20), max_size=5))
    def test_compte_ce_que_la_dll_ecrit_et_ignore_le_reste(self, evenements, bruit):
        lignes = [f"2026-11-08T14:{i % 60:02d}:00\t{e}\t{c}\tdetail" for i, (e, c) in enumerate(evenements)]
        bruit = [b for b in bruit if b.count("\t") != 3]
        r = compteur_morts.analyser("\n".join(lignes + bruit))
        assert r.morts == sum(e == "mort" for e, _c in evenements)
        assert r.chutes_balai == sum(e == "chute_balai" for e, _c in evenements)
        assert r.fins_une_vie == sum(e == "une_vie_fin" for e, _c in evenements)
        attendu = {}
        for e, c in evenements:
            if e == "mort" and c:
                attendu[c] = attendu.get(c, 0) + 1
        assert dict(r.par_carte) == attendu
        assert [n for _c, n in r.par_carte] == sorted((n for _c, n in r.par_carte), reverse=True)
