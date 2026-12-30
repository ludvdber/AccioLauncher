"""Le launcher tué net : ce que la session précédente en a laissé.

`crash_dialog.install_excepthook` ne voit que les exceptions Python. Un plantage dans Qt (pile débordée, accès
interdit, abandon C++) ferme la fenêtre sans un mot : c'est arrivé à la fin d'un import.

Un fichier est ouvert au démarrage et effacé à toute sortie voulue (`main._sortir`). Sa première ligne dit quel
processus tournait ; `faulthandler` écrit dessous la pile Python au moment du plantage. Le trouver au démarrage suivant
ne suffit pas : une coupure de courant ou une fermeture de session le laisse aussi. Il faut la pile, ou l'événement
que Windows a noté pour ce processus (un abandon C++ échappe à `faulthandler`).

`surveiller_les_fils` s'occupe du reste de ce que l'excepthook ne voit pas : une exception dans un fil Python, ou dans
un destructeur. Elles partaient sur la sortie d'erreur, que l'exe n'a pas.
"""

import faulthandler
import json
import logging
import os
import sys
import threading
from dataclasses import dataclass
from datetime import datetime
from itertools import groupby
from pathlib import Path
from typing import TextIO

from src.core import diagnostic_plantage, json_garde
from src.core.config import LOG_DIR
from src.core.diagnostic import identite
from src.core.formatting import date_locale

log = logging.getLogger(__name__)

FICHIER = "session_en_cours.txt"
_TAILLE_MAX = 512 * 1024         # une pile par fil, cent lignes au plus chacune
_flux: TextIO | None = None


@dataclass(frozen=True)
class Arret:
    """Ce qu'on sait du plantage de la session précédente."""
    identite: str        # version du launcher et système, au moment du plantage
    debut: datetime
    trace: str           # la pile Python ; vide si `faulthandler` n'a rien vu
    windows: str         # la ligne du journal de Windows ; vide sans événement
    quand: datetime | None = None    # l'instant du plantage, si `faulthandler` l'a noté
    pid: int = 0         # le processus qui a planté : retrouve sa session dans le journal


def _plier(trace: str) -> str:
    """Une pile débordée répète cent fois la même ligne : une seule, et son compte."""
    lignes = ((ligne, sum(1 for _ in suite)) for ligne, suite in groupby(trace.strip().splitlines()))
    return "\n".join(ligne if n == 1 else f"{ligne} (× {n})" for ligne, n in lignes)


def precedent(chemin: Path) -> Arret | None:
    """Le plantage de la session précédente ; None après une sortie voulue ou une simple coupure."""
    try:
        with open(chemin, encoding="utf-8", errors="replace") as f:
            entete, _, trace = f.read(_TAILLE_MAX).partition("\n")
        ecrit = date_locale(chemin.stat().st_mtime)
    except OSError:
        return None
    try:
        lu = json_garde.decoder(entete)
        pid, debut, version = int(lu["pid"]), datetime.fromisoformat(lu["debut"]), str(lu["identite"])
    except (ValueError, KeyError, TypeError):
        return None
    trace = _plier(trace)
    exe = Path(sys.executable).name
    p = diagnostic_plantage.plantage(exe, pid, None, debut)
    windows = diagnostic_plantage.detail(p, exe) if p.module else ""
    return Arret(version, debut, trace, windows, ecrit if trace else None, pid) if trace or windows else None


def ouvrir(dossier: Path = LOG_DIR) -> Arret | None:
    """Commence à surveiller cette session ; rend le plantage de la précédente, s'il y en a eu un."""
    global _flux
    chemin = dossier / FICHIER
    arret = precedent(chemin)
    if arret is not None:
        log.error("La session précédente a planté. %s\n%s", arret.windows, arret.trace)
    try:
        # Reste ouvert : `faulthandler` écrit dans ce descripteur au moment du plantage.
        flux = open(chemin, "w", encoding="utf-8")  # noqa: SIM115
        flux.write(json.dumps({"pid": os.getpid(), "debut": datetime.now().isoformat(),
                               "identite": identite()}) + "\n")
        flux.flush()
        # Tous les fils : quand la mémoire a été abîmée ailleurs, celui qui plante n'est qu'une victime (#132).
        faulthandler.enable(file=flux, all_threads=True)
    except OSError as exc:
        log.warning("Session non surveillée : %s", exc)
    else:
        _flux = flux
    return arret


def surveiller_les_fils() -> None:
    """Envoie au journal les exceptions que personne n'attrape hors du fil de l'interface."""
    def fil(args: threading.ExceptHookArgs) -> None:
        if args.exc_type is SystemExit:
            return
        nom = args.thread.name if args.thread is not None else "?"
        log.error("Exception non gérée dans le fil « %s »", nom,
                  exc_info=(args.exc_type, args.exc_value or args.exc_type(), args.exc_traceback))

    def destructeur(args: sys.UnraisableHookArgs) -> None:
        # Le TYPE de l'objet, jamais l'objet : il est en pleine destruction.
        log.error("Exception ignorée par Python (%s, %s)", args.err_msg or "destructeur", type(args.object).__name__,
                  exc_info=(args.exc_type, args.exc_value or args.exc_type(), args.exc_traceback))

    threading.excepthook = fil
    sys.unraisablehook = destructeur


def fermer() -> None:
    """Une sortie voulue : plus rien à signaler au prochain démarrage."""
    global _flux
    if _flux is None:
        return
    faulthandler.disable()
    chemin = Path(_flux.name)
    _flux.close()
    _flux = None
    try:
        chemin.unlink(missing_ok=True)
    except OSError as exc:
        log.warning("Fin de session non notée : %s", exc)
