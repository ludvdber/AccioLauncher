"""Barre de progression persistante en bas de la fenêtre, visible pendant les téléchargements."""

import sys
import time

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (
    QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget,
)

from src.ui.composants import transparent
from src.core.config import ASSETS_DIR
from src.core.formatting import append_part_info, format_progress_line
from src.core.game_data import GameData
from src.core.game_manager import GameState
from src.core.i18n import tr
from src.ui.fonts import body_font, cinzel
from src.ui.theme import themed

# Étapes affichées par le stepper (clé interne → libellé tr())
_PHASES = ("controle", "download", "verify", "install", "finalize")
# Phases sans progression chiffrée → barre indéterminée le temps qu'elles durent.
_INDETERMINATE_PHASES = ("verify", "finalize")


_JAQUETTE_L, _JAQUETTE_H = 28, 40

class DownloadBar(QWidget):
    """Barre de progression visible globalement pendant un téléchargement/installation."""

    cancel_clicked = pyqtSignal()
    # « Annuler » pendant une préparation (Wine sous Linux, composants Windows
    # sous Windows) : ce n'est pas un téléchargement qu'on arrête.
    preparation_cancel_clicked = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("downloadBar")
        self.setFixedHeight(56)
        self.setStyleSheet(themed(
            "#downloadBar { background: rgba(10, 10, 20, 0.92); "
            "border-top: 1px solid rgba(214,167,44,0.3); }"
        ))
        self.hide()

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.setSpacing(14)

        self._cover = QLabel()
        # La jaquette tient dans les 40 px que laissent les marges de la barre (40 × 56 en débordait, audit du
        # 2026-12-12), au rapport 5:7 des jaquettes.
        self._cover.setFixedSize(_JAQUETTE_L, _JAQUETTE_H)
        transparent(self._cover)
        self._cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._cover)

        text_box = QVBoxLayout()
        text_box.setSpacing(2)
        text_box.setContentsMargins(0, 0, 0, 0)
        self._title = QLabel("")
        # PlainText : ce texte vient du CATALOGUE, qui se met à jour à
        # distance. En `AutoText` (le défaut), Qt renifle le contenu et
        # bascule en rich text dès qu'il ressemble à du HTML — un
        # `<img src="http://…">` dans un nom de jeu déclenchait alors une
        # requête réseau à l'affichage de la fiche. Posé À LA CONSTRUCTION
        # pour qu'aucun `setText` ultérieur ne puisse l'oublier.
        self._title.setTextFormat(Qt.TextFormat.PlainText)
        self._title.setFont(cinzel(11, bold=True))
        self._title.setStyleSheet("color: #e0e0e0; background: transparent;")
        self._status = QLabel("")
        # PlainText aussi : sous Linux, la dernière ligne du journal de
        # winetricks ou d'umu s'y affiche pendant une préparation.
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setFont(body_font(10))
        self._status.setStyleSheet("color: #8a8aaa; background: transparent;")
        text_box.addWidget(self._title)
        text_box.addWidget(self._status)
        layout.addLayout(text_box, stretch=1)

        # Stepper « 1/4 · Téléchargement » → « 2/4 · Vérification » → « 3/4 · Installation »
        # → « 4/4 · Finalisation »
        self._phase_label = QLabel("")
        self._phase_label.setFont(body_font(10))
        self._phase_label.setStyleSheet(themed("color: #d6a72c; background: transparent;"))
        layout.addWidget(self._phase_label)

        self._progress = QProgressBar()
        self._progress.setFixedWidth(220)
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        self._progress.setTextVisible(False)
        self._progress.setStyleSheet(themed(
            "QProgressBar { background: rgba(255,255,255,0.08); border: none; border-radius: 3px; height: 8px; }"
            "QProgressBar::chunk { background: #d6a72c; border-radius: 3px; }"
        ))
        layout.addWidget(self._progress)

        self._btn_cancel = QPushButton(tr("Annuler"))
        self._btn_cancel.setObjectName("btnCancel")
        self._btn_cancel.setAccessibleName(tr("Annuler le téléchargement"))
        self._btn_cancel.setToolTip(tr("Annuler"))
        self._btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_cancel.clicked.connect(self._on_cancel)
        layout.addWidget(self._btn_cancel)

        self._game: GameData | None = None
        # Préparation (Wine, composants Windows) : la barre dit l'étape, le temps écoulé et la
        # dernière ligne de winetricks. Sans ça, plusieurs minutes passaient
        # sous un texte figé (Ludo, Bazzite, 2026-09-30 : « on ne voit pas
        # l'avancement, on ne sait pas où ça en est »).
        self._partie: tuple[int, int] | None = None   # « partie 2 sur 4 », gardée d'un relevé à l'autre
        self._preparation = False
        self._debut = 0.0
        self._etape = ""
        self._chrono = QTimer(self)
        self._chrono.setInterval(1000)
        self._chrono.timeout.connect(self._afficher_chrono)

    @property
    def en_preparation(self) -> bool:
        return self._preparation

    def _on_cancel(self) -> None:
        if self._preparation:
            self.preparation_cancel_clicked.emit()
        else:
            self.cancel_clicked.emit()

    def show_preparation(self, game: GameData) -> None:
        """Préparation pour ce jeu (Wine, ou composants Windows) : barre indéterminée et chronomètre."""
        self.show_for_game(game, GameState.INSTALLED)
        self._preparation = True
        self._debut = time.monotonic()
        self._progress.setRange(0, 0)
        if sys.platform == "win32":
            # Les composants de Microsoft (ACT-054), même barre que Wine.
            self._etape = tr("Composants Windows…")
            self._status.setText(tr("Téléchargement depuis Microsoft."))
            self._btn_cancel.setAccessibleName(tr("Annuler l'installation des composants"))
        else:
            self._etape = tr("Préparation de Wine…")
            self._status.setText(tr("Comptez quelques minutes la première fois."))
            self._btn_cancel.setAccessibleName(tr("Annuler la préparation de Wine"))
        self._btn_cancel.show()
        self._afficher_chrono()
        self._chrono.start()

    def set_preparation(self, etape: str, detail: str) -> None:
        if not self._preparation:
            return
        self._etape = etape
        if detail:
            self._status.setText(detail)
        self._afficher_chrono()

    def _afficher_chrono(self) -> None:
        ecoule = int(time.monotonic() - self._debut)
        self._phase_label.setText(f"{self._etape} · {ecoule // 60}:{ecoule % 60:02d}")

    @property
    def current_game(self) -> GameData | None:
        return self._game

    def show_for_game(self, game: GameData, state: GameState) -> None:
        """Affiche la barre pour un jeu en cours de téléchargement/installation."""
        self._game = game
        self._title.setText(game.name)
        cover_path = ASSETS_DIR / "covers" / game.cover_image
        cover = QPixmap(str(cover_path))
        if not cover.isNull():
            # Aux pixels de l'écran (net à 125 %) ; KeepAspectRatioByExpanding peut déborder : on garde le centre.
            dpr = self.devicePixelRatioF()
            larg, haut = round(_JAQUETTE_L * dpr), round(_JAQUETTE_H * dpr)
            scaled = cover.scaled(larg, haut, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                  Qt.TransformationMode.SmoothTransformation)
            image = scaled.copy((scaled.width() - larg) // 2, (scaled.height() - haut) // 2, larg, haut)
            image.setDevicePixelRatio(dpr)
            self._cover.setPixmap(image)
        else:
            self._cover.clear()
        self._set_state(state)
        self._progress.setValue(0)
        self.show()

    def _set_state(self, state: GameState) -> None:
        if state == GameState.DOWNLOADING:
            self._status.setText(tr("Téléchargement en cours…"))
            self._btn_cancel.show()
            self.set_phase("download")
        elif state == GameState.INSTALLING:
            self._status.setText(tr("Installation en cours…"))
            self._btn_cancel.hide()
            self.set_phase("install")

    def set_phase(self, phase: str) -> None:
        """Met à jour le stepper.

        La vérification (hash) et la finalisation (déblocage NTFS, copie des
        configs) n'ont pas de progression chiffrée → barre indéterminée, ce qui
        vaut infiniment mieux qu'une barre bloquée à 100 % sans explication.
        """
        if phase not in _PHASES:
            return
        self._phase = phase
        labels = {
            "controle": tr("Vérification des fichiers"),
            "download": tr("1/4 · Téléchargement"),
            "verify": tr("2/4 · Vérification"),
            "install": tr("3/4 · Installation"),
            "finalize": tr("4/4 · Finalisation"),
        }
        self._phase_label.setText(labels[phase])
        self._btn_cancel.setVisible(phase in ("controle", "download", "verify"))
        if phase in _INDETERMINATE_PHASES:
            self._progress.setRange(0, 0)
            self._status.setText(
                tr("Vérification de l'archive…") if phase == "verify"
                else tr("Finalisation de l'installation…")
            )
        elif self._progress.maximum() == 0:
            self._progress.setRange(0, 100)
            self._progress.setValue(0)

    def update_download_progress(self, downloaded: int, total: int,
                                  speed: float, eta_seconds: float) -> None:
        if total <= 0:
            return
        if self._progress.maximum() == 0:  # sortie du mode indéterminé (vérification)
            self._progress.setRange(0, 100)
        self._progress.setValue(downloaded * 100 // total)
        ligne = format_progress_line(downloaded, total, speed, eta_seconds)
        # La partie restait affichée une seule mise à jour, puis s'effaçait ; la fiche, elle,
        # la garde (audit UI f49).
        self._status.setText(append_part_info(ligne, *self._partie) if self._partie else ligne)

    def update_install_progress(self, pct: int) -> None:
        if self._progress.maximum() == 0:
            self._progress.setRange(0, 100)
        self._progress.setValue(pct)
        if self._phase == "controle":
            self._status.setText(tr("Comparaison à l'original… {} %").format(pct))
            return
        self._status.setText(tr("Installation… {} %").format(pct))
        self._btn_cancel.hide()

    def update_part_info(self, current: int, total: int) -> None:
        self._partie = (current, total) if total > 1 else None
        self._status.setText(append_part_info(self._status.text(), current, total))

    def hide_bar(self) -> None:
        self._chrono.stop()
        self._preparation = False
        self._partie = None
        self._phase = ""
        self._btn_cancel.setAccessibleName(tr("Annuler le téléchargement"))
        self._game = None
        self._title.setText("")
        self._status.setText("")
        self._phase_label.setText("")
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        self._cover.clear()
        self.hide()
