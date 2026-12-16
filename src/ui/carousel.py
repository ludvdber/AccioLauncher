"""Carrousel de jeux : bande horizontale avec étoiles scintillantes et transitions."""

import math
import random

from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, Qt, QTimer, pyqtSignal, QRectF
from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QRegion
from PyQt6.QtWidgets import QHBoxLayout, QWidget

from src.core import effets
from src.core.game_data import GameData
from src.core.game_manager import GameManager
from src.ui.carousel_item import CarouselItem, vignette_pour
from src.ui.theme import accent_qcolor
from src.ui.ticker import Ticker
from src.ui import carrousel_gpu, fond_gpu, theme


# Hauteur de la bande. Elle est la CONTRAINTE : la vignette s'y plie
# (`carousel_item.vignette_pour`), jamais l'inverse. 192 px donnent la jaquette
# de 125 px d'origine : à 149 px, elle est trop grosse (Ludo, 2026-11-09).
CAROUSEL_HEIGHT = 192
# Version compacte pour les fenêtres basses (< 780 px) : la fiche de jeu a
# alors plus besoin de ces pixels que le carrousel. Ce chiffre n'est PAS libre —
# essayé à 150, l'audit géométrie (vraies polices) a rendu 8 anomalies : la
# fiche de HP7 défilait de 18 à 20 px en espagnol à 980×660. Toute hausse ici
# se paie sur le panneau d'infos, et l'espagnol est la langue qui a le moins de
# marge.
CAROUSEL_HEIGHT_COMPACT = 130

SCALE_SELECTED = 1.1
SCALE_ADJACENT = 1.0
SCALE_FAR = 0.9

OPACITY_SELECTED = 1.0
OPACITY_ADJACENT = 0.65
# 0,45 écrasait toutes les jaquettes (valeur moyenne 0,19 à 0,30) : la couleur d'un jeu
# installé ne se distinguait plus du gris d'un absent (audit UI acc7, 2026-11-13).
OPACITY_FAR = 0.60


class Carousel(QWidget):
    """Bande horizontale de miniatures avec dégradé et étoiles."""

    game_selected = pyqtSignal(int)

    def __init__(self, games: list[GameData], manager: GameManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("carouselBar")
        self.setFixedHeight(CAROUSEL_HEIGHT)
        self._manager = manager
        self._items: list[CarouselItem] = []
        self._current_index = 0

        # ── Twinkling stars ──
        self._stars: list[tuple[float, float, float, int, bool, float]] = []
        self._star_phase = 0.0
        for _ in range(50):
            x = random.random()
            y = random.random()
            size = random.uniform(1.0, 2.2)
            max_alpha = random.randint(15, 55)
            is_gold = random.random() < 0.2
            phase = random.uniform(0, math.tau)
            self._stars.append((x, y, size, max_alpha, is_gold, phase))

        # Les étoiles sur la carte graphique quand le fond de l'accueil y est :
        # repeintes ici, elles recomposaient toute la fenêtre (`fond_gpu.EtoilesGPU`).
        self._gpu: fond_gpu.EtoilesGPU | None = None
        # Le double des vignettes vit dans la même scène que les étoiles
        # (`carrousel_gpu`) ; None = les vignettes se peignent elles-mêmes.
        self._jumeau: carrousel_gpu.CarrouselGPU | None = None
        self._jumeau_a_pousser = QTimer(self)
        self._jumeau_a_pousser.setSingleShot(True)
        self._jumeau_a_pousser.setInterval(0)
        self._jumeau_a_pousser.timeout.connect(self._pousser_jumeau)
        if fond_gpu.actif():
            self._poser_scene()

        # Ticker partagé à ~30 FPS, mais repaint des étoiles 1 tick sur 2 (~15 FPS)
        self._star_flip = False
        self._ticking = False
        self._cache_pause = False   # abonné au moment où une page le cache (`hideEvent`)
        self.resume()

        self._items_layout = QHBoxLayout(self)
        self._items_layout.setContentsMargins(24, 8, 24, 4)
        self._items_layout.setSpacing(14)
        self._items_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.set_games(games)

    def _poser_scene(self) -> None:
        """La scène la plus complète qui se charge ; rien si aucune (repli silencieux)."""
        if carrousel_gpu.actif():
            jumeau = carrousel_gpu.CarrouselGPU(self._stars, self)
            if jumeau.valide():
                jumeau.lower()
                self._gpu = self._jumeau = jumeau
                return
            jumeau.deleteLater()
        gpu = fond_gpu.EtoilesGPU(self._stars, self)
        if gpu.valide():
            gpu.lower()
            self._gpu = gpu
        else:
            gpu.deleteLater()

    def current_game_id(self) -> str | None:
        """Id du jeu actuellement surligné (None si la bande est vide)."""
        if 0 <= self._current_index < len(self._items):
            return self._items[self._current_index].game.id
        return None

    def set_games(self, games: list[GameData], selected_id: str | None = None) -> None:
        """Reconstruit la liste des items (appelé au reload du catalog).

        `selected_id` dit sur quel jeu poser la surbrillance ; à défaut on garde
        celui d'avant la reconstruction. Sans ça la bande repartait sur l'item 0
        pendant que la fiche, elle, gardait son jeu : au premier lancement suivi
        d'une mise à jour du catalogue, HP1 était surligné sous HP6 affiché.
        Et comme `select` sort tôt quand l'index ne change pas, cliquer sur HP1
        ne faisait alors plus rien — l'utilisateur était coincé.

        Aucun signal n'est émis, le contrat ne change pas : c'est à l'appelant
        de poser la fiche (voir `MainWindow._on_catalog_updated`).
        """
        vise = selected_id or self.current_game_id()

        for item in self._items:
            item.setParent(None)
            item.deleteLater()
        self._items.clear()
        if self._jumeau is not None:
            self._jumeau.oublier()

        for i, game in enumerate(games):
            item = CarouselItem(game, self._manager, self)
            if self._jumeau is not None:
                item.brancher_jumeau(self._jumeau_a_pousser.start, self._clic_en_glissement)
            item.clicked.connect(lambda idx=i: self.select(idx))
            self._items_layout.addWidget(item, alignment=Qt.AlignmentFlag.AlignBottom)
            self._items.append(item)

        # Le jeu visé peut avoir disparu du catalogue : repli sur le premier.
        self._current_index = next(
            (i for i, game in enumerate(games) if game.id == vise), 0)

        self._appliquer_taille_vignette()

        if self._items:
            self._items[self._current_index].selected = True
            self._update_depths()
            self.refresh_indicators()


    def _tick_stars(self) -> None:
        if not self.isVisible():
            return
        self._star_flip = not self._star_flip
        if self._star_flip:
            return  # 1 tick sur 2 → ~15 FPS visuel pour le scintillement
        self._star_phase += 0.04
        if self._gpu is not None:
            self._gpu.poser_phase(self._star_phase)
            return
        self.update(self._zone_des_etoiles())

    def _zone_des_etoiles(self) -> QRegion:
        """Les étoiles seules, jaquettes exclues : un `update()` de la bande
        repeignait aussi les huit jaquettes, 10 à 15 fois par seconde, pour des
        points de 1 à 2 px. Une étoile derrière une jaquette y reste fixe."""
        w, h = self.width(), self.height()
        zone = QRegion()
        for sx, sy, size, *_reste in self._stars:
            cote = int(size) + 3
            zone += QRect(int(sx * w) - cote // 2 - 1, int(sy * h) - cote // 2 - 1,
                          cote + 2, cote + 2)
        for item in self._items:
            if item.isVisible():
                zone -= QRegion(item.geometry())
        return zone

    def vignette_pour_debuter(self) -> CarouselItem | None:
        """La vignette de HP1 tant qu'aucun jeu n'est installé (visite guidée)."""
        if any(self._manager.is_installed(item.game.id) for item in self._items):
            return None
        return next((item for item in self._items if item.game.id == "hp1"), None)

    def zones_jaquettes(self) -> list[QRect]:
        """Les jaquettes visibles, en coordonnées de la fenêtre : les particules
        passent derrière (`ParticleOverlay.masquer`)."""
        if not self.isVisible():
            return []
        fenetre = self.window()
        return [QRect(item.mapTo(fenetre, QPoint(0, 0)), item.size())
                for item in self._items if item.isVisible()]

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._gpu is not None:
            self._gpu.setGeometry(self.rect())
        if self._jumeau is not None:
            self._jumeau_a_pousser.start()

    def _pousser_jumeau(self, animer: bool = False) -> None:
        """Le double reprend l'état des vrais widgets (`CarrouselGPU.synchroniser`)."""
        if self._jumeau is not None:
            self._items_layout.activate()
            self._jumeau.synchroniser(self._items, animer)

    def event(self, e: QEvent | None) -> bool:
        # Fenêtre passée sur un écran d'une autre échelle : le double reprend ses images.
        if e is not None and e.type() == QEvent.Type.DevicePixelRatioChange and self._jumeau is not None:
            self._jumeau_a_pousser.start()
        return super().event(e)

    def _clic_en_glissement(self, pos: QPointF) -> bool:
        """Pendant l'animation de la scène, le clic vise la vignette VUE sous lui.

        Les widgets sont déjà à leur place finale, l'image pas encore. Vrai si le
        clic est ainsi traité ; faux : le chemin ordinaire.
        """
        if self._jumeau is None or not self._jumeau.glisse():
            return False
        index = self._jumeau.vignette_vue_en(pos)
        if index is not None and index < len(self._items):
            self._items[index].clicked.emit()
        return True

    def mousePressEvent(self, event) -> None:
        # Une vignette se voit encore là où son widget n'est déjà plus.
        if event.button() != Qt.MouseButton.LeftButton or not self._clic_en_glissement(event.position()):
            super().mousePressEvent(event)

    def paintEvent(self, event) -> None:
        """Dégradé vertical + étoiles scintillantes."""
        if self._gpu is not None:
            return   # la scène les dessine
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = self.width(), self.height()

        # Fondu vers le bas, SANS trait de séparation. Un liseré blanc était
        # dessiné sur le bord haut : posé juste là où le dégradé est encore
        # transparent, il ressortait comme une couture nette dès que l'image de
        # fond était claire à cette hauteur (château d'Azkaban, par exemple).
        # Le dégradé sépare déjà les deux zones, en douceur.
        grad = QLinearGradient(0, 0, 0, h)
        grad.setColorAt(0, theme.bg_qcolor(0))
        grad.setColorAt(0.30, theme.bg_qcolor(120))
        grad.setColorAt(0.60, theme.bg_qcolor(205))
        grad.setColorAt(1.0, theme.bg_qcolor(242))
        p.fillRect(self.rect(), grad)

        p.setPen(Qt.PenStyle.NoPen)
        for sx, sy, size, max_a, is_gold, phase in self._stars:
            twinkle = 0.4 + 0.6 * (math.sin(self._star_phase + phase) * 0.5 + 0.5)
            alpha = int(max_a * twinkle)
            if is_gold:
                p.setBrush(accent_qcolor(alpha))
            else:
                p.setBrush(QColor(220, 220, 240, alpha))
            px = sx * w
            py = sy * h
            p.drawEllipse(QRectF(px - size * 0.5, py - size * 0.5, size, size))

        p.end()

    @property
    def current_index(self) -> int:
        return self._current_index

    def _update_depths(self) -> None:
        for i, item in enumerate(self._items):
            dist = abs(i - self._current_index)
            if dist == 0:
                item.set_depth(SCALE_SELECTED, OPACITY_SELECTED)
            elif dist == 1:
                item.set_depth(SCALE_ADJACENT, OPACITY_ADJACENT)
            else:
                item.set_depth(SCALE_FAR, OPACITY_FAR)
        # Les widgets sont déjà à leur place finale : le double y va en 400 ms.
        self._pousser_jumeau(animer=True)

    def select_id(self, game_id: str) -> None:
        """Aller au jeu `game_id` (la page d'import mène à celui que porte la copie) ; rien s'il est absent."""
        self.select(next((i for i, item in enumerate(self._items) if item.game.id == game_id), -1))

    def select(self, index: int) -> None:
        if index < 0 or index >= len(self._items):
            return
        if index == self._current_index:
            return
        self._items[self._current_index].selected = False
        self._current_index = index
        self._items[index].selected = True
        # L'utilisateur a vu le jeu → retirer le badge « NOUVEAU »
        game_id = self._items[index].game.id
        if self._manager.is_new(game_id):
            self._manager.mark_seen(game_id)
            self._items[index].refresh_state()
        self._update_depths()
        self.game_selected.emit(index)

    def select_next(self) -> None:
        if self._items:
            self.select((self._current_index + 1) % len(self._items))

    def select_prev(self) -> None:
        if self._items:
            self.select((self._current_index - 1) % len(self._items))

    def _appliquer_taille_vignette(self) -> None:
        """La bande est la contrainte : les vignettes suivent sa hauteur
        (`vignette_pour`), sinon la sélectionnée se faisait rogner."""
        marges = self._items_layout.contentsMargins()
        dispo = self.height() - marges.top() - marges.bottom()
        largeur, hauteur = vignette_pour(dispo, SCALE_SELECTED)
        for item in self._items:
            item.set_taille_vignette(largeur, hauteur)

    def set_compact(self, compact: bool) -> None:
        """Réduit la hauteur du carrousel quand la fenêtre manque de hauteur."""
        cible = CAROUSEL_HEIGHT_COMPACT if compact else CAROUSEL_HEIGHT
        if self.height() != cible:
            self.setFixedHeight(cible)
            # La bande a changé de hauteur : les vignettes doivent suivre, sinon
            # elles gardent la taille de l'ancienne et débordent.
            self._appliquer_taille_vignette()

    def pause(self) -> None:
        if self._ticking:
            Ticker.detach(self._tick_stars)
            self._ticking = False

    # Une page (Paramètres, Carnet…) cache le bandeau : ses étoiles calculaient encore leur
    # zone 15 fois par seconde, seul abonné de l'horloge (audit UI f126). Le contrat de
    # `ticker.py` : se brancher en se montrant, se débrancher en se cachant.
    def hideEvent(self, event) -> None:  # noqa: N802 (Qt)
        self._cache_pause = self._ticking
        self.pause()
        super().hideEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802 (Qt)
        super().showEvent(event)
        if self._cache_pause:
            self._cache_pause = False
            self.resume()

    def resume(self) -> None:
        # Effets coupés (`src/core/effets.py`) : les étoiles restent posées, sans scintiller.
        if not self._ticking and effets.animes():
            Ticker.instance().tick.connect(self._tick_stars)
            self._ticking = True

    def refresh_indicators(self) -> None:
        for item in self._items:
            item.refresh_state()
