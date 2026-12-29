"""Bandes-annonces : où elles vivent sur le disque, ce qui manque, ce qui a vieilli.

Pas embarquées dans l'exécutable (les huit l'auraient mené au-delà de 500 Mo) :
publiées en assets de release, déclarées par le catalogue, téléchargées sur demande
par `src/ui/trailer_store.py`. Ici, ni widget ni réseau.
"""

import logging
import re
from collections.abc import Iterable
from pathlib import Path

from src.core.config import ASSETS_DIR, LAUNCHER_DATA_PATH
from src.core.catalogue_blocs import Trailer

log = logging.getLogger(__name__)

# Des données du LAUNCHER, à un chemin FIXE : sous `config.install_path`, elles
# seraient orphelines le jour où quelqu'un déplace ses jeux.
TRAILERS_DIR = LAUNCHER_DATA_PATH / "trailers"

# Ce que ce dossier a le droit de contenir. Sert de garde-fou au ménage : on ne
# supprime QUE ce qui répond à ce motif, jamais un fichier qu'on n'a pas écrit.
_MOTIF = re.compile(r"^(?P<id>[A-Za-z0-9][A-Za-z0-9._-]*)_video_v"
                    r"(?P<version>[A-Za-z0-9][A-Za-z0-9._-]*)\.mp4$")

# Le téléchargement écrit dans `<destination>.part` et ne renomme qu'après contrôle.
# Tant que le catalogue attend cette version, c'est une REPRISE possible ; dès qu'il
# en attend une autre, ou à la suppression, il doit partir (jusqu'à 267 Mo).
_MOTIF_PART = re.compile(_MOTIF.pattern[:-1] + r"\.part$")


def dossier() -> Path:
    """Dossier des bandes-annonces (pas créé ici — l'écriture s'en charge)."""
    return TRAILERS_DIR


def chemin_local(trailer: Trailer) -> Path:
    """Où CETTE version de CETTE bande-annonce doit se trouver."""
    return TRAILERS_DIR / trailer.filename


def present(trailer: Trailer) -> bool:
    """True si le fichier est là ET non vide (zéro octet : un téléchargement
    interrompu, une vidéo qui ne se lancerait jamais)."""
    chemin = chemin_local(trailer)
    try:
        return chemin.is_file() and chemin.stat().st_size > 0
    except OSError:
        return False


def manquantes(trailers: Iterable[Trailer]) -> list[Trailer]:
    """Celles qu'il faut encore télécharger, dans l'ordre du catalogue."""
    return [t for t in trailers if not present(t)]


def poids_a_telecharger(trailers: Iterable[Trailer]) -> int:
    """Mo à télécharger pour compléter la collection (0 si tout est là)."""
    return sum(t.size_mb for t in manquantes(trailers))


def chemin_a_jouer(game_id: str, trailers: Iterable[Trailer]) -> Path | None:
    """Vidéo à jouer pour ce jeu, ou None (fond fixe).

    1. la bande-annonce téléchargée, à la version que le catalogue attend ;
    2. `assets/videos/<id>_video.mp4` : pas livré, mais on peut y déposer la sienne.
    """
    for t in trailers:
        if t.game_id == game_id:
            chemin = chemin_local(t)
            if present(t):
                return chemin
            break
    legacy = ASSETS_DIR / "videos" / f"{game_id}_video.mp4"
    try:
        if legacy.is_file() and legacy.stat().st_size > 0:
            return legacy
    except OSError:
        pass
    return None


def _fichiers() -> list[Path]:
    """Bandes-annonces TERMINÉES du dossier."""
    return _lister(_MOTIF)


def _inacheves() -> list[Path]:
    """Téléchargements interrompus (`.part`) laissés dans le dossier."""
    return _lister(_MOTIF_PART)


def _lister(motif: re.Pattern[str]) -> list[Path]:
    try:
        return [f for f in TRAILERS_DIR.iterdir()
                if f.is_file() and motif.match(f.name)]
    except OSError:
        return []


def poids_disque() -> int:
    """Octets réellement occupés, téléchargements en cours (`.part`) COMPRIS."""
    total = 0
    for f in _fichiers() + _inacheves():
        try:
            total += f.stat().st_size
        except OSError:
            continue
    return total


def nombre_present(trailers: Iterable[Trailer]) -> int:
    """Combien de bandes-annonces du catalogue sont sur le disque."""
    return sum(1 for t in trailers if present(t))


def fichiers_perimes(trailers: Iterable[Trailer]) -> list[Path]:
    """Fichiers à supprimer : anciennes versions et jeux disparus du catalogue. Le nom
    étant versionné, l'ancienne resterait sinon pour toujours."""
    attendus = {t.filename for t in trailers}
    perimes = [f for f in _fichiers() if f.name not in attendus]
    # Pour un `.part`, c'est la version VISÉE qui décide : celle qu'on attend
    # encore est une reprise à préserver, pas un déchet à jeter.
    perimes += [f for f in _inacheves()
                if f.name.removesuffix(".part") not in attendus]
    return perimes


def supprimer(chemins: Iterable[Path]) -> tuple[int, int]:
    """Supprime les fichiers donnés. Retourne (supprimés, octets libérés)."""
    n, octets = 0, 0
    for f in chemins:
        try:
            taille = f.stat().st_size
            f.unlink()
        except OSError as exc:
            log.warning("Bande-annonce non supprimée (%s) : %s", f.name, exc)
            continue
        n += 1
        octets += taille
    return n, octets


def supprimer_tout() -> tuple[int, int]:
    """Vide le dossier des bandes-annonces. Retourne (supprimés, octets libérés).

    Ne touche QUE les fichiers répondant au motif. Les `.part` partent aussi : plus
    rien ne viendrait les reprendre.
    """
    resultat = supprimer(_fichiers() + _inacheves())
    try:
        # Le dossier ne part que s'il est réellement vide — voir ci-dessus.
        TRAILERS_DIR.rmdir()
    except OSError:
        pass
    return resultat
