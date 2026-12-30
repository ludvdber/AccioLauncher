"""Utilitaires Qt partagés entre les widgets UI."""

import logging
import threading
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

from PyQt6.QtCore import QEvent, QMimeData, QObject, QPointF, QSize, Qt, QTimer, QUrl
from PyQt6.QtGui import QColor, QDesktopServices, QIcon, QImageReader, QPainter, QPaintEvent, QPen
from PyQt6.QtWidgets import (
    QAbstractScrollArea, QApplication, QComboBox, QLayout, QListView, QMessageBox, QScrollArea,
    QWidget,
)

from src.core.config import ASSETS_DIR
from src.ui.theme import accent_qcolor, themed

log = logging.getLogger(__name__)

_ICONE = ASSETS_DIR / "accio_launcher.ico"
# Repli si le .ico manque.
_ICONE_REPLI = ASSETS_DIR / "accio_launcher.png"


def apres_le_fil[T](proprietaire: QObject, travail: Callable[[], T], fin: Callable[[T], None],
                    nom: str) -> None:
    """`travail()` sur un fil à part, puis `fin(résultat)` dans le fil de l'interface.

    Aucun signal n'est émis du fil : un minuteur POSSÉDÉ par `proprietaire`
    guette la fin (règle 102). Détruit avec lui, il n'appelle plus rien ; un
    signal émis vers un objet en pleine destruction levait « 'NoneType' object
    is not callable » dans la boucle de Qt. `travail` qui lève : journalisé,
    `fin` n'est pas appelée.
    """
    resultat: list[T] = []
    fini = threading.Event()

    def lancer() -> None:
        try:
            resultat.append(travail())
        except Exception:
            log.warning("Travail « %s » en échec", nom, exc_info=True)
        finally:
            fini.set()

    minuteur = QTimer(proprietaire)
    minuteur.setInterval(15)

    def guetter() -> None:
        if not fini.is_set():
            return
        minuteur.stop()
        minuteur.deleteLater()
        if resultat:
            fin(resultat[0])
    minuteur.timeout.connect(guetter)
    minuteur.start()
    threading.Thread(target=lancer, name=nom, daemon=True).start()


@lru_cache(maxsize=64)
def taille_image(chemin: str) -> QSize:
    """La taille d'une image du launcher, lue dans son en-tête UNE fois."""
    return QImageReader(chemin).size()


@lru_cache(maxsize=1)
def icone_application() -> QIcon:
    """Icône de l'application : le .ico, qui embarque les tailles 16 à 256 dessinées
    pour chacune (un seul PNG réduit est moins net), le PNG à défaut.

    Source UNIQUE : `main.py` la pose sur l'application entière, pour
    l'assistant de premier lancement, ouvert avant la fenêtre principale.
    """
    return QIcon(str(_ICONE if _ICONE.exists() else _ICONE_REPLI))


def avertir(parent, titre: str, texte: str, conserve: str = "") -> None:
    """Constat sans question : un message, un bouton pour le congédier.

    Remplace `QMessageBox.warning(...)`, qu'aucun widget ne doit appeler :
    ① son bouton STANDARD est traduit par les `qtbase_<langue>.qm` que le build
    écarte, il sortait donc en anglais ; ② il est en `AutoText`, alors que ces
    messages citent des noms de jeu et des chemins que Qt peut prendre pour du
    HTML.
    """
    # Ici et pas en tête : `fenetre_message` passe par `composants`, qui
    # n'a pas à charger tout `utils` pour exister.
    from src.ui.fenetre_message import message
    message(parent, QMessageBox.Icon.Warning, titre, texte, conserve=conserve)


def clear_layout(layout: QLayout) -> None:
    """Retire et détruit tous les widgets d'un layout, ceux de ses sous-layouts
    compris : sinon ils restent à l'écran, enfants de la page, à leur dernière place."""
    while layout.count():
        item = layout.takeAt(0)
        if (w := item.widget()) is not None:
            w.hide()
            w.deleteLater()
        elif (sous := item.layout()) is not None:
            clear_layout(sous)


def open_url(url: str) -> None:
    """Ouvre une URL dans le navigateur par défaut. Helper unique pour tout le projet."""
    QDesktopServices.openUrl(QUrl(url))


def open_local_path(path: str) -> None:
    """Ouvre un dossier local dans l'explorateur."""
    QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def ouvrir_les_rapports() -> None:
    """Le dossier des rapports dans l'explorateur, créé s'il n'existe pas encore."""
    from src.core import rapports
    dossier = rapports.dossier()
    try:
        dossier.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        log.warning("Dossier des rapports impossible à créer : %s", exc)
        return
    open_local_path(str(dossier))


def presse_papiers(resume: str, fichier: Path | None) -> QMimeData:
    """Le FICHIER (Ctrl+V sur Discord le joint) et le résumé en texte, pour
    tout endroit qui n'accepte pas de fichier."""
    donnees = QMimeData()
    if fichier is not None:
        donnees.setUrls([QUrl.fromLocalFile(str(fichier))])
    donnees.setText(resume)
    return donnees


def is_writable_dir(path) -> bool:
    """Crée le dossier si nécessaire et vérifie qu'on peut y écrire."""
    path = Path(path)
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".accio_write_test"
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except OSError:
        return False


def liste_deroulante() -> QComboBox:
    """Une QComboBox dont la liste ouverte obéit à la feuille de style.

    La vue par défaut d'une QComboBox peint ses lignes par un délégué qui ignore
    `::item:selected` : la ligne choisie au clavier ou à la manette ne se voyait
    pas. Une QListView posée explicitement prend le délégué standard, qui lit la
    feuille de style.
    """
    liste = _ListeDeroulante()
    liste.setView(QListView(liste))
    liste.installEventFilter(_SansMolette(liste))
    return liste


class _ListeDeroulante(QComboBox):
    """Un chevron à droite : une liste se reconnaît comme telle.

    Avec une feuille de style, `::drop-down` sans `::down-arrow` ne dessine
    AUCUNE flèche. Peint ici plutôt qu'en `image: url()` : la feuille de style ne
    connaît ni l'échelle d'affichage ni la couleur du thème."""

    def paintEvent(self, event: QPaintEvent | None) -> None:
        super().paintEvent(event)
        if not self.isEnabled():
            couleur = QColor(111, 109, 142)
        elif self.underMouse() or self.view().isVisible():
            couleur = accent_qcolor()
        else:
            couleur = QColor(228, 226, 239, 150)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        stylo = QPen(couleur, 1.6)
        stylo.setCapStyle(Qt.PenCapStyle.RoundCap)
        stylo.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(stylo)
        cx, cy = self.width() - 14.0, self.height() / 2 + 1
        p.drawPolyline([QPointF(cx - 4, cy - 2), QPointF(cx, cy + 2), QPointF(cx + 4, cy - 2)])
        p.end()


class _SansMolette(QObject):
    """La molette fait défiler la PAGE, jamais le réglage sous le curseur.

    Sinon une liste fermée change de valeur, et l'écrit aussitôt, quand le
    curseur passe dessus en défilant. L'événement est passé à la zone défilante
    qui la contient, s'il y en a une.
    """

    def eventFilter(self, objet, event) -> bool:
        if event.type() != QEvent.Type.Wheel:
            return False
        zone = objet.parentWidget()
        while zone is not None and not isinstance(zone, QAbstractScrollArea):
            zone = zone.parentWidget()
        if zone is not None:
            QApplication.sendEvent(zone.viewport(), event)
        return True


# La barre verticale du launcher : bleu nuit, or au survol, sans flèches. À poser
# sur toute liste ou zone qui défile (sans elle, la barre claire du système).
BARRE_DEFILEMENT = (
    "QScrollBar:vertical { background: transparent; width: 10px; margin: 0; }"
    "QScrollBar::handle:vertical {"
    "  background: #2c3e6b; border-radius: 5px; min-height: 30px; }"
    "QScrollBar::handle:vertical:hover { background: #d6a72c; }"
    "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
    "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical"
    " { background: none; }")


def zone_defilable(page: QWidget) -> QScrollArea:
    """Rend une page défilable UNIQUEMENT si son contenu ne tient pas.

    `ScrollBarAsNeeded` : les écrans courts sont inchangés. Sans défilement, un
    contenu trop haut (le Choixpeau) se chevauchait jusqu'au premier
    redimensionnement.

    Le fond est transparent sur le `QScrollArea` ET sur son viewport : un
    `QAbstractScrollArea` peint le sien, un rectangle clair au milieu du bleu
    nuit. La barre est stylée pour la même raison.
    """
    zone = QScrollArea()
    # La feuille AVANT le contenu : posée après, elle repasse sur chaque widget
    # déjà rattaché (62 ms pour la page Image de HP6).
    zone.setStyleSheet(themed(
        "QScrollArea, QScrollArea > QWidget > QWidget"
        " { background: transparent; border: none; }" + BARRE_DEFILEMENT))
    zone.setWidget(page)
    zone.setWidgetResizable(True)
    zone.setFrameShape(QScrollArea.Shape.NoFrame)
    # Pas un arrêt de Tab : la zone prendrait le focus sans rien montrer. Ce
    # qu'elle contient s'atteint toujours, et elle défile jusqu'au widget focalisé.
    zone.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    zone.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    zone.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    zone.viewport().setAutoFillBackground(False)
    return zone
