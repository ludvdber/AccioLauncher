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

# (type d'exception, morceau du message) des bugs prouvés, NON corrigés.
CONNUS: tuple[tuple[str, str], ...] = (
    # B1 : version « 1.² » ou de plus de 4300 chiffres (version_utils._parts).
    ("ValueError", "invalid literal for int()"),
    ("ValueError", "Exceeds the limit"),
    # B2 : zip de partage corrompu (partage_sauvegardes._lire_zip).
    ("error", "while decompressing"),
    ("EOFError", ""),
    ("LZMAError", ""),
    ("ZstdError", ""),
    # B9 : sauvegarde de HP3 aux structures en tableau (folio_hp3._champs, _niveaux).
    ("ValueError", "values to unpack"),
    # B3 : JSON très imbriqué (fichier de langue, manifeste de partage).
    ("RecursionError", ""),
)


def connu(exc: BaseException) -> bool:
    nom, texte = type(exc).__name__, str(exc)
    return any(nom == n and m in texte for n, m in CONNUS)
