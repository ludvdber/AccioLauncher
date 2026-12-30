"""Tests pour src/ui/disk_scan_worker.py — scan disque en arrière-plan."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("pytestqt")

from src.ui.disk_scan_worker import DiskScanWorker  # noqa: E402

RACINE = Path(__file__).resolve().parents[1]


class TestDiskScanWorker:
    def test_result_emitted(self, qtbot, tmp_path):
        game_dir = tmp_path / "HPTest"
        game_dir.mkdir()
        (game_dir / "a.bin").write_bytes(b"x" * 1000)
        (game_dir / "b.bin").write_bytes(b"y" * 500)

        worker = DiskScanWorker([game_dir])
        with qtbot.waitSignal(worker.result, timeout=3000) as blocker:
            worker.start()
        worker.wait()

        count, total = blocker.args
        assert count == 1
        assert total == 1500

    def test_missing_path_skipped(self, qtbot, tmp_path):
        worker = DiskScanWorker([tmp_path / "inexistant"])
        with qtbot.waitSignal(worker.result, timeout=3000) as blocker:
            worker.start()
        worker.wait()

        count, total = blocker.args
        assert count == 1  # compté comme jeu, mais 0 octet
        assert total == 0


ESSAI = """
import sys, threading
from pathlib import Path
racine, dossier, affiches = sys.argv[1], Path(sys.argv[2]), sys.argv[3] == "oui"
sys.path.insert(0, racine)
from PyQt6.QtCore import QCoreApplication, QEvent
from PyQt6.QtWidgets import QApplication
app = QApplication([])
import src.core.config as config
config.CONFIG_FILE_PATH = dossier / "c.json"
from src.core.game_manager import GameManager
from src.ui import disk_scan_worker, settings_panel
libere, vrai = threading.Event(), disk_scan_worker.DiskScanWorker.run
disk_scan_worker.DiskScanWorker.run = lambda fil: (libere.wait(20), vrai(fil))[1]
cfg = config.Config(install_path=dossier / "g", cache_path=dossier / "g" / "c")
dlg = settings_panel.SettingsDialog(cfg, GameManager(cfg))
if affiches:
    dlg.show()
    threading.Timer(0.2, libere.set).start()
dlg.close()
dlg.deleteLater()
QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
libere.set()
while getattr(disk_scan_worker, "_en_marche", None):
    app.processEvents()
print("FINI", flush=True)
"""


@pytest.mark.parametrize("affiches", ["non", "oui"])
def test_des_parametres_detruits_pendant_la_mesure_n_arretent_pas_le_programme(tmp_path, affiches):
    """Dans un programme à part : le défaut le tuait net, sans exception ni pile."""
    essai = tmp_path / "essai.py"
    essai.write_text(ESSAI, encoding="utf-8")
    lu = subprocess.run([sys.executable, str(essai), str(RACINE), str(tmp_path), affiches],
                        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"}, capture_output=True, text=True,
                        encoding="utf-8", timeout=60, check=False)
    assert "FINI" in lu.stdout, (lu.returncode, lu.stderr[-800:])
