"""Les archives d'EA des jeux 4 à 6 : lister, découper, extraire vers le cache.

Relevé pour la Médiathèque (atelier, `notes/HP4.md`, `HP5.md`,
`HP6.md`, section « Musique et cinématiques ») :

- **BIGF** (`movies.big`, `music.big`) : « BIGF », taille totale (petit-
  boutiste), nombre d'entrées et taille de l'en-tête (gros-boutistes), puis
  par entrée : début, taille (gros-boutistes) et nom terminé par un zéro.
- **Flux audio SCHl** : blocs « étiquette sur 4 octets + taille sur 4 octets
  (petit-boutiste) », de `SCHl` à `SCEl`. Une `.mus` de musique en met
  plusieurs bout à bout après 256 octets d'en-tête, parfois séparés par du
  remplissage : chaque flux est un morceau (ou une transition très courte).
  Un flux seul est un fichier `.asf` qu'FFmpeg lit (`adpcm_ea_r3`, HP4).

La lecture est en Rust (`accio_lecteurs`, dépôt public accio-lecteurs) ; ici, le cache et l'extraction.
L'archive n'est jamais écrite : on lit, et on recopie vers le cache. Aucune
fonction ne lève ; une archive illisible donne une liste vide.
"""

import logging
import os
import tempfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import accio_lecteurs

log = logging.getLogger(__name__)

_EN_TETE_MUS = 256


@dataclass(frozen=True, slots=True)
class Entree:
    nom: str          # chemin dans l'archive, « / » comme séparateur
    debut: int
    taille: int


def _lire_entrees(chemin: Path) -> tuple[Entree, ...]:
    """Les entrées qui tiennent dans l'archive."""
    taille_archive = chemin.stat().st_size
    return tuple(Entree(nom.replace("\\", "/"), debut, taille)
                 for nom, debut, taille in accio_lecteurs.entrees_big(chemin) or ()
                 if debut + taille <= taille_archive)


@lru_cache(maxsize=16)
def _entrees_en_cache(chemin: Path, _taille: int, _modifie: float) -> tuple[Entree, ...]:
    return _lire_entrees(chemin)


def lister(chemin: Path) -> tuple[Entree, ...]:
    """Les entrées d'une archive BIGF ; relu seulement si le fichier change."""
    try:
        st = chemin.stat()
        return _entrees_en_cache(chemin, st.st_size, st.st_mtime)
    except OSError as exc:
        log.debug("Archive EA illisible (%s) : %s", chemin, exc)
        return ()


def trouver(chemin: Path, nom: str) -> Entree | None:
    """L'entrée de ce nom, casse ignorée."""
    cherche = nom.lower()
    return next((e for e in lister(chemin) if e.nom.lower() == cherche), None)


def flux_schl(chemin: Path, entree: Entree, en_tete: int = _EN_TETE_MUS) -> list[tuple[int, int]]:
    """(début absolu, taille) de chaque flux SCHl…SCEl d'une entrée : un `.mus`
    (256 octets d'en-tête) ou, avec `en_tete=0`, une banque `_s.sdt` (HP5)."""
    try:
        return accio_lecteurs.flux_schl(chemin, entree.debut + en_tete, entree.debut + entree.taille)
    except OSError as exc:
        log.debug("Flux de %s illisibles : %s", entree.nom, exc)
        return []


def flux_a(chemin: Path, entree: Entree, decalage: int) -> tuple[int, int] | None:
    """(début absolu, taille) du flux SCHl qui commence à `decalage` dans
    l'entrée ; None sinon. Une banque de chapitre de HP6 en range 1 531 : on
    n'en lit qu'un.

    Dans ces banques, chaque son est précédé d'un en-tête « ADAT » (sa taille
    à +8, ses sous-titres « SUB3 » en UTF-16), puis de zéros jusqu'au SCHl :
    vu à 0x40 pour un en-tête de 0x10 octets.
    """
    if not 0 <= decalage < entree.taille:
        return None
    try:
        return accio_lecteurs.flux_schl_a(chemin, entree.debut + decalage, entree.debut + entree.taille)
    except OSError as exc:
        log.debug("Flux de %s illisible : %s", entree.nom, exc)
        return None


def lire(chemin: Path, entree: Entree, plafond: int = 1 << 20) -> bytes | None:
    """Le contenu d'une PETITE entrée (un index de banque) ; None au-delà du plafond."""
    if entree.taille > plafond:
        return None
    try:
        with chemin.open("rb") as f:
            f.seek(entree.debut)
            brut = f.read(entree.taille)
    except OSError as exc:
        log.debug("Lecture de %s impossible : %s", entree.nom, exc)
        return None
    return brut if len(brut) == entree.taille else None


def extraire(chemin: Path, debut: int, taille: int, cible: Path) -> Path | None:
    """Recopie [debut, debut + taille) de l'archive dans `cible` (écriture atomique).

    Une cible déjà là et de la bonne taille sert telle quelle : c'est une
    extraction précédente.
    """
    try:
        if cible.is_file() and cible.stat().st_size == taille:
            return cible
        cible.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=cible.parent, suffix=".accio-tmp")
        try:
            with os.fdopen(fd, "wb") as ecrit, chemin.open("rb") as lu:
                lu.seek(debut)
                reste = taille
                while reste > 0:
                    morceau = lu.read(min(reste, 1 << 20))
                    if not morceau:
                        raise OSError("archive plus courte que prévu")
                    ecrit.write(morceau)
                    reste -= len(morceau)
            os.replace(tmp, cible)
        except OSError:
            try:
                os.remove(tmp)               # notre propre fichier temporaire
            except OSError:
                pass
            raise
    except OSError as exc:
        log.warning("Extraction de %s échouée : %s", cible.name, exc)
        return None
    return cible
