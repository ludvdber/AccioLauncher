"""Panneau d'actions dynamique — boutons et barres de progression selon l'état du jeu."""

from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFontMetrics
from PyQt6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from src.core import reprise, une_vie
from src.core.game_data import GameData
from src.core.game_manager import GameManager, GameState
from src.core.i18n import tr
from src.core.liens import DISCORD_URL
from src.ui import focus_visible
from src.ui.composants import feuille_de_style, lien, transparent
from src.ui.alert_banner import AlertBanner
from src.ui.carte_progression import CarteProgression
from src.ui.fonts import cinzel, body_font
from src.ui.glow_button import GlowButton, TAILLE_ICONE, ECART_ICONE
from src.ui.icon_button import IconButton
from src.ui.theme import current as palette_courante, themed
from src.ui.utils import clear_layout, open_url

# Largeur du bloc « bientôt disponible » : le bouton ET la note en dessous, dont la
# hauteur se calcule à cette largeur-là.
_COMING_SOON_W = 300
# L'action principale d'un jeu, d'un état à l'autre : le focus de l'une passe à l'autre.
_PRINCIPAUX = ("btnPlay", "btnImport")

# Bornes du bouton d'action principal. Il suit son libellé (les traductions
# s'allongent) mais reste imposant quand il est court, et ne dépasse jamais la
# moitié d'un panneau d'info de 700 px.
_BOUTON_MIN_W = 240
_BOUTON_MAX_W = 460
_MARGE_BOUTON = 34   # respiration intérieure de part et d'autre du texte
# Bouton JOUER et engrenage à la même hauteur qu'IMPORTER. À 48, l'espagnol de HP7
# débordait de 2 px à 980×660.
_HAUTEUR_JOUER = 46
_VERT_JOUER = "#2b8c53"
_CADRE_ICONES = "#8a8aaa"
# Le gris de la ligne méta : au gris du cadre, celui de « BIENTÔT DISPONIBLE »
# désactivé, ces boutons se lisaient comme inactifs à côté du vert plein.
_ENCRE_ICONES = "#b4b4d0"


def _police_action():
    """Le libellé des boutons d'action : Gelasio gras, en minuscules."""
    police = body_font(15)
    police.setBold(True)
    return police


class _BoutonIcone(IconButton):
    """Bouton encadré de la rangée : le contour reste discret, l'encre se lit. `vif` : un
    état qui dévie de l'habituel (la difficulté hors Normal), cadre et encre à l'accent."""

    def __init__(self, icone: str, second: str | None = None, *, vif: bool = False) -> None:
        super().__init__(icone, taille=_HAUTEUR_JOUER,
                         cadre=palette_courante().accent if vif else _CADRE_ICONES, second=second)
        self._vif = vif

    def _encre(self, actif: bool) -> QColor:
        return super()._encre(actif) if actif or self._vif else QColor(_ENCRE_ICONES)


class ActionPanel(QWidget):
    """Panneau d'actions qui s'adapte à l'état du jeu (importer, mettre à jour, jouer)."""

    cancel_clicked = pyqtSignal()
    play_clicked = pyqtSignal()
    update_clicked = pyqtSignal()
    settings_requested = pyqtSignal()   # « Changer de dossier » depuis l'alerte disque
    # « Installer » les composants manquants (Windows : installateur intégré ;
    # Linux : préfixe Wine).
    preparation_requested = pyqtSignal()
    # Engrenage : les réglages du jeu (langue, image, touches…).
    game_settings_clicked = pyqtSignal()
    # Les Collections du jeu (musique, cinématiques, captures) : deux
    # pictogrammes à côté de l'engrenage.
    medias_clicked = pyqtSignal()
    # L'onglet « Difficulté », dernier de la rangée. ABSENT là où aucun preset ne
    # change rien : grisé, il passait pour un bouton cassé.
    difficulte_clicked = pyqtSignal()
    # « Importer mon jeu » : la page « Apporter votre copie ».
    import_copie_clicked = pyqtSignal()
    # La course : seulement là où le correctif installé la connaît (`mode_course.ini`).
    course_clicked = pyqtSignal()

    def __init__(self, manager: GameManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._focus_pose = False         # le premier focus, posé une fois (`showEvent`)
        # Le dernier contrôle de la fiche AU-DESSUS du panneau (le Folio, « Lire la suite ») : Tab passe de lui aux
        # boutons du panneau (`_ordonner`). Posé par la fiche.
        self.precede: Callable[[], QWidget | None] = lambda: None
        self._manager = manager
        self._game: GameData | None = None
        transparent(self)
        self.setSizePolicy(
            self.sizePolicy().horizontalPolicy(),
            self.sizePolicy().verticalPolicy(),
        )

        # État réseau et prérequis. Optimistes par défaut : tant que rien ne
        # prouve un problème, on n'en invente pas un.
        self._online = True
        # Détruit et reconstruit à chaque `refresh` : jamais de `hasattr`,
        # tout membre existe dès `__init__`.
        self._btn_reglages = None

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(8)

        # Bandeau d'avertissement, AU-DESSUS des boutons : on le lit avant d'agir.
        self._alert = AlertBanner(manager, self)
        self._alert.setFont(body_font(12))
        self._alert.settings_requested.connect(self.settings_requested)
        self._alert.preparation_requested.connect(self.preparation_requested)
        self._alert.masque.connect(self.refresh)
        self._layout.addWidget(self._alert)

        # Ligne principale des boutons
        self._action_container = QWidget()
        transparent(self._action_container)
        self._action_layout = QHBoxLayout(self._action_container)
        self._action_layout.setContentsMargins(0, 0, 0, 0)
        self._action_layout.setSpacing(14)
        self._action_layout.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self._layout.addWidget(self._action_container)

        # Ligne de mise à jour
        self._update_row = QWidget()
        transparent(self._update_row)
        self._update_row.hide()
        self._update_row_layout = QHBoxLayout(self._update_row)
        self._update_row_layout.setContentsMargins(0, 0, 0, 0)
        self._update_row_layout.setSpacing(8)
        self._update_row_layout.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self._layout.addWidget(self._update_row)

        # La carte de progression vit tant qu'une opération sur le jeu tourne ;
        # `phase_courante` dit où elle en est quand la fiche se reconstruit en route.
        self._carte: CarteProgression | None = None
        self.phase_courante = lambda: ""
        # Et ses derniers chiffres (`GameOperations.derniere_progression`).
        self.progression_courante = lambda: {}
        # Note « bientôt disponible » : sa hauteur se recalcule à chaque
        # redimensionnement, donc on garde la référence (cf. _fit_coming_soon_note).
        self._coming_soon_note: QLabel | None = None

    def set_game(self, game: GameData | None) -> None:
        self._game = game

    def set_online(self, online: bool) -> None:
        """Reçoit le diagnostic réseau de l'UpdateChecker."""
        if online == self._online:
            return
        self._online = online
        self.refresh()

    def recheck_prerequisites(self) -> None:
        """Re-teste les prérequis au retour dans la fenêtre — sans rien faire
        si l'utilisateur n'est jamais parti en installer un.

        Reconstruire à chaque activation volerait le focus à chaque alt-tab.
        """
        if not self._alert.prerequis_attendu:
            return
        self._alert.oublier_attente()
        self.refresh()

    # ── Avertissements (affichés UNIQUEMENT en cas de manque) ──

    def alert_height(self) -> int:
        """Place prise par le bandeau, espacement du layout compris.

        Lue par `GameDetailView._position_info` pour raccourcir la description
        d'autant. L'espacement est une propriété de CE layout, d'où l'ajout ici.
        """
        hauteur = self._alert.hauteur_reservee()
        return hauteur + self._layout.spacing() if hauteur else 0

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._alert.isVisible():
            self._alert.ajuster_hauteur()
        self._fit_coming_soon_note()

    def refresh(self) -> None:
        """Reconstruit le panneau selon l'état courant du jeu.

        Le focus passe au bouton équivalent du panneau neuf, anneau compris : sinon, changer
        de jeu avec ← / → depuis Jouer laisse le focus sur un bouton détruit.
        """
        focus = QApplication.focusWidget()
        garde = focus.objectName() if focus is not None and self.isAncestorOf(focus) else ""
        anneau = bool(garde) and bool(focus.property(focus_visible.PROPRIETE))
        self._refaire()
        self._ordonner()
        if garde:
            # Au tour suivant : un bouton neuf ne s'affiche qu'après son ajout au layout.
            QTimer.singleShot(0, lambda: self._rendre_focus(garde, anneau))

    def _ordonner(self) -> None:
        """Range les contrôles du panneau juste après `precede()` dans l'ordre de Tab. Qt met un widget neuf en fin
        de chaîne : les boutons refaits à chaque `refresh` passaient avant « Lire la suite », plus haut à l'écran, et
        Tab remontait des boutons à la description puis aux onglets."""
        avant = self.precede()
        if avant is None:
            return
        # Un bouton neuf n'est montré qu'au tour suivant ; un bouton retiré est masqué EXPRÈS, en attente de destruction.
        for w in self.findChildren(QWidget):
            retire = w.isHidden() and w.testAttribute(Qt.WidgetAttribute.WA_WState_ExplicitShowHide)
            if w.focusPolicy() & Qt.FocusPolicy.TabFocus and not retire:
                QWidget.setTabOrder(avant, w)
                avant = w

    def showEvent(self, event) -> None:
        super().showEvent(event)
        # Le premier focus va à l'action du jeu : Qt le posait sur le premier contrôle de
        # la chaîne, et Jouer n'arrivait qu'au 13e Tab. Sans anneau.
        if not event.spontaneous() and not self._focus_pose:
            self._focus_pose = True
            QTimer.singleShot(0, self.focus_principal)

    def focus_principal(self) -> None:
        """Le focus à l'action principale (Jouer, Importer), sans anneau."""
        self._rendre_focus(_PRINCIPAUX[0], False)

    def _rendre_focus(self, nom: str, anneau: bool) -> None:
        vivants = [b for b in self.findChildren(QPushButton) if b.isVisible()]
        noms = _PRINCIPAUX if nom in _PRINCIPAUX else (nom,)
        cible = next((b for b in vivants if b.objectName() in noms), None)
        if cible is None:
            return
        cible.setFocus(Qt.FocusReason.OtherFocusReason)
        if anneau:
            focus_visible.marquer(cible)

    def _refaire(self) -> None:
        self._clear_layout(self._action_layout)
        self._clear_layout(self._update_row_layout)
        self._update_row.hide()
        self._carte = None
        self._coming_soon_note = None
        self._btn_reglages = None
        self._action_layout.setDirection(QHBoxLayout.Direction.LeftToRight)
        self._action_layout.setSpacing(14)

        if self._game is None:
            self._alert.hide()
            return

        state = self._manager.get_state(self._game.id)
        self._alert.mettre_a_jour(self._game, state, online=self._online)
        match state:
            case GameState.NOT_INSTALLED:
                self._build_not_installed()
            case GameState.DOWNLOADING:
                self._build_progression()
            case GameState.INSTALLED:
                self._build_installed()

    # ── Callbacks de progression ──

    def update_download_progress(self, downloaded: int, total: int,
                                   speed: float, eta_seconds: float) -> None:
        if self._carte is not None:
            self._carte.regler_telechargement(downloaded, total, speed, eta_seconds)

    def update_install_progress(self, pct: int) -> None:
        if self._carte is not None:
            self._carte.regler_installation(pct)

    def set_phase(self, phase: str) -> None:
        if self._carte is not None:
            self._carte.regler_phase(phase)

    # ── Construction des états ──

    def _build_not_installed(self) -> None:
        if self._game.importable:
            self._build_importer()
        else:
            self._build_coming_soon()

    def _build_importer(self) -> None:
        """« Importer mon jeu » en action principale, l'aide du Discord juste dessous.

        PLEIN, dans l'accent de la maison : c'est l'action principale d'un jeu absent, elle pèse autant que le JOUER
        vert d'un jeu installé. Le Discord reste toujours visible.
        """
        from src.core import import_preparation     # différé : le lecteur Rust, inutile au démarrage
        libelle = tr("Importer mon jeu")
        btn = GlowButton(libelle, text_color=palette_courante().bg, icone="disque")
        btn.setObjectName("btnImport")
        btn.setAccessibleName(tr("Importer {}").format(self._game.name))
        btn.setFont(_police_action())
        btn.setFixedSize(self._largeur_bouton(libelle, _police_action()), 46)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setToolTip(tr("Votre disque, son image ou un dossier installé : seuls les fichiers qui manquent "
                          "se téléchargent."))
        btn.clicked.connect(self.import_copie_clicked)
        # La table d'empreintes d'un catalogue neuf arrive au démarrage, avec le réseau : sans elle, rien à comparer.
        if not self._online or not import_preparation.disponible(self._game):
            btn.setEnabled(False)
            btn.setToolTip(tr("Hors ligne : une connexion est nécessaire pour importer."))
        self._action_layout.addWidget(btn)

        aide = lien(tr("Besoin d'aide ? Le Discord répond"))
        aide.setStyleSheet(feuille_de_style())     # le panneau n'a pas la feuille des pages
        aide.setProperty("role", "discordImport")   # le nom d'objet reste « lien » : la feuille le vise
        aide.setToolTip(tr("Ouvrir le Discord"))
        aide.clicked.connect(lambda: open_url(DISCORD_URL))
        self._update_row_layout.addWidget(aide)
        self._update_row.show()

    def _largeur_bouton(self, libelle: str, police) -> int:
        """Largeur qu'il faut au bouton pour afficher `libelle` en entier.

        Jamais moins que `_BOUTON_MIN_W` (le bouton principal reste imposant),
        jamais plus que la place disponible dans le panneau.
        """
        besoin = (QFontMetrics(police).horizontalAdvance(libelle) + _MARGE_BOUTON
                  + TAILLE_ICONE + ECART_ICONE)
        dispo = self._action_container.width() or self.width()
        plafond = max(_BOUTON_MIN_W, dispo) if dispo else _BOUTON_MAX_W
        return max(_BOUTON_MIN_W, min(besoin, plafond, _BOUTON_MAX_W))

    def _build_coming_soon(self) -> None:
        """Jeu annoncé au catalogue, pas encore importable : un bouton désactivé plutôt qu'un bouton qui échoue."""
        # En colonne, et non côte à côte : à droite d'un bouton de 300 px il ne
        # reste que ~266 px pour une phrase qui en réclame 428.
        self._action_layout.setDirection(QVBoxLayout.Direction.TopToBottom)
        self._action_layout.setSpacing(6)

        btn = QPushButton(tr("BIENTÔT DISPONIBLE"))
        btn.setObjectName("btnComingSoon")
        btn.setEnabled(False)
        btn.setFont(cinzel(13, bold=True))
        btn.setFixedSize(_COMING_SOON_W, 46)
        btn.setStyleSheet(themed(
            "QPushButton { background: rgba(255,255,255,0.04); color: #8a8aaa;"
            " border: 1px solid #2c3e6b; border-radius: 6px; }"
        ))
        self._action_layout.addWidget(btn)

        note = QLabel(tr("Les fichiers de ce jeu ne sont pas encore en ligne."))
        note.setObjectName("comingSoonNote")
        note.setFont(body_font(12))
        note.setWordWrap(True)   # ceinture ET bretelles : traductions plus longues
        note.setStyleSheet("color: #8a8aaa; background: transparent;")
        # La note prend la LARGEUR RÉELLE du panneau, pas les 300 px du bouton : elle
        # y tient sur une ligne, au lieu de deux dont la seconde était rognée.
        self._coming_soon_note = note
        self._action_layout.addWidget(note)
        self._fit_coming_soon_note()

    def _fit_coming_soon_note(self) -> None:
        """Donne à la note la hauteur que son texte réclame à sa largeur réelle.

        Un QLabel en `wordWrap` posé dans un layout reçoit la hauteur de son
        `sizeHint`, calculée à une largeur qui n'est pas la sienne. On remet le
        minimum à zéro avant de mesurer, sinon la valeur ne fait que monter.
        """
        note = self._coming_soon_note
        if note is None:
            return
        # Le layout est en AlignLeft : sans largeur imposée, la note reste à celle du
        # bouton. On impose les deux ensemble, la hauteur se mesure À CETTE largeur.
        largeur = max(_COMING_SOON_W, self._action_container.width())
        note.setFixedWidth(largeur)
        note.setMinimumHeight(0)
        note.setMinimumHeight(note.heightForWidth(largeur))

    def _build_progression(self) -> None:
        """La carte de progression à la place du bouton (`carte_progression.py`)."""
        phase = self.phase_courante() or "download"
        self._carte = CarteProgression(phase)
        self._carte.annuler.connect(self.cancel_clicked)
        self._action_layout.addWidget(self._carte, stretch=1)
        # Rebâtie en route : elle reprend les derniers chiffres au lieu de 0 %.
        chiffres = self.progression_courante()
        if phase == "download" and "telechargement" in chiffres:
            self._carte.regler_telechargement(*chiffres["telechargement"])
        elif phase in ("install", "controle") and "installation" in chiffres:
            self._carte.regler_installation(*chiffres["installation"])

    def _build_installed(self) -> None:
        # « REPRENDRE » seulement quand le clic reprend vraiment la partie (HP1 à
        # HP3, option active ; en une seule vie, celle du mode, HP2 toujours) :
        # ailleurs, le même bouton ouvre le menu du jeu.
        config = self._manager.config
        joue = une_vie.pour_la_partie(self._game, config.install_path)
        impose = une_vie.arguments(joue)
        reprend = (impose == une_vie.REPRISE_HP2 if impose is not None
                   else bool(config.reprise.get(self._game.id, False) and reprise.reprise_possible(joue)))
        libelle = tr("Reprendre") if reprend else tr("Jouer")
        # Vert MAT : le `#2ecc71` vif d'avant était l'autre moitié du code des
        # faux boutons. 4,2 de contraste avec le blanc (gras 15 pt : seuil 3).
        btn_play = GlowButton(libelle, glow_color=_VERT_JOUER, style="filled",
                              bg_stops=(_VERT_JOUER,) * 3, text_color="#ffffff", icone="play")
        btn_play.setObjectName("btnPlay")
        btn_play.setAccessibleName((tr("Reprendre {}") if reprend else tr("Jouer à {}")).format(self._game.name))
        btn_play.setFont(_police_action())
        btn_play.setFixedSize(200, _HAUTEUR_JOUER)
        btn_play.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_play.clicked.connect(self.play_clicked)
        self._action_layout.addWidget(btn_play)

        # Engrenage sur TOUT jeu installé : la fenêtre porte toujours les fichiers du
        # jeu (versions, réparation, dossier, désinstallation). Roue DESSINÉE (SVG),
        # pas U+2699, que Windows rend en couleur. Le folio est dans la ligne
        # d'indices, à côté de la version (`InfoPanel._refresh_indices`).
        btn_reglages = _BoutonIcone("reglages")
        btn_reglages.setObjectName("btnGameSettings")
        btn_reglages.setAccessibleName(
            tr("Réglages de {}").format(self._game.name))
        btn_reglages.setToolTip(tr("Réglages du jeu"))
        btn_reglages.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_reglages.clicked.connect(self.game_settings_clicked)
        self._action_layout.addWidget(btn_reglages)
        self._btn_reglages = btn_reglages
        self._ajouter_medias()
        self._ajouter_difficulte()
        self._ajouter_course()

        if self._manager.has_update(self._game.id):
            installed_ver = self._manager.installed_version(self._game.id) or "?"
            recommended = self._game.version_importee
            lbl = QLabel(tr("Mise à jour disponible : v{} → v{}").format(installed_ver, recommended))
            lbl.setFont(body_font(12))
            lbl.setStyleSheet(themed("color: #d6a72c; background: transparent;"))
            link = lien(tr("Mettre à jour"))
            link.setStyleSheet(feuille_de_style())     # le panneau n'a pas la feuille des pages
            link.clicked.connect(self.update_clicked)
            self._update_row_layout.addWidget(lbl)
            self._update_row_layout.addWidget(link)
            self._update_row.show()

    def _ajouter_difficulte(self) -> None:
        from src.core import difficulte_presets as dp
        from src.core import reglages_correctif
        game = self._game
        ini = (reglages_correctif.ini_du_correctif(
            self._manager.config.install_path / Path(game.executable).parent)
            if game.fix_settings else None)
        config = self._manager.config
        idents = dp.idents_du_jeu(game, ini)
        if not any(p.ident != "normal" for p in dp.proposes(game, config, idents)):
            return
        # L'épée dit le niveau quand il n'est pas Normal : une partie en Hardcore avait la même
        # fiche qu'en Normal. Au repos, elle reste discrète.
        courant = dp.courant(dp.lire(game, config, ini, idents), idents, dp.une_vie_active(game, config))
        nom = tr("Sur mesure") if courant == dp.SUR_MESURE else tr(dp.PAR_IDENT[courant].nom)
        btn = _BoutonIcone("epee", vif=courant != "normal")
        btn.setObjectName("boutonDifficulte")
        btn.setAccessibleName(tr("Difficulté de {} : {}").format(game.name, nom))
        btn.setToolTip(tr("Difficulté") if courant == "normal" else tr("Difficulté : {}").format(nom))
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(self.difficulte_clicked)
        self._action_layout.addWidget(btn)

    def _ajouter_course(self) -> None:
        # Sur tout jeu installé qui a une course, même si son correctif est trop ancien pour chronométrer :
        # la page de la course le dit et propose la mise à jour, plutôt qu'un chrono absent sans raison.
        from src.core import mode_course
        if not mode_course.propose(self._game):
            return
        btn = _BoutonIcone("chrono")
        btn.setObjectName("boutonCourse")
        btn.setToolTip(tr("Course chronométrée"))
        btn.setAccessibleName(tr("Course chronométrée de {}").format(self._game.name))
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(self.course_clicked)
        self._action_layout.addWidget(btn)

    def _ajouter_medias(self) -> None:
        from src.ui.mediatheque import a_de_la_musique, a_des_medias
        if not a_des_medias(self._game.id):
            return
        # HP7 et HP8 n'ont que des cinématiques : la pellicule, pas la note, et une bulle qui ne
        # promet pas la musique.
        musique = a_de_la_musique(self._game.id)
        btn = _BoutonIcone("musique" if musique else "film", second="images")
        btn.setObjectName("boutonMedias")
        contenu = (tr("La musique, les cinématiques et les captures du jeu") if musique
                   else tr("Les cinématiques et les captures du jeu"))
        btn.setToolTip(contenu)
        btn.setAccessibleName(tr("Collections : {}").format(contenu))
        btn.clicked.connect(self.medias_clicked)
        self._action_layout.addWidget(btn)

    @staticmethod
    def _clear_layout(layout) -> None:
        clear_layout(layout)
