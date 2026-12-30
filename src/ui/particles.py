"""Particules magiques flottantes — le rendu de l'Almanach.

Ce module ne décide de RIEN : il reçoit un `season.Profil` (des nombres purs,
testables sans Qt) et sait le peindre. Les ambiances, leurs couleurs et leurs
dates vivent dans `season.py`.

Ici, seulement les QUATRE gestes de peinture et la mécanique de déplacement,
commune à tous.
Formes :
- `point` — le fond ordinaire, et la poudreuse derrière les autres formes ;
- `flocon` — six branches dessinées, qui tournoient (Noël) ;
- `enveloppe` — la lettre de Poudlard, cachet de cire à l'accent du THÈME,
  donc à la couleur de la maison de l'utilisateur (rentrée) ;
- `flamme` — une goutte inversée à cœur clair, posée dans un large halo : ce
  sont les bougies de la Grande Salle, et c'est le HALO qui fait la scène.
"""

import logging
import math
import random

from PyQt6.QtCore import Qt, QPointF, QRect, QRectF
from PyQt6.QtGui import (
    QColor, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient, QRegion,
)
from PyQt6.QtWidgets import QWidget

from src.ui.composants import transparent
from src.ui import theme
from src.core.season import Profil, profil as profil_de
from src.ui.ticker import TICK_MS, Ticker

log = logging.getLogger(__name__)

# Marge autour d'une particule dans sa zone sale : antialiasing + le déplacement
# d'un tick (< 1 px). Trop court, elle laisserait une traînée.
_MARGE_ZONE = 3


def _tirer(intervalle: tuple[float, float]) -> float:
    return random.uniform(*intervalle)


def _tirer_couleur(palette) -> tuple[int, int, int]:
    """Tire une couleur de la palette pondérée ; `None` = accent du thème.

    C'est ce repli qui garde les particules ordinaires à la couleur de la maison.
    """
    tirage = random.random()
    cumul = 0.0
    for couleur, part in palette:
        cumul += part
        if tirage <= cumul:
            return couleur if couleur is not None else theme.current().accent_rgb
    couleur = palette[-1][0] if palette else None
    return couleur if couleur is not None else theme.current().accent_rgb


class _Particle:
    __slots__ = (
        "x", "y", "size", "speed_y", "speed_x", "phase", "phase_speed",
        "base_opacity", "opacity_variation", "color_rgb", "has_glow",
        "glow_size", "shape", "sway", "flicker", "rotation", "rot_speed",
        "halo",
    )

    def __init__(self, width: int, height: int, profil: Profil) -> None:
        self.x = random.uniform(0, max(width, 1))
        self.y = random.uniform(0, max(height, 1))

        # La forme n'est portée que par une PART des particules, le reste fait le
        # fond : sans lui, une ambiance à forme paraît vide entre ses éléments.
        porte_la_forme = random.random() < profil.part_forme
        self.shape = profil.forme if porte_la_forme else "point"
        if porte_la_forme or profil.taille_fond is None:
            self.size = _tirer(profil.taille)
        else:
            self.size = _tirer(profil.taille_fond)

        self.speed_y = _tirer(profil.vitesse_y)
        self.speed_x = _tirer(profil.derive_x)
        self.sway = profil.oscillation
        self.phase = random.uniform(0, math.tau)
        self.phase_speed = profil.vitesse_phase
        self.rotation = random.uniform(0, 360) if porte_la_forme else 0.0
        self.rot_speed = _tirer(profil.vitesse_rotation) if porte_la_forme else 0.0
        self.flicker = _tirer(profil.scintillement)

        self.base_opacity = _tirer(profil.opacite)
        self.opacity_variation = _tirer(profil.variation)
        self.color_rgb = _tirer_couleur(profil.palette)

        self.has_glow = random.random() < profil.proba_halo
        self.glow_size = _tirer(profil.halo) if self.has_glow else 0.0
        self.halo: QPixmap | None = None     # peint au premier besoin (`_halo`)


class ParticleOverlay(QWidget):
    """Overlay transparent avec particules subtiles style prototype HTML."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        transparent(self)

        self._particles: list[_Particle] = []
        self._time = 0.0
        self._ticking = False
        self._en_marche = False              # `resume` et `pause` ; le Ticker n'est branché que s'il y a des particules
        self._season = "aucune"
        self._profil = profil_de("aucune")
        # Ce que les particules contournent (`masquer`) : rien par défaut.
        self._zones_masquees = lambda: []

        self.resume()

    def masquer(self, zones) -> None:
        """Les particules passent DERRIÈRE ces zones : ni peintes ni repeintes.

        `zones()` rend des QRect en coordonnées de la fenêtre, lues à chaque image
        (une jaquette grossit au survol). Une particule qui traversait une jaquette
        la faisait repeindre : environ 130 fois par seconde pour les huit.
        """
        self._zones_masquees = zones

    def _masque(self) -> QRegion:
        masque = QRegion()
        decalage = self.pos()     # enfant direct de la fenêtre
        for zone in self._zones_masquees():
            masque += zone.translated(-decalage)
        return masque

    def apply_season(self, season: str) -> None:
        """Change l'ambiance EN DIRECT : les particules sont re-semées au tick suivant."""
        if season == self._season:
            return
        self._season = season
        self._profil = profil_de(season)
        self._particles.clear()
        self._brancher()
        self.update()
        log.info("Particules saisonnières : %s", season)

    def _ensure_particles(self) -> None:
        w, h = self.width(), self.height()
        while len(self._particles) < self._profil.nombre:
            self._particles.append(_Particle(w, h, self._profil))

    @staticmethod
    def _zone(pt: _Particle) -> QRect:
        """Rectangle sale d'une particule : sa taille, son halo, et une marge.

        Les formes ÉTENDUES (enveloppe, flamme) débordent du rayon `size` :
        `_ETALEMENT` le rattrape.
        """
        rayon = max(pt.size * _ETALEMENT.get(pt.shape, 1.0),
                    pt.glow_size) + _MARGE_ZONE
        return QRect(int(pt.x - rayon), int(pt.y - rayon),
                     int(rayon * 2) + 1, int(rayon * 2) + 1)

    def _advance(self) -> None:
        if not self.isVisible():
            return
        self._ensure_particles()
        self._time += TICK_MS / 1000.0
        h = self.height()
        w = self.width()
        # Zone à repeindre, et non la fenêtre entière : cet overlay est TRANSLUCIDE,
        # un `update()` nu ferait repeindre tout ce qui est dessous trente fois par
        # seconde. Mesuré : −41 % de CPU, rendu identique.
        sale = QRegion()
        for pt in self._particles:
            sale += self._zone(pt)          # là où elle était
            # Dérive verticale : vers le haut ou vers le bas selon l'ambiance
            pt.y += pt.speed_y
            # Horizontale : léger glissement + oscillation
            pt.x += pt.speed_x + math.sin(pt.phase) * pt.sway
            pt.phase += pt.phase_speed
            pt.rotation += pt.rot_speed

            # Wrap : une ambiance peut MONTER (braises) ou DESCENDRE (flocons,
            # lettres, cendres), donc les deux bords sont gérés.
            if pt.y < -20:
                pt.y = h + 10
                pt.x = random.uniform(0, max(w, 1))
            elif pt.y > h + 20:
                pt.y = -10
                pt.x = random.uniform(0, max(w, 1))
            if pt.x < -20:
                pt.x = w + 10
            elif pt.x > w + 20:
                pt.x = -10
            sale += self._zone(pt)          # là où elle arrive
        self.update(sale - self._masque())

    @staticmethod
    def _halo(pt: _Particle, dpr: float) -> QPixmap:
        """Le halo d'une particule, peint UNE fois à pleine opacité ; chaque image
        le pose avec `setOpacity`. Un dégradé radial par halo et par image
        coûtait 1,5 ms pour 50 halos (30 images/s), contre 0,08 ms posés."""
        if pt.halo is None or pt.halo.devicePixelRatio() != dpr:
            gs = pt.glow_size
            cote = math.ceil(gs) * 2 + 2
            halo = QPixmap(math.ceil(cote * dpr), math.ceil(cote * dpr))
            halo.setDevicePixelRatio(dpr)
            halo.fill(Qt.GlobalColor.transparent)
            q = QPainter(halo)
            q.setRenderHint(QPainter.RenderHint.Antialiasing)
            r, g, b = pt.color_rgb
            centre = cote / 2
            grad = QRadialGradient(centre, centre, gs)
            grad.setColorAt(0, QColor(r, g, b, 255))
            grad.setColorAt(1, QColor(r, g, b, 0))
            q.setPen(Qt.PenStyle.NoPen)
            q.setBrush(grad)
            q.drawEllipse(QRectF(centre - gs, centre - gs, gs * 2, gs * 2))
            q.end()
            pt.halo = halo
        return pt.halo

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        # Le halo se pose au sous-pixel près, comme le dégradé qu'il remplace.
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        dpr = self.devicePixelRatioF()
        masque = self._masque()
        if not masque.isEmpty():
            # Aussi sur une repeinte complète (redimensionnement) : peinte une
            # fois sur une jaquette, une particule y resterait, jamais effacée.
            p.setClipRegion(QRegion(self.rect()) - masque)

        for pt in self._particles:
            # Opacité oscillante (scintillement rapide pour les braises).
            opacity = pt.base_opacity + math.sin(
                self._time * pt.flicker + pt.phase
            ) * pt.opacity_variation
            opacity = max(0.05, min(opacity, 0.55))
            alpha = int(opacity * 255)

            r, g, b = pt.color_rgb

            # ── Halo (peint derrière, plus large et plus transparent) ──
            if pt.has_glow:
                glow_alpha = max(int(alpha * 0.30), 3)
                halo = self._halo(pt, dpr)
                demi = halo.width() / dpr / 2
                p.setOpacity(glow_alpha / 255)
                p.drawPixmap(QPointF(pt.x - demi, pt.y - demi), halo)
                p.setOpacity(1.0)

            peintre = _FORMES.get(pt.shape)
            if peintre is not None:
                peintre(p, pt, QColor(r, g, b, alpha))
                continue

            # ── Point : le fond ordinaire ──
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(r, g, b, alpha))
            s = pt.size
            p.drawEllipse(QRectF(pt.x - s, pt.y - s, s * 2, s * 2))

        p.end()

    # ── Les quatre gestes de peinture ────────────────────────────────────

    @staticmethod
    def _paint_flake(p: QPainter, pt: _Particle, color: QColor) -> None:
        """Flocon 6 branches : 3 segments croisés à 60° + pointe centrale."""
        p.save()
        p.translate(pt.x, pt.y)
        p.rotate(pt.rotation)
        p.setPen(QPen(color, 1.0))
        s = pt.size
        for angle in (0.0, 60.0, 120.0):
            rad = math.radians(angle)
            dx, dy = math.cos(rad) * s, math.sin(rad) * s
            p.drawLine(QPointF(-dx, -dy), QPointF(dx, dy))
        p.setBrush(color)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(-0.8, -0.8, 1.6, 1.6))
        p.restore()

    @staticmethod
    def _paint_envelope(p: QPainter, pt: _Particle, color: QColor) -> None:
        """Lettre de Poudlard : rectangle, rabat en V, cachet de cire.

        Le cachet prend l'accent du THÈME, jamais la couleur du papier. Il est peint
        à l'alpha de la lettre pour ne pas rester visible quand elle s'efface.
        """
        demi_l = pt.size * 0.78
        demi_h = pt.size * 0.52
        p.save()
        p.translate(pt.x, pt.y)
        p.rotate(pt.rotation)

        corps = QRectF(-demi_l, -demi_h, demi_l * 2, demi_h * 2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color.red(), color.green(), color.blue(),
                          int(color.alpha() * 0.62)))
        p.drawRect(corps)
        p.setPen(QPen(color, 0.9))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(corps)
        # Rabat : les deux arêtes qui descendent des coins hauts vers le centre.
        p.drawLine(QPointF(-demi_l, -demi_h), QPointF(0.0, demi_h * 0.18))
        p.drawLine(QPointF(demi_l, -demi_h), QPointF(0.0, demi_h * 0.18))

        r, g, b = theme.current().accent_rgb
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(r, g, b, color.alpha()))
        cire = max(pt.size * 0.17, 0.7)
        p.drawEllipse(QRectF(-cire, demi_h * 0.18 - cire, cire * 2, cire * 2))
        p.restore()

    @staticmethod
    def _paint_flame(p: QPainter, pt: _Particle, color: QColor) -> None:
        """Bougie flottante : une goutte inversée, et un cœur plus clair.

        Pas de rotation : la POINTE reste vers le haut, quel que soit le sens de
        déplacement de la particule.
        """
        hauteur = pt.size
        largeur = pt.size * 0.62
        p.save()
        p.translate(pt.x, pt.y)

        goutte = QPainterPath()
        goutte.moveTo(0.0, -hauteur)
        goutte.quadTo(largeur, -hauteur * 0.15, 0.0, hauteur)
        goutte.quadTo(-largeur, -hauteur * 0.15, 0.0, -hauteur)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawPath(goutte)

        # Cœur : la même goutte en réduction, plus claire. C'est ce qui
        # empêche la flamme de se lire comme une simple tache.
        coeur = QPainterPath()
        coeur.moveTo(0.0, -hauteur * 0.45)
        coeur.quadTo(largeur * 0.42, 0.0, 0.0, hauteur * 0.55)
        coeur.quadTo(-largeur * 0.42, 0.0, 0.0, -hauteur * 0.45)
        p.setBrush(QColor(255, 248, 225, min(255, int(color.alpha() * 1.35))))
        p.drawPath(coeur)
        p.restore()

    def showEvent(self, event) -> None:
        self.resume()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self.pause()
        super().hideEvent(event)

    def pause(self) -> None:
        self._en_marche = False
        self._brancher()

    def resume(self) -> None:
        self._en_marche = True
        self._brancher()

    def _brancher(self) -> None:
        voulu = self._en_marche and self._profil.nombre > 0
        if voulu and not self._ticking:
            Ticker.instance().tick.connect(self._advance)
        elif self._ticking and not voulu:
            Ticker.detach(self._advance)
        self._ticking = voulu


# Aiguillage de peinture. Une forme absente retombe sur le point : une
# `config.json` écrite par une version plus récente peut en nommer une inconnue.
_FORMES = {
    "flocon": ParticleOverlay._paint_flake,
    "enveloppe": ParticleOverlay._paint_envelope,
    "flamme": ParticleOverlay._paint_flame,
}

# Débordement d'une forme au-delà de son rayon `size`, pour la zone sale. Mesuré
# sur les tracés ci-dessus : la lettre fait 0,78 × size en demi-largeur, sa
# diagonale ~0,94 quand elle tourne ; arrondi au-dessus.
_ETALEMENT = {"enveloppe": 1.1, "flamme": 1.05, "flocon": 1.0}
