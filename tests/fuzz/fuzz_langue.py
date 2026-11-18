"""Fuzzing des fichiers de langue (`_Launcher/i18n/<code>.json`, déposés par le joueur
ou venus d'une contribution) : jamais un plantage au démarrage."""

import sys

from _commun import connu

import atheris

with atheris.instrument_imports():
    from tests.fuzz import entrees


def test_un(data: bytes) -> None:
    try:
        entrees.pack_de_langue(data)
    except Exception as exc:
        if connu(exc):
            return
        raise


if __name__ == "__main__":
    atheris.Setup(sys.argv, test_un)
    atheris.Fuzz()
