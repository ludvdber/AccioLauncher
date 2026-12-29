"""Arrêt d'un `QThread` à la FERMETURE, le seul moment où l'on n'a plus le temps.

En cours de session, un thread qui ne rend pas la main se **gare**
(`GameOperations._zombies`, `UpdateDispatcher.shutdown_checker`) : on attend son
`finished` natif sans gêner personne.

À la fermeture, le laisser vivre n'est pas neutre : Qt DÉTRUIT le `QThread` avec son
parent, et détruire un thread qui tourne **abandonne le processus** (`0xC0000409`,
aucun message, `install_excepthook` ne le voit pas). Attendre ne suffit pas : le
`read` httpx est réglé à 120 s, et l'annulation n'est relue qu'entre deux morceaux.

D'où `terminate()`, déconseillé en général mais sans risque ici : le processus s'en va
aussitôt, et un `.part` tronqué est rattrapé par la reprise HTTP et le SHA-256.
"""

import logging

from PyQt6.QtCore import QThread

log = logging.getLogger(__name__)

# Temps laissé au thread pour s'arrêter de lui-même. Au-delà, il est bloqué sur
# un read réseau mort et n'a aucune raison de revenir avant le timeout de 120 s.
DELAI_GRACE_MS = 3000

# Temps laissé à `terminate()` pour aboutir. Court : l'appel est traité par
# l'ordonnanceur, pas par le code du thread.
DELAI_ARRET_MS = 2000


def arreter_a_la_fermeture(thread: QThread, nom: str) -> bool:
    """Arrête `thread` de façon BORNÉE. À n'appeler QUE depuis un `closeEvent`.

    L'appelant doit avoir demandé l'annulation (`cancel()`). True si le thread est
    réellement arrêté.
    """
    if not thread.isRunning():
        return True
    thread.requestInterruption()
    if thread.wait(DELAI_GRACE_MS):
        return True
    log.warning("%s encore actif à la fermeture — arrêt forcé", nom)
    thread.terminate()
    if not thread.wait(DELAI_ARRET_MS):
        log.error("%s n'a pas répondu à terminate() — fermeture à risque", nom)
        return False
    return True


# Temps laissé à un thread pour finir son `run()` APRÈS son signal de fin nommé :
# des microsecondes en pratique, le plafond évite seulement de figer la fenêtre.
DELAI_FIN_MS = 5000


def liberer_apres_fin(thread: QThread) -> None:
    """Détruit `thread` depuis le slot de son PROPRE signal de fin nommé.

    Ces signaux partent de `run()` JUSTE AVANT son retour : quand le slot tourne, le
    thread peut être encore vivant. Le détruire alors (`deleteLater()`, ou la mort de
    son parent) abandonne le processus (« QThread: Destroyed while thread is still
    running »). On attend sa vraie fin ; à défaut, il n'est détruit qu'à son
    `finished` natif.
    """
    if thread.wait(DELAI_FIN_MS):
        thread.deleteLater()
    else:
        log.warning("%s encore actif après son signal de fin — libération différée",
                    type(thread).__name__)
        thread.finished.connect(thread.deleteLater)
