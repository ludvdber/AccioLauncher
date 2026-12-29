"""La page « Apporter votre copie » (1.6) : maquette validée par Ludo le 2026-12-03, trois étapes dans le bandeau.

1. Apporter : le disque dans le lecteur, une image, une archive ou un dossier installé. 2. Vérifier : la lecture, puis
le bilan (ce qui vient de la copie, ce qu'Accio télécharge). 3. Importer : téléchargement, copie, vérification.

Chaque écran a le gabarit du bilan validé (audit UI du 2026-12-12, « pas très joli ni moderne ») : le contenu à
gauche, à droite la colonne des gestes (récapitulatif, bouton principal en bas, aide du Discord). Les deux colonnes
s'alignent sur le bandeau et finissent à la même hauteur ; le bouton principal est toujours au même endroit.

La page ne fait que montrer une `import_copie_ui.SessionImport` : fermée pendant un import, elle ne l'arrête pas, et une
autre page ouverte sur la même session reprend où il en est. Un refus dit pourquoi et propose le téléchargement du
jeu (`telecharger`, avec son poids quand il est téléchargeable) ou, sans archive, le Discord ; une autre copie dans
les deux cas.
"""

import shutil
import time
from collections.abc import Callable
from pathlib import Path
from typing import cast

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from src.core import import_preparation as ip
from src.core.formatting import format_bytes, morceaux_de_progression
from src.core.game_data import GameData
from src.core.i18n import tr, trn
from src.core.import_fil import EXTRACTION, POSE, TELECHARGEMENT, VERIFICATION, archive_dans
from src.core.lecteurs import ChercheDisque, Disque
from src.core.liens import DISCORD_URL
from src.ui import course_visuel as visuel, rapport_import
from src.ui.aide_antivirus import AideAntivirus
from src.ui.bandeau_jeu import bandeau_du_jeu
from src.ui.composants import (
    MARGES_PAGE,
    TAILLE_MINIMALE_PAGE,
    bouton_retour,
    colonne_centree,
    feuille_de_style,
    lien,
    surtitre,
    transparent,
)
from src.ui.entree_focus import entree_suit_le_focus
from src.ui.flow_layout import FlowLayout
from src.ui.styles import RADIO_STYLE
from src.ui.icon_button import pixmap_icone
from src.ui.import_copie_ui import APPORTER, BILAN, FINI, IMPORT, LECTURE, SessionImport
from src.ui.theme import themed
from src.ui.utils import open_url, zone_defilable

LARGEUR_COTE = 380
FILTRE_IMAGES = "*.iso *.bin *.cue *.img"
FILTRE_ARCHIVES = "*.7z *.7z.001 *.zip"
DISQUE, IMAGE, ARCHIVE, DOSSIER = "disque", "image", "archive", "dossier"
_BLEU = "#9ab8e8"
_TRAIT, _TRAIT_FAIT = "#34345a", "#d6a72c"
_STYLE = """
QDialog { background: #060611; }
QFrame#panneauImport, QFrame#carteImport { background: rgba(13, 13, 26, 0.92); border: 1px solid #1f1f3a;
                                           border-radius: 12px; }
QFrame#carteOrImport { background: rgba(13, 13, 26, 0.92); border: 1px solid rgba(214, 167, 44, 0.4);
                       border-radius: 12px; }
QFrame#provenanceVerte { background: rgba(63, 191, 127, 0.08); border: none; border-radius: 10px; }
QFrame#provenance { background: #12121f; border: none; border-radius: 10px; }
QFrame#etapeImport { background: rgba(10, 10, 22, 0.72); border: 1px solid #34345a; border-radius: 16px; }
QFrame#etapeImport[ici="true"] { background: rgba(214, 167, 44, 0.16); border-color: #d6a72c; }
QFrame#piedImport { background: transparent; border: none; border-top: 1px solid #1f1f3a; }
QFrame#ligneImport { background: transparent; border: none; border-bottom: 1px solid #1a1a30; }
QPushButton#tuileChoix { padding: 0; border-radius: 10px; background: #11111f; border: 1px solid #24243e; }
QPushButton#tuileChoix:hover { border-color: #8a7430; }
QPushButton#tuileChoix:checked { background: rgba(214, 167, 44, 0.10); border-color: #d6a72c; }
QPushButton#tuileChoix:disabled { background: transparent; border: 1px dashed #26263f; }
QPushButton#secondImport {
    min-height: 44px; max-height: 44px; padding: 0 20px; border-radius: 6px;
    background: transparent; border: 1px solid #3a3a58; color: #d4d4e4;
}
QPushButton#secondImport:hover { border-color: #d6a72c; color: #f4ecd0; }
QPushButton#boutonCadreOr { min-height: 44px; max-height: 44px; border-radius: 6px; }
QLabel#cheminImport { background: #0a0a16; border: 1px solid #24243e; border-radius: 6px; padding: 0 14px;
                      color: #f4ecd0; }
QProgressBar { background: #1a1a30; border: none; border-radius: 4px; min-height: 8px; max-height: 8px; }
QProgressBar::chunk { background: #d6a72c; border-radius: 4px; }
"""
# Les chercheurs de disque encore en marche quand leur page se ferme (un lecteur qui se met en rotation) : jamais
# détruits avant leur fin.
_CHERCHEURS: list[ChercheDisque] = []


def refus(code: str, nom_du_jeu: str) -> tuple[str, str]:
    """Le titre et la phrase d'un refus."""
    return {
        ip.AUTRE_JEU: (tr("Cette copie n'est pas celle de ce jeu"),
                       tr("Aucun des fichiers que toutes les éditions de {} partagent n'y est. C'est peut-être un autre "
                          "jeu de la série : il s'importe depuis sa propre fiche.").format(nom_du_jeu)),
        ip.INCOMPLET: (tr("Il manque l'essentiel du jeu"),
                       tr("Un dossier copié en partie, ou une image abîmée, donne ce résultat.")),
    }[code]


def poids(octets: int) -> str:
    return tr("moins de 1 Mo") if 0 < octets < 1 << 20 else format_bytes(octets)


def _coupable(chemin: Path | str) -> str:
    """Un chemin n'a pas d'espace : une coupure invisible après chaque séparateur le fait passer à la ligne là."""
    return str(chemin).replace("\\", "\\​").replace("/", "/​")


def _mono(lbl: QLabel, px: int = 13) -> QLabel:
    """Un chemin en chasse fixe (la maquette) : la barre oblique inverse du Gelasio s'entoure d'espaces. Les familles
    sont nommées : la police « fixe » du système peut manquer (hors écran, elle tombait sur Cinzel)."""
    f = QFont()
    f.setFamilies(["Cascadia Mono", "Consolas", "DejaVu Sans Mono", "Liberation Mono", "Noto Sans Mono"])
    f.setStyleHint(QFont.StyleHint.Monospace)
    f.setPixelSize(px)
    lbl.setFont(f)
    return lbl


def _vider(lay: QLayout) -> None:
    while (item := lay.takeAt(0)) is not None:
        if (w := item.widget()) is not None:
            w.hide()
            w.deleteLater()


def _icone(nom: str, taille: int, couleur: str) -> QLabel:
    lbl = QLabel()
    transparent(lbl)
    lbl.setPixmap(pixmap_icone(nom, taille, QColor(couleur)))
    return lbl


def _rond(nom: str, taille: int, couleur: str, fond: str) -> QLabel:
    """Un pictogramme dans un rond teinté (tuiles, fin, refus)."""
    rond = _icone(nom, taille * 3 // 5, couleur)
    rond.setStyleSheet(f"background: {fond}; border-radius: {taille // 2}px;")
    rond.setFixedSize(taille, taille)
    rond.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return rond


def _phrase(icone: str, couleur: str, texte: str) -> QWidget:
    """Une phrase précédée de son pictogramme, sans cadre : l'aide d'un écran."""
    ligne = QWidget()
    transparent(ligne)
    h = QHBoxLayout(ligne)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(10)
    h.addWidget(_icone(icone, 18, couleur), alignment=Qt.AlignmentFlag.AlignTop)
    h.addWidget(visuel.libelle(texte, 14, visuel.GRIS_CLAIR, retour=True), 1)
    return ligne


def _provenance(nom: str, icone: str, couleur: str, titre: str, valeur: str, texte: str) -> QFrame:
    """Une tuile du bilan : d'où viennent les fichiers, combien, et ce qu'ils sont."""
    f, lay = visuel.cadre(nom, (18, 16, 18, 16), 14, horizontal=True)
    lay.addWidget(_icone(icone, 24, couleur), alignment=Qt.AlignmentFlag.AlignTop)
    col = QVBoxLayout()
    col.setSpacing(4)
    col.addWidget(visuel.libelle(titre, 13, visuel.GRIS_CLAIR))
    col.addWidget(visuel.temps(valeur, 20, visuel.CREME))
    col.addWidget(visuel.libelle(texte, 13, visuel.GRIS_CLAIR, retour=True))
    col.addStretch()
    lay.addLayout(col, 1)
    return f


def _tete(titre: str) -> tuple[QHBoxLayout, QLabel]:
    """Le titre d'un écran et, à droite sur sa ligne, le compte qui avance."""
    tete = QHBoxLayout()
    tete.addWidget(visuel.grand_titre(titre, 24, visuel.OR_CLAIR), 1)
    compte = visuel.temps("", 15)
    tete.addWidget(compte, 0, Qt.AlignmentFlag.AlignBaseline)
    return tete, compte


def _barre() -> QProgressBar:
    barre = QProgressBar()
    barre.setRange(0, 1000)
    barre.setTextVisible(False)
    return barre


class ImportPage(QDialog):
    jouer = pyqtSignal()
    telecharger = pyqtSignal()
    langue = pyqtSignal(str)          # le code choisi sur l'écran « Fini » ; la fiche l'applique
    reglages = pyqtSignal()           # « Tous les réglages du jeu » sur l'écran « Fini »
    vers_autre_jeu = pyqtSignal(object, object, bool)    # le jeu que porte la copie, la copie, l'y importer

    def __init__(self, session: SessionImport, parent: QWidget | None = None, poids_du_jeu: str = "") -> None:
        super().__init__(parent)
        self._poids_du_jeu = poids_du_jeu
        entree_suit_le_focus(self)
        self.session = session
        self.game = session.game
        self._disques: list[Disque] = []
        self._chemins: dict[str, Path] = {}
        self._source: Path | None = None
        self._type = DOSSIER
        self._chercheur: ChercheDisque | None = None
        self._rapport: QPushButton | None = None
        self.setWindowTitle(tr("Apporter votre copie"))
        self.setMinimumSize(*TAILLE_MINIMALE_PAGE)
        self.setStyleSheet(feuille_de_style() + themed(visuel.STYLE + _STYLE))
        racine = QVBoxLayout(self)
        racine.setContentsMargins(0, 0, 0, 0)
        racine.setSpacing(0)
        bandeau, nom, self._etapes = bandeau_du_jeu(self.game, bouton_retour(self.game.name, self.reject))
        nom.setText(tr("Apporter votre copie"))
        racine.addWidget(bandeau)
        self._corps = QWidget()
        transparent(self._corps, "corpsImport")
        self._lay = QVBoxLayout(self._corps)
        self._lay.setContentsMargins(MARGES_PAGE[0], 20, MARGES_PAGE[2], 24)
        colonne_centree(self._corps)
        racine.addWidget(zone_defilable(self._corps), 1)
        session.change.connect(self._montrer)
        session.progress.connect(self._avance)
        session.lecture.connect(self._lit)
        self._montrer()
        self._chercher_un_disque()

    # ── Le gabarit ──

    def _montrer(self) -> None:
        """Rebâtit les deux colonnes pour l'état de la session."""
        _vider(self._lay)
        self._barre: QProgressBar | None = None
        self._fichier: QLabel | None = None
        self._compte: QLabel | None = None
        self._phase: QLabel | None = None
        self._detail_dl: QLabel | None = None
        self._mesure = (time.monotonic(), 0, 0.0)     # instant, octets reçus, débit : le débit se lisse à la seconde
        self._lignes: dict[str, tuple[QLabel, QLabel, QLabel]] = {}
        self._faits: list[tuple[str, str, str, str]] = []
        self.principal: QPushButton | None = None
        etat = self.session.etat
        self._dessiner_etapes({APPORTER: 0, LECTURE: 1, BILAN: 1, IMPORT: 2, FINI: 3}[etat])
        panneau, lay_ = visuel.cadre("panneauImport", (32, 28, 32, 28), 18)
        lay = cast(QVBoxLayout, lay_)
        analyse = self.session.analyse
        if etat == BILAN and analyse is not None and analyse.refus:
            cote = self._ecran_refus(lay, analyse)
        else:
            cote = {APPORTER: self._ecran_apporter, LECTURE: self._ecran_lecture, BILAN: self._ecran_bilan,
                    IMPORT: self._ecran_import, FINI: self._ecran_fini}[etat](lay)
        lay.addStretch(1)
        if self._faits:
            lay.addWidget(self._pied_des_faits())
        rangee = QWidget()
        transparent(rangee, "rangeeImport")
        h = QHBoxLayout(rangee)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(24)
        h.addWidget(panneau, 1)
        h.addWidget(cote)
        self._lay.addWidget(rangee)
        self._lay.addStretch()
        if self.principal is not None and self.principal.isEnabled():
            self.principal.setFocus(Qt.FocusReason.OtherFocusReason)

    def _colonne(self, cartes: list[QWidget], principal: tuple[str, Callable[[], object]] | None,
                 second: tuple[str, Callable[[], object]] | None = None, note: str = "") -> QWidget:
        """La colonne de droite : les cartes du récapitulatif, puis en bas le bouton principal, le second geste,
        la phrase qui rassure et l'aide du Discord."""
        cote = QWidget()
        transparent(cote, "coteImport")
        cote.setFixedWidth(LARGEUR_COTE)
        col = QVBoxLayout(cote)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(12)
        for carte in cartes:
            col.addWidget(carte)
        col.addStretch(1)
        col.addSpacing(12)
        if principal is not None:
            self.principal = visuel.bouton_nomme(principal[0], "partirCourse", 18, cinzel_gras=True)
            self.principal.clicked.connect(lambda: principal[1]())
            col.addWidget(self.principal)
        if second is not None:
            b = visuel.bouton_nomme(second[0], "secondImport", 15)
            b.setAutoDefault(False)
            b.clicked.connect(lambda: second[1]())
            col.addWidget(b)
        if note:
            phrase = visuel.libelle(note, 13, visuel.GRIS, retour=True)
            phrase.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            col.addWidget(phrase)
        col.addSpacing(8)
        col.addWidget(self._aide())
        return cote

    @staticmethod
    def _fait(icone: str, intitule: str, valeur: str, precision: str) -> QHBoxLayout:
        """Un fait : le pictogramme, l'intitulé, la valeur et, en chasse fixe, sa précision (un chemin)."""
        ligne = QHBoxLayout()
        ligne.setSpacing(12)
        ligne.addWidget(_icone(icone, 18, visuel.OR), alignment=Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(3)
        col.addWidget(visuel.libelle(intitule, 13, visuel.GRIS))
        col.addWidget(visuel.libelle(valeur, 15, visuel.CREME, retour=True))
        if precision:
            col.addWidget(_mono(visuel.libelle(_coupable(precision), 12, visuel.GRIS, retour=True), 12))
        col.addStretch()
        ligne.addLayout(col, 1)
        return ligne

    def _carte(self, *lignes: tuple[str, str, str, str]) -> QFrame:
        """Une carte de la colonne : une ligne par fait."""
        carte, lay = visuel.cadre("carteImport", (20, 18, 20, 18), 16)
        for ligne in lignes:
            lay.addLayout(self._fait(*ligne))
        return carte

    def _pied_des_faits(self) -> QFrame:
        """Au pied du panneau, sous un filet : la copie lue et le dossier du jeu, côte à côte."""
        pied, lay = visuel.cadre("piedImport", (0, 18, 0, 0), 24, horizontal=True)
        for ligne in self._faits:
            lay.addLayout(self._fait(*ligne), 1)
        return pied

    def _ligne_copie(self) -> tuple[str, str, str, str]:
        source = self.session.source
        if source is None:
            return ("disque", tr("Votre copie"), tr("Aucune copie choisie"), "")
        if source.parent == source:      # la racine d'un lecteur : le disque
            disque = next((d for d in self._disques if d.racine == source), None)
            return ("disque", tr("Votre copie"), disque.nom if disque is not None and disque.nom else str(source),
                    str(source))
        return ("archive" if source.is_file() else "dossier", tr("Votre copie"), source.name, str(source.parent))

    def _ligne_dossier(self) -> tuple[str, str, str, str]:
        chemin = self.session.install_path / self.session.preparation.dossier_jeu
        return ("dossier", tr("Installé dans"), chemin.name, str(chemin.parent))

    def _a_signaler(self) -> bool:
        """Un refus, un échec ou une édition pas encore relevée : l'équipe a besoin du détail."""
        a = self.session.analyse
        return bool(self.session.erreur or (a is not None and self.session.autre is None and (
            a.refus or (a.edition is None and not a.depuis_accio))))

    def _copier_le_rapport(self) -> None:
        ecrit = rapport_import.copier(self.session)
        if self._rapport is not None:
            self._rapport.setText(tr("Copié : Ctrl+V sur le Discord"))
            self._rapport.setToolTip(tr("Il est aussi sur votre Bureau.") if ecrit else "")

    def _aide(self) -> QWidget:
        """Sous chaque écran, le Discord (Ludo, 2026-12-11 : l'aide du Discord conseillée partout) : une copie qui
        ne passe pas, une édition inconnue ou une question s'y règlent avec l'équipe."""
        ligne = QWidget()
        transparent(ligne, "aideImport")
        g = QGridLayout(ligne)
        g.setContentsMargins(4, 0, 4, 0)
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(2)
        g.addWidget(_icone("discord", 18, visuel.OR), 0, 0, 2, 1, Qt.AlignmentFlag.AlignTop)
        g.addWidget(visuel.libelle(tr("Une question, une copie qui ne passe pas ?"), 13, visuel.GRIS_CLAIR,
                                   retour=True), 0, 1)
        lien_discord = visuel.lien_or(tr("Le Discord vous répond"))
        lien_discord.setProperty("role", "discordImport")   # le nom « lien » reste : la feuille le vise
        lien_discord.clicked.connect(lambda: open_url(DISCORD_URL))
        g.addWidget(lien_discord, 1, 1, Qt.AlignmentFlag.AlignLeft)
        self._rapport = None
        if self._a_signaler():
            self._rapport = visuel.lien_or(tr("Copier le rapport à y coller"))
            self._rapport.setProperty("role", "rapportImport")
            self._rapport.setToolTip(tr("Les fichiers de votre copie et leurs empreintes, sans votre nom ni le contenu."))
            self._rapport.clicked.connect(self._copier_le_rapport)
            g.addWidget(self._rapport, 2, 1, Qt.AlignmentFlag.AlignLeft)
        g.setColumnStretch(1, 1)
        return ligne

    def _dessiner_etapes(self, ou: int) -> None:
        """Les trois pastilles du bandeau, reliées par un trait doré jusqu'à l'étape en cours (la maquette)."""
        _vider(self._etapes)
        for i, nom in enumerate((tr("Apporter"), tr("Vérifier"), tr("Importer"))):
            if i:
                trait = QFrame()
                trait.setFixedSize(24, 1)
                trait.setStyleSheet(f"background: {_TRAIT_FAIT if i <= ou else _TRAIT}; border: none;")
                self._etapes.addWidget(trait, alignment=Qt.AlignmentFlag.AlignVCenter)
            etape, lay = visuel.cadre("etapeImport", (14, 0, 14, 0), 8, horizontal=True)
            etape.setProperty("ici", i == ou)
            etape.setFixedHeight(32)
            if i < ou:
                lay.addWidget(_icone("coche", 14, visuel.VERT))
            else:
                lay.addWidget(visuel.temps(str(i + 1), 14, visuel.OR_CLAIR if i == ou else visuel.GRIS, gras=True))
            lay.addWidget(visuel.libelle(nom, 14, visuel.CREME if i == ou else visuel.GRIS_CLAIR))
            self._etapes.addWidget(etape)
        self._etapes.addStretch()

    def _alerte(self, phrase: str) -> QWidget:
        """L'échec ; quand il vient de l'antivirus, avec le geste qui le règle."""
        if not self.session.antivirus:
            return visuel.alerte(phrase)
        geste = visuel.bouton_nomme(tr("Que faire ?"), "boutonCadreOr")
        geste.clicked.connect(self._aide_antivirus)
        return visuel.alerte(phrase, geste)

    def _aide_antivirus(self) -> None:
        aide = AideAntivirus(self.session.install_path, self.window())
        aide.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        aide.exec()

    # ── Les écrans : chacun remplit le panneau et rend sa colonne ──

    def _ecran_apporter(self, lay: QVBoxLayout) -> QWidget:
        lay.addWidget(visuel.grand_titre(tr("D'où vient votre jeu ?"), 24, visuel.OR_CLAIR))
        if self.session.erreur:
            lay.addWidget(self._alerte(self.session.erreur))
        choix = QGridLayout()
        choix.setSpacing(12)
        groupe = QButtonGroup(self._corps)
        self.sources: dict[str, QPushButton] = {}
        for rang, (cle, icone, nom, texte) in enumerate((
                (DISQUE, "disque", tr("Le disque dans le lecteur"),
                 tr("Disque trouvé : {}").format(self._disques[0].nom or self._disques[0].racine) if self._disques
                 else tr("Aucun disque trouvé.")),
                (IMAGE, "images", tr("Une image du disque"), tr("Un fichier .iso ou .img, ou un .bin avec son .cue.")),
                (ARCHIVE, "archive", tr("Une archive du jeu"),
                 tr("Un fichier .7z ou .zip, même en plusieurs parties.")),
                (DOSSIER, "dossier", tr("Le jeu déjà installé"),
                 tr("Un dossier : une ancienne installation, ou une copie d'un autre PC.")))):
            b = self._tuile(cle, icone, nom, texte)
            b.clicked.connect(lambda _c=False, cle=cle: self.choisir(cle))
            groupe.addButton(b)
            choix.addWidget(b, rang // 2, rang % 2)
            self.sources[cle] = b
        choix.setColumnStretch(0, 1)
        choix.setColumnStretch(1, 1)
        lay.addLayout(choix)
        lay.addSpacing(4)
        self._copie_choisie(lay)
        self._faits = [self._ligne_dossier()]
        cote = self._colonne(
            [self._carte(
                ("cadenas", tr("Votre copie reste intacte"),
                 tr("Accio la lit et bâtit le jeu dans son propre dossier."), ""),
                ("telechargement", tr("Rien sans votre accord"),
                 tr("Le bilan dit ce qui se télécharge avant que rien ne parte."), ""))],
            (tr("Vérifier ma copie"), self._verifier), (tr("Annuler"), self.reject))
        if self.principal is not None:
            self.principal.setEnabled(self._source is not None)
        return cote

    def _tuile(self, cle: str, icone: str, nom: str, texte: str) -> QPushButton:
        """Une source : le pictogramme dans son rond, le nom, la phrase, et le rond de choix à droite."""
        b = QPushButton()
        b.setObjectName("tuileChoix")
        b.setCheckable(True)
        coche = cle == self._type
        b.setChecked(coche)
        actif = cle != DISQUE or bool(self._disques)
        b.setEnabled(actif)
        b.setAutoDefault(False)
        b.setCursor(Qt.CursorShape.PointingHandCursor if actif else Qt.CursorShape.ArrowCursor)
        b.setAccessibleName(nom)
        b.setAccessibleDescription(texte)
        b.setMinimumHeight(104)
        h = QHBoxLayout(b)
        h.setContentsMargins(18, 18, 18, 18)
        h.setSpacing(16)
        encre = visuel.OR if actif else visuel.GRIS
        rond = _rond(icone, 48, encre, "rgba(214, 167, 44, 0.12)" if actif else "rgba(255, 255, 255, 0.04)")
        col = QVBoxLayout()
        col.setSpacing(4)
        titre = visuel.libelle(nom, 17, visuel.CREME if actif else visuel.GRIS, retour=True)
        phrase = visuel.libelle(texte, 13, visuel.GRIS_CLAIR if actif else visuel.GRIS, retour=True)
        col.addWidget(titre)
        col.addWidget(phrase)
        col.addStretch()
        choix = QLabel()
        choix.setFixedSize(18, 18)
        choix.setStyleSheet("border: 5px solid #d6a72c; border-radius: 9px; background: #14110a;" if coche and actif
                            else "border: 1.5px solid #4a4a66; border-radius: 9px; background: transparent;")
        for w in (rond, titre, phrase, choix):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        h.addWidget(rond, 0, Qt.AlignmentFlag.AlignTop)
        h.addLayout(col, 1)
        h.addWidget(choix, 0, Qt.AlignmentFlag.AlignTop)
        return b

    def _copie_choisie(self, lay: QVBoxLayout) -> None:
        """Sous les tuiles : la copie retenue pour la source choisie, le geste qui en prend une autre, et ce
        qu'il faut en savoir."""
        disque = self._disques[0] if self._disques else None
        titre, vide, bouton, aide = {
            DISQUE: (tr("Lecteur trouvé"), tr("Aucun disque trouvé."), "",
                     tr("Laissez le disque dans le lecteur jusqu'à la fin de la vérification.")),
            IMAGE: (tr("Image choisie"), tr("Aucune image choisie."), tr("Choisir une image…"),
                    tr("L'image n'a pas besoin d'être montée : Accio la lit directement.")),
            ARCHIVE: (tr("Archive choisie"), tr("Aucune archive choisie."), tr("Choisir une archive…"),
                      tr("En plusieurs parties (.7z.001, .7z.002…), choisissez la première. Accio "
                         "l'extrait, la lit, puis efface ce qu'il a extrait.")),
            DOSSIER: (tr("Dossier choisi"), tr("Aucun dossier choisi."), tr("Choisir un dossier…"),
                      tr("Un exe retouché ou un fichier d'une autre version est simplement remplacé par le nôtre.")),
        }[self._type]
        lay.addWidget(surtitre(titre if self._source is not None else vide))
        rangee = QHBoxLayout()
        rangee.setSpacing(12)
        if self._source is not None:
            texte = (f"{disque.racine}  ·  {disque.nom}" if self._type == DISQUE and disque is not None and disque.nom
                     else str(self._source))
            chemin = _mono(QLabel(), 14)
            chemin.setObjectName("cheminImport")
            chemin.setTextFormat(Qt.TextFormat.PlainText)
            chemin.setFixedHeight(44)
            chemin.setMinimumWidth(1)
            chemin.setToolTip(texte)
            chemin.setText(texte)
            rangee.addWidget(chemin, 1)
        if bouton:
            autre = visuel.bouton_nomme(bouton, "boutonCadreOr")
            autre.setAutoDefault(False)
            autre.clicked.connect(self._parcourir)
            rangee.addWidget(autre)
        if self._source is None:
            rangee.addStretch(1)
        lay.addLayout(rangee)
        lay.addWidget(_phrase("infos", visuel.GRIS, aide))

    def _ecran_lecture(self, lay: QVBoxLayout) -> QWidget:
        """La maquette : le titre et le compte sur une ligne, ce que fait la lecture, la barre, le fichier lu."""
        tete, self._compte = _tete(tr("Lecture de votre copie"))
        lay.addLayout(tete)
        self._phase = visuel.libelle(tr("Ouverture de la copie…"), 15, visuel.CREME)
        lay.addWidget(self._phase)
        self._barre = _barre()
        lay.addWidget(self._barre)
        self._fichier = visuel.temps("", 13, visuel.GRIS)
        self._fichier.setMinimumWidth(1)
        lay.addWidget(self._fichier)
        self._faits = [self._ligne_copie(), self._ligne_dossier()]
        return self._colonne([self._carte(("infos", tr("Ce que fait la lecture"), tr(
            "Chaque fichier est comparé au nôtre : un fichier identique vient de votre copie, les autres se "
            "téléchargeront."), ""))], None,
                             (tr("Annuler"), self.session.revenir), tr("Rien n'est encore copié ni téléchargé."))

    def _ecran_refus(self, lay: QVBoxLayout, analyse: ip.Analyse) -> QWidget:
        if (autre_jeu := self.session.autre) is not None:
            return self._ecran_autre_jeu(lay, autre_jeu)
        titre, texte = refus(analyse.refus, self.game.name)
        lay.addWidget(_rond("attention", 56, "#e8968a", "rgba(224, 122, 106, 0.14)"))
        lay.addWidget(visuel.grand_titre(titre, 24, visuel.CREME))
        lay.addWidget(visuel.libelle(texte, 15, visuel.GRIS_CLAIR, retour=True))
        self._faits = [self._ligne_copie()]
        cartes: list[QWidget] = []
        autre = (tr("Choisir une autre copie"), self.session.revenir)
        note = tr("Rien n'a été copié ni téléchargé.")
        if self._poids_du_jeu:
            return self._colonne(cartes, (tr("Télécharger le jeu · {}").format(self._poids_du_jeu), self._telecharger),
                                 autre, note)
        # plus d'archive à proposer : l'équipe aide à trouver la copie qui passe
        return self._colonne(cartes, autre, (tr("Demander sur le Discord"), lambda: open_url(DISCORD_URL)), note)

    def _ecran_autre_jeu(self, lay: QVBoxLayout, autre_jeu: GameData) -> QWidget:
        """Une copie d'un autre jeu de la série (HP4 apporté à HP3) : la reconnaître et proposer son import."""
        importer = self.session.autre_a_importer
        lay.addWidget(_rond("infos", 56, visuel.OR_CLAIR, "rgba(214, 167, 44, 0.14)"))
        lay.addWidget(visuel.grand_titre(tr("Cette copie est celle de {}").format(autre_jeu.name), 24, visuel.CREME))
        lay.addWidget(visuel.libelle(
            tr("{} n'est pas encore installé : Accio peut l'importer avec cette copie, qui sera relue pour ce "
               "jeu.").format(autre_jeu.name) if importer
            else tr("{} est déjà installé : sa fiche vous y attend.").format(autre_jeu.name),
            15, visuel.GRIS_CLAIR, retour=True))
        self._faits = [self._ligne_copie()]
        source = self.session.source
        principal = ((tr("Importer ce jeu"), lambda: self._vers(autre_jeu, source, True))
                     if importer else (tr("Voir sa fiche"), lambda: self._vers(autre_jeu, None, False)))
        return self._colonne([], principal, (tr("Choisir une autre copie"), self.session.revenir),
                             tr("Rien n'a été copié ni téléchargé."))

    def _vers(self, autre_jeu: GameData, source: Path | None, importer: bool) -> None:
        self.accept()
        self.vers_autre_jeu.emit(autre_jeu, source, importer)

    def _ecran_bilan(self, lay: QVBoxLayout) -> QWidget:
        """La maquette : à gauche la copie reconnue et ce qui vient d'où, à droite le poids, le dossier et le geste."""
        analyse = self.session.analyse
        if analyse is None:
            return self._colonne([], None)
        # Le titre a sa ligne (coupé à 1280 quand l'édition la partageait, audit du 2026-12-12) ; l'édition dessous.
        tete = QVBoxLayout()
        tete.setSpacing(2)
        tete.addWidget(visuel.grand_titre(tr("Votre copie est reconnue"), 24, visuel.OR_CLAIR))
        if analyse.edition is not None:
            nom, detail = self.session.preparation.edition_affichee(analyse.edition)
            tete.addWidget(visuel.libelle(nom, 15, visuel.CREME, retour=True))
            if detail:
                tete.addWidget(visuel.libelle(detail, 13, visuel.GRIS_CLAIR, retour=True))
        elif analyse.depuis_accio:
            tete.addWidget(visuel.libelle(tr("Une copie d'Accio"), 15, visuel.CREME))
        lay.addLayout(tete)
        if self.session.erreur:
            lay.addWidget(self._alerte(tr("L'import s'est arrêté, rien n'a été posé : {}").format(self.session.erreur)))
        if analyse.edition is None and not analyse.depuis_accio:
            lay.addWidget(self._edition_inconnue())
        tuiles = QGridLayout()
        tuiles.setSpacing(12)
        n, m = len(analyse.plan.du_joueur), len(analyse.plan.a_telecharger)
        tuiles.addWidget(_provenance("provenanceVerte", "disque", visuel.VERT, tr("Depuis votre copie"), trn(
            n, "{} fichier", "{} fichiers").format(n) + " · " + format_bytes(analyse.octets_du_joueur), tr(
            "Cartes, musiques, textures et voix : identiques aux nôtres, rien à télécharger.")), 0, 0)
        apport = (tr("Votre copie porte déjà tout, correctif compris.") if not m
                  else tr("Les autres langues du jeu, et le correctif d'Accio s'il a changé.")
                  if analyse.sans_ses_langues
                  else tr("Le correctif d'Accio dans sa dernière version.") if analyse.depuis_accio
                  else tr("Le correctif d'Accio, le programme qui démarre sous Windows 10 et 11, et ce qu'aucun "
                          "disque ne porte, comme les autres langues."))
        tuiles.addWidget(_provenance("provenance", "telechargement", visuel.OR, tr("D'Accio"), trn(
            m, "{} fichier", "{} fichiers").format(m) if m else tr("Rien"), apport), 0, 1)
        tuiles.setColumnStretch(0, 1)
        tuiles.setColumnStretch(1, 1)
        lay.addLayout(tuiles)
        self._faits = [self._ligne_copie(), self._ligne_dossier()]
        if analyse.illisibles:
            lay.addWidget(_phrase("attention", visuel.GRIS, trn(
                len(analyse.illisibles), "{} archive de votre copie n'a pas pu être lue.",
                "{} archives de votre copie n'ont pas pu être lues.").format(len(analyse.illisibles))))
        poids_, lay_poids = visuel.cadre("carteOrImport", (20, 18, 20, 18), 10)
        lay_poids.addWidget(surtitre(tr("À télécharger")))
        self.poids = visuel.temps("", 34, visuel.OR_CLAIR)
        lay_poids.addWidget(self.poids)
        self._place = visuel.libelle("", 13, visuel.ROUGE, retour=True)
        self._place.hide()
        lay_poids.addWidget(self._place)
        lay_poids.addWidget(visuel.libelle(tr("Le jeu entier pèse {}.").format(format_bytes(analyse.octets_du_jeu)),
                                           13, visuel.GRIS, retour=True))
        cote = self._colonne(
            [poids_],
            (tr("Réessayer") if self.session.erreur else tr("Importer le jeu"), self._importer),
            (tr("Choisir une autre copie"), self.session.revenir))
        self._chiffrer()
        return cote

    @staticmethod
    def _edition_inconnue() -> QWidget:
        """Une édition pas encore relevée : rien ne change pour le joueur, et sa langue peut manquer aux autres."""
        ligne = QWidget()
        transparent(ligne)
        g = QGridLayout(ligne)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(4)
        g.addWidget(_icone("infos", 18, _BLEU), 0, 0, Qt.AlignmentFlag.AlignTop)
        g.addWidget(visuel.libelle(tr(
            "Votre édition n'est pas encore dans notre liste. Rien ne change pour vous : chaque fichier identique au "
            "nôtre vient de votre copie, le reste se télécharge."), 14, visuel.GRIS_CLAIR, retour=True), 0, 1)
        g.addWidget(visuel.libelle(tr(
            "Votre copie a une langue que nous n'avons pas ? Partagez-la sur le Discord : nous l'ajouterons pour "
            "tout le monde."), 14, visuel.GRIS_CLAIR, retour=True), 1, 1)
        partager = visuel.lien_or(tr("Partager ma version sur le Discord"))
        partager.clicked.connect(lambda: open_url(DISCORD_URL))
        g.addWidget(partager, 2, 1, Qt.AlignmentFlag.AlignLeft)
        g.setColumnStretch(1, 1)
        return ligne

    def _ecran_import(self, lay: QVBoxLayout) -> QWidget:
        """La maquette : le titre et le compte, la barre, puis une ligne par étape (repère, nom, détail, état)."""
        analyse = self.session.analyse
        n, m = (len(analyse.plan.du_joueur), len(analyse.plan.a_telecharger)) if analyse is not None else (0, 0)
        tete, self._compte = _tete(tr("Import en cours"))
        lay.addLayout(tete)
        self._barre = _barre()
        lay.addWidget(self._barre)
        lay.addSpacing(4)
        etapes = (
            (TELECHARGEMENT, tr("Téléchargement de ce qui manque"), trn(m, "{} fichier", "{} fichiers").format(m)),
            (POSE, tr("Copie des fichiers"), trn(n + m, "{} fichier", "{} fichiers").format(n + m)),
            (VERIFICATION, tr("Vérification de chaque fichier"),
             tr("Le jeu n'est déclaré installé que si tout est identique au nôtre.")))
        for cle, texte, detail in etapes:
            if cle == TELECHARGEMENT and not (analyse is not None and analyse.paquets):
                continue
            ligne, h = visuel.cadre("ligneImport", (4, 16, 4, 16), 16, horizontal=True)
            repere = QLabel()
            repere.setFixedSize(24, 24)
            repere.setAlignment(Qt.AlignmentFlag.AlignCenter)
            h.addWidget(repere)
            col = QVBoxLayout()
            col.setSpacing(2)
            nom = visuel.libelle(texte, 16, visuel.GRIS_CLAIR)
            col.addWidget(nom)
            sous = visuel.libelle(detail, 13, visuel.GRIS, retour=True)
            col.addWidget(sous)
            if cle == TELECHARGEMENT:
                self._detail_dl = sous
            h.addLayout(col, 1)
            etat = visuel.temps("", 13, visuel.GRIS)
            h.addWidget(etat)
            lay.addWidget(ligne)
            self._lignes[cle] = (repere, nom, etat)
        self._marquer(next(iter(self._lignes), ""))
        self._faits = [self._ligne_copie(), self._ligne_dossier()]
        return self._colonne([self._carte(
            ("fleche_droite", tr("Continuez à parcourir"),
             tr("L'import se poursuit si vous quittez cette page ; la fiche du jeu y ramène."), ""),
            ("corbeille", tr("Annulé, rien ne reste"), tr("Un import annulé ne laisse rien dans le dossier du jeu."), ""))],
            None, (tr("Annuler l'import"), self.session.revenir))

    def _marquer(self, ici: str) -> None:
        """Les étapes avant `ici` sont faites, `ici` est en cours, les suivantes à venir."""
        ordre = list(self._lignes)
        rang = ordre.index(ici) if ici in ordre else 0
        for i, cle in enumerate(ordre):
            repere, nom, etat = self._lignes[cle]
            if i < rang:
                repere.setStyleSheet("background: rgba(63, 191, 127, 0.14); border-radius: 12px;")
                repere.setPixmap(pixmap_icone("coche", 14, QColor(visuel.VERT)))
                etat.setText(tr("fait"))
                etat.setStyleSheet(f"color: {visuel.VERT}; background: transparent;")
            elif i == rang:
                repere.setStyleSheet("background: rgba(214, 167, 44, 0.16); border-radius: 12px;")
                repere.setPixmap(pixmap_icone("chrono", 14, QColor(visuel.OR)))
                etat.setText(tr("en cours"))
                etat.setStyleSheet(f"color: {visuel.OR_CLAIR}; background: transparent;")
            else:
                repere.clear()
                repere.setStyleSheet("border: 1.5px solid #4a4a66; border-radius: 12px; background: transparent;")
                etat.setText(tr("à venir"))
                etat.setStyleSheet(f"color: {visuel.GRIS}; background: transparent;")
            nom.setStyleSheet(f"color: {visuel.CREME if i <= rang else visuel.GRIS_CLAIR}; background: transparent;")

    def _ecran_fini(self, lay: QVBoxLayout) -> QWidget:
        analyse = self.session.analyse
        n = len(analyse.plan.du_joueur) + len(analyse.plan.a_telecharger) if analyse is not None else 0
        lay.addWidget(_rond("coche", 64, visuel.VERT, "rgba(63, 191, 127, 0.14)"))
        lay.addWidget(visuel.grand_titre(tr("Votre copie est importée"), 26, visuel.OR_CLAIR))
        lay.addWidget(visuel.libelle(trn(
            n, "{} fichier vérifié, identique au nôtre. Le jeu n'a plus besoin de votre copie.",
            "{} fichiers vérifiés, identiques aux nôtres. Le jeu n'a plus besoin de votre copie.").format(n), 15,
            visuel.GRIS_CLAIR, retour=True))
        self._faits = [self._ligne_dossier()]
        self._langues_du_jeu(lay)
        reglages = lien(tr("Résolution, manette et le reste : les réglages du jeu"))
        reglages.setStyleSheet(feuille_de_style())
        reglages.clicked.connect(self._reglages)
        lay.addSpacing(6)
        lay.addWidget(reglages, 0, Qt.AlignmentFlag.AlignLeft)
        return self._colonne(self._recapitulatif(), (tr("Jouer"), self._jouer),
                             (tr("Revenir au jeu"), self.accept))

    def _recapitulatif(self) -> list[QWidget]:
        """À droite de l'écran de fin : la copie, ce qui en vient, ce qu'Accio a ajouté, et pourquoi la garder."""
        analyse = self.session.analyse
        if analyse is None:
            return []
        n, m = len(analyse.plan.du_joueur), len(analyse.plan.a_telecharger)
        faits = [self._ligne_copie(),
                 ("coche", tr("Depuis votre copie"), trn(n, "{} fichier", "{} fichiers").format(n) + " · "
                  + format_bytes(analyse.octets_du_joueur), "")]
        if m:
            faits.append(("telechargement", tr("D'Accio"), trn(m, "{} fichier", "{} fichiers").format(m) + " · "
                          + poids(analyse.plan.octets_a_telecharger), ""))
        return [self._carte(*faits), self._carte(
            ("cadenas", tr("Gardez votre copie"), tr("Elle servira à réinstaller le jeu."), ""))]

    def _langues_du_jeu(self, lay: QVBoxLayout) -> None:
        """Avant de jouer : la langue dans laquelle le jeu démarrera, à changer d'un clic. Le disque n'en décide pas
        (l'import refait notre version, toutes ses langues comprises) : sans ce choix, un joueur qui importe son CD
        espagnol découvrait le jeu dans la langue du launcher (Ludo, 2026-12-13)."""
        self._radios: dict[str, QRadioButton] = {}
        manager = self.session.manager
        if manager is None or self.game.langues is None:
            return
        proposables = manager.langues_disponibles(self.game)
        if len(proposables) < 2:
            return
        lay.addSpacing(10)
        lay.addWidget(surtitre(tr("Langue du jeu")))
        choix = QWidget()
        transparent(choix, "languesImport")
        rangee = FlowLayout(choix, spacing=10)     # à la ligne : Quidditch a onze langues
        rangee.setContentsMargins(0, 0, 0, 0)
        groupe = QButtonGroup(self._corps)
        courant = manager.game_language(self.game)
        for langue in proposables:
            radio = QRadioButton(langue.label)
            radio.setCursor(Qt.CursorShape.PointingHandCursor)
            radio.setStyleSheet(themed(RADIO_STYLE))
            radio.setChecked(langue.code == courant)
            radio.toggled.connect(lambda coche, code=langue.code: self._choisir_langue(code) if coche else None)
            groupe.addButton(radio)
            rangee.addWidget(radio)
            self._radios[langue.code] = radio
        lay.addWidget(choix)
        lay.addWidget(_phrase("infos", visuel.GRIS, tr("Par défaut, le jeu suit la langue du launcher quand il l'a.")))

    def _choisir_langue(self, code: str) -> None:
        """La fiche applique (registre ou fichiers, une invite possible) ; les boutons reviennent ensuite sur ce que
        le jeu porte VRAIMENT, un choix refusé ne reste pas coché."""
        self.langue.emit(code)
        manager = self.session.manager
        courant = manager.game_language(self.game) if manager is not None else None
        for cle, radio in self._radios.items():
            radio.blockSignals(True)
            radio.setChecked(cle == courant)
            radio.blockSignals(False)

    def _reglages(self) -> None:
        self.accept()
        self.reglages.emit()

    # ── Ce que dit la session ──

    def _avance(self, etape: str, fait: int, total: int) -> None:
        if self._barre is None or self._compte is None:
            return
        self._barre.setValue(int(fait * 1000 // total) if total else 0)
        self._compte.setText(f"{fait} %" if etape == EXTRACTION else f"{format_bytes(fait)} / {format_bytes(total)}")
        if self._phase is not None:
            self._phase.setText(tr("Extraction de l'archive…") if etape == EXTRACTION
                                else tr("Comparaison des fichiers…"))
        ici = TELECHARGEMENT if etape == EXTRACTION else etape
        if ici in self._lignes:
            self._marquer(ici)
        if self._detail_dl is not None and ici == TELECHARGEMENT:
            self._detail_dl.setText(self._ou_en_est_le_telechargement(etape, fait, total))

    def _ou_en_est_le_telechargement(self, etape: str, fait: int, total: int) -> str:
        """Sous « Téléchargement de ce qui manque » : reçu sur attendu, débit et temps restant ; puis la décompression,
        qui suit le téléchargement et dont le pourcentage reste longtemps à 99 (Ludo, 2026-12-13 : « figé à 99 %, on
        sait pas où en est le téléchargement »)."""
        if etape == EXTRACTION:
            return tr("Décompression des fichiers reçus : {} %").format(fait)
        maintenant = time.monotonic()
        instant, recu, debit = self._mesure
        if fait < recu:                         # un autre paquet commence
            self._mesure = (maintenant, fait, 0.0)
        elif maintenant - instant >= 1.0:
            debit = (fait - recu) / (maintenant - instant)
            self._mesure = (maintenant, fait, debit)
        debit = self._mesure[2]
        _pc, deja, attendu, vitesse, reste = morceaux_de_progression(
            fait, total, debit, (total - fait) / debit if debit > 0 else 0)
        morceaux = [tr("{fait} sur {attendu}").format(fait=deja, attendu=attendu)]
        if debit > 0:
            morceaux += [vitesse, reste] if reste else [vitesse]
        return " · ".join(morceaux)

    def _lit(self, fichier: str) -> None:
        source = self.session.source
        if source is not None and fichier == source.name:
            fichier = ""        # l'archive qu'on extrait : déjà dite au pied du panneau
        if self._fichier is not None:
            metrique = self._fichier.fontMetrics()
            self._fichier.setText(metrique.elidedText(fichier, Qt.TextElideMode.ElideMiddle, self._fichier.width()))

    def _chiffrer(self) -> None:
        """Le poids à télécharger, et la place : sans elle, pas d'import."""
        analyse = self.session.analyse
        if analyse is None or self.principal is None:
            return
        self.poids.setText(poids(analyse.octets_a_telecharger) if analyse.paquets else tr("Rien"))
        besoin = analyse.octets_du_jeu + analyse.octets_a_telecharger
        dossier = next((d for d in (self.session.install_path, *self.session.install_path.parents) if d.exists()), None)
        libre = shutil.disk_usage(dossier).free if dossier is not None else besoin
        self.principal.setEnabled(libre >= besoin)
        if libre < besoin:
            self._place.setText(tr("Place insuffisante : {} libres, il en faut {}.").format(
                format_bytes(libre), format_bytes(besoin)))
            self._place.show()

    # ── Les gestes ──

    def choisir(self, cle: str) -> None:
        """Une tuile : la source retenue, rien d'autre. Le fichier ou le dossier se demande par le bouton « Choisir… »
        dessous : une tuile parcourue au clavier (les flèches la cochent) ou cliquée n'ouvre aucune fenêtre (Ludo,
        2026-12-13). La tuile garde le focus, l'écran rebâti."""
        self._type = cle
        self._source = self._chemins.get(cle)
        self._montrer()
        tuile = self.sources.get(cle)
        if tuile is not None:
            tuile.setFocus(Qt.FocusReason.OtherFocusReason)

    def _parcourir(self) -> None:
        depart = str(self._chemins.get(self._type, Path.home()))
        if self._type == IMAGE:
            chemin, _ = QFileDialog.getOpenFileName(self, tr("L'image du disque de {}").format(self.game.name), depart,
                                                    tr("Images de disque ({})").format(FILTRE_IMAGES))
        elif self._type == ARCHIVE:
            chemin, _ = QFileDialog.getOpenFileName(self, tr("L'archive de {}").format(self.game.name), depart,
                                                    tr("Archives du jeu ({})").format(FILTRE_ARCHIVES))
        else:
            chemin = QFileDialog.getExistingDirectory(self, tr("Le dossier de {}").format(self.game.name), depart)
        if chemin:
            choisi = Path(chemin)
            archive = archive_dans(choisi, self.session.preparation.dossier_jeu) if self._type == DOSSIER else None
            if archive is not None:      # le dossier ne fait que ranger l'archive : c'est elle, la copie
                self._type, choisi = ARCHIVE, archive
            self._chemins[self._type] = choisi
        self._source = self._chemins.get(self._type)
        self._montrer()

    def _verifier(self) -> None:
        if self._source is not None:
            self.session.verifier(self._source)

    def _importer(self) -> None:
        self.session.importer()

    def _jouer(self) -> None:
        self.accept()
        self.jouer.emit()

    def _telecharger(self) -> None:
        self.accept()
        self.telecharger.emit()

    # ── Le disque dans le lecteur ──

    def _chercher_un_disque(self) -> None:
        self._chercheur = ChercheDisque()
        _CHERCHEURS.append(self._chercheur)
        fil = self._chercheur
        fil.finished.connect(lambda: _CHERCHEURS.remove(fil) if fil in _CHERCHEURS else None)
        fil.result.connect(self._disques_trouves)
        fil.start()

    def _disques_trouves(self, disques: list[Disque]) -> None:
        self._disques = disques
        if disques:
            self._chemins[DISQUE] = disques[0].racine
        if disques and self.session.etat == APPORTER and self._source is None:
            self._type, self._source = DISQUE, disques[0].racine
            self._montrer()

    def done(self, code: int) -> None:
        for signal, slot in ((self.session.change, self._montrer), (self.session.progress, self._avance),
                             (self.session.lecture, self._lit)):
            try:
                signal.disconnect(slot)
            except TypeError:
                pass
        if self._chercheur is not None:
            try:
                self._chercheur.result.disconnect(self._disques_trouves)
            except TypeError:
                pass
            self._chercheur = None
        super().done(code)
