"""Le préréglage conseillé d'après la carte graphique et l'écran (`src/core/conseil_image.py`, ticket #74)."""

import pytest

from src.core import conseil_image

_FHD, _QHD, _4K = (1920, 1080), (2560, 1440), (3840, 2160)


@pytest.mark.parametrize("cartes, ecran, attendu", [
    (["Intel(R) UHD Graphics 620 · pilote 31.0.101 · 1 Go"], _FHD, "legere"),
    (["AMD Radeon(TM) Graphics · pilote 24.1 · 4 Go"], _FHD, "legere"),
    (["AMD Radeon 780M · pilote 24.1 · 4 Go"], _FHD, "legere"),
    (["AMD Radeon(TM) Vega 8 Graphics · pilote 24.1 · 2 Go"], _FHD, "legere"),
    (["NVIDIA GeForce GTX 1050 · pilote 560.94 · 2 Go"], _FHD, "legere"),
    (["NVIDIA GeForce GTX 1060 6GB · pilote 560.94 · 6 Go"], _QHD, "equilibree"),
    (["NVIDIA GeForce RTX 3070 · pilote 560.94 · 8 Go"], _QHD, "maximale"),
    (["NVIDIA GeForce RTX 3070 · pilote 560.94 · 8 Go"], _4K, "equilibree"),
    (["AMD Radeon RX 6800 · pilote 24.1 · 16 Go"], _4K, "maximale"),
    (["Intel(R) Arc(TM) A770 Graphics · pilote 32.0 · 16 Go"], _QHD, "maximale"),
    (["NVIDIA GeForce RTX 3070 · pilote 560.94 · 8 Go"], None, "maximale"),
])
def test_la_carte_et_l_ecran_decident(cartes, ecran, attendu):
    assert conseil_image.prereglage(cartes, ecran) == attendu


def test_la_plus_dotee_compte_sur_un_portable_a_deux_puces():
    cartes = ["Intel(R) Iris(R) Xe Graphics · pilote 31.0 · 1 Go",
              "NVIDIA GeForce RTX 4060 Laptop GPU · pilote 560.94 · 8 Go"]
    assert conseil_image.prereglage(cartes, _FHD) == "maximale"


@pytest.mark.parametrize("cartes", [
    [],
    ["Parsec Virtual Display Adapter · pilote 0.45 · virtuel"],
    ["Microsoft Basic Display Adapter · pilote 10.0"],
    ["Carte inconnue · pilote nouveau"],
])
def test_aucun_conseil_sans_carte_reconnue(cartes):
    assert conseil_image.prereglage(cartes, _FHD) == ""


def test_les_trois_identifiants_sont_ceux_de_tous_les_prereglages():
    from src.core import qualite_rendu, reglages_graphiques, reglages_table
    connus = {conseil_image.LEGERE, conseil_image.EQUILIBREE, conseil_image.MAXIMALE}
    for prereglages in (qualite_rendu.PREREGLAGES, reglages_graphiques.PREREGLAGES, reglages_table.PREREGLAGES):
        assert {p[0] for p in prereglages} == connus
