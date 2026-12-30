"""Les fonds de l'accueil gardés DÉCODÉS sur le disque, pour un PC lent.

Décoder une illustration de 3840 pixels prend 72 ms sur un Ryzen 7 2700X, plus d'une demi-seconde sur un vieux cœur
à 1 GHz, à chaque lancement et pour chaque jeu. Le même fond écrit en PPM, sans compression ni perte, se relit en 8 ms.
En échange, 8 Mo par jeu sur le disque : seulement quand les effets animés sont coupés (`effets.animes`).
"""

import hashlib
import logging
import os
import threading
from pathlib import Path

from PyQt6.QtCore import QBuffer, QIODevice, QSize
from PyQt6.QtGui import QImage

from src.core import config
from src.core.ecriture_atomique import ecrire_octets_atomique

log = logging.getLogger(__name__)

# L'écriture attend que le démarrage soit passé : elle prendrait le disque et un cœur au pire moment.
_ATTENTE_S = 6.0
_verrou = threading.Lock()


def chemin(source: Path, taille: QSize) -> Path | None:
    """Où vit `source` décodée à `taille` ; None si elle est illisible. Son nom change avec elle."""
    try:
        infos = source.stat()
    except OSError:
        return None
    cle = f"{source}|{infos.st_mtime_ns}|{infos.st_size}|{taille.width()}x{taille.height()}"
    empreinte = hashlib.sha256(cle.encode("utf-8", "surrogatepass")).hexdigest()[:24]
    return config.CONFIG_FILE_PATH.parent / "cache" / "fonds" / f"{source.stem}-{empreinte}.ppm"


def lire(garde: Path, taille: QSize) -> QImage | None:
    """Le fond gardé, s'il est entier : un fichier coupé rendrait une image à moitié noire."""
    w, h = taille.width(), taille.height()
    entete = f"P6\n{w} {h}\n255\n".encode()
    try:
        with garde.open("rb") as f:
            if f.read(len(entete)) != entete or os.fstat(f.fileno()).st_size != len(entete) + 3 * w * h:
                return None
    except OSError:
        return None
    image = QImage(str(garde), "PPM")
    return image if image.size() == taille else None


def garder(garde: Path, image: QImage) -> None:
    """Écrit `image`, et retire celles que ce fond avait à une autre taille d'écran."""
    tampon = QBuffer()
    tampon.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(tampon, "PPM"):
        return
    source = garde.name.rpartition("-")[0]
    try:
        with _verrou:                          # aucun temporaire en cours : ceux qui restent sont d'un arrêt
            garde.parent.mkdir(parents=True, exist_ok=True)
            for ancien in (*garde.parent.glob(f"{source}-*.ppm"), *garde.parent.glob("*.tmp")):
                ancien.unlink(missing_ok=True)
            # Pas `jetable` : une coupure de courant laisserait un fichier entier par la taille, à moitié noir.
            ecrire_octets_atomique(garde, tampon.data().data())
    except OSError as exc:
        log.info("Fond décodé non gardé (%s) : il sera décodé au prochain lancement", exc)


def garder_plus_tard(garde: Path, image: QImage) -> None:
    minuterie = threading.Timer(_ATTENTE_S, garder, (garde, image))
    minuterie.daemon = True
    minuterie.start()
