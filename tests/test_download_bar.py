"""Tests pour src/ui/download_bar.py — couvre les fixes hide_bar reset + cover scaling."""

import pytest

pytest.importorskip("pytestqt")

from src.core.game_data import GameData  # noqa: E402
from src.core.game_manager import GameState  # noqa: E402
from src.ui.download_bar import DownloadBar  # noqa: E402


_GAME = GameData.from_dict({
    "id": "hp1", "name": "Harry Potter 1", "year": 2001, "description": "d",
    "developer": "Dev", "executable": "HP1/hp.exe", "cover_image": "hp1_cover.jpg",
})


class TestDownloadBarLifecycle:
    def test_hidden_at_construction(self, qtbot):
        bar = DownloadBar()
        qtbot.addWidget(bar)
        assert not bar.isVisible()
        assert bar.current_game is None

    def test_le_statut_est_en_texte_brut(self, qtbot):
        """Sous Linux, la dernière ligne du journal de winetricks s'y affiche (audit du 2026-11-02)."""
        from PyQt6.QtCore import Qt
        bar = DownloadBar()
        qtbot.addWidget(bar)
        assert bar._status.textFormat() == Qt.TextFormat.PlainText

    def test_show_for_game_sets_state(self, qtbot):
        bar = DownloadBar()
        qtbot.addWidget(bar)
        bar.show_for_game(_GAME, GameState.DOWNLOADING)
        assert bar.current_game is _GAME
        assert bar._title.text() == "Harry Potter 1"
        assert bar._progress.value() == 0

    def test_la_jaquette_tient_dans_les_marges_de_la_barre(self, qtbot):
        """40 × 56 dans une barre de 56 px aux marges de 8 : la jaquette en débordait (audit du 2026-12-12)."""
        bar = DownloadBar()
        qtbot.addWidget(bar)
        bar.show_for_game(_GAME, GameState.DOWNLOADING)
        haut, bas = bar.layout().contentsMargins().top(), bar.layout().contentsMargins().bottom()
        assert bar._cover.height() <= bar.height() - haut - bas

    def test_les_deux_etapes(self, qtbot):
        bar = DownloadBar()
        qtbot.addWidget(bar)
        bar.show_for_game(_GAME, GameState.DOWNLOADING)
        assert bar._phase_label.text().startswith("1/2") and not bar._btn_cancel.isHidden()

        bar.set_phase("install")
        assert bar._phase_label.text().startswith("2/2")
        assert bar._btn_cancel.isHidden(), "une installation arrêtée laisserait un jeu à moitié posé"

        bar.set_phase("inconnu")  # ignoré sans crash
        assert bar._phase_label.text().startswith("2/2"), "phase inconnue = pas de changement"

        bar.hide_bar()
        assert bar._phase_label.text() == ""

    def test_hide_bar_resets_everything(self, qtbot):
        """Régression : hide_bar doit reset titre/status/progress sinon flash au prochain show."""
        bar = DownloadBar()
        qtbot.addWidget(bar)
        bar.show_for_game(_GAME, GameState.DOWNLOADING)
        bar.update_download_progress(50, 100, 1024 * 1024.0, 5.0)
        assert bar._progress.value() == 50
        assert bar._status.text() != ""

        bar.hide_bar()

        assert bar.current_game is None
        assert bar._progress.value() == 0
        assert bar._title.text() == ""
        assert bar._status.text() == ""

    def test_update_progress_sets_value(self, qtbot):
        bar = DownloadBar()
        qtbot.addWidget(bar)
        bar.show_for_game(_GAME, GameState.DOWNLOADING)
        bar.update_download_progress(75, 100, 0.0, -1.0)
        assert bar._progress.value() == 75

    def test_update_progress_ignores_zero_total(self, qtbot):
        bar = DownloadBar()
        qtbot.addWidget(bar)
        bar.show_for_game(_GAME, GameState.DOWNLOADING)
        bar.update_download_progress(0, 0, 0.0, -1.0)
        assert bar._progress.value() == 0

    def test_cancel_signal(self, qtbot):
        bar = DownloadBar()
        qtbot.addWidget(bar)
        with qtbot.waitSignal(bar.cancel_clicked, timeout=500):
            bar._btn_cancel.click()
