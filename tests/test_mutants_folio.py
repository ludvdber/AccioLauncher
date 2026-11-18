"""Tests qui tuent les mutants SURVIVANTS de `folio` (HP1) (audit du 2026-11-18).

Ce que le Folio AFFICHE de HP1 : les chiffres d'une propriété absente, les bornes
des numéros de cartes, et la lecture de `GameSaveInfoN` (le niveau et le point de
sauvegarde). Les sauvegardes sont fabriquées par les fabriques de tests/test_folio.py
(importées, pas recopiées).
"""

import pytest

from src.core import folio
from tests.test_folio import _info, _paquet_harry


class TestValeursDHarry:
    def test_propriete_absente_vaut_zero(self):
        """L208-209 : sans `numBeans`, 0 dragée (pas 1)."""
        valeurs = folio.lire_harry_hp1(_paquet_harry({"numHousePointsHarry": 5}))
        assert valeurs is not None
        assert valeurs["dragees"] == 0 and valeurs["points_harry"] == 5

    def test_points_absents_valent_zero(self):
        valeurs = folio.lire_harry_hp1(_paquet_harry({"numBeans": 12}))
        assert valeurs["points_harry"] == 0 and valeurs["dragees"] == 12

    def test_cartes_aux_bornes(self):
        """L179 : indices 0 à CARTES_HP1 - 1 ; l'indice CARTES_HP1 est écarté."""
        dernier = folio.CARTES_HP1 - 1
        valeurs = folio.lire_harry_hp1(_paquet_harry({"numBeans": 1},
                                                     {0: True, dernier: True, folio.CARTES_HP1: True}))
        assert valeurs["cartes"] == frozenset({1, folio.CARTES_HP1})

    def test_une_carte_non_obtenue_n_est_pas_comptee(self):
        valeurs = folio.lire_harry_hp1(_paquet_harry({"numBeans": 1}, {3: False, 4: True}))
        assert valeurs["cartes"] == frozenset({5})


class TestGameSaveInfo:
    """L223-231 : niveau de 1 à 62 caractères [A-Za-z0-9_] (la taille lue compte le nul
    final : de 2 à 63). La borne des 18 octets est équivalente : un fichier de 18 octets
    ne peut porter qu'une chaîne vide, refusée de toute façon."""

    @pytest.mark.parametrize("niveau,attendu", [
        (b"LEV2_HOGFRONT", ("LEV2_HOGFRONT", -1)),
        (b"A", ("A", -1)),                            # un caractère : taille 2 (le nul compte)
        (b"", ("", -1)),                              # chaîne vide : taille 1, refusée
        (b"N" * 62, ("N" * 62, -1)),                  # taille 63 : la plus longue
        (b"N" * 63, ("", -1)),                        # taille 64 : refusée
        (b"LEV-2", ("", -1)),
    ])
    def test_niveau(self, tmp_path, niveau, attendu):
        info = tmp_path / "GameSaveInfo1"
        info.write_bytes(_info(niveau))
        assert folio.info_hp1(info) == attendu

    def test_point_de_sauvegarde(self, tmp_path):
        info = tmp_path / "GameSaveInfo1"
        brut = bytearray(_info(b"LEV2"))
        brut[12:16] = (7).to_bytes(4, "little")
        info.write_bytes(bytes(brut))
        assert folio.info_hp1(info) == ("LEV2", 7)

    @pytest.mark.parametrize("taille", [0, 17])
    def test_trop_court(self, tmp_path, taille):
        info = tmp_path / "GameSaveInfo1"
        info.write_bytes(_info(b"LEV2")[:taille])
        assert folio.info_hp1(info) == ("", -1)
