"""Les boutons d'un dialogue : lisibles, et dans la langue choisie (Ludo, 2026-09-23).

① « Mettre à jour maintenant » sortait de son cadre : un `min-width: 70px` de feuille de style devient un
   `setMinimumWidth()`, qui REMPLACE le minimum calculé au lieu d'en prendre le maximum. 146 px accordés pour
   182 demandés, et `QMessageBox` se dimensionne sur ce minimum.

② « Yes » et « No » dans un launcher en français : ces libellés viennent des `qtbase_<langue>.qm` de Qt, que le
   build écarte. Les dialogues du launcher nomment donc leurs boutons."""

import ast
from pathlib import Path

import pytest

pytest.importorskip("pytestqt")

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import QMessageBox, QWidget  # noqa: E402

from src.ui.styles import MAIN_STYLE  # noqa: E402
from src.ui.theme import themed  # noqa: E402

SRC = Path(__file__).resolve().parents[1] / "src"

# Boutons dont le libellé est fourni par Qt, donc traduit hors de `src/data/i18n`.
_BOUTONS_DE_QT = {"Yes", "No", "Ok", "Cancel", "Abort", "Retry", "Ignore",
                  "Close", "Save", "Discard", "Apply", "Open"}
# Raccourcis `QMessageBox` qui posent eux-mêmes un bouton standard, et laissent
# en prime le texte en `AutoText` alors qu'il interpole souvent du catalogue.
_RACCOURCIS = {"question", "warning", "information", "critical", "about"}


def _chemin_attribut(noeud: ast.AST) -> str:
    """« QMessageBox.StandardButton.Yes » à partir du nœud AST, ou ''."""
    morceaux = []
    while isinstance(noeud, ast.Attribute):
        morceaux.append(noeud.attr)
        noeud = noeud.value
    if not isinstance(noeud, ast.Name):
        return ""
    morceaux.append(noeud.id)
    return ".".join(reversed(morceaux))


def _fichiers_python():
    return sorted(p for p in SRC.rglob("*.py") if "__pycache__" not in p.parts)


class TestAucunBoutonTraduitParQt:
    """L'AST et non le texte : les commentaires de ce dépôt CITENT ces noms
    pour expliquer pourquoi on ne les emploie plus, et un balayage littéral se
    ferait piéger par sa propre documentation."""

    def test_aucun_standardbutton_dans_src(self):
        fautes = []
        for chemin in _fichiers_python():
            arbre = ast.parse(chemin.read_text(encoding="utf-8"))
            for noeud in ast.walk(arbre):
                if not isinstance(noeud, ast.Attribute):
                    continue
                plein = _chemin_attribut(noeud)
                if (plein.startswith("QMessageBox.StandardButton.")
                        and plein.rsplit(".", 1)[1] in _BOUTONS_DE_QT):
                    fautes.append(f"{chemin.relative_to(SRC)}:{noeud.lineno} {plein}")
        assert not fautes, (
            "ces boutons sont traduits par les .qm de Qt, que le build écarte — "
            "ils sortiront en anglais : " + ", ".join(fautes))

    def test_aucun_raccourci_qmessagebox(self):
        """`QMessageBox.question(...)` pose un Yes/No de Qt et laisse le texte
        en AutoText. Passer par `_boite` (handlers) ou `utils.avertir`."""
        fautes = []
        for chemin in _fichiers_python():
            arbre = ast.parse(chemin.read_text(encoding="utf-8"))
            for noeud in ast.walk(arbre):
                if not isinstance(noeud, ast.Call):
                    continue
                plein = _chemin_attribut(noeud.func)
                if (plein.startswith("QMessageBox.")
                        and plein.split(".")[1] in _RACCOURCIS):
                    fautes.append(f"{chemin.relative_to(SRC)}:{noeud.lineno} {plein}")
        assert not fautes, (
            "raccourci QMessageBox à remplacer par _boite / avertir : "
            + ", ".join(fautes))


class TestLaFeuilleDeStyleNeBridePasLesBoutons:

    def test_pas_de_min_width_sur_les_boutons_de_dialogue(self):
        """Le `min-width` d'une feuille de style devient un minimum DUR qui
        écrase celui que Qt calcule d'après le texte."""
        regle = MAIN_STYLE.split("QMessageBox QPushButton")[1].split("}}")[0]
        assert "min-width" not in regle, (
            "un min-width ici rogne tout bouton dont le libellé dépasse cette "
            "largeur — le confort visuel se règle par le padding")


class TestAucunePoliceDansUnPseudoEtat:
    """Le bouton par défaut ne passe pas en GRAS par `QMessageBox QPushButton:default`.

    Qt dimensionne avec la police de la règle de base et n'applique le gras qu'au dessin : 144 px pour 154 px de
    texte. Mesurer avec `fontMetrics()` du widget (non gras) ne voit pas ce défaut."""

    def test_aucune_propriete_de_police_sous_un_pseudo_etat(self):
        import re

        # Les commentaires d'abord : ils CITENT des pseudo-états pour expliquer.
        style = re.sub(r"/\*.*?\*/", "", MAIN_STYLE, flags=re.DOTALL)
        fautes = []
        for selecteur, corps in re.findall(r"([^{}]+)\{\{?([^{}]*)\}", style):
            if ":" not in selecteur.split("::")[0]:
                continue
            if "QPushButton" in selecteur and re.search(r"\bfont(-[a-z]+)?\s*:", corps):
                fautes.append(" ".join(selecteur.split()))
        assert not fautes, (
            "police changée dans un pseudo-état : le bouton est dimensionné "
            "sans elle et son libellé sera rogné — " + ", ".join(fautes))


class TestUnBoutonNEstJamaisRogne:

    @staticmethod
    def _boite_avec(qtbot, libelle_long: str):
        hote = QWidget()
        hote.setStyleSheet(themed(MAIN_STYLE))
        qtbot.addWidget(hote)
        hote.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        hote.show()

        boite = QMessageBox(hote)
        qtbot.addWidget(boite)
        boite.setIcon(QMessageBox.Icon.NoIcon)
        boite.setTextFormat(Qt.TextFormat.PlainText)
        boite.setText("Accio Launcher v9.9.9 est disponible !")
        # Un texte COURT : c'est le cas piège. Une boîte large cache le défaut,
        # puisque les boutons y tiennent par accident.
        boite.setInformativeText("Courte explication.")
        long = boite.addButton(libelle_long, QMessageBox.ButtonRole.AcceptRole)
        court = boite.addButton("Plus tard", QMessageBox.ButtonRole.RejectRole)
        boite.setDefaultButton(long)
        boite.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        boite.show()
        qtbot.waitUntil(lambda: boite.isVisible(), timeout=3000)
        return boite, long, court

    def test_le_bouton_recoit_la_largeur_qu_il_demande(self, qtbot):
        boite, long, _ = self._boite_avec(qtbot, "Mettre à jour maintenant")
        assert long.width() >= long.sizeHint().width(), (
            f"bouton rogné de {long.sizeHint().width() - long.width()} px : "
            "son libellé sortira du cadre")

    def test_le_texte_tient_dans_le_bouton(self, qtbot):
        """La mesure qui compte pour l'utilisateur : le libellé est-il lisible
        en entier ? On compare à l'AVANCE du texte, pas au sizeHint."""
        libelle = "Mettre à jour maintenant"
        boite, long, _ = self._boite_avec(qtbot, libelle)
        assert long.width() >= long.fontMetrics().horizontalAdvance(libelle), (
            "le libellé déborde du bouton (il était coupé des deux côtés, "
            "le texte d'un QPushButton étant centré)")

    def test_la_boite_grandit_pour_ses_boutons(self, qtbot):
        """Le dialogue doit GRANDIR pour ses boutons, jamais les comprimer.

        Le libellé reste réaliste (« Déplacer et importer », le plus long des nôtres) : avec une chaîne absurde, on
        mesurerait le plafond de largeur que `QMessageBox` tire de l'écran."""
        boite, long, court = self._boite_avec(qtbot, "Déplacer et importer")
        assert long.width() >= long.sizeHint().width()
        assert boite.width() >= long.width() + court.width()
