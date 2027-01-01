"""Rapport de crash en un clic — excepthook global + dialogue de signalement.

Une exception non gérée dans un slot Qt tuerait l'application sans un mot.
`install_excepthook()` (appelé par main.py après la création du QApplication)
loggue l'erreur, écrit le rapport entier dans `_Launcher/logs/` (`core/rapports`)
puis affiche un dialogue : « Copier le rapport », « Ouvrir le dossier », « Ouvrir le
Discord » ou « Signaler sur GitHub » (message prérempli). Aucun envoi automatique —
l'utilisateur voit exactement ce qui part.

Un plantage de Qt, lui, échappe à tout cela : `signaler_arret_brutal` montre le même
dialogue au démarrage suivant, avec ce que `core/arret_brutal` a gardé.
"""

import logging
import os
import sys
import threading
import traceback
import urllib.parse
from datetime import datetime
from pathlib import Path

from src.core import arret_brutal, diagnostic, liens, rapports
from src.core.config import APP_VERSION
# `scrub_user_paths` est réexporté ici pour ses appelants.
from src.core.diagnostic import identite, scrub_user_paths
from src.core.i18n import tr_rapport

log = logging.getLogger(__name__)

_ISSUES_URL = liens.SIGNALER_URL
# Les URLs ont une longueur max pratique (~2000) : le ticket prérempli ne porte que la version et l'erreur. Le
# rapport entier est un fichier, à y joindre (Ctrl+V).
_MAX_ISSUE_BODY = 1500
_COUPE = "[…]"


def _titre_journal() -> str:
    return tr_rapport("── Journal de la session ──")


def build_crash_report(exc_text: str, journal: str = "", qui: str = "", materiel: list[str] | None = None,
                       quand: datetime | None = None) -> str:
    """Assemble le rapport (version, OS, matériel, traceback, journal), chemins anonymisés.
    `qui` : la version qui a planté, si ce n'est pas celle-ci ; `quand` : l'heure du plantage, sur ce PC."""
    parts = [
        qui or identite(),
        *([tr_rapport("Plantage du {} à {}").format(f"{quand:%Y-%m-%d}", f"{quand:%H:%M:%S}")] if quand is not None else []),
        "",
        tr_rapport("── Erreur ──"),
        exc_text.rstrip(),
    ]
    if materiel:
        parts += ["", tr_rapport("── Machine ──"), *materiel]
    if journal:
        parts += ["", _titre_journal(), journal.rstrip()]
    return scrub_user_paths("\n".join(parts))


def _materiel() -> list[str]:
    try:
        return diagnostic.materiel()
    except Exception as exc:  # un registre inattendu ne doit pas priver du reste
        log.warning("Matériel illisible pour le rapport : %s", exc)
        return []


def rapport_de_cette_session(exc_text: str) -> str:
    return build_crash_report(exc_text, rapports.journal_de_la_session(os.getpid()), materiel=_materiel(),
                              quand=datetime.now())


def _raccourcir(texte: str, place: int) -> str:
    """Le début et la fin de `texte`, en lignes entières : une trace dit son erreur à la FIN, un plantage natif au
    début."""
    if len(texte) <= place:
        return texte
    moitie = (place - len(_COUPE) - 2) // 2
    debut, fin = texte[:moitie], texte[-moitie:]
    return "\n".join((debut.rpartition("\n")[0] or debut, _COUPE, fin.partition("\n")[2] or fin))


def github_issue_url(report: str, joindre: str = "") -> str:
    """URL d'issue GitHub pré-remplie : la version et l'erreur, jamais le journal. `joindre` : la phrase qui dit de
    coller le rapport entier."""
    resume = report.partition(f"\n{_titre_journal()}")[0].rstrip()
    corps = f"```\n{_raccourcir(resume, _MAX_ISSUE_BODY)}\n```"
    if joindre:
        corps = f"{joindre}\n\n\n\n{corps}"
    title = f"[Crash] Accio Launcher v{APP_VERSION}"
    return f"{_ISSUES_URL}?title={urllib.parse.quote(title)}&body={urllib.parse.quote(corps)}"


def construire_dialogue(report: str, apres_coup: bool = False, fichier: Path | None = None):
    """Le dialogue de plantage, prêt à être `exec()`uté. `apres_coup` : le plantage date de la
    session précédente, il n'y a donc rien à redémarrer. `fichier` : le rapport écrit, que la copie joint.

    Séparé de `_show_crash_dialog` pour être construit dans un test sans le
    modal bloquant.

    Deux rangées : en haut, obtenir de l'aide (le Discord d'abord, une issue GitHub
    demande un compte) ; en bas, que faire du launcher.
    """
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QColor, QFontDatabase
    from PyQt6.QtWidgets import (
        QApplication, QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout,
    )

    from src.core.i18n import tr
    from src.core.liens import DISCORD_URL
    from src.ui.composants import feuille_de_style, police, texte
    from src.ui.entree_focus import entree_suit_le_focus
    from src.ui.icon_button import pixmap_icone
    from src.ui.theme import RAYON_CARTE, RAYON_CONTROLE, themed
    from src.ui.utils import open_url, ouvrir_les_rapports, presse_papiers

    # Le titre dit ce qui s'est passé, puis le rapport et les boutons.
    dlg = QDialog()
    dlg.setWindowTitle(tr("Accio Launcher : erreur inattendue"))
    dlg.setMinimumSize(560, 460)
    dlg.setStyleSheet(themed(
        "QDialog { background: #0d0d1a; }"
        "QPlainTextEdit { background: #060611; color: #b0b0c8; border: 1px solid #1a2744;"
        f" border-radius: {RAYON_CARTE}px; font-size: 11px; padding: 6px; }}"
        # Le bouton Discord garde son nom (les tests le cherchent) : style secondaire.
        "QPushButton#crashDiscord { min-height: 34px; max-height: 34px; padding: 0 16px;"
        f" border-radius: {RAYON_CONTROLE}px; color: #d9d6e8; background: rgba(255, 255, 255, 0.03);"
        " border: 1px solid rgba(255, 255, 255, 0.14); }"
        "QPushButton#crashDiscord:hover { border-color: #d6a72c; }"
    ) + feuille_de_style())
    layout = QVBoxLayout(dlg)
    layout.setContentsMargins(28, 24, 28, 22)
    layout.setSpacing(0)

    tete = QHBoxLayout()
    tete.setSpacing(14)
    icone = QLabel()
    icone.setPixmap(pixmap_icone("attention", 26, QColor("#e0584f")))
    tete.addWidget(icone)
    titre = texte(tr("Le launcher s'est fermé tout seul la dernière fois") if apres_coup
                  else tr("Le launcher a rencontré une erreur"), 17, "#f4f2f8", retour=True)
    titre.setFont(police(17, gras=True))
    tete.addWidget(titre, stretch=1)
    layout.addLayout(tete)
    layout.addSpacing(12)
    layout.addWidget(texte(tr(
        "Copiez le rapport et collez-le sur le Discord pour obtenir de l'aide, "
        "ou signalez-le sur GitHub (message prérempli)."), 14, "#d9d6e8", retour=True))
    layout.addSpacing(14)

    text = QPlainTextEdit(report)
    text.setReadOnly(True)
    # Consolas si elle est là, sinon la chasse fixe que déclare le système (règle 89) :
    # nommée seule, Consolas n'existe pas sous Linux. Le système seul donnait Courier
    # New sous Windows, plus terne. La taille vient de la feuille de style.
    chasse_fixe = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    chasse_fixe.setFamilies(["Consolas", chasse_fixe.family()])
    text.setFont(chasse_fixe)
    layout.addWidget(text, stretch=1)
    layout.addSpacing(16)

    def _bouton(libelle: str, nom: str = "secondaire") -> QPushButton:
        btn = QPushButton(libelle)
        btn.setObjectName(nom)
        btn.setFont(police(13, gras=True))
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setAutoDefault(False)
        return btn

    # Rangée 1 : obtenir de l'aide.
    aide = QHBoxLayout()
    aide.setSpacing(10)
    btn_copy = _bouton(tr("Copier le rapport"), "principal")

    def _copy() -> None:
        QApplication.clipboard().setMimeData(presse_papiers(report, fichier))
        btn_copy.setText(tr("Rapport copié"))

    btn_copy.clicked.connect(_copy)
    aide.addWidget(btn_copy)

    btn_discord = _bouton(tr("Ouvrir le Discord"), "crashDiscord")
    btn_discord.clicked.connect(lambda: open_url(DISCORD_URL))
    aide.addWidget(btn_discord)

    btn_issue = _bouton(tr("Signaler sur GitHub"))

    def _signaler() -> None:
        _copy()          # le ticket prérempli dit de le coller
        open_url(github_issue_url(report, tr("Collez ici le rapport complet (Ctrl+V), il est déjà copié :")))

    btn_issue.clicked.connect(_signaler)
    aide.addWidget(btn_issue)
    aide.addStretch()
    layout.addLayout(aide)
    layout.addSpacing(10)

    # Rangée 2 : que faire du launcher.
    buttons = QHBoxLayout()
    buttons.setSpacing(10)
    btn_dossier = _bouton(tr("Ouvrir le dossier"))
    btn_dossier.setToolTip(tr("Le journal et les rapports de plantage y sont gardés."))
    btn_dossier.clicked.connect(ouvrir_les_rapports)
    buttons.addWidget(btn_dossier)
    buttons.addStretch()
    btn_close = _bouton(tr("Fermer"))
    btn_close.clicked.connect(dlg.accept)
    buttons.addWidget(btn_close)

    if apres_coup:
        layout.addLayout(buttons)
        entree_suit_le_focus(dlg)
        return dlg

    btn_restart = _bouton(tr("Redémarrer le launcher"))

    def _restart() -> None:
        from src.core.self_update import relaunch_after_exit

        if relaunch_after_exit():
            # Après un crash, l'état du process n'est plus fiable : sortie franche,
            # le .bat détaché relance une instance propre.
            arret_brutal.fermer()
            os._exit(1)
        dlg.accept()

    btn_restart.clicked.connect(_restart)
    buttons.addWidget(btn_restart)
    layout.addLayout(buttons)
    # Aucun bouton par défaut ici : sans ce filtre, Entrée ne faisait rien.
    entree_suit_le_focus(dlg)
    return dlg


def _show_crash_dialog(report: str) -> None:
    # Écrit AVANT la fenêtre : si elle ne s'ouvre pas, le rapport existe.
    fichier = rapports.ecrire_plantage(report)
    construire_dialogue(report, fichier=fichier).exec()


def signaler_arret_brutal(arret: arret_brutal.Arret) -> None:
    """Le plantage de la session précédente, montré au démarrage. Ne lève jamais."""
    try:
        cause = "\n\n".join(p for p in (arret.windows, arret.trace) if p)
        rapport = build_crash_report(cause, rapports.journal_de_la_session(arret.pid, os.getpid()), arret.identite,
                                     _materiel(), arret.quand)
        fichier = rapports.ecrire_plantage(rapport)
        from src.ui.fonts import load_fonts

        load_fonts()                     # l'écran de démarrage, qui les charge, n'est pas encore là
        construire_dialogue(rapport, apres_coup=True, fichier=fichier).exec()
    except Exception:  # signaler un plantage ne doit jamais empêcher de démarrer
        log.exception("Échec de l'affichage du plantage précédent")


# Un seul dialogue de crash dans la vie du process (voir _hook).
_dialog_shown = False
# Vrai pendant l'exec() du dialogue : une exception levée par le dialogue
# lui-même ne doit pas rouvrir un dialogue.
_in_hook = False


def reset_crash_state() -> None:
    """Réarme le dialogue (tests uniquement — jamais appelé en production)."""
    global _dialog_shown, _in_hook
    _dialog_shown = False
    _in_hook = False


def install_excepthook() -> None:
    """Route les exceptions non gérées vers le log + le dialogue de rapport.

    Sans hook, PyQt6 abandonne le processus ; avec lui, l'application
    continue. Le dialogue n'est donc montré QU'UNE FOIS : une exception d'un
    slot rappelé en boucle (paintEvent, Ticker) empilait sinon une modale par
    répétition. Les suivantes restent journalisées ; KeyboardInterrupt garde le
    comportement standard.

    PyQt appelle le hook dans le fil où l'exception est levée : celle d'un `QThread`
    (téléchargement, import) ouvrait la fenêtre HORS du fil de l'interface, ce que Qt
    interdit. Un signal la rend au bon fil.
    """
    from PyQt6.QtCore import QObject, Qt, pyqtSignal

    class _Relais(QObject):
        rapport = pyqtSignal(str)

        def montrer(self, texte: str) -> None:
            _montrer(texte)

    relais = _Relais()
    relais.rapport.connect(relais.montrer, Qt.ConnectionType.QueuedConnection)

    def _montrer(report: str) -> None:
        global _in_hook
        _in_hook = True
        try:
            _show_crash_dialog(report)
        except Exception:  # le handler de crash ne doit jamais crasher
            log.exception("Échec de l'affichage du rapport de crash")
        finally:
            _in_hook = False

    def _hook(exc_type, exc_value, exc_tb) -> None:
        global _dialog_shown

        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        exc_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        log.critical("Exception non gérée (fil « %s ») :\n%s", threading.current_thread().name, exc_text)

        if _in_hook:
            # Exception levée PENDANT l'affichage du dialogue : log seul.
            log.error("Exception pendant l'affichage du rapport de crash — dialogue non rouvert")
            return
        if _dialog_shown:
            log.warning("Dialogue de crash déjà affiché — exception journalisée seulement")
            return

        try:
            from PyQt6.QtWidgets import QApplication
            if QApplication.instance() is None:
                return
            _dialog_shown = True
            report = rapport_de_cette_session(exc_text)
            if threading.current_thread() is threading.main_thread():
                _montrer(report)
            else:
                relais.rapport.emit(report)
        except Exception:  # le handler de crash ne doit jamais crasher
            log.exception("Échec de la préparation du rapport de crash")

    sys.excepthook = _hook
