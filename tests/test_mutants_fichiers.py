"""Tests qui tuent les mutants SURVIVANTS de `chemins`, `ecriture_atomique` et
`lecture_ini` (audit du 2026-11-18).

`chemins` est LA barrière des chemins venus du catalogue distant : un composant
vide ou « . » ne doit pas arrêter l'examen des suivants (un `continue` changé en
`break` laissait passer « ./../evil.dll », sans qu'un test le voie).
"""

import os

import pytest

from src.core import chemins, ecriture_atomique, lecture_ini


class TestCheminsApresUnComposantVide:
    """L56 : `continue`, pas `break` : ce qui suit un « . » ou un « // » est examiné."""

    @pytest.mark.parametrize("chemin,raison", [
        ("./../evil.dll", "remontée"),
        ("HP1//../../evil.dll", "remontée"),
        ("HP1/./../../evil.dll", "remontée"),
        ("HP1//CON", "nom réservé"),
        ("./HP1/aux.ini", "nom réservé"),
    ])
    def test_refuse(self, chemin, raison):
        assert chemins.refus_de_chemin(chemin) == raison

    @pytest.mark.parametrize("chemin", ["./HP1/System/HP.exe", "HP1//System/HP.exe"])
    def test_accepte(self, chemin):
        assert chemins.refus_de_chemin(chemin) is None

    @pytest.mark.parametrize("nom", ["com1", "COM9.txt", "lpt1", "LPT9", "nul.ini", "prn"])
    def test_noms_reserves_aux_bornes(self, nom):
        """L19-21 : com1 à com9, lpt1 à lpt9 (les bornes du `range`)."""
        assert chemins.est_peripherique(nom)

    @pytest.mark.parametrize("nom", ["com10", "lpt10", "lpt0", "com0", "console"])
    def test_juste_hors_des_bornes(self, nom):
        assert not chemins.est_peripherique(nom)

    def test_longueur_maximale(self):
        """L26 : 260 caractères passent, 261 non."""
        assert chemins.refus_de_chemin("a" * 260) is None
        assert chemins.refus_de_chemin("a" * 261).startswith("trop long")


class TestMettreDeCote:
    """L61-69 : la copie d'un fichier illisible ne remplace jamais la précédente, et
    `mettre_de_cote` rend le chemin de la copie."""

    def test_deux_fois_dans_la_meme_seconde(self, tmp_path, monkeypatch):
        import datetime as dt

        class _Fige(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2026, 11, 18, 12, 0, 0)
        monkeypatch.setattr(dt, "datetime", _Fige)
        cible = tmp_path / "config.json"
        cible.write_text("un", encoding="utf-8")
        premiere = ecriture_atomique.mettre_de_cote(cible)
        cible.write_text("deux", encoding="utf-8")
        seconde = ecriture_atomique.mettre_de_cote(cible)
        assert premiere == tmp_path / "config.2026-11-18_120000.corrompu"
        assert seconde == tmp_path / "config.2026-11-18_120000-2.corrompu"
        assert premiere.read_text(encoding="utf-8") == "un"
        assert seconde.read_text(encoding="utf-8") == "deux"

    def test_marquer_illisible_par_defaut(self, tmp_path):
        """L80 : sans second argument, le fichier EST marqué illisible."""
        chemin = tmp_path / "stats.json"
        ecriture_atomique.marquer_illisible(chemin)
        try:
            assert ecriture_atomique.ne_pas_ecraser(chemin)
        finally:
            ecriture_atomique.marquer_illisible(chemin, False)


class TestCacheDeLectureIni:
    """L25, L49-50 : 16 fichiers gardés ; au 17e, le PLUS ANCIEN part (pas le dernier)."""

    def test_le_plus_ancien_est_oublie(self, tmp_path):
        lecture_ini._cache.clear()
        fichiers = []
        for i in range(lecture_ini._TAILLE + 1):
            f = tmp_path / f"{i}.ini"
            f.write_text(f"[S]\nK={i}\n", encoding="utf-8")
            os.utime(f, ns=(1_700_000_000_000_000_000, 1_700_000_000_000_000_000))  # date « fiable »
            lecture_ini.lire_lignes(f)
            fichiers.append(str(f))
        assert len(lecture_ini._cache) == lecture_ini._TAILLE == 16
        assert fichiers[0] not in lecture_ini._cache
        assert fichiers[-1] in lecture_ini._cache and fichiers[1] in lecture_ini._cache
        lecture_ini._cache.clear()

    def test_differe(self, tmp_path):
        """L60-68 : origine absente → rien à remettre ; fichier absent → différent ; mêmes lignes → non."""
        a, b = tmp_path / "a.ini", tmp_path / "b.ini"
        assert lecture_ini.differe(a, b) is False
        b.write_text("x", encoding="utf-8")
        assert lecture_ini.differe(a, b) is True
        a.write_text("x", encoding="utf-8")
        lecture_ini.oublier(a)
        assert lecture_ini.differe(a, b) is False
