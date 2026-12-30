"""Effets animés du launcher : particules, zoom lent du fond, parallaxe, étoiles
du carrousel, rotation au repos des modèles 3D (audit UI f116).

Le joueur choisit dans Paramètres > Son et image : « Selon ce PC » (défaut),
« Oui » ou « Non ». Selon ce PC, ils se coupent d'office dans trois cas :

- Windows a éteint ses propres animations (Accessibilité > Effets visuels >
  Effets d'animation) : le joueur a déjà dit qu'il n'en veut pas ;
- aucune carte graphique n'a de pilote (seul l'adaptateur de base de
  Microsoft) : tout est alors dessiné par le processeur, 15 % d'un cœur au
  repos mesurés en rendu logiciel ;
- hors Windows, où le processeur dessine l'accueil, ce processeur est trop lent
  (`processeur_lent`, mesuré en 4 ms au démarrage).

Coupés, et l'accueil dessiné par le processeur, un changement de jeu se pose aussi
d'un coup, sans fondu.

Décidé UNE fois au démarrage (`decider`), comme le thème : changer le réglage
demande de redémarrer. Les widgets lisent `animes()`.
"""

import functools
import logging
import sys
import time

from src.core import diagnostic
from src.core.season import SANS_PARTICULES
from src.core.season import resolve as resoudre_saison

log = logging.getLogger(__name__)

MODES = ("auto", "oui", "non")

# SystemParametersInfo : « Effets d'animation » de Windows (winuser.h).
_SPI_GETCLIENTAREAANIMATION = 0x1042

# Agrandir un million de pixels en lissé : 1,3 ms sur un Ryzen 7 2700X, où une image complète de l'accueil en 1366 × 768
# en prend 8. À 4, elle prend 25 des 33 ms entre deux pas du Ticker : il ne reste rien pour répondre aux clics.
# Un processeur récent bridé à 1 GHz est à 5,3.
_LENT_MS_PAR_MILLION = 4.0
_MESURE_S = 0.002

_animes = True


def animations_windows() -> bool:
    """Windows anime-t-il ses propres fenêtres ? Vrai hors Windows, et si la lecture échoue."""
    if sys.platform != "win32":
        return True
    import ctypes
    valeur = ctypes.c_int(1)
    try:
        lu = ctypes.windll.user32.SystemParametersInfoW(
            _SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(valeur), 0)
    except (AttributeError, OSError):
        return True
    return not lu or bool(valeur.value)


@functools.cache
def sans_pilote() -> bool:
    """Aucune carte graphique n'a de pilote ? Lu une fois : le registre ne change pas en route."""
    return diagnostic.sans_pilote_graphique()


def _ms_par_million() -> float:
    """Le temps d'un agrandissement lissé d'un million de pixels. Deux mesures, la meilleure : un programme qui passe au
    mauvais moment ne coupe rien."""
    from PyQt6.QtCore import QRectF
    from PyQt6.QtGui import QImage, QPainter
    source = QImage(480, 270, QImage.Format.Format_RGB32)
    source.fill(0xFF203040)
    cible = QImage(512, 288, QImage.Format.Format_ARGB32_Premultiplied)
    essais = []
    for _ in range(2):
        debut, tours = time.perf_counter(), 0
        while (ecoule := time.perf_counter() - debut) < _MESURE_S:
            peintre = QPainter(cible)
            peintre.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            peintre.drawImage(QRectF(cible.rect()), source, QRectF(1.5, 1.5, 470.0, 264.0))
            peintre.end()
            tours += 1
        essais.append(ecoule * 1000 / tours / (cible.width() * cible.height() / 1e6))
    return min(essais)


@functools.cache
def processeur_lent() -> bool:
    """Hors Windows, le processeur dessine-t-il l'accueil trop lentement pour l'animer ? Mesuré une fois."""
    if sys.platform == "win32":
        return False                      # l'accueil passe par la carte graphique, ou `sans_pilote` a déjà répondu
    mesure = _ms_par_million()
    log.info("Dessin au processeur : %.1f ms par million de pixels", mesure)
    return mesure > _LENT_MS_PAR_MILLION


def choisir(mode: str, animations: bool, pilote_absent: bool, lent: bool) -> bool:
    """La règle, pure : « oui » et « non » forcent ; sinon les trois cas du module."""
    if mode == "oui":
        return True
    if mode == "non":
        return False
    return animations and not pilote_absent and not lent


def selon(mode: str) -> bool:
    """Ce que `mode` donnerait sur ce PC (les Paramètres : redémarrer changerait-il quelque chose ?)."""
    return choisir(mode, animations_windows(), sans_pilote(), mode not in ("oui", "non") and processeur_lent())


def decider(mode: str) -> bool:
    """Pose la décision pour toute la session et la rend."""
    global _animes
    _animes = selon(mode)
    return _animes


def saison_des_particules(valeur_config: str) -> str:
    """L'ambiance à semer : celle de l'Almanach, ou aucune particule quand les effets sont coupés."""
    return resoudre_saison(valeur_config) if _animes else SANS_PARTICULES


def animes() -> bool:
    """Les effets animés tournent-ils ? Vrai tant que rien n'a été décidé."""
    return _animes
