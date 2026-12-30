"""Écriture atomique d'un fichier texte : un temporaire voisin, puis `os.replace`.

Un arrêt au milieu (plantage, coupure, disque plein) laisse l'ancien fichier
entier ou le nouveau entier, jamais un JSON tronqué qui ferait perdre la config
ou l'historique de jeu. Le temporaire naît dans le MÊME dossier : entre deux
volumes, un renommage devient une copie et n'est plus atomique.

Le contenu est forcé sur le disque AVANT le remplacement : sinon une coupure de courant peut garder le
nouveau nom et perdre le contenu (un fichier vide ou plein de zéros). 4 ms sur un SSD, 40 sur un disque dur ;
`jetable` s'en passe, pour un cache qui se refait.
"""

import contextlib
import os
import stat
import sys
import tempfile
import time
from pathlib import Path
from typing import IO, Any


def _poser_sur_le_disque(f: IO[Any]) -> None:
    f.flush()
    with contextlib.suppress(OSError):           # un disque réseau peut refuser : l'écriture, elle, est faite
        os.fsync(f.fileno())


def ecrire_atomique(chemin: Path, texte: str, suffixe: str = ".tmp", *, jetable: bool = False) -> None:
    """Remplace `chemin` par `texte` (UTF-8) d'un seul coup.

    Un caractère que l'UTF-8 ne sait pas écrire (« \\ud800 » dans un JSON retouché) devient « ? » : il
    faisait échouer chaque enregistrement. Le dossier doit exister. Lève `OSError` si l'écriture échoue, et le
    temporaire ne reste pas derrière, même sur une interruption.
    """
    fd, tmp = tempfile.mkstemp(dir=chemin.parent, suffix=suffixe)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="replace") as f:
            f.write(texte)
            if not jetable:
                _poser_sur_le_disque(f)
        os.replace(tmp, chemin)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


# Attentes entre deux essais de remplacement : une synchronisation ou un antivirus ne tient un fichier qu'un instant.
_ATTENTES_S = (0.05, 0.1, 0.2)


def _remplacer(tmp: str, chemin: Path) -> None:
    """`os.replace`, sans s'arrêter à ce qui bloque un fichier sous Windows.

    Le `User.ini` d'un joueur, dans un Documents synchronisé, refusait chaque
    lancement (WinError 5) : Windows répond ainsi pour un fichier
    en lecture seule comme pour un fichier qu'un autre programme tient ouvert.
    La lecture seule est levée le temps du remplacement, puis remise ; un
    fichier tenu est réessayé. Lève la dernière `PermissionError` sinon.
    """
    if sys.platform != "win32":
        os.replace(tmp, chemin)
        return
    protege = chemin.exists() and not chemin.stat().st_mode & stat.S_IWRITE
    try:
        if protege:
            os.chmod(chemin, stat.S_IWRITE)
        for attente in _ATTENTES_S:
            try:
                os.replace(tmp, chemin)
                return
            except PermissionError:
                time.sleep(attente)
        os.replace(tmp, chemin)
    finally:
        if protege:
            with contextlib.suppress(OSError):
                os.chmod(chemin, stat.S_IREAD)


def ecrire_octets_atomique(chemin: Path, octets: bytes, suffixe: str = ".tmp", *, jetable: bool = False) -> None:
    """Comme `ecrire_atomique`, pour des octets (un exécutable, `memoire_4go`).

    Fichiers du JEU (exe, INI) : on garde leurs droits et leurs liens. `mkstemp`
    crée en 0600 et `os.replace` mettrait ces droits à la place de ceux d'origine
    (exe 0755) ; sur un lien symbolique, il remplacerait le LIEN par un fichier.
    `ecrire_atomique` (config, statistiques) garde son 0600 : c'est voulu.
    """
    chemin = Path(os.path.realpath(chemin))
    fd, tmp = tempfile.mkstemp(dir=chemin.parent, suffix=suffixe)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(octets)
            if not jetable:
                _poser_sur_le_disque(f)
        # Hors Windows seulement : là, `chmod` ne pose que la lecture seule, et
        # un temporaire en lecture seule ne s'effacerait plus après un échec.
        if sys.platform != "win32":
            with contextlib.suppress(OSError):   # fichier neuf : rien à reprendre
                os.chmod(tmp, stat.S_IMODE(os.stat(chemin).st_mode))
        _remplacer(tmp, chemin)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def mettre_de_cote(chemin: Path) -> Path | None:
    """Renomme un fichier illisible en `<nom>.<date>.corrompu`, sans écraser.

    Le nom était fixe (`.corrompu`) : une seconde corruption, des mois plus
    tard, détruisait la première copie, celle qui portait l'historique complet.
    Rend le nouveau chemin, ou None si le renommage a
    échoué (le fichier est peut-être verrouillé : ce n'est alors pas une
    corruption, voir `marquer_illisible`).
    """
    from datetime import datetime

    horodatage = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    cible = chemin.with_name(f"{chemin.stem}.{horodatage}.corrompu")
    n = 1
    while cible.exists():
        n += 1
        cible = chemin.with_name(f"{chemin.stem}.{horodatage}-{n}.corrompu")
    try:
        os.replace(chemin, cible)
    except OSError:
        return None
    return cible


# Fichiers qu'une lecture n'a pas pu OUVRIR (verrou d'un antivirus, d'une
# synchronisation) pendant cette session. Les repartir de vide puis les
# sauvegarder remplaçait la vraie config ou le vrai journal par des valeurs
# par défaut, définitivement. Une lecture réussie les
# retire.
_ILLISIBLES: set[Path] = set()


def marquer_illisible(chemin: Path, illisible: bool = True) -> None:
    if illisible:
        _ILLISIBLES.add(chemin)
    else:
        _ILLISIBLES.discard(chemin)


def ne_pas_ecraser(chemin: Path) -> bool:
    """Vrai si ce fichier n'a pas pu être lu : on n'écrit pas par-dessus."""
    return chemin in _ILLISIBLES
