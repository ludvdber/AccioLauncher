"""Zone de notification : ce qui rouvre la fenêtre, et ce qui ne doit pas.

Seul le DOUBLE-clic restaurait, alors que Steam, Discord ou Spotify rouvrent au premier clic (Ludo, 2026-08-30). On
appelle `_on_activated` avec chaque raison : un vrai clic supposerait une vraie zone de notification."""

import pytest

pytest.importorskip("pytestqt")

from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QSystemTrayIcon, QWidget

from src.ui.tray_manager import TrayManager

RAISON = QSystemTrayIcon.ActivationReason


@pytest.fixture
def tray(qtbot):
    """`yield` et non `return` : le parent doit rester VIVANT, sinon Qt détruit le `TrayManager` avec lui (mesuré)."""
    parent = QWidget()
    qtbot.addWidget(parent)
    yield TrayManager(QIcon(), parent)


class TestCeQuiRouvreLaFenetre:
    def test_le_clic_gauche_simple_restaure(self, tray, qtbot):
        """Le code d'avant n'écoutait que `DoubleClick`."""
        with qtbot.waitSignal(tray.restore_requested, timeout=500):
            tray._on_activated(RAISON.Trigger)

    def test_le_double_clic_restaure_toujours(self, tray, qtbot):
        """L'ancien geste reste permis."""
        with qtbot.waitSignal(tray.restore_requested, timeout=500):
            tray._on_activated(RAISON.DoubleClick)


class TestCeQuiNeDoitPasRouvrir:
    def test_le_clic_droit_ne_restaure_pas(self, tray, qtbot):
        """Qt sert déjà le clic droit par `setContextMenu` : la fenêtre surgirait EN MÊME TEMPS que le menu."""
        with qtbot.assertNotEmitted(tray.restore_requested):
            tray._on_activated(RAISON.Context)

    def test_le_clic_milieu_ne_restaure_pas(self, tray, qtbot):
        """Aucun sens établi dans une zone de notification."""
        with qtbot.assertNotEmitted(tray.restore_requested):
            tray._on_activated(RAISON.MiddleClick)

    def test_un_survol_ne_restaure_pas(self, tray, qtbot):
        """`Unknown` couvre le survol sur certaines plateformes."""
        with qtbot.assertNotEmitted(tray.restore_requested):
            tray._on_activated(RAISON.Unknown)
