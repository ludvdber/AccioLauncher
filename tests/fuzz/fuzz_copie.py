"""Fuzzing de la copie d'un jeu apportée à l'import : image de disque, cabinet InstallShield, zip.

Corpus de départ : des contenants valides fabriqués (voir `amorces.py`).
"""

import sys

from _commun import connu

import atheris

with atheris.instrument_imports():
    from tests.fuzz import entrees


def test_un(data: bytes) -> None:
    try:
        entrees.copie(data)
    except Exception as exc:
        if connu(exc):
            return
        raise


if __name__ == "__main__":
    atheris.Setup(sys.argv, test_un)
    atheris.Fuzz()
