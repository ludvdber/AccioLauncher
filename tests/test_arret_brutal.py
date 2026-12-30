"""Un plantage de Qt se signale au démarrage suivant (`arret_brutal`, `crash_dialog.signaler_arret_brutal`)."""
import json
import logging
import os
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

import pytest

from src.core import arret_brutal, diagnostic_plantage

RACINE = Path(__file__).resolve().parents[1]
_SESSION = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from src.core import arret_brutal
arret_brutal.ouvrir(Path(sys.argv[2]))
{}
"""


@pytest.fixture(autouse=True)
def sans_journal_windows(monkeypatch):
    monkeypatch.setattr(diagnostic_plantage, "_evenements", lambda *_a: [])


def _session(dossier: Path, fin: str) -> int:
    return subprocess.run([sys.executable, "-c", _SESSION.format(fin), str(RACINE), str(dossier)],
                          capture_output=True, timeout=60).returncode


def test_un_plantage_natif_laisse_sa_pile(tmp_path):
    assert _session(tmp_path, "import faulthandler\nfaulthandler._sigsegv()") != 0
    arret = arret_brutal.precedent(tmp_path / arret_brutal.FICHIER)
    assert arret is not None and "most recent call first" in arret.trace


def test_une_sortie_voulue_ne_laisse_rien(tmp_path):
    assert _session(tmp_path, "arret_brutal.fermer()") == 0
    assert not (tmp_path / arret_brutal.FICHIER).exists()


def test_une_coupure_n_est_pas_un_plantage(tmp_path):
    _session(tmp_path, "import os\nos._exit(1)")
    assert (tmp_path / arret_brutal.FICHIER).exists()
    assert arret_brutal.precedent(tmp_path / arret_brutal.FICHIER) is None


def _entete(dossier: Path, pid: int = 4242) -> Path:
    chemin = dossier / arret_brutal.FICHIER
    chemin.write_text(json.dumps({"pid": pid, "debut": datetime.now().isoformat(), "identite": "v9"}) + "\n",
                      encoding="utf-8")
    return chemin


def test_un_abandon_note_par_windows_seul(tmp_path, monkeypatch):
    """`0xC0000409` échappe à `faulthandler` : Windows, lui, l'a noté pour ce processus."""
    evenement = {"AppName": Path(sys.executable).name, "ProcessId": hex(4242), "ExceptionCode": "c0000409",
                 "ModuleName": "Qt6Core.dll"}
    monkeypatch.setattr(diagnostic_plantage, "_evenements", lambda *_a: [evenement])
    arret = arret_brutal.precedent(_entete(tmp_path))
    assert arret is not None and arret.identite == "v9"
    assert "Qt6Core.dll" in arret.windows and "0xc0000409" in arret.windows
    assert arret_brutal.precedent(_entete(tmp_path, pid=1)) is None, "le plantage d'un autre processus"


@pytest.mark.parametrize("contenu", ["", "abc\nxyz", "{}\ntrace", "[1]\ntrace"])
def test_un_fichier_abime_ne_dit_rien(tmp_path, contenu):
    chemin = tmp_path / arret_brutal.FICHIER
    chemin.write_text(contenu, encoding="utf-8")
    assert arret_brutal.precedent(chemin) is None


def test_le_rapport_montre_au_demarrage(qapp, monkeypatch, tmp_path):
    from src.ui import crash_dialog
    monkeypatch.setattr("src.core.config.LOG_DIR", tmp_path)
    (tmp_path / "accio_launcher.log").write_text(
        "h [root] INFO: ===== v9 · processus 70 =====\nligne d'avant\n"
        "h [root] INFO: ===== v9 · processus 71 =====\nsecond lancement\nla fin de la session\n"
        f"h [root] INFO: ===== v10 · processus {os.getpid()} =====\nligne de maintenant\n", encoding="utf-8")
    vus = []

    class Faux:
        def exec(self):
            vus.append("ouvert")

    def construire(rapport, apres_coup=False, fichier=None):
        vus.extend([rapport, apres_coup])
        assert fichier.read_text(encoding="utf-8") == rapport
        return Faux()

    monkeypatch.setattr(crash_dialog, "construire_dialogue", construire)
    crash_dialog.signaler_arret_brutal(arret_brutal.Arret("v9", datetime.now(), "la pile", "python.exe · Qt6Gui.dll",
                                                          datetime(2026, 12, 30, 15, 12, 3), 70))
    rapport, apres_coup, ouvert = vus
    assert apres_coup and ouvert == "ouvert"
    assert rapport.startswith("v9") and "la pile" in rapport and "Qt6Gui.dll" in rapport
    assert "Plantage du 2026-12-30 à 15:12:03" in rapport
    assert "la fin de la session" in rapport, "un second lancement au milieu ne coupe pas la session"
    assert "ligne d'avant" in rapport and "ligne de maintenant" not in rapport


def test_rien_a_redemarrer_apres_coup(qapp):
    from PyQt6.QtWidgets import QPushButton

    from src.core.i18n import tr
    from src.ui.crash_dialog import construire_dialogue
    dlg = construire_dialogue("rapport", apres_coup=True)
    libelles = {b.text() for b in dlg.findChildren(QPushButton)}
    assert tr("Copier le rapport") in libelles and tr("Redémarrer le launcher") not in libelles
    dlg.deleteLater()


def test_une_erreur_dans_un_fil_va_au_journal(monkeypatch, caplog):
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    monkeypatch.setattr(sys, "unraisablehook", sys.unraisablehook)
    arret_brutal.surveiller_les_fils()

    def rater():
        raise ValueError("boum")
    with caplog.at_level(logging.ERROR):
        fil = threading.Thread(target=rater, name="mon-fil")
        fil.start()
        fil.join()

        class Rate:
            def __del__(self):
                raise KeyError("fin")
        Rate()
    assert "« mon-fil »" in caplog.text and "ValueError: boum" in caplog.text
    assert "KeyError: 'fin'" in caplog.text


def test_la_pile_de_chaque_fil(tmp_path):
    """Un tas abîmé se voit dans un fil qui n'y est pour rien (#132) : tous doivent être au rapport."""
    assert _session(tmp_path, "import faulthandler, threading, time\n"
                    "def l_autre(): time.sleep(30)\n"
                    "threading.Thread(target=l_autre, daemon=True).start()\ntime.sleep(0.3)\n"
                    "faulthandler._sigsegv()") != 0
    assert "l_autre" in arret_brutal.precedent(tmp_path / arret_brutal.FICHIER).trace


def test_une_pile_repetee_se_replie(tmp_path):
    chemin = _entete(tmp_path)
    with chemin.open("a", encoding="utf-8") as f:
        f.write("stack overflow\n" + "  File a, line 487\n" * 100 + "  File b, line 3\n")
    arret = arret_brutal.precedent(chemin)
    assert arret is not None
    assert arret.trace.splitlines() == ["stack overflow", "  File a, line 487 (× 100)", "  File b, line 3"]
