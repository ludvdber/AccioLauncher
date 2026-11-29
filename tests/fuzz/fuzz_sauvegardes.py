"""Fuzzing des sauvegardes lues par le Folio (HP1 à HP7) et du compteur de morts.

Ces octets viennent du dossier de sauvegarde du JEU : abîmés par un plantage, un
disque plein, ou une sauvegarde d'une autre version. Le Folio doit n'en rien
afficher, jamais planter.
"""

import sys

from _commun import connu  # noqa: F401  (pose aussi sys.path et HOME)

import atheris

with atheris.instrument_imports():
    from tests.fuzz import entrees


def test_un(data: bytes) -> None:
    try:
        entrees.sauvegarde(data)
        entrees.compteur(data.decode("utf-8", errors="replace"))
    except Exception as exc:
        if connu(exc):
            return
        raise


if __name__ == "__main__":
    atheris.Setup(sys.argv, test_un)
    atheris.Fuzz()
