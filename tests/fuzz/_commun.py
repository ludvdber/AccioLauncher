"""Ce que partagent les cibles Atheris de tests/fuzz/ (Linux, Python 3.14 comme fuzz.yml).

Lancer depuis la racine du dépôt :

    python tests/fuzz/fuzz_sauvegardes.py corpus/sauvegardes -max_total_time=1800

Les BUGS DÉJÀ PROUVÉS (un test `xfail(strict=True)` chacun dans
tests/test_fuzz_entrees.py) sont écartés par `connu()` : sans cela, le fuzzer
s'arrêterait sur le premier et ne chercherait plus les autres. Une fois un bug
corrigé, retirer sa ligne de `CONNUS` : le fuzzer le surveillera de nouveau.
"""

import logging
import os
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RACINE))
logging.disable(logging.CRITICAL)
# Le launcher ne doit rien écrire dans le vrai dossier personnel pendant le fuzzing.
os.environ.setdefault("HOME", "/tmp/accio-fuzz-home")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# (type d'exception, morceau du message) des bugs prouvés, NON corrigés. B1 à B9 le sont depuis le 2026-11-29 : le
# fuzzer les surveille de nouveau.
CONNUS: tuple[tuple[str, str], ...] = ()


def connu(exc: BaseException) -> bool:
    nom, texte = type(exc).__name__, str(exc)
    return any(nom == n and m in texte for n, m in CONNUS)
