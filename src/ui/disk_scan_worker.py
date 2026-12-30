"""Worker QThread pour scanner la taille des jeux installés en arrière-plan."""

import os
from functools import partial
from pathlib import Path

from PyQt6.QtCore import QThread, QTimer, pyqtSignal

# Les fils en marche, tenus ici jusqu'à leur vraie fin : un `QThread` détruit pendant qu'il tourne arrête net le
# programme, sans pile Python. Enfant de sa fenêtre, il mourait avec elle dès qu'une fermeture évitait `done()` :
# des Paramètres jamais affichés, cinq plantages de la CI Windows en décembre 2026.
_en_marche: list[DiskScanWorker] = []


def _lacher(fil: DiskScanWorker) -> None:
    fil.wait()
    if fil in _en_marche:
        _en_marche.remove(fil)


class DiskScanWorker(QThread):
    """Calcule la taille totale d'une liste de dossiers de jeux.

    Reçoit un snapshot de chemins (préparé sur le thread principal) pour rester thread-safe.
    """
    # « qlonglong » et non `int` : côté Qt, un `int` fait 32 bits, et une
    # bibliothèque de jeux dépasse 4 Gio (13,04 Go arrivaient en 154,5 Mo).
    result = pyqtSignal(int, "qlonglong")  # (count, total_bytes)

    def __init__(self, game_paths: list[Path]) -> None:
        super().__init__()
        self._game_paths = game_paths
        self.finished.connect(self._fini)

    def start(self, priority: QThread.Priority = QThread.Priority.InheritPriority) -> None:
        _en_marche.append(self)
        super().start(priority)

    def _fini(self) -> None:
        # Au tour suivant : lâché ici, le fil serait détruit pendant son propre signal.
        QTimer.singleShot(0, partial(_lacher, self))

    def run(self) -> None:
        count = len(self._game_paths)
        total_bytes = 0
        # `os.scandir` et non `rglob` + `stat` : sous Windows, la taille vient avec
        # l'entrée de dossier (10 ms contre 150 pour 2 040 fichiers), et ce fil
        # tenait le verrou de Python pendant la construction des Paramètres.
        # Sans `exists()` d'avance : un dossier absent tombe dans l'OSError, et
        # l'interruption est lue avant chaque dossier.
        pile = [str(p) for p in self._game_paths]
        while pile:
            if self.isInterruptionRequested():
                return
            try:
                with os.scandir(pile.pop()) as entrees:
                    for entree in entrees:
                        # Interruption coopérative : permet à done() d'attendre
                        # la fin du thread sans risquer un wait() infini.
                        if self.isInterruptionRequested():
                            return
                        if entree.is_dir(follow_symlinks=False):
                            pile.append(entree.path)
                        elif entree.is_file(follow_symlinks=False):
                            total_bytes += entree.stat(follow_symlinks=False).st_size
            except OSError:
                pass
        self.result.emit(count, total_bytes)
