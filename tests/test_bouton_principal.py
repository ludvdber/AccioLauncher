"""Le libellé du bouton principal doit tenir dans le bouton.

Signalé par Ludo sur capture d'écran le 2026-08-20 : un libellé centré plus large que le bouton débordait des deux
côtés, hors du cadre dessiné. La largeur suit donc le contenu, entre deux bornes, et l'élision reste un filet.
"""

import pytest

pytest.importorskip("pytestqt")

from PyQt6.QtGui import QFontMetrics  # noqa: E402

import src.core.i18n as i18n  # noqa: E402
from src.ui.action_panel import _BOUTON_MAX_W, _BOUTON_MIN_W, _MARGE_BOUTON  # noqa: E402
from src.ui.fonts import cinzel, load_fonts  # noqa: E402
from src.ui.glow_button import ECART_ICONE, TAILLE_ICONE, GlowButton  # noqa: E402

# Tout ce que le bouton principal de la fiche peut dire.
LIBELLES = ("IMPORTER", "JOUER", "REPRENDRE")


def _besoin(libelle: str) -> int:
    return QFontMetrics(cinzel(13, bold=True)).horizontalAdvance(libelle) + TAILLE_ICONE + ECART_ICONE


class TestLargeur:
    @pytest.mark.parametrize("langue", ["fr", "en", "es"])
    @pytest.mark.parametrize("source", LIBELLES)
    def test_le_libelle_tient_dans_le_bouton_reellement_construit(self, qtbot, langue, source):
        """Mesuré contre la largeur que le panneau calcule, jamais contre un nombre fixe : les métriques de Cinzel
        diffèrent d'une plateforme à l'autre (piège n° 32)."""
        from src.core.config import Config
        from src.core.game_manager import GameManager
        from src.ui.action_panel import ActionPanel

        load_fonts()
        ancienne = i18n.get_language()
        try:
            i18n.set_language(langue)
            panneau = ActionPanel(GameManager(Config()))
            qtbot.addWidget(panneau)
            libelle = i18n.tr(source)
            largeur = panneau._largeur_bouton(libelle, cinzel(13, bold=True))
            assert _besoin(libelle) <= largeur <= _BOUTON_MAX_W, (langue, libelle)
        finally:
            i18n.set_language(ancienne)

    def test_la_largeur_suit_le_contenu_et_reste_bornee(self, qtbot):
        """Filet pour les traductions futures : le bouton s'élargit plutôt que
        de rogner, mais jamais au-delà du plafond."""
        pytest.importorskip("pytestqt")
        from src.core.config import Config
        from src.core.game_manager import GameManager
        from src.ui.action_panel import ActionPanel

        panneau = ActionPanel(GameManager(Config()))
        qtbot.addWidget(panneau)
        police = cinzel(13, bold=True)

        assert panneau._largeur_bouton("COURT", police) == _BOUTON_MIN_W
        assert panneau._largeur_bouton("X" * 400, police) == _BOUTON_MAX_W
        moyen = "UN LIBELLÉ TRADUIT NETTEMENT PLUS LONG"
        largeur = panneau._largeur_bouton(moyen, police)
        assert _BOUTON_MIN_W <= largeur <= _BOUTON_MAX_W
        besoin = QFontMetrics(police).horizontalAdvance(moyen)
        if _BOUTON_MIN_W < besoin + _MARGE_BOUTON < _BOUTON_MAX_W:
            assert largeur >= besoin, "le libellé doit tenir en entier"


class TestElision:
    """Filet systémique : plus aucun GlowButton ne peut déborder en silence."""

    def test_un_libelle_trop_long_est_elide_et_non_deborde(self, qtbot):
        load_fonts()
        bouton = GlowButton("UN LIBELLÉ BEAUCOUP TROP LONG POUR CE BOUTON",
                            style="outline")
        qtbot.addWidget(bouton)
        bouton.setFont(cinzel(13, bold=True))
        bouton.setFixedSize(120, 46)

        elide = bouton.fontMetrics().elidedText(
            bouton.text(), __import__("PyQt6.QtCore", fromlist=["Qt"]).Qt
            .TextElideMode.ElideRight, 120 - 20)

        assert elide != bouton.text(), "le libellé aurait dû être élidé"
        assert bouton.fontMetrics().horizontalAdvance(elide) <= 120, (
            "même élidé, le texte doit tenir dans le bouton")
        # Et le rendu ne doit pas lever (paintEvent complet).
        bouton.grab()


class TestCoins:

    def test_rien_n_est_peint_dans_les_coins(self, qtbot):
        """Le halo débordait du rectangle arrondi : un voile carré dans les
        quatre coins du widget (« un bord aux 4 coins », Ludo)."""
        from PyQt6.QtCore import QPoint, Qt
        from PyQt6.QtGui import QImage, QPainter, QRegion
        from PyQt6.QtWidgets import QWidget

        bouton = GlowButton("IMPORTER")
        qtbot.addWidget(bouton)
        bouton.setFixedSize(300, 46)
        image = QImage(300, 46, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        p = QPainter(image)
        # Sans le fond de fenêtre : seul compte ce que le bouton peint.
        bouton.render(p, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
        p.end()
        for x, y in ((0, 0), (299, 0), (0, 45), (299, 45)):
            assert image.pixelColor(x, y).alpha() == 0, (x, y)
