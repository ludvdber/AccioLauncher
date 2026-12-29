"""Boutons entièrement peints — le bouton principal de la fiche.

Deux variantes :
- "filled" : fond plein (JOUER, IMPORTER)
- "outline" : fond à peine teinté + bordure colorée (actions secondaires)

Le nom est historique : ni halo, ni reflet, ni dégradé, rien ne bouge au repos. Un
gros bouton doré qui scintille est le code visuel des faux boutons de
téléchargement des sites douteux. Couleurs mates, libellé en minuscules de Gelasio
et un pictogramme devant ; le survol éclaircit, l'appui assombrit.
"""

from PyQt6.QtCore import Qt, QRectF
from PyQt6.QtGui import (
    QColor, QEnterEvent, QPainter, QPainterPath,
    QPen,
)
from PyQt6.QtWidgets import QPushButton, QWidget

from src.ui import theme
from src.ui.icon_button import pixmap_icone


# Marge intérieure réservée au texte d'un GlowButton, en pixels logiques.
# Elle évite que l'élision ne colle le libellé au bord arrondi.
_MARGE_TEXTE = 20
# Pictogramme devant le libellé : 18 px, le plancher du Bold de Phosphor (règle 51).
TAILLE_ICONE = 18
ECART_ICONE = 10


class GlowButton(QPushButton):
    """Bouton peint, deux styles : filled / outline.

    Sans `glow_color` / `bg_stops` explicites, l'accent du thème actif est
    utilisé (thèmes maisons). Les couleurs passées explicitement (JOUER vert)
    ne sont pas thématisées.
    """

    def __init__(
        self,
        text: str,
        glow_color: str | None = None,
        style: str = "filled",
        bg_stops: tuple[str, str, str] | None = None,
        text_color: str | None = None,
        parent: QWidget | None = None,
        icone: str = "",
    ) -> None:
        super().__init__(text, parent)
        palette = theme.current()
        if glow_color is None:
            glow_color = palette.accent
        self._style = style  # "filled" or "outline"
        self._glow_color = QColor(glow_color)
        self._icone = icone

        # Le dégradé est parti avec l'animation : seule la
        # couleur du haut fait encore le fond.
        self._bg_top = QColor(bg_stops[0] if bg_stops else palette.accent)

        if text_color:
            self._text_color = QColor(text_color)
        elif style == "outline":
            self._text_color = QColor(glow_color)
        else:
            self._text_color = QColor("#ffffff")

        self._hovered = False
        self._pressed = False

        self.setStyleSheet("QPushButton { background: transparent; border: none; }")

    def largeur_icone(self) -> int:
        """Ce que le pictogramme ajoute devant le libellé (0 sans pictogramme)."""
        return TAILLE_ICONE + ECART_ICONE if self._icone else 0

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        if not self.isEnabled():
            # IMPORTER hors ligne : plein et doré, il avait l'air cliquable.
            p.setOpacity(0.45)

        w = self.width()
        h = self.height()
        radius = 6.0
        # Tout ce qui est peint reste DANS le rectangle arrondi : rien ne
        # déborde vers les coins du widget.
        btn_rect = QRectF(0.5, 0.5, w - 1, h - 1)
        clip = QPainterPath()
        clip.addRoundedRect(btn_rect, radius, radius)
        p.setClipPath(clip)
        if self._style == "filled":
            self._paint_filled(p, h, btn_rect)
        else:
            self._paint_outline(p, btn_rect)
        p.setClipping(False)

        if self._style == "outline":
            r, g, b = self._glow_color.red(), self._glow_color.green(), self._glow_color.blue()
            p.setPen(QPen(QColor(r, g, b, 180 if self._hovered else 120), 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(btn_rect, radius, radius)

        tc = QColor(self._text_color)
        if self._style == "outline" and self._hovered:
            tc = tc.lighter(130)
        self._paint_texte(p, tc, QRectF(0, 0, w, h))
        p.end()

    def _paint_texte(self, p: QPainter, couleur: QColor, rect: QRectF) -> None:
        """Pictogramme et libellé, centrés ensemble.

        Élision de sécurité : `drawText` centré ne coupe RIEN, un libellé trop large
        déborde des DEUX côtés et son début disparaît. Les appelants dimensionnent le
        bouton à son contenu (cf. ActionPanel).
        """
        icone = self.largeur_icone()
        dispo = max(0, int(rect.width()) - _MARGE_TEXTE - icone)
        fm = self.fontMetrics()
        texte = fm.elidedText(self.text(), Qt.TextElideMode.ElideRight, dispo)
        largeur = fm.horizontalAdvance(texte)
        x = rect.x() + (rect.width() - icone - largeur) / 2
        if self._icone:
            pm = pixmap_icone(self._icone, TAILLE_ICONE, couleur)
            p.drawPixmap(round(x), round(rect.y() + (rect.height() - TAILLE_ICONE) / 2), pm)
            x += icone
        p.setPen(couleur)
        p.setFont(self.font())
        p.drawText(QRectF(x, rect.y(), largeur, rect.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
                   | Qt.TextFlag.TextDontClip, texte)

    def _paint_filled(self, p: QPainter, _h: int, rect: QRectF) -> None:
        """Fond UNI, mat : le survol éclaircit à peine, l'appui assombrit."""
        fond = QColor(self._bg_top)
        if self._enfonce():
            fond = fond.darker(112)
        elif self._hovered:
            fond = fond.lighter(108)
        p.fillRect(rect, fond)

    def _paint_outline(self, p: QPainter, rect: QRectF) -> None:
        """Fond à peine teinté — pour les actions secondaires."""
        if self._enfonce():
            p.fillRect(rect, QColor(255, 255, 255, 12))
        elif self._hovered:
            r, g, b = self._glow_color.red(), self._glow_color.green(), self._glow_color.blue()
            p.fillRect(rect, QColor(r, g, b, 20))
        else:
            p.fillRect(rect, QColor(255, 255, 255, 6))

    def _enfonce(self) -> bool:
        """Appuyé à la souris, ou tenu par Espace (au clavier, `isDown` seul le sait)."""
        return self._pressed or self.isDown()

    def keyPressEvent(self, event) -> None:
        # Espace est géré par QPushButton ; Entrée ne l'est que dans un dialogue
        # (bouton par défaut). Ailleurs elle remonterait à MainWindow, qui lance
        # l'action principale de la fiche.
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not event.isAutoRepeat():
                self.animateClick()
            event.accept()
            return
        super().keyPressEvent(event)

    def enterEvent(self, event: QEnterEvent) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        self._pressed = True
        self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._pressed = False
        self.update()
        super().mouseReleaseEvent(event)
