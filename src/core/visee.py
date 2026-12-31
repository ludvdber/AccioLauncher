"""Viser d'un clic (HP1 à HP3) : un premier appui vise, un second lance le sort (issue #67).

Dans ces trois jeux, on vise tant que le bouton est enfoncé et le sort part quand on le relâche.
Le moteur lit ce geste dans un alias de `User.ini`, `[Engine.Input]` : « Button bAltFire | AltFire »
(« bFire » pour HP3) tient la visée pendant l'appui, « Toggle bAltFire | AltFire » la garde jusqu'à
l'appui suivant. Une seule ligne change, donc toutes les touches et la manette suivent. Changer la
touche elle-même ne suffit pas dans HP1 et HP2 : relâcher l'alias y remet le bouton à zéro.

Le choix vit dans la config du launcher (`Config.visee_d_un_clic`) et s'écrit au LANCEMENT, comme le
rendu (`qualite_rendu`) : le jeu réécrit son ini en quittant. Jamais réglé, rien n'est écrit ; éteint
après avoir servi, la ligne d'origine revient. Elle revient aussi pendant une course (`mode_course`) : tout le
monde y vise de la même façon.
"""

from src.core import mode_course
from src.core.config import Config
from src.core.game_data import GameData
from src.core.pre_launch import ecrire_cles_ini

SECTION = "Engine.Input"
# jeu → (rang de l'alias dans la table du moteur, le même dans les trois ini livrés ; sa commande)
_ALIAS = {"hp1": (1, "AltFire"), "hp2": (1, "AltFire"), "hp3": (0, "Fire")}


def _fichier(game: GameData) -> str | None:
    """Le `User.ini` du joueur, tel que le catalogue le nomme déjà pour ses touches."""
    if game.id not in _ALIAS or game.pre_launch is None:
        return None
    return next((p.file for p in game.pre_launch.ini_patches
                 if p.section.casefold() == SECTION.casefold()), None)


def gere(game: GameData) -> bool:
    return _fichier(game) is not None


def appliquer(game: GameData, config: Config) -> bool:
    """Écrit le choix du joueur dans `User.ini`. True si quelque chose a été écrit."""
    fichier, oui = _fichier(game), config.visee_d_un_clic.get(game.id)
    if fichier is None or oui is None:
        return False
    rang, commande = _ALIAS[game.id]
    geste = "Toggle" if oui and not mode_course.en_cours(game.id) else "Button"
    ligne = f'(Command="{geste} b{commande} | {commande}",Alias={commande})'
    return ecrire_cles_ini(fichier, SECTION, {f"Aliases[{rang}]": ligne}, game, config)
