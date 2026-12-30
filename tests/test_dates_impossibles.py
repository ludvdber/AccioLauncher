"""Un fichier à la date nulle de Windows (1er janvier 1601), qu'une archive ou un outil laisse parfois : la galerie, la
fiche, les copies et le partage des sauvegardes levaient OverflowError."""

import os
import re
from datetime import datetime
from pathlib import Path

import pytest

from src.core import captures, copies_sauvegardes, formatting, galerie, partage_sauvegardes

SRC = Path(__file__).resolve().parent.parent / "src"


@pytest.fixture
def de_1601(tmp_path):
    fichier = tmp_path / "Save0.usa"
    fichier.write_bytes(b"partie")
    # Un jour après la date nulle, sous Windows : il lit la date nulle elle-même comme « ne change pas ».
    os.utime(fichier, (-11_644_387_200, -11_644_387_200))
    if fichier.stat().st_mtime > -11_000_000_000:
        pytest.skip("ce système de fichiers ne garde pas une date si ancienne")
    return fichier


def test_une_date_ordinaire_ne_change_pas():
    assert formatting.date_locale(1_700_000_000) == datetime.fromtimestamp(1_700_000_000)


def test_la_galerie_et_les_captures(de_1601):
    assert galerie._quand(de_1601).year in (1601, 1970)
    assert captures._destination(de_1601.parent, de_1601, ".png").suffix == ".png"


def test_la_copie_d_une_sauvegarde(de_1601, tmp_path):
    cible, neuve = copies_sauvegardes._copier(de_1601, tmp_path / "copies", None)
    assert neuve and cible is not None and cible.is_file()


def test_chaque_date_de_fichier_passe_par_la_meme_porte():
    """`datetime.fromtimestamp` sur la date d'un fichier : `formatting.date_locale`, qui ne lève pas."""
    ailleurs = [f.relative_to(SRC).as_posix() for f in SRC.rglob("*.py")
                if re.search(r"datetime\.fromtimestamp\(", f.read_text(encoding="utf-8"))]
    # `sauvegardes._jour` rattrape lui-même l'erreur : une date impossible y vaut « pas de date ».
    assert sorted(ailleurs) == ["core/formatting.py", "core/sauvegardes.py"]


def test_le_partage_d_une_sauvegarde(de_1601, tmp_path):
    fichier = partage_sauvegardes.Fichier(de_1601.name, de_1601.read_bytes(), de_1601.stat().st_mtime)
    assert partage_sauvegardes._ecrire_zip("hp1", de_1601.name, [fichier], tmp_path / "partie.zip", "1")
