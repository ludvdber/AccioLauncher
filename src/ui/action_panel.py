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
from src.ui.glow_button import ECART_DETAIL, GlowButton, TAILLE_ICONE, ECART_ICONE
from src.ui.icon_button import IconButton
from src.core.formatting import (
    format_size,
)
from src.ui.theme import current as palette_courante, themed
from src.ui.utils import clear_layout, open_url

# Largeur du bloc « bientôt disponible » : le bouton ET la note en dessous.
# Une seule constante parce que la hauteur de la note se calcule à cette
# largeur-là — deux valeurs qui divergent, et la note se fait rogner.
_COMING_SOON_W = 300
# L'action principale d'un jeu, d'un état à l'autre : le focus de l'une passe à l'autre.
_PRINCIPAUX = ("btnPlay", "btnDownload", "btnImport")

# Bornes du bouton d'action principal. Il suit son libellé (les traductions
# s'allongent) mais reste imposant quand il est court, et ne dépasse jamais la
# moitié d'un panneau d'info de 700 px.
_BOUTON_MIN_W = 240
_BOUTON_MAX_W = 460
_MARGE_BOUTON = 34   # respiration intérieure de part et d'autre du texte
# Bouton JOUER et engrenage à la même hauteur que TÉLÉCHARGER (piste A,
# 2026-10-09). À 48, l'espagnol de HP7 débordait de 2 px à 980×660.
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


# Largeur imposée : la hauteur d'un texte replié se calcule à cette largeur-là. Deux lignes au plus : quatre
# faisaient défiler la fiche en petite fenêtre (`tools/audit_geometrie.py`, CI du 2026-12-16).
_LARGEUR_URGENCE = 540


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
    """Panneau d'actions qui s'adapte à l'état du jeu (télécharger/installer/jouer)."""

    download_clicked = pyqtSignal()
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
    # L'onglet « Difficulté » (1.4, Ludo 2026-10-30), dernier de la rangée.
    # ABSENT là où aucun preset ne change encore rien : grisé sur HP3, il
    # passait pour un bouton cassé (Ludo, 2026-10-31 : « l'épée fonctionne pas »).
    difficulte_clicked = pyqtSignal()
    # « J'ai déjà le jeu » (1.6) : seulement quand une table d'empreintes décrit l'archive à installer.
    import_copie_clicked = pyqtSignal()
    # La course (1.5) : seulement là où le correctif installé la connaît (`mode_course.ini`).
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
        # Widget à part entière (`alert_banner.py`) : c'est lui qui décide du
        # message, qui élide le texte du catalogue et qui mesure sa hauteur.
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

        # 1.6.0 : le jeu complet se télécharge pour la dernière fois (Ludo, 2026-12-13 : « met quand même l'urgence »).
        # Part avec le lien qu'il accompagne.
        self._urgence = QLabel()
        self._urgence.setObjectName("urgenceJeuComplet")
        self._urgence.setFont(body_font(12))
        self._urgence.setWordWrap(True)
        self._urgence.setStyleSheet("color: #f0b27a; background: transparent;")
        self._urgence.hide()
        self._layout.addWidget(self._urgence)

        # Widgets dynamiques. La carte de progression vit tant que le jeu se
        # télécharge ou s'installe ; `phase_courante` dit où en est l'opération
        # quand la fiche se reconstruit en route (retour sur ce jeu).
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

        Rafraîchir à chaque activation de fenêtre reconstruirait les boutons à
        chaque alt-tab (et volerait le focus au passage) ; on ne le fait donc
        qu'après un clic sur « Installer », le seul cas où le résultat a pu
        changer.
        """
        if not self._alert.prerequis_attendu:
            return
        self._alert.oublier_attente()
        self.refresh()

    # ── Avertissements (affichés UNIQUEMENT en cas de manque) ──

    def alert_height(self) -> int:
        """Place prise par le bandeau, espacement du layout compris.

        Lue par `GameDetailView._position_info` pour raccourcir la description
        d'autant. L'espacement s'ajoute ICI et non dans le bandeau : c'est une
        propriété de CE layout, que le widget n'a pas à connaître.
        """
        hauteur = self._alert.hauteur_reservee()
        hauteur += self._layout.spacing() if hauteur else 0
        return hauteur if self._urgence.isHidden() else hauteur + self._urgence.height() + self._layout.spacing()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._alert.isVisible():
            self._alert.ajuster_hauteur()
        self._fit_coming_soon_note()

    def refresh(self) -> None:
        """Reconstruit le panneau selon l'état courant du jeu.

        Le focus passe au bouton équivalent du panneau neuf, anneau compris : changer de
        jeu avec ← / → depuis Jouer laissait le focus sur un bouton détruit, plus rien
        n'était cerclé, et il fallait 13 Tab pour revenir à Jouer (audit UI, 2026-11-13).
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
        Tab remontait des boutons à la description puis aux onglets (audit de Codex, 2026-12-12)."""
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
        # la chaîne, et Jouer n'arrivait qu'au 13e Tab (audit UI, 2026-11-13). Sans anneau.
        if not event.spontaneous() and not self._focus_pose:
            self._focus_pose = True
            QTimer.singleShot(0, self.focus_principal)

    def focus_principal(self) -> None:
        """Le focus à l'action principale (Jouer, Installer), sans anneau."""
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
        self._urgence.hide()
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
                self._build_downloading()
            case GameState.INSTALLING:
                self._build_installing()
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

    def update_part_info(self, current: int, total: int) -> None:
        if self._carte is not None:
            self._carte.regler_parties(current, total)

    def set_phase(self, phase: str) -> None:
        if self._carte is not None:
            self._carte.regler_phase(phase)

    # ── Construction des états ──

    def _build_not_installed(self) -> None:
        from src.core import import_preparation
        # 1.6 : un jeu que le catalogue décrit pour l'import s'importe d'abord. Le joueur apporte
        # sa copie, Accio ne télécharge que ce qui manque ; l'archive complète, tant qu'elle
        # existe, n'est plus qu'un lien discret (`_build_importer`).
        if self._game.import_ is not None and import_preparation.disponible(self._game):
            self._build_importer()
            return
        dl = self._game.current_download
        if dl is None or not dl.is_available:
            self._build_coming_soon()
            return
        # Le poids, et RIEN d'autre. Le bouton portait aussi une durée estimée
        # (« ≈ 18 s ») : elle allongeait le libellé jusqu'à le faire déborder,
        # et elle promettait un temps calculé sur la vitesse du DERNIER
        # téléchargement — une valeur qui n'a aucune raison de valoir encore.
        # Écartée à la demande de Ludo le 2026-08-20.
        # Le poids RÉEL de l'archive quand GitHub l'a publié, et non le
        # `size_mb` du catalogue : celui-ci est la taille du jeu une fois
        # INSTALLÉ, soit de 1,77 à 2,30 fois le téléchargement (mesuré sur les
        # six jeux en ligne). Le bouton promettait « 4,4 Go » là où la barre de
        # progression comptait ensuite jusqu'à 2,1 Go — l'interface se
        # contredisait d'un écran à l'autre. Repli sur le catalogue tant que
        # l'API n'a pas répondu.
        poids = self._manager.archive_size_mb(dl) or dl.size_mb
        # Reprise : le téléchargeur la fait depuis toujours (`.part` + Range),
        # mais RIEN ne le disait. Le bouton l'annonce quand — et seulement
        # quand — il y a réellement quelque chose à reprendre : c'est la règle
        # du projet, un état ne s'affiche que lorsqu'il DÉVIE de la normale.
        # Le CALCUL, lui, vit dans `GameManager.reprise` : la vignette du
        # carrousel l'affiche aussi, et deux seuils recopiés divergent.
        reprise = self._manager.reprise(self._game)
        # « INSTALLER », et le poids à côté, plus discret (audit UI, 2026-10-14).
        # « TÉLÉCHARGER — 4,6 GO » en grandes capitales dorées, c'était le faux
        # bouton des sites douteux (« fait vraiment virus », Ludo), et le tiret
        # cadratin faisait texte généré. Installer est ce que le clic accomplit
        # (télécharger, extraire, corriger), et le mot de Steam, GOG et Epic.
        # Deuxième passe le même jour (Ludo : « ressemble trop à un bouton virus
        # des sites internet ») : minuscules de Gelasio, pictogramme devant, fond
        # uni (`glow_button.py`), comme Steam et GOG.
        if reprise is not None:
            _, restant = reprise
            libelle = tr("Reprendre")
            detail = tr("{} restants").format(format_size(round(restant)))
        else:
            libelle = tr("Installer")
            detail = format_size(poids)
        # PLEIN, dans l'accent de la maison (ACT-055, 2026-10-08) : c'est l'action
        # principale d'un jeu absent, elle doit peser autant que le JOUER vert
        # d'un jeu installé. En contour, elle pesait MOINS que le DÉSINSTALLER
        # voisin. Texte sombre : du blanc sur l'or ne passe pas le contraste.
        btn = GlowButton(libelle, text_color=palette_courante().bg,
                         detail=detail, detail_font=body_font(14), icone="telechargement")
        btn.setObjectName("btnDownload")
        btn.setAccessibleName(tr("Installer {}").format(self._game.name) + f" ({detail})")
        btn.setFont(_police_action())
        # Largeur SUIVIE SUR LE CONTENU (libellé + détail) : les traductions
        # s'allongent.
        btn.setFixedSize(self._largeur_bouton(libelle, _police_action(),
                                              detail, body_font(14)), 46)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(self.download_clicked)
        # Le détail est le poids à télécharger ; la place prise sur le disque,
        # autre chiffre (règle 86), se dit ici tant que la ligne méta la tait.
        btn.setToolTip(tr("{} une fois installé").format(format_size(dl.size_mb)))
        if not self._online:
            # Le bandeau au-dessus dit pourquoi. Laisser le bouton actif ne
            # ferait qu'échanger une explication contre une erreur réseau
            # générique quelques secondes plus tard.
            btn.setEnabled(False)
            btn.setToolTip(tr("Hors ligne : une connexion est nécessaire pour télécharger."))
        self._action_layout.addWidget(btn)
        self._ajouter_import_copie()

    def _build_importer(self) -> None:
        """« Importer mon jeu » en action principale, l'aide du Discord juste dessous.

        Le bouton garde la place, la couleur et la taille d'« Installer » (maquette validée,
        `Main.dc.html`) : seuls le verbe et le pictogramme du disque changent. La seconde
        ligne porte le Discord, toujours visible (Ludo, 2026-12-11 : conseiller l'aide du
        Discord partout), et l'archive complète tant que le catalogue la publie encore.
        """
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
        if not self._online:
            btn.setEnabled(False)
            btn.setToolTip(tr("Hors ligne : une connexion est nécessaire pour importer."))
        self._action_layout.addWidget(btn)

        aide = lien(tr("Besoin d'aide ? Le Discord répond"))
        aide.setStyleSheet(feuille_de_style())     # le panneau n'a pas la feuille des pages
        aide.setProperty("role", "discordImport")   # le nom d'objet reste « lien » : la feuille le vise
        aide.setToolTip(tr("Ouvrir le Discord"))
        aide.clicked.connect(lambda: open_url(DISCORD_URL))
        self._update_row_layout.addWidget(aide)
        dl = self._game.current_download
        if dl is not None and dl.is_available:
            poids = self._manager.archive_size_mb(dl) or dl.size_mb
            complet = lien(tr("Télécharger le jeu complet · {}").format(format_size(poids)), discret=True)
            complet.setProperty("role", "jeuComplet")
            complet.setStyleSheet(feuille_de_style())
            complet.setEnabled(self._online)
            complet.clicked.connect(self.download_clicked)
            self._update_row_layout.addWidget(complet)
            self._urgence.setText(tr(
                "Dernière occasion : pour des raisons de droits d'auteur, ce téléchargement va disparaître. "
                "Il faudra importer votre copie, avec l'aide du Discord."))
            self._urgence.setFixedSize(_LARGEUR_URGENCE, self._urgence.heightForWidth(_LARGEUR_URGENCE))
            self._urgence.show()
        self._update_row.show()

    def _ajouter_import_copie(self) -> None:
        from src.core import import_preparation
        if not import_preparation.disponible(self._game):
            return
        lien_import = lien(tr("J'ai déjà le jeu"), discret=True)
        lien_import.setProperty("role", "importCopie")
        lien_import.setStyleSheet(feuille_de_style())
        lien_import.setToolTip(tr("Votre disque, son image ou un dossier installé : seuls les fichiers identiques aux "
                                  "nôtres sont repris, le reste se télécharge."))
        lien_import.setEnabled(self._online)
        lien_import.clicked.connect(self.import_copie_clicked)
        self._action_layout.addWidget(lien_import)

    def _largeur_bouton(self, libelle: str, police, detail: str = "",
                        police_detail=None) -> int:
        """Largeur qu'il faut au bouton pour afficher `libelle` (et son détail) en entier.

        Bornée des deux côtés : jamais moins que la largeur historique (le
        bouton principal doit rester imposant même avec un libellé court),
        jamais plus que la place réellement disponible dans le panneau — sans
        quoi on remplacerait une troncature par un débordement.
        """
        besoin = (QFontMetrics(police).horizontalAdvance(libelle) + _MARGE_BOUTON
                  + TAILLE_ICONE + ECART_ICONE)
        if detail:
            besoin += ECART_DETAIL + QFontMetrics(police_detail or police).horizontalAdvance(detail)
        dispo = self._action_container.width() or self.width()
        plafond = max(_BOUTON_MIN_W, dispo) if dispo else _BOUTON_MAX_W
        return max(_BOUTON_MIN_W, min(besoin, plafond, _BOUTON_MAX_W))

    def _build_coming_soon(self) -> None:
        """Jeu au catalogue dont aucune archive n'est encore publiée.

        Un bouton désactivé plutôt qu'un bouton actif qui échoue : le message
        d'erreur générique accusait la connexion de l'utilisateur alors que le
        launcher fonctionne très bien — c'est le catalogue qui est en avance
        sur les archives.
        """
        # En colonne, et non côte à côte : à droite d'un bouton de 300 px fixes
        # il ne restait que ~266 px pour une phrase qui en réclame 428, et elle
        # était coupée en plein mot — à TOUTES les tailles de fenêtre.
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
        # La note prend la LARGEUR RÉELLE du panneau, pas les 300 px du bouton.
        # Contrainte à 300 px elle passait sur deux lignes, et le layout ne lui
        # accordait que la hauteur d'une seule (32 px pour 38 nécessaires) : le
        # bas de la seconde ligne était tranché — le jambage du « g » de
        # « ligne », pareil en espagnol. À la largeur du panneau la phrase tient
        # sur une ligne, ce qui supprime la troncature ET rend la zone d'action
        # plus courte qu'avant.
        self._coming_soon_note = note
        self._action_layout.addWidget(note)
        self._fit_coming_soon_note()

    def _fit_coming_soon_note(self) -> None:
        """Donne à la note la hauteur que son texte réclame à sa largeur réelle.

        Un QLabel en `wordWrap` posé dans un layout reçoit la hauteur de son
        `sizeHint`, calculée à une largeur qui n'est pas la sienne. Il faut donc
        la lui imposer — et remettre le minimum à zéro avant de mesurer, sinon
        la valeur ne fait que cliqueter vers le haut à chaque redimensionnement.
        """
        note = self._coming_soon_note
        if note is None:
            return
        # Le layout est en AlignLeft : sans largeur imposée, la note reste à la
        # largeur du bouton (300 px) et repasse sur deux lignes. On lui donne la
        # largeur réelle du conteneur, puis la hauteur qu'elle réclame À CETTE
        # largeur-là. Les deux vont ensemble : mesurer à une largeur qu'on
        # n'applique pas, c'est exactement ce qui produisait la troncature.
        largeur = max(_COMING_SOON_W, self._action_container.width())
        note.setFixedWidth(largeur)
        note.setMinimumHeight(0)
        note.setMinimumHeight(note.heightForWidth(largeur))

    def _build_downloading(self) -> None:
        self._build_progression("download")

    def _build_installing(self) -> None:
        self._build_progression("install")

    def _build_progression(self, par_defaut: str) -> None:
        """La carte de progression à la place du bouton (`carte_progression.py`)."""
        phase = self.phase_courante() or par_defaut
        self._carte = CarteProgression(phase)
        self._carte.annuler.connect(self.cancel_clicked)
        self._action_layout.addWidget(self._carte, stretch=1)
        # Rebâtie en route : elle reprend les derniers chiffres au lieu de 0 %.
        chiffres = self.progression_courante()
        if "parties" in chiffres:
            self._carte.regler_parties(*chiffres["parties"])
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

        # Plus de DÉSINSTALLER ici (ACT-055, 2026-10-08) : deuxième bouton de la
        # rangée, il passait avant l'engrenage qui ouvre tout le reste. Il vit
        # dans la rubrique « Fichiers du jeu » de l'engrenage, à côté de
        # « Réparer » ; la confirmation, elle, n'a pas bougé.
        # Engrenage sur TOUT jeu installé. Il n'apparaissait qu'avec une langue
        # à choisir, donc sur HP1 seul, alors que la fenêtre porte toujours les
        # fichiers du jeu (versions, réparation, dossier) et, pour HP4-HP7b, les
        # captures et les réglages du correctif — inatteignables autrement
        # (Ludo, 2026-09-27). La rubrique « Langue » s'y cache quand il n'y a
        # pas de langue à régler. Roue DESSINÉE (SVG Phosphor), plus U+2699. Ce caractère était réputé
        # sûr parce que sa propriété Unicode est `Emoji_Presentation=No` — mais
        # la propriété dit ce que le caractère DEMANDE, pas ce que la chaîne de
        # repli de Windows lui DONNE. Mesuré le 2026-08-26 en le rendant en anti-crénelage
        # niveaux de gris : 49 % de pixels colorés, contre 0 % pour une lettre
        # et 22 % pour 🔊 pris comme témoin. Il partait donc en couleur, comme
        # le haut-parleur de la barre audio, et plus franchement encore.
        # Le folio n'est plus un bouton ici : il faisait passer le temps de
        # jeu sous la rangée (Ludo, 2026-10-14). Il est dans la ligne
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
            recommended = self._manager.version_visee(self._game)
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
        # fiche qu'en Normal (audit UI acc5, 2026-11-13). Au repos, elle reste discrète.
        courant = dp.courant(dp.lire(game, config, ini, idents), idents, dp.une_vie_active(game, config))
        nom = tr("Sur mesure") if courant == dp.SUR_MESURE else tr(dp.PAR_IDENT[courant].nom)
        btn = _BoutonIcone("epee", vif=courant != "normal")
        btn.setObjectName("boutonDifficulte")
        btn.setAccessibleName(tr("Difficulté de {} : {}").format(game.name, nom))
        btn.setToolTip(tr("Difficulté") if courant == "normal" else tr("Difficulté : {}").format(nom))
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(self.difficulte_clicked)
        self._action_layout.addWidget(btn)
        self._btn_difficulte = btn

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
        # promet pas la musique (audit UI f48).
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
