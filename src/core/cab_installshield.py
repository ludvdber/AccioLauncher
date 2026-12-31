"""Les cabinets InstallShield (`data1.hdr`, `data1.cab`, `data2.cab`…) des CD de HP1 et HP2, sans lancer l'installeur.

Le format se lit en Rust (`accio_lecteurs.Cabinet`), décrit dans le dépôt public accio-lecteurs. Ici : l'ouverture des
fichiers, posés dans un dossier ou restés dans une image de disque. Un cabinet abîmé lève `ValueError`.
"""

from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO

import accio_lecteurs

# Un nom de fichier du jeu de cabinets (`data1.hdr`, `data2.cab`…) → son flux ouvert en lecture, ou None s'il manque.
# La casse du nom ne compte pas : les disques l'écrivent comme ils veulent.
Ouvreur = Callable[[str], BinaryIO | None]


def ouvreur_de_dossier(dossier: Path) -> Ouvreur:
    noms = {enfant.name.lower(): enfant for enfant in dossier.iterdir() if enfant.is_file()}

    def ouvrir(nom: str) -> BinaryIO | None:
        chemin = noms.get(nom.lower())
        return chemin.open("rb") if chemin is not None else None
    return ouvrir


def ouvrir(source: Path | Ouvreur) -> accio_lecteurs.Cabinet:
    """Le cabinet posé dans un dossier, ou dont l'appelant ouvre les fichiers."""
    ouvreur = ouvreur_de_dossier(source) if isinstance(source, Path) else source

    def lire(nom: str, position: int, octets: int) -> bytes | None:
        flux = ouvreur(nom)
        if flux is None:
            return None
        with flux:
            flux.seek(position)
            return flux.read(octets)
    return accio_lecteurs.Cabinet(lire)
