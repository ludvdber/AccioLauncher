"""Le comparateur avant/après de la fiche de la page Image (`apercus_image`).

Les deux images d'un réglage l'une sur l'autre : l'autre valeur à gauche du trait, la valeur livrée à
droite. Le trait ne bouge que tiré à la souris (ou d'un clic) et reste où on l'a mis, d'un réglage à
l'autre (Ludo, 2026-12-03 : il suivait le survol et revenait seul au milieu) ; chaque côté porte son nom
dans un coin bas. Les images sont lues à la première demande et gardées tant que la fiche vit (une
poignée de JPEG). Un réglage pris à plusieurs endroits du jeu a un petit bouton « 1 / 3 » qui passe au
suivant, et un autre ouvre l'image sur toute la fenêtre (`_en_grand`). Sans aperçu, le widget se cache.
"""

from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFontMetrics, QMouseEvent, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QDialog, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from src.core.apercus_image import Apercu
from src.core.i18n import tr
from src.ui.composants import icone_de_bouton, police
from src.ui.theme import accent_qcolor, bg_qcolor, themed

_RAYON = 8
_STYLE_BOUTONS = """
QPushButton { color: #f4f2f8; background: rgba(8, 8, 18, 0.78); border: 1px solid rgba(255, 255, 255, 0.25);
              border-radius: 6px; padding: 3px 9px; }
QPushButton:hover { border-color: #d6a72c; color: #f4e2a8; }
"""


class Comparateur(QWidget):
    """`montrer(apercus)` : les vues de ce réglage ; aucune cache le widget."""

    def __init__(self, largeur: int, *, grand: bool = False) -> None:
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setFont(police(11, gras=True))
        self._images: dict[Path, QPixmap] = {}
        self._apercus: tuple[Apercu, ...] = ()
        self._vue = 0
        self._livree = ""
        self._part = 0.5          # la place du trait, de 0 (toute la valeur livrée) à 1 (toute l'autre)
        self.suivant = self._bouton(tr("Voir un autre endroit du jeu"), self._passer)
        self.plein = self._bouton(tr("Réduire l'image") if grand else tr("Agrandir l'image"),
                                  self._reduire if grand else self._en_grand)
        self.plein.setIcon(icone_de_bouton("quitter_plein_ecran" if grand else "plein_ecran", 14))
        self.plein.setIconSize(QSize(14, 14))
        self.elargir(largeur)
        self.hide()

    def _bouton(self, bulle: str, action: Callable[[], None]) -> QPushButton:
        b = QPushButton(self)
        b.setAutoDefault(False)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFont(police(11, gras=True))
        b.setStyleSheet(themed(_STYLE_BOUTONS))
        b.setToolTip(bulle)
        b.setAccessibleName(bulle)
        b.clicked.connect(lambda: action())
        return b

    def _en_grand(self) -> None:
        """La même image, au même endroit du jeu, sur toute la fenêtre du launcher ; Échap la referme."""
        fenetre = self.window()
        if fenetre is None:
            return
        voile = QDialog(fenetre, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        voile.setObjectName("avantApresGrand")
        voile.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        voile.setWindowTitle(tr("Agrandir l'image"))
        voile.setStyleSheet(themed("#avantApresGrand { background: #06060f; }"))
        voile.setGeometry(fenetre.geometry())
        grand = Comparateur(min(voile.width() - 48, (voile.height() - 48) * 16 // 9), grand=True)
        grand.montrer(self._apercus, self._livree)
        grand._vue, grand._part = self._vue, self._part
        grand._placer_boutons()
        for b in (grand.suivant, grand.plein):
            b.setAutoDefault(True)     # seuls boutons de cette fenêtre : Entrée va à celui qui a le focus
        lay = QVBoxLayout(voile)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(grand, 0, Qt.AlignmentFlag.AlignCenter)
        voile.setModal(True)
        voile.show()
        grand.plein.setFocus()

    def _reduire(self) -> None:
        if (fenetre := self.window()) is not None:
            fenetre.close()

    def elargir(self, largeur: int) -> None:
        """Change la largeur, en 16:9."""
        self.setFixedSize(largeur, round(largeur * 9 / 16))
        self._placer_boutons()

    def montrer(self, apercus: tuple[Apercu, ...], livree: str = "Accio") -> None:
        """`livree` : le nom du côté droit, déjà traduit."""
        if apercus != self._apercus:     # la fiche se refait à chaque cran d'un curseur : l'endroit reste
            self._apercus, self._vue = apercus, 0
        self._livree = livree
        self._placer_boutons()
        self.setVisible(bool(apercus))
        self.update()

    def _passer(self) -> None:
        self._vue = (self._vue + 1) % len(self._apercus)
        self._placer_boutons()
        self.update()

    def _placer_boutons(self) -> None:
        self.plein.adjustSize()
        self.suivant.setVisible(len(self._apercus) > 1)
        self.suivant.setText(f"{self._vue + 1} / {len(self._apercus)}")
        self.suivant.adjustSize()
        self.plein.resize(self.plein.width(), self.suivant.height())
        self.plein.move(self.width() - self.plein.width() - 8, 8)
        self.suivant.move(self.plein.x() - self.suivant.width() - 6, 8)

    def _image(self, chemin: Path) -> QPixmap:
        if chemin not in self._images:
            self._images[chemin] = QPixmap(str(chemin))
        return self._images[chemin]

    def mousePressEvent(self, event: QMouseEvent | None) -> None:  # noqa: N802 (Qt)
        if event is not None and event.button() == Qt.MouseButton.LeftButton:
            self._suivre(event.position().x())

    def mouseMoveEvent(self, event: QMouseEvent | None) -> None:  # noqa: N802 (Qt)
        # Sans suivi de la souris, Qt ne l'envoie que bouton tenu.
        if event is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self._suivre(event.position().x())

    def _suivre(self, x: float) -> None:
        self._part = min(1.0, max(0.0, x / max(1, self.width())))
        self.update()

    def paintEvent(self, event: object) -> None:  # noqa: N802 (Qt)
        if not self._apercus:
            return
        vue = self._apercus[self._vue]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        cadre = QRectF(self.rect())
        bord = QPainterPath()
        bord.addRoundedRect(cadre, _RAYON, _RAYON)
        p.setClipPath(bord)
        x = cadre.width() * self._part
        p.drawPixmap(cadre, self._image(vue.accio), QRectF(self._image(vue.accio).rect()))
        autre = self._image(vue.autre)
        p.save()
        p.setClipRect(QRectF(0, 0, x, cadre.height()), Qt.ClipOperation.IntersectClip)
        p.drawPixmap(cadre, autre, QRectF(autre.rect()))
        p.restore()
        # Le trait et sa poignée.
        p.setPen(QPen(accent_qcolor(), 2))
        p.drawLine(QPointF(x, 0), QPointF(x, cadre.height()))
        p.setBrush(accent_qcolor())
        p.setPen(QPen(QColor(0, 0, 0, 140), 1))
        p.drawEllipse(QPointF(x, cadre.height() / 2), 8, 8)
        # Les noms, chacun dans son coin, seulement si son côté se voit assez.
        fm = QFontMetrics(self.font())
        for texte, gauche in ((tr(vue.libelle), True), (self._livree, False)):
            largeur = fm.horizontalAdvance(texte) + 12
            place = x if gauche else cadre.width() - x
            if place < largeur + 8:
                continue
            boite = QRectF(6 if gauche else cadre.width() - largeur - 6, cadre.height() - fm.height() - 12,
                           largeur, fm.height() + 6)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bg_qcolor(190))
            p.drawRoundedRect(boite, 4, 4)
            p.setPen(QColor("#f4f2f8") if gauche else accent_qcolor())
            p.drawText(boite, Qt.AlignmentFlag.AlignCenter, texte)
        p.setClipping(False)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(cadre.adjusted(0.5, 0.5, -0.5, -0.5), _RAYON, _RAYON)
        p.end()
