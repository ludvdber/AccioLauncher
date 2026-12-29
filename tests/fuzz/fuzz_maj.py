"""Fuzzing de la réponse de GitHub (releases, assets, empreintes) et des versions.

La réponse est du JSON distant ; les versions viennent du catalogue distant et des
étiquettes de release. Deux moitiés : du JSON quelconque pour `reponse_github` et `nouveautes_en_ligne`,
deux chaînes pour `versions`.
"""

import json
import sys

from _commun import connu

import atheris

with atheris.instrument_imports():
    from tests.fuzz import entrees


def test_un(data: bytes) -> None:
    fdp = atheris.FuzzedDataProvider(data)
    a = fdp.ConsumeUnicodeNoSurrogates(fdp.ConsumeIntInRange(0, 40))
    b = fdp.ConsumeUnicodeNoSurrogates(fdp.ConsumeIntInRange(0, 40))
    reste = fdp.ConsumeBytes(fdp.remaining_bytes())
    try:
        entrees.versions(a, b)
        try:
            brut = json.loads(reste.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            return
        entrees.reponse_github(brut)
        entrees.nouveautes_en_ligne(brut)
    except Exception as exc:
        if connu(exc):
            return
        raise


if __name__ == "__main__":
    atheris.Setup(sys.argv, test_un)
    atheris.Fuzz()
