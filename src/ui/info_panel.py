"""Panneau d'informations du jeu — titre, metadata, description, version."""

import logging
import threading
from datetime import datetime
from html import escape
from pathlib import Path

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon
from PyQt6.QtWidgets import (
    QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QSpacerItem, QVBoxLayout, QWidget,
)

from src.core import folio, sauvegardes
from src.core.game_data import GameData
from src.core.game_manager import GameManager
from src.core.i18n import get_language, tr
from src.ui.composants import ECART_PICTO, feuille_de_style, filtre, picto_espace, transparent
from src.ui.clickable_label import ClickableLabel
from src.ui.fonts import cinzel, body_font
from src.ui.icon_button import pixmap_icone
from src.ui.resume_partie import BlocFolio, cartes_eventail, lieu_resume, lire_resume, phrase_derniere_partie
from src.ui.theme import current as current_theme, themed
from src.core.formatting import format_duree_compacte, format_size

log = logging.getLogger(__name__)

# Largeurs de CONFORT, toujours rabotées à la place réelle : figées, elles
# débordaient sous ~1100 px de fenêtre.
_TITLE_MAX_W = 600
_DESC_MAX_W = 520
# Crans de réduction du titre (px) et plancher. Un seul cran suffit au pire cas
# (espagnol HP7a à 980×660) ; avec deux, le rattrapage les prenait tous les deux.
_TITRE_CRANS = (0, 6)
_TITRE_MIN_PX = 24
_SCROLLBAR_W = 6
# Sous-estimer de 2 px fait apparaître une barre de défilement pour rien.
_HAUTEUR_SLACK = 8
# Écart entre le bouton principal et la ligne « JOUABLE À LA MANETTE · VERSION 1.3 ».
_ECART_INDICES = 12
# Le pictogramme de la pastille sous le bouton, celui des rubriques de réglages (`bandeau_jeu._TAILLE_PICTO`).
_PICTO_PASTILLE = 16
_HAUTEUR_ECART_PLEIN = 760
# Mots sur lesquels une description ne s'arrête pas (« …de potions et le… ») :
# articles, conjonctions et prépositions des langues de l'interface. Une liste,
# pas « trois lettres en minuscules » : « jeu », « vie », « roi » se coupaient
# aussi (audit du 2026-11-02).
_MOTS_DE_LIAISON = frozenset("""
    le la les un une des du de au aux et ou ni à en par pour sur sans dans avec que qui
    mais car donc dont son sa ses leur leurs ce cet cette ces
    a an the and or nor but of to in on at by for with from as his her its their
    el los las unos unas y e o u del al con por para sin pero su sus
""".split())


def _colonne_stat(libelle: str, valeur: QLabel) -> QWidget:
    """« TEMPS DE JEU » au-dessus de « 14 h 22 » : le libellé petit et gris,
    la valeur lisible."""
    col = QWidget()
    transparent(col)
    boite = QVBoxLayout(col)
    boite.setContentsMargins(0, 0, 0, 0)
    boite.setSpacing(3)
    haut = QLabel(libelle.upper())
    haut.setFont(cinzel(8, bold=True))
    haut.setStyleSheet("color: #8f8db0; letter-spacing: 2px;")
    valeur.setFont(body_font(15))
    valeur.setStyleSheet("color: #f2f2f4;")
    boite.addWidget(haut)
    boite.addWidget(valeur)
    return col


def _insecable(texte: str) -> str:
    """Rend un segment de la ligne méta insécable : elle ne peut se replier
    qu'au séparateur ◆, jamais au milieu d'une information (règle 64)."""
    return texte.replace(" ", " ")


def _manette(game: GameData) -> str:
    """Dite seulement si le jeu a été essayé (`controller` vide : rien, règle 108)."""
    return {"yes": tr("Jouable à la manette"), "partial": tr("Manette en partie"),
            "no": tr("Sans manette")}.get(game.controller, "")


_PICTO = 18     # px logiques : au-dessous, le pictogramme ne se lit plus (règle 51)
_pictos: dict[tuple[str, float], str] = {}


def _image_en_ligne(couleur: str, ratio: float) -> str:
    """Le pictogramme de la manette en `data:` pour la ligne méta (RichText) :
    rendu à la taille PHYSIQUE, posé à la taille logique, net à 125 %."""
    cle = (couleur, ratio)
    if cle not in _pictos:
        import base64
        from PyQt6.QtCore import QBuffer, QByteArray, QIODevice
        pix = pixmap_icone("manette", _PICTO, QColor(couleur))
        octets = QByteArray()
        tampon = QBuffer(octets)
        tampon.open(QIODevice.OpenModeFlag.WriteOnly)
        pix.save(tampon, "PNG")
        _pictos[cle] = base64.b64encode(bytes(octets)).decode("ascii")
    return (f'<img src="data:image/png;base64,{_pictos[cle]}" width="{_PICTO}" '
            f'height="{_PICTO}" style="vertical-align: middle;">')


class InfoPanel(QWidget):
    """Panneau d'infos du jeu : contenu défilant + zone d'action épinglée.

    La zone d'action vit hors du défilement : dans le flux, le bouton
    principal passait sous la ligne de flottaison vers 1100 px de large.
    """

    versions_clicked = pyqtSignal()
    # Langue du jeu cliquée dans la ligne méta (aiguillage gardé, voir _on_meta_link).
    language_clicked = pyqtSignal()
    # Le contenu a changé de hauteur : le parent doit repositionner le panneau.
    content_changed = pyqtSignal()
    # « Folio » de la ligne d'indices, pour un jeu installé dont il sait lire
    # les sauvegardes. Bouton près de l'engrenage jusqu'au 2026-10-14 : il
    # faisait passer le temps de jeu sous la rangée (Ludo).
    folio_clicked = pyqtSignal()
    # La partie relue dans un fil vient d'être posée sur la fiche affichée : le
    # parent range le panneau d'actions et repositionne (règle 40).
    partie_lue = pyqtSignal()
    # Interne : (numéro, jeu, résumé, avancée), émis par le fil de lecture.
    _lecture_finie = pyqtSignal(int, str, object, object)

    def __init__(self, manager: GameManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._manager = manager
        self._desc_expanded: bool = False
        self._full_desc: str = ""
        # Crans de troncature demandés par le parent quand le panneau déborde
        # alors qu'il ne peut plus grandir.
        self._desc_squeeze: int = 0
        self._title_size: int = 0    # px, posé par _apply_title_size
        # Dernier levier du rattrapage, après la description (cf. squeeze_title).
        self._title_squeeze: int = 0
        self._height_budget: int = 10_000   # posé par GameDetailView
        # La partie en cours, quand on sait la lire : elle remplace la
        # description (resume_partie.py). `_a_propos` : la personne a demandé
        # à relire la description malgré tout.
        self._game: GameData | None = None
        self._resume: folio.Resume | None = None
        self._a_propos = False
        # Sans folio, l'avancement que le jeu écrit (HP5 : « 14 % ») : une
        # ligne au-dessus de la description, qui reste (Ludo, 2026-10-15).
        self._avancee: sauvegardes.Etat | None = None
        # Les sauvegardes se lisent dans un fil, jamais dans celui de
        # l'interface (Ludo, 2026-10-31) ; la dernière lecture de chaque jeu
        # reste ici, pour qu'un retour sur sa fiche ne repasse pas par la
        # description le temps de relire. `_demandes` : le numéro de la
        # lecture la plus récente par jeu (une plus ancienne arrive trop tard).
        self._parties: dict[str, tuple[folio.Resume | None, sauvegardes.Etat | None]] = {}
        self._demandes: dict[str, int] = {}
        self._numero = 0
        self._en_attente = 0
        self._prelu = False
        self._lecture_finie.connect(self._poser_lecture)

        self._layout = QVBoxLayout()
        self._layout.setContentsMargins(50, 0, 30, 0)
        self._layout.setSpacing(0)
        self._build_widgets()

        container = QWidget()
        transparent(container)
        container.setLayout(self._layout)

        self._scroll = QScrollArea(self)
        self._setup_scroll()
        self._scroll.setWidget(container)

        self._action_slot = QVBoxLayout()
        self._action_slot.setContentsMargins(50, 6, 30, 0)
        self._action_slot.setSpacing(0)

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._scroll, stretch=1)
        root.addLayout(self._action_slot)

    def set_height_budget(self, pixels: int) -> None:
        """Hauteur maximale que le parent peut accorder au panneau.

        Ne dépend que de la fenêtre, jamais de nos ajustements : pas de boucle.
        """
        if pixels != self._height_budget:
            self._height_budget = pixels
            # Nouvelle taille : repartir du nominal (règle 43).
            self._desc_squeeze = 0
            self._title_squeeze = 0
            if not self._desc_expanded and self._full_desc:
                self._apply_desc_truncation()

    def _desc_budget(self) -> int:
        """Nombre de caractères affichés avant « Lire la suite ».

        Trois paliers selon la hauteur, plus `_desc_squeeze` quand le panneau
        déborde ENCORE à pleine taille (seul cas vu : l'espagnol des deux titres
        les plus longs à 980×660). Un palier fixe plus bas aurait raccourci
        l'accroche de tous les jeux pour deux.
        """
        if self._height_budget >= 430:
            depart = 0
        elif self._height_budget >= 380:
            depart = 1
        else:
            depart = 2
        index = min(depart + self._desc_squeeze, len(self._DESC_PALIERS) - 1)
        return self._DESC_PALIERS[index]

    def squeeze_description(self) -> bool:
        """Descend d'un palier de troncature. False s'il n'y a plus de marge."""
        if self._desc_expanded or not self._full_desc or not self.description_montree():
            return False
        avant = self._desc_budget()
        self._desc_squeeze += 1
        if self._desc_budget() == avant:
            self._desc_squeeze -= 1
            return False
        self._apply_desc_truncation()
        self._apply_available_width()
        return True

    def _apply_desc_truncation(self) -> None:
        limite = self._desc_budget()
        if len(self._full_desc) > limite:
            # Coupé à la fin d'un mot : « dans l'aventure la plus immersive de la série. Re… »
            # (HP5, 2026-11-01).
            coupe = self._full_desc[:limite]
            if not self._full_desc[limite].isspace() and " " in coupe:
                coupe = coupe.rsplit(" ", 1)[0]
            # Ni sur un article ni sur une conjonction : « …de potions et le… ».
            for _ in range(2):
                tete, _, dernier = coupe.rstrip(" ,;:.—-").rpartition(" ")
                if tete and dernier in _MOTS_DE_LIAISON:
                    coupe = tete
            self._desc.setText(coupe.rstrip(" ,;:.—-") + "…")
            self._btn_expand.setText(tr("Lire la suite…"))
            self._btn_expand.setVisible(self.description_montree())
        else:
            self._desc.setText(self._full_desc)
            self._btn_expand.setVisible(False)

    def natural_height(self) -> int:
        """Hauteur nécessaire pour tout montrer sans défiler (au-delà, la zone
        d'action épinglée creuserait un vide sous la description)."""
        if self._scroll.widget() is None:
            return 0
        # `heightForWidth`, jamais `sizeHint` (règle 39) : celui d'un QLabel
        # en wordWrap surestime (195 px pour 97). La largeur du LAYOUT, marges
        # comprises : il les retire lui-même, et `available_width` les a déjà
        # ôtées ; le titre se mesurait 80 px trop étroit, sur trois lignes au
        # lieu de deux, et la fiche gardait un trou de 62 px (audit UI, 2026-11-13).
        left, _, right, _ = self._layout.getContentsMargins()
        return (self._layout.heightForWidth(self.available_width() + left + right)
                + self._hauteur_zone_action()
                + _HAUTEUR_SLACK)

    def _hauteur_zone_action(self) -> int:
        """Hauteur RÉELLE de la zone d'action, sans passer par son `sizeHint`.

        Son `sizeHint` annonçait 134 px pour 68 (la ligne de statistiques en
        wordWrap) : un trou de 66 px entre la description et le bouton, sur
        tout jeu déjà joué. Remède habituel : `heightForWidth` (règle 39).
        """
        marges = self._action_slot.contentsMargins()
        total = marges.top() + marges.bottom()
        largeur = self.available_width()
        premier = True
        for i in range(self._action_slot.count()):
            item = self._action_slot.itemAt(i)
            if item.spacerItem() is not None:
                # L'écart sous le bouton : le layout le pose toujours.
                total += item.spacerItem().sizeHint().height()
                continue
            widget = item.widget()
            # Caché = sans place (statistiques d'un jeu jamais lancé).
            if widget is None or widget.isHidden():
                continue
            if not premier:
                total += self._action_slot.spacing()
            premier = False
            if widget.hasHeightForWidth():
                total += widget.heightForWidth(largeur)
            else:
                # Le minimum l'emporte, comme dans le layout : la pastille sous le bouton annonce 18 px et en
                # occupe 28 (`setFixedHeight`).
                total += max(widget.sizeHint().height(), widget.minimumHeight())
        return total

    def overflow(self) -> int:
        """Pixels qui manquent pour tout montrer sans défiler, lus APRÈS la mise
        en page : `natural_height` sous-estime dans les cas limites (titre sur
        trois lignes). Zéro quand tout tient."""
        conteneur = self._scroll.widget()
        if conteneur is None:
            return 0
        # Sinon la plage de la barre est encore celle d'avant.
        layout = conteneur.layout()
        if layout is not None:
            layout.activate()
        return max(0, self._scroll.verticalScrollBar().maximum())

    def _setup_scroll(self) -> None:
        self._scroll.setWidgetResizable(True)
        # Pas un arrêt de Tab : la zone prenait le focus sans rien montrer.
        self._scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._scroll.setStyleSheet(themed(
            "QScrollArea { background: transparent; border: none; }"
            "QScrollBar:vertical { background: transparent; width: 4px; border: none; }"
            "QScrollBar::handle:vertical { background: rgba(214,167,44,0.3); border-radius: 2px; min-height: 20px; }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
            "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }"
        ))

    def _build_widgets(self) -> None:
        lay = self._layout

        # Titre
        self._title = QLabel()
        self._title.setObjectName("gameTitle")
        # Texte du catalogue : PlainText dès la construction (règle 57).
        self._title.setTextFormat(Qt.TextFormat.PlainText)
        # Cinzel en Black, capitales régulières : Cinzel Decorative n'orne que certaines
        # initiales, et on lisait « Harry potter », « l'école des Sorciers » sur le plus gros
        # texte de l'écran (audit UI acc12, 2026-11-13). La Decorative reste à la marque.
        titre = cinzel(36)                           # famille ; la TAILLE vient du QSS
        titre.setWeight(QFont.Weight.Black)
        self._title.setFont(titre)
        self._title.setWordWrap(True)
        self._title.setMaximumWidth(_TITLE_MAX_W)  # raboté dans _apply_available_width
        # Sélecteur par ID : avec un simple « QLabel », la règle
        # `QLabel#gameTitle` de styles.py gagnait et figeait 36 px.
        self._title.setStyleSheet(
            "QLabel#gameTitle { color: #f2f2f4; background: transparent; }")
        lay.addWidget(self._title)

        # « Partie 1 » des deux HP7, sortie du nom du catalogue à l'affichage :
        # le « — » pendait en bout de ligne et « PARTIE 2 » prenait à 36 px une
        # troisième ligne pour lui seul. Caché pour les six autres jeux.
        self._partie = QLabel()
        self._partie.setObjectName("gamePartie")
        self._partie.setTextFormat(Qt.TextFormat.PlainText)
        self._partie.setFont(cinzel(15, bold=True))
        self._partie.setStyleSheet(themed("QLabel { color: #d6a72c; background: transparent; }"))
        self._partie.setContentsMargins(0, 2, 0, 0)
        self._partie.hide()
        lay.addWidget(self._partie)
        lay.addSpacing(10)

        # Ligne méta UNIQUE (année, studio, téléchargements, et le poids d'un jeu
        # installé) : un seul libellé qui se replie comme une phrase. La version et ses nouveautés
        # sont descendues sous le bouton (piste A, 2026-10-09).
        # En plusieurs widgets, le compteur sautait de place d'un jeu à l'autre.
        self._meta = QLabel()
        self._meta.setObjectName("gameMeta")
        self._meta.setFont(cinzel(14))
        self._meta.setWordWrap(True)
        self._meta.setTextFormat(Qt.TextFormat.RichText)
        # Sans `LinksAccessibleByKeyboard` : la ligne n'a plus de lien, et Qt lui
        # donnait le focus, donc Tab s'y arrêtait pour rien (grand audit du 2026-11-02).
        self._meta.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
        # `#b4b4d0` : à `#8a8aaa`, 44 % des illustrations passaient sous WCAG AA.
        self._meta.setStyleSheet("QLabel { color: #b4b4d0; background: transparent; }")
        self._meta.linkActivated.connect(self._on_meta_link)
        lay.addWidget(self._meta)
        lay.addSpacing(16)

        # « Dernière partie hier · Parc de Poudlard », à la place de la
        # description quand une sauvegarde se lit. Le lieu vient du jeu :
        # RichText échappé (règle 58).
        self._derniere = QLabel()
        self._derniere.setObjectName("derniere_partie")
        self._derniere.setFont(body_font(15))
        self._derniere.setWordWrap(True)
        self._derniere.setTextFormat(Qt.TextFormat.RichText)
        self._derniere.setStyleSheet("QLabel { color: #f2f2f4; background: transparent; }")
        self._derniere.hide()
        lay.addWidget(self._derniere)

        # Le bloc du folio et le temps de jeu à sa droite, épinglés AU-DESSUS
        # du bouton (add_bottom_widget) : la partie d'abord, puis ce qui la
        # reprend, en pyramide inversée (Ludo, 2026-10-27). Le temps de jeu
        # était à droite des boutons, où il passait dessous faute de place ;
        # le galet « Collections » est devenu un bouton à côté de l'engrenage
        # (`ActionPanel.medias_clicked`).
        self._bloc = BlocFolio()
        self._bloc.clicked.connect(self.folio_clicked)
        self._bloc_hote = QWidget()
        hote = QHBoxLayout(self._bloc_hote)
        hote.setContentsMargins(0, 0, 0, 12)
        hote.setSpacing(18)
        hote.addWidget(self._bloc, 0, Qt.AlignmentFlag.AlignVCenter)
        self._filet_temps = QWidget()
        self._filet_temps.setFixedSize(1, 40)
        self._filet_temps.setStyleSheet("background: rgba(255,255,255,0.14);")
        hote.addWidget(self._filet_temps, 0, Qt.AlignmentFlag.AlignVCenter)
        self._temps_jeu = QLabel()
        self._temps = _colonne_stat(tr("Temps de jeu"), self._temps_jeu)
        self._temps.setObjectName("statsJeu")
        hote.addWidget(self._temps, 0, Qt.AlignmentFlag.AlignVCenter)
        hote.addStretch()
        self._bloc_hote.hide()

        # Sous le bouton (add_bottom_widget), une pastille : « À propos du jeu » quand le bloc du folio cache la
        # description (cochée tant qu'elle est montrée), sinon « Folio ». C'était un lien souligné en petites
        # capitales, « dégueu » (Ludo, 2026-12-18) : la pastille des rubriques de réglages, avec son pictogramme.
        self._indices = filtre("")
        self._indices.setObjectName("filtre")
        self._indices.setStyleSheet(feuille_de_style())     # le panneau n'a pas la feuille des pages
        self._indices.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._indices.hide()
        self._indice_cible = ""
        self._indices.clicked.connect(lambda: self._on_meta_link(self._indice_cible))
        self._ecart_indices = QSpacerItem(0, _ECART_INDICES)

        # Description
        self._desc = QLabel()
        self._desc.setObjectName("gameDescription")
        # Texte du catalogue : PlainText dès la construction (règle 57).
        self._desc.setTextFormat(Qt.TextFormat.PlainText)
        self._desc.setFont(body_font(15))
        self._desc.setWordWrap(True)
        self._desc.setMaximumWidth(_DESC_MAX_W)  # raboté dans _apply_available_width
        # OPAQUE (règle 65) : à 0,75 d'opacité, 40 % des illustrations sous
        # WCAG AA ; `#b8b8d0` tient aussi l'illustration de HP4 sous un voile à 15 %.
        self._desc.setStyleSheet(
            "QLabel { color: #b8b8d0; background: transparent;"
            " line-height: 1.5; }"
        )
        lay.addWidget(self._desc)

        # Expand/collapse — ClickableLabel : focusable clavier (A11Y)
        self._btn_expand = ClickableLabel()
        self._btn_expand.setFont(body_font(13))
        self._btn_expand.setStyleSheet(themed(
            "QLabel { color: #d6a72c; background: transparent; padding-top: 4px; }"
            "QLabel:hover { color: #e8c547; }"
        ))
        self._btn_expand.setIndent(0)
        self._btn_expand.setVisible(False)
        self._btn_expand.clicked.connect(self._toggle_desc)
        lay.addWidget(self._btn_expand)
        # L'air sous la description ; sans elle (partie lue), il creusait un
        # vide entre « Dernière partie » et le folio (Ludo, 2026-10-27).
        self._ecart_bas = QSpacerItem(0, 12)
        lay.addSpacerItem(self._ecart_bas)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_available_width()

    def available_width(self) -> int:
        """Largeur offerte au contenu, mesurée sur le PANNEAU : pendant
        `resizeEvent`, le viewport rend encore sa largeur précédente, et le
        titre restait plafonné à 120 px pour de bon."""
        left, _, right, _ = self._layout.getContentsMargins()
        return max(120, self.width() - left - right - _SCROLLBAR_W)

    def _apply_available_width(self) -> None:
        """Rabote les largeurs sur la place réelle : un QLabel en wordWrap ne
        descend pas seul sous son `minimumSizeHint`."""
        self._apply_margins()
        avail = self.available_width()
        self._apply_title_size(avail)
        self._title.setMaximumWidth(min(_TITLE_MAX_W, avail))
        self._desc.setMaximumWidth(min(_DESC_MAX_W, avail))
        self._meta.setMaximumWidth(avail)
        self._derniere.setMaximumWidth(min(_DESC_MAX_W, avail))
        self._fit_height(self._title)
        self._fit_height(self._desc)
        self._fit_height(self._derniere)
        self._fit_height(self._meta)

    def _apply_margins(self) -> None:
        """Marges resserrées sur panneau étroit (80 px sur 550, c'est 15 %)."""
        # L'écart sous le bouton rend sa place sur une fenêtre basse : à
        # 980×660, en espagnol, les 12 px faisaient défiler HP7 de 7 px
        # (audit de géométrie, 2026-10-14).
        ecart = _ECART_INDICES if self.window().height() >= _HAUTEUR_ECART_PLEIN else 4
        if self._ecart_indices.sizeHint().height() != ecart:
            self._ecart_indices.changeSize(0, ecart)
            self._action_slot.invalidate()
        wide = self.width() >= 620
        left, right = (50, 30) if wide else (32, 22)
        if self._layout.contentsMargins().left() != left:
            self._layout.setContentsMargins(left, 0, right, 0)
            self._action_slot.setContentsMargins(left, 6, right, 0)

    def _apply_title_size(self, avail: int) -> None:
        """Taille du titre selon la largeur de la colonne, moins les crans.

        Par le STYLESHEET, pas `setFont` (règle 14) : la règle applicative de
        styles.py l'emportait, et ces paliers n'ont longtemps rien changé. La
        hauteur manquante, elle, passe par les crans (squeeze_title).
        """
        base = 36 if avail >= 520 else 30 if avail >= 440 else 26
        size = max(_TITRE_MIN_PX,
                   base - _TITRE_CRANS[min(self._title_squeeze, len(_TITRE_CRANS) - 1)])
        if size != self._title_size:
            self._title_size = size
            self._title.setStyleSheet(
                "QLabel#gameTitle { color: #f2f2f4; background: transparent;"
                f" font-size: {size}px; }}")

    def squeeze_title(self) -> bool:
        """Descend le titre d'un cran (dernier levier : c'est le plus gros
        bloc du panneau). False s'il n'y a plus de marge."""
        avant = self._title_size
        self._title_squeeze += 1
        self._apply_available_width()
        if self._title_size == avant:
            self._title_squeeze -= 1
            return False
        return True

    @staticmethod
    def _fit_height(label: QLabel) -> None:
        """Hauteur que le texte réclame à sa largeur (règle 38) : sinon on
        lisait « Harry Potter à l'École des » sans « Sorciers »."""
        width = label.maximumWidth()
        if width <= 0 or not label.text():
            return
        # `heightForWidth` rend max(minimumHeight, calcul) : remettre le minimum
        # à zéro d'abord, sinon le titre ne rétrécit plus jamais.
        label.setMinimumHeight(0)
        label.setMinimumHeight(label.heightForWidth(width))

    # ──────────────────── API publique ────────────────────

    # Longueurs d'accroche, du plus généreux au plus serré.
    _DESC_PALIERS = (160, 90, 55, 30)

    def _on_meta_link(self, href: str) -> None:
        """Aiguillage des liens de la ligne d'INDICES (« À propos du jeu »,
        « FOLIO », la version) ; un lambda qui ignore le href renverrait tout
        futur lien vers les versions."""
        if href == "langue":
            self.language_clicked.emit()
        elif href == "folio":
            self.folio_clicked.emit()
        elif href == "a-propos":
            self._basculer_a_propos()
        else:
            self.versions_clicked.emit()

    def apply_game(self, game: GameData) -> None:
        """Met à jour tous les labels avec les données du jeu."""
        # Titre PLEIN à chaque jeu (règle 43) : un cran pris par le titre
        # espagnol le plus long restait sinon sur les sept autres.
        self._title_squeeze = 0
        titre, _, partie = game.name.partition(" — ")
        self._title.setText(titre)
        self._title.setAccessibleName(game.name)    # le nom entier reste dit au lecteur d'écran
        self._partie.setText(partie)
        self._partie.setVisible(bool(partie))
        # La partie se relit dans `rafraichir_indices`, que le parent appelle
        # juste après : la lire ici aussi coûterait deux lectures par jeu.
        nouveau = self._game is None or self._game.id != game.id
        self._game = game
        if nouveau:
            self._resume, self._avancee = self._parties.get(game.id, (None, None))
            self._a_propos = False
            self._appliquer_partie()

        self._refresh_meta(game)
        self._refresh_indices(game)

        # Description
        self._set_desc_text(game.description)

        # Remesurer : un libellé gardait la hauteur du jeu PRÉCÉDENT (161 px
        # d'une description dépliée pour une courte).
        self._apply_available_width()

    def _refresh_meta(self, game: GameData) -> None:
        """La ligne méta : aussi après un changement d'état, le poids en dépend."""
        gold = current_theme().accent
        sep = f'<span style="color:{gold}; margin: 0 6px;"> ◆ </span>'
        # `escape` sur tout (règle 58) : en RichText, le balisage d'un nom de
        # studio serait interprété (et un `<img src="file:///…">` lu).
        morceaux = [escape(str(game.year), quote=False),
                    _insecable(escape(game.developer, quote=False))]
        # La place occupée, donc une fois le jeu installé seulement : avant, le
        # bouton porte le poids à télécharger, et « 7,0 GO » juste au-dessus de
        # « Installer 3,4 Go » désignait autre chose sans le dire (règle 86).
        dl = game.current_download
        if dl is not None and self._manager.is_installed(game.id):
            morceaux.append(_insecable(escape(format_size(dl.size_mb), quote=False)))

        # La manette, fait sur le jeu, rejoint ses faits (maquette « Plan du
        # launcher v2 », 2026-10-26) ; sa nuance passe en infobulle.
        manette = _manette(game)
        if manette:
            morceaux.append(self._fait_manette(game))

        # PAS de langue du jeu ici : « FRANÇAIS » est un état normal (règle 107).
        # Le réglage vit dans l'engrenage (GameSettingsDialog, rubrique « Langue »).

        # Téléchargements cumulés, sans seuil (règle 120). 0 = réponse GitHub
        # absente, pas « personne » : on n'affiche alors rien (règle 108).
        count = self._manager.download_count(game.id)
        if count > 0:
            pretty = f"{count:,}".replace(",", " ")  # espace fine insécable FR
            key = "{} téléchargement" if count == 1 else "{} téléchargements"
            # En doré : la preuve sociale ressort du gris de la ligne.
            morceaux.append(f'<span style="color:{gold};">'
                            + _insecable(tr(key).format(pretty)) + '</span>')
            bulles = [tr("Téléchargements cumulés de toutes les versions (GitHub)")]
        else:
            bulles = []
        if manette:
            bulles.insert(0, manette + (f" : {game.controller_note}" if game.controller_note else ""))
        # Une infobulle est en AutoText : la note du catalogue DISTANT y était
        # interprétée comme du balisage (règle 57, audit du 2026-10-29). Riche
        # d'office (`<qt>`), chaque ligne échappée.
        self._meta.setToolTip(
            "<qt>" + "<br>".join(escape(b, quote=False) for b in bulles) + "</qt>" if bulles else "")

        self._meta.setText(
            '<span style="text-transform:uppercase; letter-spacing:2px;">'
            + sep.join(morceaux) + '</span>'
        )

    def ordre_avant_les_actions(self) -> QWidget:
        """Tab va de « Lire la suite » au Folio, posé dessous : rend le Folio, après lequel viennent les boutons
        d'action (`ActionPanel.precede`). Un contrôle masqué est sauté par Tab, l'ordre tient sans lui."""
        QWidget.setTabOrder(self._btn_expand, self._bloc)
        return self._bloc

    def add_bottom_widget(self, widget: QWidget) -> None:
        """Épingle un widget sous la zone défilante : le bloc du folio
        au-dessus, la ligne d'indices (« À propos du jeu ») juste dessous."""
        self._action_slot.addWidget(self._bloc_hote)
        self._action_slot.addWidget(widget)
        # De l'air sous le bouton : collée à lui, la ligne avait l'air d'en
        # faire partie (Ludo, 2026-10-14).
        self._action_slot.addSpacerItem(self._ecart_indices)
        self._action_slot.addWidget(self._indices, 0, Qt.AlignmentFlag.AlignLeft)

    def add_stretch(self) -> None:
        self._layout.addStretch()

    # ──────────────────── Description ────────────────────

    def _set_desc_text(self, text: str) -> None:
        self._full_desc = text
        self._desc_expanded = False
        # Nouveau jeu : le resserrement décidé pour le précédent ne le concerne pas.
        self._desc_squeeze = 0
        self._apply_desc_truncation()

    def _toggle_desc(self) -> None:
        self._desc_expanded = not self._desc_expanded
        if self._desc_expanded:
            self._desc.setText(self._full_desc)
            self._btn_expand.setText(tr("Réduire le texte"))
        else:
            self._apply_desc_truncation()
        # Remesurer puis faire repositionner, sinon le panneau défile au lieu de grandir.
        self._apply_available_width()
        self.content_changed.emit()

    # ──────────────────── Indices ────────────────────

    def rafraichir_indices(self, game: GameData | None) -> None:
        """Après un changement d'état du jeu (installé, désinstallé, retour
        de partie) : la partie en cours se relit, puis la ligne d'indices."""
        if game is None:
            return
        self._game = game
        if self._manager.is_installed(game.id):
            self._lire_en_fond([game])
        else:
            # Désinstallé, la fiche redevient une invitation : rien à lire.
            self._parties.pop(game.id, None)
            self._resume, self._avancee = None, None
        self._refresh_meta(game)    # avant `_appliquer_partie`, qui remesure
        self._appliquer_partie()
        self._refresh_indices(game)
        if not self._prelu:
            # Une fois : les autres jeux installés d'avance, pour que passer
            # de fiche en fiche ne montre pas la description un instant.
            self._prelu = True
            self._lire_en_fond([e.game for e in self._manager.get_games()
                                if e.game.id != game.id and self._manager.is_installed(e.game.id)])

    def lecture_en_cours(self) -> bool:
        """Une lecture de sauvegarde n'est pas encore posée (tests, audit de géométrie)."""
        return self._en_attente > 0

    def _lire_en_fond(self, jeux: list[GameData]) -> None:
        """Lit la partie de `jeux` dans un fil ; chaque résultat revient par
        `_lecture_finie`, donc dans le fil de l'interface."""
        if not jeux:
            return
        langue, install = get_language(), self._manager.config.install_path
        travail = []
        for game in jeux:
            self._numero += 1
            self._demandes[game.id] = self._numero
            travail.append((self._numero, game, install / Path(game.executable).parent))
        self._en_attente += len(travail)

        def lire() -> None:
            for numero, game, system in travail:
                resume, avancee = None, None
                try:
                    if game.id in folio.FICHES:
                        resume = lire_resume(game, system, langue)
                    if resume is None:
                        avancee = sauvegardes.derniere_avancee(game.sauvegardes)
                except Exception:   # une sauvegarde illisible : la fiche garde sa description
                    log.debug("Fiche : partie de %s illisible", game.id, exc_info=True)
                    resume, avancee = None, None
                try:
                    self._lecture_finie.emit(numero, game.id, resume, avancee)
                except RuntimeError:    # la fiche a été détruite entre-temps
                    return
        threading.Thread(target=lire, name="fiche-partie", daemon=True).start()

    def _poser_lecture(self, numero: int, jeu: str, resume: object, avancee: object) -> None:
        self._en_attente -= 1
        if numero != self._demandes.get(jeu) or not self._manager.is_installed(jeu):
            return      # une lecture plus récente suit, ou le jeu n'est plus là
        partie = (resume if isinstance(resume, folio.Resume) else None,
                  avancee if isinstance(avancee, sauvegardes.Etat) else None)
        self._parties[jeu] = partie
        if self._game is None or self._game.id != jeu:
            return
        self._resume, self._avancee = partie
        self._appliquer_partie()
        self._refresh_indices(self._game)
        self.partie_lue.emit()

    # ──────────────────── Partie en cours ────────────────────

    def partie_affichee(self) -> bool:
        """Vrai quand la fiche montre la partie plutôt que la description :
        le panneau d'actions range alors ses statistiques dans le bloc."""
        return self._resume is not None

    def description_montree(self) -> bool:
        return self._resume is None or self._a_propos

    def indice(self) -> str:
        """Ce qu'ouvre la pastille sous le bouton (« a-propos », « folio »), vide quand elle est cachée."""
        return "" if self._indices.isHidden() else self._indice_cible

    def deplie(self) -> bool:
        """La description est dépliée (« Lire la suite ») ou ressortie (« À propos du jeu ») : le parent garde le
        titre à sa place et laisse le panneau grandir vers le bas."""
        return self._desc_expanded or self._a_propos

    def _appliquer_partie(self) -> None:
        resume, game = self._resume, self._game
        description = self.description_montree()
        self._desc.setVisible(description)
        if self._desc_expanded:
            self._btn_expand.setVisible(description)
        else:
            self._apply_desc_truncation()
        avancee = self._avancee
        # Sans partie lue, la dernière session du launcher : la date a UNE
        # place pour tous les jeux, au-dessus du bouton (Ludo, 2026-10-27 :
        # pas d'information en double). Elle était aussi en colonne à côté
        # du temps de jeu pour HP4 à HP8.
        session = self._derniere_session() if resume is None and (
            avancee is None or avancee.avancement is None) else None
        self._derniere.setVisible((resume is not None and not self._a_propos)
                                  or (resume is None and avancee is not None
                                      and avancee.avancement is not None)
                                  or session is not None)
        if session is not None:
            self._derniere.setText(phrase_derniere_partie(session, ""))
        secondes = (self._manager.get_playtime(game.id)
                    if game is not None and self._manager.is_installed(game.id) else 0)
        self._bloc.setVisible(resume is not None)
        self._temps.setVisible(secondes > 0)
        self._filet_temps.setVisible(resume is not None and secondes > 0)
        if secondes > 0:
            self._temps_jeu.setText(format_duree_compacte(secondes))
        self._bloc_hote.setVisible(resume is not None or secondes > 0)
        # L'air sous « Dernière partie » ne sert qu'avant une description.
        self._derniere.setContentsMargins(0, 0, 0, 10 if description else 0)
        self._ecart_bas.changeSize(0, 12 if description else 0)
        self._layout.invalidate()
        if resume is None and avancee is not None and avancee.avancement is not None:
            self._derniere.setText(phrase_derniere_partie(
                datetime.fromtimestamp(avancee.modifie),
                tr("{} % terminé").format(avancee.avancement)))
        if resume is not None and game is not None:
            self._derniere.setText(phrase_derniere_partie(resume.quand or datetime.now(),
                                                          lieu_resume(resume)))
            system = self._manager.config.install_path / Path(game.executable).parent
            self._bloc.montrer(resume, cartes_eventail(game.id, system, resume.releve,
                                                       self.devicePixelRatioF()))
        self._apply_available_width()

    def _derniere_session(self) -> datetime | None:
        game = self._game
        if game is None or not self._manager.is_installed(game.id):
            return None
        iso = self._manager.last_played(game.id)
        try:
            return datetime.fromisoformat(iso) if iso else None
        except ValueError:
            return None

    def _basculer_a_propos(self) -> None:
        """« À propos du jeu » remet la description, « Ma partie » la retire."""
        self._a_propos = not self._a_propos
        self._appliquer_partie()
        if self._game is not None:
            self._refresh_indices(self._game)
        self._apply_available_width()
        self.content_changed.emit()

    def _fait_manette(self, game: GameData) -> str:
        """Pictogramme pour « oui » et « en partie », « Sans manette » en toutes
        lettres ; la nuance est dans l'infobulle."""
        if game.controller == "no":
            return _insecable(escape(tr("Sans manette"), quote=False))
        return _image_en_ligne("#b4b4d0", self.devicePixelRatioF())

    def _refresh_indices(self, game: GameData) -> None:
        """Sous le bouton, la seule pastille vers la partie : « À propos du jeu »
        quand le bloc du folio cache la description, sinon « Folio ».

        Maquette « Plan du launcher v2 » (Ludo, 2026-10-26) : la manette est
        montée dans la ligne méta, la version est partie dans l'engrenage
        (le journal des changements) ; une ligne qui mêlait une information, une
        action de dépannage et un lien ne se lisait pas.
        """
        if self._resume is not None:
            # Le bloc porte déjà « Folio › » : ici, la description rangée, cochée tant qu'elle est montrée.
            cible, libelle, icone, cochable = "a-propos", tr("À propos du jeu"), "infos", True
        elif game.id in folio.JEUX and self._manager.is_installed(game.id):
            cible, libelle, icone, cochable = "folio", tr("Folio"), "folio", False
        else:
            self._indice_cible = ""
            self._indices.hide()
            return
        self._indice_cible = cible
        self._indices.setText(libelle)
        self._indices.setAccessibleName(libelle)
        self._indices.setCheckable(cochable)
        self._indices.setChecked(cochable and self._a_propos)
        picto = QIcon()
        for etat, encre in ((QIcon.State.Off, "#c9c7da"), (QIcon.State.On, current_theme().accent_light)):
            picto.addPixmap(picto_espace(pixmap_icone(icone, _PICTO_PASTILLE, QColor(encre))),
                            QIcon.Mode.Normal, etat)
        self._indices.setIcon(picto)
        self._indices.setIconSize(QSize(_PICTO_PASTILLE + ECART_PICTO, _PICTO_PASTILLE))
        self._indices.setVisible(True)

