"""Les petites jaquettes du Relevé, de la Gazette et des pastilles des Collections, décodées une fois.

`precharger` les décode d'avance, sur un fil : à la première ouverture des Collections, elles prenaient 21 des 110 ms
du fil de l'interface.
"""

from collections.abc import Iterable
from functools import lru_cache

from PyQt6.QtGui import QImage, QImageReader, QPixmap

from src.core.config import ASSETS_DIR
from src.ui import bandeau_jeu

# La plus grande jaquette affichée fait 65 px de haut (`stats_releve`, ligne de 84 px) ; 2× : écrans à 200 %.
HAUTEUR_DECODEE = 130


@lru_cache(maxsize=16)
def decodee(nom_fichier: str) -> QImage | None:
    """Réduite par le DÉCODEUR, comme le carrousel : décoder une jaquette de 1024 px pour l'afficher à 42 coûterait
    l'ouverture de la page. Une QImage et non une QPixmap : elle se décode sur un fil et survit à l'application."""
    chemin = ASSETS_DIR / "covers" / nom_fichier
    if not chemin.exists():
        return None
    lecteur = QImageReader(str(chemin))
    source = lecteur.size()
    if source.isValid() and source.height() > 0:
        facteur = HAUTEUR_DECODEE / source.height()
        if facteur < 1.0:
            lecteur.setScaledSize(source * facteur)
    image = lecteur.read()
    return None if image.isNull() else image


def jaquette(nom_fichier: str) -> QPixmap | None:
    image = decodee(nom_fichier)
    return None if image is None else QPixmap.fromImage(image)


def precharger(noms: Iterable[str]) -> None:
    """Une tâche par jaquette : un bandeau demandé entre-temps n'attend que celle en cours."""
    for nom in noms:
        bandeau_jeu.en_fond(decodee, nom)
