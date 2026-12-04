"""Surveillance d'un processus de jeu lancé.

Gère deux modes :
1. Popen.poll() — tant que le process initial tourne.
2. Recherche par nom d'exe — si le jeu redémarre son propre process
   (ex: UE1 wizard → jeu — relance après chargement d'une save) : `tasklist`
   sous Windows, `/proc` sous Linux, où le jeu tourne sous Wine
   (`compat.processus_du_jeu`). Même grâce de 10 s des deux côtés — mais
   seulement pour un jeu qui se relance (`GameData.relance`) : pour les autres,
   la fin du processus EST la fin de la partie, et la grâce faisait attendre
   10 s devant un bureau vide (audit du 2026-10-07, P6-005). Un `tasklist`
   sans réponse (plus de 5 s sous charge) n'est PAS une fermeture : il faut
   trois sondages sans réponse d'affilée pour conclure.

Émet `game_exited(nom, code, durée)` quand le jeu est vraiment fermé, et
`battement()` régulièrement tant qu'il tourne (le launcher s'en sert pour
noter la partie en cours, cf. `src/core/stats.py`).

**La durée émise est celle qu'on a OBSERVÉE**, pas le temps écoulé jusqu'à la
détection : la fenêtre de grâce de 10 s était comptée comme du temps de jeu,
donc CHAQUE partie était surestimée de 10 à 12 s. Sur une session de quatre
minutes, c'est 5 %.
"""

import logging
import os
import subprocess
import sys
import time

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from src.core import compat
from src.core.win_utils import commande_systeme, processus_lance

log = logging.getLogger(__name__)

# Règle 6 : nommée à l'import et sous garde, la constante n'existe que sous Windows.
_SANS_FENETRE = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

_POLL_MS = 2000
_GRACE_S = 10.0  # délai avant de chercher l'exe par nom (le temps que UE1 redémarre)
# Un battement par minute : assez fin pour qu'une partie interrompue ne perde
# qu'une minute, assez rare pour que le fichier de reprise ne soit pas réécrit
# en boucle. 30 sondages de 2 s.
_BATTEMENTS_TOUS_LES = 30
# Délai de `tasklist`. Mesuré le 2026-11-01 pendant la suite de tests : 0,1 à
# 4,1 s, et une fois plus de 5 s. Un dépassement ne dit RIEN du jeu.
_TASKLIST_DELAI_S = 5
# Sondages sans réponse d'affilée avant de conclure à la fermeture : un jeu qui
# tourne répond à l'un des trois ; un `tasklist` cassé pour de bon ne retient la
# session que 6 s de plus.
_INCONNUS_MAX = 3


class ProcessMonitor(QObject):
    """Surveille la durée de vie du process d'un jeu lancé."""

    # (nom, code de sortie ou None, secondes réellement observées)
    game_exited = pyqtSignal(str, object, float)
    battement = pyqtSignal()       # le jeu tourne toujours

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._process: subprocess.Popen | None = None
        self._game_name: str = ""
        self._exe_name: str = ""
        self._grace_until: float = 0.0
        self._relance: bool = False
        self._code: int | None = None
        self._debut: float = 0.0
        self._vu_vivant: float = 0.0   # dernier instant où le jeu tournait VRAIMENT
        self._sondages: int = 0
        self._inconnus: int = 0        # sondages par nom sans réponse, d'affilée
        self._timer = QTimer(self)
        self._timer.setInterval(_POLL_MS)
        self._timer.timeout.connect(self._poll)

    @property
    def game_name(self) -> str:
        return self._game_name

    def start(self, process: subprocess.Popen, game_name: str, *, relance: bool) -> None:
        """Démarre la surveillance d'un nouveau process de jeu.

        `relance` : le jeu ré-exécute un autre processus à sa place (HP1, HP2) ;
        alors, et alors seulement, la mort du premier ouvre une grâce.
        """
        self._process = process
        self._relance = relance
        self._game_name = game_name
        self._exe_name = self._nom_de_l_exe(process.args)
        self._code = None
        self._debut = self._vu_vivant = time.monotonic()
        self._sondages = 0
        self._inconnus = 0
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        self._process = None
        self._game_name = ""
        self._exe_name = ""
        self._grace_until = 0.0
        self._sondages = 0
        self._inconnus = 0

    @staticmethod
    def _nom_de_l_exe(args) -> str:
        """Le nom de l'exe du JEU dans la commande lancée.

        Sous Windows, c'est le premier argument. Sous Linux, le premier est
        `umu-run` ou `wine`, et c'est l'exe Windows qui suit qu'il faut
        chercher — sinon le repli par nom surveillerait le lanceur, qui aura
        disparu quand UE1 relance le jeu.
        """
        if isinstance(args, (str, bytes)) or args is None:
            args = [args] if args else []
        # Antislash normalisé : un chemin Windows n'a pas de séparateur pour
        # `Path` sous Linux, et un chemin Unix n'en a pas d'autre sous Windows.
        noms = [os.fsdecode(a).replace("\\", "/").rsplit("/", 1)[-1] for a in args]
        exe = next((n for n in reversed(noms) if n.lower().endswith(".exe")),
                   noms[0] if noms else "")
        return exe.lower()

    @staticmethod
    def _is_exe_running(exe_name: str) -> bool | None:
        """Un processus avec ce nom d'exe tourne-t-il encore ?

        `None` : on ne sait pas (`tasklist` en échec, hors délai ou introuvable). Rendre
        `False` à la place terminait la session d'un jeu qui tournait.
        """
        if not exe_name:
            return False
        if sys.platform != "win32":
            # Sans lanceur, aucun jeu n'a pu partir sous Wine.
            if compat.lanceur() is None:
                return False
            return compat.processus_du_jeu(exe_name, compat.prefixe())
        try:
            return processus_lance(exe_name)
        except OSError as e:             # liste refusée : `tasklist`, comme avant
            log.debug("Liste des processus refusée (%s), repli sur tasklist", e)
        try:
            # Chemin système absolu, jamais « tasklist » seul (cf.
            # `commande_systeme`). Arguments en liste, sans shell ; le nom
            # vient d'un `executable` validé au parsing du catalogue.
            result = subprocess.run(  # nosec B603  # noqa: S603
                [commande_systeme("tasklist.exe"), "/FI", f"IMAGENAME eq {exe_name}", "/NH"],
                # Page OEM de la console, nommée : implicite, l'encodage change en 3.15 (UTF-8).
                capture_output=True, encoding="oem", errors="replace",
                timeout=_TASKLIST_DELAI_S, creationflags=_SANS_FENETRE,
            )
            if result.returncode != 0:
                log.warning("tasklist a échoué pour %s (code %s)", exe_name, result.returncode)
                return None
            return exe_name.lower() in result.stdout.lower()
        except (OSError, subprocess.TimeoutExpired) as e:
            log.warning("tasklist sans réponse pour %s : %s", exe_name, e)
            return None

    def _vivant(self) -> None:
        """Le jeu tourne : on note l'instant, et on bat une fois par minute."""
        self._vu_vivant = time.monotonic()
        self._sondages += 1
        if self._sondages % _BATTEMENTS_TOUS_LES == 0:
            self.battement.emit()

    def _poll(self) -> None:
        """Vérifie si le jeu tourne encore (toutes les 2s)."""
        if self._process is not None:
            ret = self._process.poll()
            if ret is None:
                self._vivant()
                return  # process initial vivant
            grace = _GRACE_S if self._relance else 0.0
            if self._relance:
                log.info("Process initial terminé (code %s), grâce de %ds…", ret, int(grace))
            else:
                log.info("Process initial terminé (code %s), ce jeu ne se relance pas", ret)
            # Le code de sortie était journalisé puis JETÉ. C'est pourtant la
            # seule trace d'un jeu qui refuse de démarrer — et ces huit jeux de
            # 2001-2011 sur Windows 11 échouent en silence, sortie 0 en une
            # demi-seconde, sans fenêtre ni entrée dans le journal Windows.
            self._code = ret
            self._process = None
            self._grace_until = time.monotonic() + grace
            if self._relance:
                return
            # Sans relance, pas de sondage de plus à attendre : on cherche tout
            # de suite le nom de l'exe (un lanceur qui passe la main), puis on conclut.

        tourne = self._is_exe_running(self._exe_name) if self._exe_name else False
        if tourne:
            self._inconnus = 0
            self._vivant()
            return  # le jeu tourne encore (process redémarré)
        if tourne is None:
            # Sans réponse : ni vivant (la durée ne s'allonge pas), ni fermé.
            self._inconnus += 1
            if self._inconnus < _INCONNUS_MAX:
                return
        else:
            self._inconnus = 0

        if time.monotonic() < self._grace_until:
            return  # grâce post-exit pour laisser le jeu redémarrer

        # Vraiment fermé. La durée s'arrête au dernier instant où on l'a vu
        # tourner, pas maintenant : la grâce n'est pas du temps de jeu.
        name, code = self._game_name, self._code
        duree = max(0.0, self._vu_vivant - self._debut)
        log.info("Jeu terminé : %s (code %s, %.0f s observées)", name, code, duree)
        self.stop()
        self.game_exited.emit(name, code, duree)
