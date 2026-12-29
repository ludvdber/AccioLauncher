"""Chargement des polices embarquées et helpers typographiques.

Cinzel (titres secondaires, boutons, méta), Accio Titres (titre principal) et
Gelasio (texte courant). Accio Titres est Cinzel Decorative dont le « h » est
celui de Cinzel : l'original porte un crochet qui mord sur la lettre d'avant.
Renommée, car l'OFL réserve le nom Cinzel. Gelasio (OFL) remplace Georgia, absente
sous Linux.

Embarquées, elles donnent aussi à la suite de tests les mêmes largeurs qu'à
l'écran : sous `offscreen`, `QFontDatabase.families()` est vide.
"""

import logging

from PyQt6.QtGui import QFont, QFontDatabase, QGuiApplication

from src.core.config import ASSETS_DIR

log = logging.getLogger(__name__)

FONTS_DIR = ASSETS_DIR / "fonts"

_cinzel_family: str | None = None
_cinzel_deco_family: str | None = None
_body_family: str | None = None
_loaded = False

# Repli si le fichier embarqué manque : Georgia (Windows/macOS), puis n'importe
# quelle serif. `StyleHint.Serif` évite qu'un Linux sans Georgia tombe sur une
# sans-serif, ce qui changerait complètement l'allure des descriptions.
_REPLI_CORPS = "Georgia"


def load_fonts() -> None:
    """Charge les polices Cinzel, Accio Titres et Gelasio depuis assets/fonts/."""
    global _cinzel_family, _cinzel_deco_family, _body_family, _loaded
    if _loaded:
        return
    _loaded = True

    # Cinzel (variable font — supporte Regular à Black)
    for name in ("Cinzel-Variable.ttf", "Cinzel-Regular.ttf", "Cinzel-Bold.ttf"):
        path = FONTS_DIR / name
        if path.exists():
            fid = QFontDatabase.addApplicationFont(str(path))
            if fid >= 0:
                families = QFontDatabase.applicationFontFamilies(fid)
                if families and _cinzel_family is None:
                    _cinzel_family = families[0]
                    log.info("Police Cinzel chargée : %s", _cinzel_family)

    # Accio Titres (Cinzel Decorative au « h » refait)
    for name in ("AccioTitres-Black.ttf", "AccioTitres-Bold.ttf", "AccioTitres-Regular.ttf"):
        path = FONTS_DIR / name
        if path.exists():
            fid = QFontDatabase.addApplicationFont(str(path))
            if fid >= 0:
                families = QFontDatabase.applicationFontFamilies(fid)
                if families and _cinzel_deco_family is None:
                    _cinzel_deco_family = families[0]
                    log.info("Police Accio Titres chargée : %s", _cinzel_deco_family)

    # Gelasio — police de corps (variable : Regular → Bold)
    path = FONTS_DIR / "Gelasio-Variable.ttf"
    if path.exists():
        fid = QFontDatabase.addApplicationFont(str(path))
        if fid >= 0:
            families = QFontDatabase.applicationFontFamilies(fid)
            if families:
                _body_family = families[0]
                log.info("Police de corps chargée : %s", _body_family)

    if _body_family:
        police_de_l_application(_body_family)

    if not _cinzel_family:
        log.warning("Cinzel non trouvée, repli sur %s", _REPLI_CORPS)
    if not _cinzel_deco_family:
        log.warning("Accio Titres non trouvée, repli sur %s", _REPLI_CORPS)
    if not _body_family:
        log.warning("Gelasio non trouvée, repli sur %s (absente sous Linux)",
                    _REPLI_CORPS)


def police_de_l_application(famille: str) -> None:
    """Gelasio pour TOUT widget qui ne choisit pas sa police : sinon Paramètres,
    dialogues et assistant prennent celle du système, inconnue sous Linux. La
    TAILLE reste celle du système.
    """
    app = QGuiApplication.instance()
    if app is None:
        return
    police = QGuiApplication.font()
    police.setFamilies([famille])
    police.setStyleHint(QFont.StyleHint.Serif)
    QGuiApplication.setFont(police)


def cinzel(size: int, bold: bool = False) -> QFont:
    """Police Cinzel pour sous-titres, méta, boutons, tags."""
    family = _cinzel_family or _body_family or _REPLI_CORPS
    weight = QFont.Weight.Bold if bold else QFont.Weight.Normal
    return QFont(family, size, weight)


def cinzel_decorative(size: int, weight: QFont.Weight = QFont.Weight.Black) -> QFont:
    """Police Accio Titres (Cinzel Decorative au « h » refait) pour titres principaux.

    Crénage coupé : la police porte une paire « o-o » à −560 unités pour un « o »
    large de 900, et « Notebook » s'affichait « NOTEB∞K ».
    """
    family = _cinzel_deco_family or _body_family or _REPLI_CORPS
    police = QFont(family, size, weight)
    police.setKerning(False)
    return police


def body_font(size: int = 14) -> QFont:
    """Police de corps (descriptions, notes, toasts) — embarquée."""
    police = QFont(_body_family or _REPLI_CORPS, size)
    police.setStyleHint(QFont.StyleHint.Serif)
    return police
