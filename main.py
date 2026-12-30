# Accio Launcher — Copyright (c) 2026 ASTeam — https://acciolauncher.be/
# GNU GPL v3 uniquement, avec des termes additionnels (article 7) qui valent pour
# tous les fichiers du dépôt : voir LICENSE et ADDITIONAL-TERMS.md.
import logging
import logging.handlers
import os
import sys
import traceback

from PyQt6.QtWidgets import QApplication, QMessageBox

from src.core.config import DEFAULT_LANGUAGE, LOG_DIR, migrer_arborescence

LOG_FILE = LOG_DIR / "accio_launcher.log"
# Identifiant de l'application sous Linux : nom du `.desktop` de l'AppImage
# (sans l'extension), et `app_id` de la fenêtre sous Wayland.
DESKTOP_ID = "be.acciolauncher.AccioLauncher"
LOG_MAX_BYTES = 5 * 1024 * 1024  # 5 Mo
LOG_BACKUP_COUNT = 3
_ETAT_APRES_MS = 8000


def _setup_logging() -> None:
    """Configure le logging : DEBUG dans le fichier (rotation), INFO dans la console."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)

    fmt = logging.Formatter("%(asctime)s [%(name)s] %(levelname)s: %(message)s")

    console = logging.StreamHandler(sys.stdout)
    console.setLevel(logging.INFO)
    console.setFormatter(fmt)
    root.addHandler(console)

    file_handler = logging.handlers.RotatingFileHandler(
        str(LOG_FILE), encoding="utf-8",
        maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUP_COUNT,
    )
    # INFO dans l'exe, DEBUG depuis les sources : en DEBUG, le journal qu'on demande
    # sur le Discord raconte surtout le décor. ACCIO_JOURNAL=debug rend le détail
    # sans republier.
    detaille = (not getattr(sys, "frozen", False)
                or os.environ.get("ACCIO_JOURNAL", "").lower() == "debug")
    file_handler.setLevel(logging.DEBUG if detaille else logging.INFO)
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)

    # En-tête de session : la version et le système, première question qu'on pose.
    from src.core.rapports import entete_de_session
    # ASCII : la console Windows est en cp1252 et refusait les filets « ─ ».
    root.info("%s", entete_de_session())
    if sys.platform != "win32":
        # Sous Linux, la seconde question est « avec quoi le jeu tourne-t-il ? ».
        from src.core.diagnostic import ligne_compatibilite
        try:
            root.info("%s", ligne_compatibilite())
        except Exception as exc:  # une ligne de journal n'empêche jamais de démarrer
            root.warning("Préfixe Wine illisible : %s", exc)

    # httpcore déverse tous les en-têtes HTTP en DEBUG — il remplirait à lui
    # seul la rotation de 5 Mo ; httpx garde sa ligne INFO « HTTP Request: … ».
    logging.getLogger("httpcore").setLevel(logging.INFO)


def _create_splash(faits_du_jour: bool):
    """Écran de démarrage de marque (cf. src/ui/splash.py).

    Les polices sont chargées ici parce que le splash est le tout premier
    élément peint : sans elles, son libellé d'état partirait en repli système.
    Le fait du jour est celui de la barre du bas, et se coupe avec elle.
    """
    from src.core import almanach
    from src.core.i18n import tr
    from src.ui.fonts import load_fonts
    from src.ui.splash import AccioSplash

    load_fonts()
    fait = almanach.fait_du_jour() if faits_du_jour else ""
    return AccioSplash(fait=tr(fait) if fait else "")


# Variables par lesquelles l'utilisateur règle lui-même l'échelle de Qt : une
# seule posée, et le launcher n'y touche pas.
_ECHELLE_DE_L_UTILISATEUR = ("QT_SCALE_FACTOR", "QT_SCREEN_SCALE_FACTORS",
                             "QT_ENABLE_HIGHDPI_SCALING")


def _plafonner_echelle(environ=None, mesurer=None) -> str | None:
    """Windows : pose `QT_SCALE_FACTOR` si la fenêtre minimale déborde de l'écran.

    À 175 % sur un 1920×1080, la zone de travail fait 1097×569 pixels logiques, moins
    que les 980×660 de `setMinimumSize` : le facteur ramène l'échelle juste assez
    (`window_chrome.echelle_plafonnee`). À poser AVANT `QApplication`, qui ne relit
    plus la variable ensuite. Rend la valeur posée, ou None. Rien sous Linux :
    appelé derrière `sys.platform`.
    """
    environ = os.environ if environ is None else environ
    if any(environ.get(nom) for nom in _ECHELLE_DE_L_UTILISATEUR):
        return None
    if mesurer is None:
        from src.core.win_utils import zone_de_travail_principale as mesurer
    zone = mesurer()
    if zone is None:
        return None
    from src.ui.window_chrome import echelle_plafonnee
    facteur = echelle_plafonnee(*zone)
    if facteur is None:
        return None
    environ["QT_SCALE_FACTOR"] = valeur = f"{facteur:.3f}"
    return valeur


def _sortir(code: int):
    """Quitte SANS finalisation de l'interpréteur, dès que `QApplication` existe.

    Pendant celle-ci, sip détruit les objets C++ restants dans un ordre qu'il ne
    maîtrise pas : violation d'accès mesurée à 2 fermetures sur 8, fenêtre déjà
    fermée, donc un plantage invisible mais réel. Rien n'est perdu à sauter cette
    étape : la config et les stats sont écrites dans `closeEvent`, les threads y sont
    arrêtés, le journal est vidé ici, et le dossier temporaire de l'exe est nettoyé
    par le processus parent de PyInstaller.
    """
    from src.core import arret_brutal
    arret_brutal.fermer()
    logging.shutdown()
    for flux in (sys.stdout, sys.stderr):
        if flux is not None:
            flux.flush()
    os._exit(code)


def main():
    # Tout premier : les modules du launcher importés ensuite se chargent à leur
    # premier usage (Python 3.15), et les modules d'extension Qt sont créés
    # maintenant, avant tout objet Qt (règle 5).
    from src.ui.imports_paresseux import activer as activer_imports_paresseux
    _paresseux = activer_imports_paresseux()

    # L'exe construit se vérifie et quitte (CI, `verification_exe`) : AVANT la
    # migration et le journal, qui écriraient chez l'utilisateur.
    from src.ui.verification_exe import demande as verification_demandee
    if (rapport := verification_demandee(sys.argv)) is not None:
        from src.ui.verification_exe import executer
        _sortir(executer(rapport))

    # Le vérificateur d'une course : rapport sur la sortie et à côté du journal, puis on quitte, sans
    # rien écrire chez l'utilisateur (l'exe n'a pas de console : le fichier `.verification.txt` est la trace).
    from src.core import course
    if (journal := course.demande_de_verification(sys.argv)) is not None:
        texte, code = course.rapport_verification(journal)
        if sys.stdout is not None:
            print(texte)
        try:
            journal.with_name(journal.name + ".verification.txt").write_text(texte + "\n", encoding="utf-8")
        except (OSError, ValueError):     # ValueError : aucun fichier nommé après l'option
            pass
        _sortir(code)

    # AVANT le logging : le journal s'ouvre dans `_Launcher/logs/`, et un
    # `RotatingFileHandler` qui tient l'ancien fichier ouvert empêcherait de le
    # déplacer. Avant `Config.exists()` aussi, sinon un `config.json` resté à
    # l'ancien emplacement passerait pour absent et l'assistant de premier
    # lancement rouvrirait chez quelqu'un qui a déjà huit jeux installés.
    try:
        _deplaces = migrer_arborescence()
    except OSError as exc:
        print(f"Migration de l'arborescence impossible : {exc}", file=sys.stderr)
        _deplaces = []

    try:
        _setup_logging()
    except OSError as exc:
        print(f"Impossible d'initialiser le logging : {exc}", file=sys.stderr)

    # Dès le journal ouvert : l'exe n'a pas de console, une erreur dans un fil s'y perdait.
    from src.core import arret_brutal
    arret_brutal.surveiller_les_fils()

    log = logging.getLogger(__name__)
    log.info("Imports paresseux : %s", "actifs" if _paresseux else "absents de cet interpréteur")
    if _deplaces:
        log.info("Arborescence rangée dans %s : %s",
                 LOG_DIR.parent.name, ", ".join(_deplaces))

    # Identité applicative explicite : groupement taskbar, icône et
    # notifications corrects (sinon Windows regroupe sous "python.exe" en dev).
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ASTeam.AccioLauncher")
        except (AttributeError, OSError):
            pass
        # Une échelle Windows élevée sur un petit écran : la fenêtre minimale
        # déborderait. La mesure n'empêche jamais de démarrer.
        try:
            _echelle = _plafonner_echelle()
        except Exception as exc:
            log.warning("Échelle de l'écran illisible : %s", exc)
            _echelle = None
        if _echelle:
            log.info("Échelle plafonnée à %s : 980×660 ne tenait pas dans l'écran principal",
                     _echelle)
    else:
        # Dans l'AppImage : ce que Qt lancera (xdg-open, le navigateur) ne doit
        # pas hériter des bibliothèques embarquées. Voir `compat`.
        from src.core.compat import assainir_environnement
        assainir_environnement()
        # Le FFmpeg de Qt décode en MATÉRIEL (VAAPI) : l'image reste dans la carte
        # graphique, et sans rendu GPU pour la recevoir, `QVideoFrame.toImage()` la
        # rend vide (le son sans l'image). Une valeur VIDE coupe le décodage
        # matériel ; une valeur de l'utilisateur reste la sienne.
        os.environ.setdefault("QT_FFMPEG_DECODING_HW_DEVICE_TYPES", "")

    try:
        app = QApplication(sys.argv)
        if sys.platform != "win32":
            # L'équivalent de l'AppUserModelID : sous Wayland, c'est CE nom, celui du
            # `.desktop` de l'AppImage, qui donne à la fenêtre son icône et son nom
            # dans le dock (`setWindowIcon` y est ignoré).
            app.setDesktopFileName(DESKTOP_ID)
        # Icône de TOUTE l'application, pas seulement de MainWindow : l'assistant de
        # premier lancement s'ouvre avant elle.
        from src.ui.utils import icone_application
        app.setWindowIcon(icone_application())
        # Écrans et mise à l'échelle : certains défauts n'existent qu'à 125 %.
        from src.core.diagnostic import ecran
        log.info("Écrans : %s", " ; ".join(
            ecran(e.size().width(), e.size().height(), e.devicePixelRatio())
            for e in app.screens()))
        # Écran branché sur la puce du processeur ? Lu en fond (DXGI, Windows), gardé.
        from src.core import ecran_branche
        ecran_branche.lancer()

        # La langue doit être active AVANT le premier texte affiché, celui du splash.
        from src.core.config import Config as _Config
        from src.core.i18n import set_language
        # Lue UNE fois pour tout le démarrage : rien ne l'écrit d'ici là.
        _cfg = _Config.load() if _Config.exists() else None
        set_language(_cfg.langue if _cfg is not None else DEFAULT_LANGUAGE)

        # L'anneau de focus doré ne doit apparaître qu'au clavier. Posé ici,
        # le filtre couvre aussi l'assistant de premier lancement.
        from src.ui.focus_visible import install as install_focus_clavier
        install_focus_clavier(app)

        # Les modes de l'écran se demandent une fois (42 ms à l'ouverture des réglages de HP4 à
        # HP6) : un écran branché ou retiré les fait redemander.
        from src.core import resolution_jeu
        for ecrans_changes in (app.screenAdded, app.screenRemoved, app.primaryScreenChanged):
            ecrans_changes.connect(lambda *_a: resolution_jeu.oublier_les_modes())

        # La manette rejoue ses appuis comme des touches : posée ici, elle
        # pilote aussi l'assistant de premier lancement.
        from src.ui import manette_nav
        manette_nav.install(
            app, _cfg.navigation_manette if _cfg is not None else True)

        # Rapport de crash en un clic : les exceptions non gérées dans les slots
        # affichent un dialogue copiable au lieu de tuer le process en silence.
        from src.ui.crash_dialog import install_excepthook
        install_excepthook()

        # Instance unique : un second lancement active la fenêtre existante et quitte.
        from src.ui.single_instance import SingleInstance
        from src.core import liste_saut
        # « Jouer à … » de l'icône Windows : le jeu demandé, relayé s'il y a déjà une fenêtre.
        jouer = liste_saut.id_demande(sys.argv)
        guard = SingleInstance()
        if not guard.try_acquire(jouer=jouer):
            _sortir(0)

        # Un plantage de Qt ne laisse rien à l'écran : le dire au démarrage suivant. AVANT `MainWindow`, pour que le
        # rapport s'ouvre aussi quand c'est elle qui plante.
        if (arret := arret_brutal.ouvrir()) is not None:
            from src.ui.crash_dialog import signaler_arret_brutal
            signaler_arret_brutal(arret)

        splash = _create_splash(_cfg.faits_du_jour if _cfg is not None else True)
        splash.show()
        # Les étapes affichées sont annoncées par le code qui les fait
        # (`src/core/demarrage.py`) : rien n'est simulé, et la ligne n'avance
        # que quand quelque chose commence réellement.
        app.processEvents()

        from src.core import demarrage
        from src.ui.main_window import MainWindow
        from src.ui.onboarding import OnboardingAnnule

        # Le splash bloquerait les dialogues de l'assistant : fermé avant MainWindow
        # au premier lancement, et pour la version courte montrée une fois à ceux
        # qui avaient le launcher avant le Choixpeau.
        from src.core.assistant import etapes_a_rattraper
        if _cfg is None:
            splash.close()
        else:
            if etapes_a_rattraper(_cfg.etapes_assistant, _cfg.theme, _cfg.trailers_optin):
                splash.close()

        try:
            window = MainWindow()
        except OnboardingAnnule:
            # L'assistant a été fermé sans aboutir. On n'écrit AUCUNE config et on ne
            # démarre pas : la croix reporte l'installation. Une config par défaut
            # rendrait `Config.exists()` vrai, et l'assistant ne reviendrait jamais.
            log.info("Premier lancement abandonné — aucune configuration écrite")
            splash.close()
            # Le Choixpeau a pu colorer la manette : elle resterait allumée.
            from src.core import manette
            if manette.allumee_par_nous():
                manette.eteindre()
            _sortir(0)
        guard.activate_requested.connect(window.bring_to_front)
        from src.ui import question_reprise, raccourci_jouer
        raccourci_jouer.brancher(window, guard)
        question_reprise.brancher(window)

        # `window.show()` déclenche la première mise en page ET le premier rendu
        # complet : 304 ms, la deuxième étape la plus coûteuse du démarrage. Elle a
        # donc sa propre étape, et l'écran se ferme sans « Prêt » (règle 107).
        demarrage.annoncer(demarrage.FENETRE)
        window.show()
        # Compté ICI et non à la construction de MainWindow : la suite de tests en
        # construit des dizaines.
        from src.core import stats as _stats
        _stats.enregistrer_demarrage()
        splash.finish(window)
        from PyQt6.QtCore import QTimer
        from src.core import etat_processus
        # Une fois tout chargé : les programmes qui s'accrochent au launcher le font à sa première image.
        QTimer.singleShot(_ETAT_APRES_MS, lambda: etat_processus.noter_en_fond("démarré"))
        if jouer:
            QTimer.singleShot(0, lambda: raccourci_jouer.jouer_demande(window, jouer))
        _sortir(app.exec())

    except Exception as exc:
        log.critical("Erreur fatale au démarrage : %s", exc, exc_info=True)
        try:
            from src.ui.crash_dialog import rapport_de_cette_session
            from src.core import rapports
            rapports.ecrire_plantage(rapport_de_cette_session(traceback.format_exc()))
        except Exception:
            log.warning("Rapport de plantage non écrit", exc_info=True)
        try:
            afficher_erreur_fatale(exc)
        except Exception:
            # L'échec de la boîte ne change pas l'issue, mais il dit que
            # l'utilisateur n'a rien vu à l'écran.
            log.warning("Boîte d'erreur fatale impossible à afficher",
                        exc_info=True)
        print(f"Erreur fatale : {exc}", file=sys.stderr)
        traceback.print_exc(file=sys.stderr)
        _sortir(1)


def afficher_erreur_fatale(exc: BaseException, fabrique=QMessageBox) -> bool:
    """La boîte d'un démarrage raté. Rend False quand rien ne peut s'afficher.

    Elle dit où trouver le journal, la première chose que demande l'aide sur le
    Discord. La langue est celle de la config si elle a eu le temps d'être posée, le
    français sinon : `tr` ne lève jamais.
    """
    if QApplication.instance() is None:
        return False
    from PyQt6.QtCore import Qt

    from src.core.i18n import tr
    boite = fabrique()
    boite.setWindowTitle("Accio Launcher")
    boite.setIcon(QMessageBox.Icon.Critical)
    boite.setTextFormat(Qt.TextFormat.PlainText)
    boite.setText(tr("Accio Launcher n'a pas pu démarrer."))
    boite.setInformativeText(tr(
        "Le détail est dans le journal :\n{}\n\nJoignez ce fichier à votre "
        "message sur le Discord.").format(LOG_FILE))
    boite.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    boite.setDetailedText(f"{type(exc).__name__}: {exc}")
    boite.addButton(tr("Fermer"), QMessageBox.ButtonRole.AcceptRole)
    boite.exec()
    return True


if __name__ == "__main__":
    main()
