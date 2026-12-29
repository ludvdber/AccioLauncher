"""Un plantage de Qt se signale au démarrage suivant (`arret_brutal`, `crash_dialog.signaler_arret_brutal`)."""
import json
import subprocess
import sys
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
        "h [root] INFO: ===== A =====\nligne d'avant\nh [root] INFO: ===== B =====\nligne de maintenant\n",
        encoding="utf-8")
    vus = []

    class Faux:
        def exec(self):
            vus.append("ouvert")

    def construire(rapport, apres_coup=False):
        vus.extend([rapport, apres_coup])
        return Faux()

    monkeypatch.setattr(crash_dialog, "construire_dialogue", construire)
    crash_dialog.signaler_arret_brutal(arret_brutal.Arret("v9", datetime.now(), "la pile", "python.exe · Qt6Gui.dll"))
    rapport, apres_coup, ouvert = vus
    assert apres_coup and ouvert == "ouvert"
    assert rapport.startswith("v9") and "la pile" in rapport and "Qt6Gui.dll" in rapport
    assert "ligne d'avant" in rapport and "ligne de maintenant" not in rapport


def test_rien_a_redemarrer_apres_coup(qapp):
    from PyQt6.QtWidgets import QPushButton

    from src.core.i18n import tr
    from src.ui.crash_dialog import construire_dialogue
    dlg = construire_dialogue("rapport", apres_coup=True)
    libelles = {b.text() for b in dlg.findChildren(QPushButton)}
    assert tr("Copier le rapport") in libelles and tr("Redémarrer le launcher") not in libelles
    dlg.deleteLater()


def test_une_pile_repetee_se_replie(tmp_path):
    chemin = _entete(tmp_path)
    with chemin.open("a", encoding="utf-8") as f:
        f.write("stack overflow\n" + "  File a, line 487\n" * 100 + "  File b, line 3\n")
    arret = arret_brutal.precedent(chemin)
    assert arret is not None
    assert arret.trace.splitlines() == ["stack overflow", "  File a, line 487 (× 100)", "  File b, line 3"]
