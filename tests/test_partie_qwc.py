"""La partie de Coupe du Monde de Quidditch lue par le lecteur Rust (`accio_lecteurs.partie_qwc`).

Une partie fabriquée avec la disposition relevée sur une vraie (notes de l'atelier, `QUIDDITCH.md`) :
en-tête de 0x1C octets, entrées `clé, genre, nombre, taille`, valeurs alignées sur 4, réserve vide.
"""
import struct

import accio_lecteurs
import pytest

CARTES_POSSEDEES, CARTES_GAGNEES, RECORDS_BATTUS, MAISONS = 0xACFE6233, 0xA20DAF5D, 0xA4BEBCDD, 0xF82CEE20


def _entree(cle: int, genre: int, nombre: int, taille: int, valeur: bytes) -> bytes:
    brut = struct.pack("<IIHH", cle, genre, nombre, taille) + valeur
    return brut + b"\0" * (-len(brut) % 4)


def _maisons() -> bytes:
    fiches = bytearray(4 * 316)
    for k in range(4):
        fiches[k * 316 + 4] = k
        for r in range(6):
            struct.pack_into("<I", fiches, k * 316 + 0x20 + r * 0x1C, 5)
    # Gryffondor, défi 1 : 89,83 s contre 35,1, 59,6 et 119,9.
    struct.pack_into("<If", fiches, 0x20, 3, 89.83)
    struct.pack_into("<3f", fiches, 0x20 + 12, 35.1, 59.6, 119.9)
    return bytes(fiches)


def _partie() -> bytes:
    cartes = bytearray(30)
    cartes[0] = 0b1             # groupe 0, carte 0
    cartes[2 * 14] = 0b100000   # groupe 14, carte 5
    return (b"\xdf\xda\x5b\xe6" + b"\0" * 0x18
            + _entree(CARTES_POSSEDEES, 1, 15, 2, bytes(cartes))
            + _entree(CARTES_GAGNEES, 6, 1, 4, struct.pack("<I", 2))
            + _entree(RECORDS_BATTUS, 6, 1, 4, struct.pack("<I", 1))
            + _entree(MAISONS, 9, 4, 316, _maisons())
            + b"\0" * 24)


def test_cartes_compteurs_et_defis():
    cartes, gagnees, records, defis = accio_lecteurs.partie_qwc(_partie())
    assert cartes == [(0, 0), (14, 5)]
    assert (gagnees, records) == (2, 1)
    assert len(defis) == 24
    maison, rang, etat, temps, a_battre = defis[0]
    assert (maison, rang, etat) == (0, 0, 3)
    assert temps == pytest.approx(89.83) and a_battre == pytest.approx((35.1, 59.6, 119.9))
    assert {d[0] for d in defis} == {0, 1, 2, 3} and all(d[2] == 5 for d in defis[1:])


@pytest.mark.parametrize("donnees", [b"", b"\0" * 64, _partie()[:0x1C + 14]])
def test_un_fichier_qui_n_en_est_pas_une(donnees):
    with pytest.raises(ValueError):
        accio_lecteurs.partie_qwc(donnees)
