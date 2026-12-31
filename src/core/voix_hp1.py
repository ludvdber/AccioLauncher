"""Les voix de HP1 avec tous leurs aigus.

Ses voix françaises et espagnoles sont enregistrées à 44 100 Hz, mais le jeu sort tout son son à 22 050 Hz : la
moitié haute se perd. Une clé de `HP.ini` suffit, la fréquence de sortie de son moteur sonore. Mesuré en jeu : les
voix y gagnent leurs vrais aigus, de 11 à 15 kHz ; les bruitages, enregistrés à 22 050 Hz pour la plupart,
sonnent un peu plus brillants, d'où un choix et non une valeur imposée.

Le choix vit dans la config du launcher (`Config.voix_claires`) et s'écrit au lancement. Jamais réglé, rien n'est
écrit ; éteint après avoir servi, la fréquence d'origine revient.
"""

from src.core.config import Config
from src.core.game_data import GameData
from src.core.pre_launch import ecrire_cles_ini

_INI = "%DOCUMENTS%\\Harry Potter\\HP.ini"
_SECTION, _CLE = "Galaxy.GalaxyAudioSubsystem", "OutputRate"
_ORIGINE, _CLAIR = "22050Hz", "44100Hz"


def gere(game: GameData) -> bool:
    return game.id == "hp1"


def appliquer(game: GameData, config: Config) -> bool:
    """Écrit le choix du joueur. True si c'est fait."""
    if not gere(game) or config.voix_claires is None:
        return False
    return ecrire_cles_ini(_INI, _SECTION, {_CLE: _CLAIR if config.voix_claires else _ORIGINE}, game, config)
