"""`theme.encrer` : la couleur d'un texte sans feuille de style, et ce qu'elle ne doit pas casser."""

import re
from pathlib import Path

from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import QDialog, QLabel, QPushButton, QVBoxLayout

from src.ui.theme import encrer


def _couleur(libelle: QLabel) -> str:
    libelle.ensurePolished()
    return libelle.palette().color(QPalette.ColorGroup.Active, libelle.foregroundRole()).name()


def _page(qtbot) -> tuple[QDialog, list[QLabel]]:
    """Un texte posé dans la page, un autre sur un bouton."""
    page = QDialog()
    qtbot.addWidget(page)
    page.setStyleSheet("QPushButton { color: #00ff00; }")
    bouton = QPushButton()
    libelles = [QLabel("a"), QLabel("b")]
    for libelle in libelles:
        encrer(libelle, "#ff0000")
    QVBoxLayout(bouton).addWidget(libelles[1])
    pile = QVBoxLayout(page)
    pile.addWidget(libelles[0])
    pile.addWidget(bouton)
    return page, libelles


def test_a_la_construction_sans_feuille_de_style(qtbot):
    page, libelles = _page(qtbot)
    page.show()
    assert [_couleur(lbl) for lbl in libelles] == ["#ff0000"] * 2, "sur un bouton aussi"
    assert [lbl.styleSheet() for lbl in libelles] == ["", ""]


def test_grise_il_garde_sa_couleur(qtbot):
    page, libelles = _page(qtbot)
    page.setEnabled(False)
    assert libelles[0].palette().color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText).name() == "#ff0000"


def test_recolore_apres_l_affichage_il_garde_la_derniere(qtbot):
    """Qt rend la palette du premier affichage dès que la feuille d'un ancêtre change : l'étape courante de
    l'assistant redevenait grise au verdict du Choixpeau."""
    page, libelles = _page(qtbot)
    page.show()
    for libelle in libelles:
        encrer(libelle, "#0000ff")
    page.setStyleSheet("QPushButton { color: #00ffff; }")
    assert [_couleur(lbl) for lbl in libelles] == ["#0000ff"] * 2


def test_une_couleur_seule_ne_passe_plus_par_une_feuille():
    """Chaque feuille posée à la construction ralentit la page entière. Les panneaux dont la feuille vise `QLabel`
    gardent les leurs : elle l'emporterait sur la palette."""
    gardes = {"theme.py", "aide_antivirus.py", "alert_banner.py", "info_panel.py", "stats_releve.py", "stats_widgets.py"}
    seule = re.compile(r'\.setStyleSheet\((?:themed\()?f?"color: [^;"]+;(?: background: transparent;)?(?: border: none;)?"')
    fautifs = [f"{f.name}:{n}" for f in Path("src/ui").glob("*.py") if f.name not in gardes
               for n, ligne in enumerate(f.read_text(encoding="utf-8").splitlines(), 1) if seule.search(ligne)]
    assert fautifs == []
