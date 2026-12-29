"""Ticker partagé ~30 FPS pour toutes les animations décoratives.

Un seul QTimer au lieu d'un par widget. `pause()` / `resume()` globaux pilotés par
MainWindow (tray, perte de focus). Sans abonné, l'horloge se tait d'elle-même et
repart au premier qui se branche : rien ne réveille le launcher derrière une page.

Les abonnés se connectent/déconnectent du signal `tick` dans leurs
showEvent/hideEvent (ou pause/resume) et gardent leur check `isVisible()`.
"""

from PyQt6 import sip
from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal

TICK_MS = 33  # ~30 FPS


class Ticker(QObject):
    """Horloge d'animation globale (singleton paresseux — créé après QApplication)."""

    tick = pyqtSignal()

    _instance: Ticker | None = None

    def __init__(self) -> None:
        super().__init__()
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._battre)
        self._en_pause = False
        self._timer.start()

    @classmethod
    def instance(cls) -> Ticker:
        # `sip.isdeleted` : à l'extinction, Qt détruit l'objet C++ mais l'enveloppe
        # Python survit ; y accéder lèverait RuntimeError.
        if cls._instance is None or sip.isdeleted(cls._instance):
            cls._instance = Ticker()
        return cls._instance

    @classmethod
    def detach(cls, slot) -> None:
        """Désabonne un slot sans jamais lever, même à l'extinction.

        À la fermeture, Qt détruit l'horloge AVANT que les widgets ne reçoivent
        leur `hideEvent` : sans cette garde, le désabonnement remontait au hook
        de crash, qui affichait un rapport à l'utilisateur en train de fermer.
        """
        courant = cls._instance
        if courant is None or sip.isdeleted(courant):
            return
        try:
            courant.tick.disconnect(slot)
        except (RuntimeError, TypeError):
            pass

    def _battre(self) -> None:
        if self.receivers(self.tick) == 0:
            self._timer.stop()   # repart au prochain abonné (`connectNotify`)
            return
        self.tick.emit()

    def connectNotify(self, signal) -> None:  # noqa: N802 (Qt)
        super().connectNotify(signal)
        if not self._en_pause and not self._timer.isActive():
            self._timer.start()

    def pause(self) -> None:
        self._en_pause = True
        self._timer.stop()

    def resume(self) -> None:
        self._en_pause = False
        if not self._timer.isActive() and self.receivers(self.tick):
            self._timer.start()
