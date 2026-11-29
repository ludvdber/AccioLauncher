"""Fuzzing des paquets de sauvegarde PARTAGÉS (fichier reçu d'un autre joueur).

`partage_sauvegardes.lire` est appelé par « Importer » (copies_dialog) sans
`try` : toute exception non prévue ouvre le rapport de plantage. Corpus de départ :
un vrai zip de partage (voir `amorces.py`).
"""

import sys

from _commun import connu

import atheris

with atheris.instrument_imports():
    from tests.fuzz import entrees


def test_un(data: bytes) -> None:
    try:
        entrees.paquet(data)
    except Exception as exc:
        if connu(exc):
            return
        raise


if __name__ == "__main__":
    atheris.Setup(sys.argv, test_un)
    atheris.Fuzz()
