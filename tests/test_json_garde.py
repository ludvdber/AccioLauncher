"""Le JSON venu d'ailleurs : borné, et tout refus est une ValueError."""

import pytest

from src.core import json_garde


def test_un_fichier_a_la_taille_exacte_se_lit_un_octet_de_plus_est_refuse(tmp_path):
    fichier = tmp_path / "a.json"
    fichier.write_bytes(b'{"a":1}')
    assert json_garde.lire_borne(fichier, 7) == {"a": 1}
    with pytest.raises(ValueError, match="plus de 6 octets"):
        json_garde.lire_borne(fichier, 6)


def test_une_imbrication_sans_fin_est_une_valeur_refusee():
    with pytest.raises(ValueError, match="imbriqu"):
        json_garde.decoder("[" * 200_000)
