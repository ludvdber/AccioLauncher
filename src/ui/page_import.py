"""La page « Apporter votre copie » (1.6) : maquette validée par Ludo le 2026-12-03, trois étapes dans le bandeau.

1. Apporter : le disque dans le lecteur, une image, ou un dossier installé. 2. Vérifier : la lecture, puis le bilan (ce
qui vient de la copie, ce qu'Accio télécharge, les langues). 3. Importer : copie, téléchargement, vérification.

La page ne fait que montrer une `import_copie_ui.SessionImport` : fermée pendant un import, elle ne l'arrête pas, et une
autre page ouverte sur la même session reprend où il en est. Un refus dit pourquoi et propose le téléchargement du
jeu (`telecharger`, avec son poids quand il est téléchargeable) ou, sans archive, le Discord ; une autre copie dans
les deux cas. Sous chaque écran, le lien du Discord.
"""

import shutil
from collections.abc import Callable
from typing import cast
from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor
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
    QVBoxLayout,
    QWidget,
)

from src.core import import_preparation as ip
from src.core.formatting import format_bytes
from src.core.i18n import tr, trn
from src.core.import_fil import EXTRACTION, POSE, TELECHARGEMENT, VERIFICATION
from src.core.lecteurs import ChercheDisque, Disque
from src.core.liens import DISCORD_URL
from src.ui import course_visuel as visuel
from src.ui.bandeau_jeu import bandeau_du_jeu
from src.ui.composants import (
    MARGES_PAGE,
    TAILLE_MINIMALE_PAGE,
    bouton_retour,
    colonne_centree,
    feuille_de_style,
    surtitre,
    transparent,
)
from src.ui.entree_focus import entree_suit_le_focus
from src.ui.icon_button import pixmap_icone
from src.ui.import_copie_ui import APPORTER, BILAN, FINI, IMPORT, LECTURE, SessionImport
from src.ui.theme import themed
from src.ui.utils import open_url, zone_defilable

LARGEUR_PANNEAU = 1040
LARGEUR_BILAN, LARGEUR_COTE = 1280, 380
FILTRE_IMAGES = "*.iso *.bin *.cue"
FILTRE_ARCHIVES = "*.7z *.7z.001 *.zip"
DISQUE, IMAGE, ARCHIVE, DOSSIER = "disque", "image", "archive", "dossier"
_BLEU = "#9ab8e8"
_STYLE = themed("""
QDialog { background: #060611; }
QFrame#infoImport { background: rgba(120, 150, 220, 0.08); border: 1px solid rgba(140, 170, 230, 0.4);
                    border-radius: 8px; }
QFrame#etapeImport { background: rgba(10, 10, 22, 0.72); border: 1px solid #34345a; border-radius: 16px; }
QFrame#etapeImport[ici="true"] { background: rgba(214, 167, 44, 0.16); border-color: #d6a72c; }
QLabel#cheminImport { background: #0a0a16; border: 1px solid #2a2a48; border-radius: 4px; padding: 0 12px; }
QProgressBar { background: #1a1a30; border: none; border-radius: 5px; min-height: 10px; max-height: 10px; }
QProgressBar::chunk { background: #d6a72c; border-radius: 5px; }
""")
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


def _encart(nom: str, icone: str, couleur: str, titre: str, texte: str) -> QFrame:
    """Un cadre coloré : le pictogramme, un titre clair et sa phrase."""
    f, lay = visuel.cadre(nom, (16, 14, 16, 14), 12, horizontal=True)
    lay.addWidget(_icone(icone, 22, couleur), alignment=Qt.AlignmentFlag.AlignTop)
    col = QVBoxLayout()
    col.setSpacing(4)
    if titre:
        col.addWidget(visuel.libelle(titre, 18, visuel.CREME, retour=True))
    col.addWidget(visuel.libelle(texte, 14, visuel.GRIS_CLAIR, retour=True))
    lay.addLayout(col, 1)
    return f


def _provenance(nom: str, icone: str, couleur: str, titre: str, valeur: str, texte: str) -> QFrame:
    """Une tuile du bilan : d'où viennent les fichiers, combien, et ce qu'ils sont."""
    f, lay = visuel.cadre(nom, (16, 14, 16, 14), 12, horizontal=True)
    lay.addWidget(_icone(icone, 24, couleur), alignment=Qt.AlignmentFlag.AlignTop)
    col = QVBoxLayout()
    col.setSpacing(4)
    col.addWidget(visuel.libelle(titre, 13, visuel.GRIS_CLAIR))
    col.addWidget(visuel.temps(valeur, 20, visuel.CREME))
    col.addWidget(visuel.libelle(texte, 13, visuel.GRIS_CLAIR, retour=True))
    col.addStretch()
    lay.addLayout(col, 1)
    return f


class ImportPage(QDialog):
    jouer = pyqtSignal()
    telecharger = pyqtSignal()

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
        self.setWindowTitle(tr("Apporter votre copie"))
        self.setMinimumSize(*TAILLE_MINIMALE_PAGE)
        self.setStyleSheet(feuille_de_style() + visuel.STYLE + _STYLE)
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

    # ── Les écrans ──

    def _montrer(self) -> None:
        """Rebâtit le panneau pour l'état de la session."""
        _vider(self._lay)
        self._barre: QProgressBar | None = None
        self._fichier: QLabel | None = None
        self._compte: QLabel | None = None
        self._lignes: dict[str, tuple[QLabel, QLabel, QLabel]] = {}
        self.principal: QPushButton | None = None
        self._cote: QWidget | None = None
        etat = self.session.etat
        self._dessiner_etapes({APPORTER: 0, LECTURE: 1, BILAN: 1, IMPORT: 2, FINI: 3}[etat])
        panneau, lay_ = visuel.cadre("panneauCourse", (28, 24, 28, 24), 16)
        lay = cast(QVBoxLayout, lay_)
        panneau.setMaximumWidth(LARGEUR_PANNEAU)
        analyse = self.session.analyse
        if etat == BILAN and analyse is not None and analyse.refus:
            self._ecran_refus(lay, analyse)
        else:
            {APPORTER: self._ecran_apporter, LECTURE: self._ecran_lecture, BILAN: self._ecran_bilan,
             IMPORT: self._ecran_import, FINI: self._ecran_fini}[etat](lay)
        rangee = QWidget()
        transparent(rangee, "rangeeImport")
        h = QHBoxLayout(rangee)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(24)
        h.addStretch(1)
        if self._cote is not None:
            panneau.setMaximumWidth(LARGEUR_BILAN - LARGEUR_COTE - 24)
            h.addWidget(panneau, 100, Qt.AlignmentFlag.AlignTop)
            h.addWidget(self._cote)
        else:
            h.addWidget(panneau, 100)
        h.addStretch(1)
        self._lay.addWidget(rangee)
        self._lay.addSpacing(14)
        self._lay.addWidget(self._aide(), alignment=Qt.AlignmentFlag.AlignHCenter)
        self._lay.addStretch()
        if self.principal is not None:
            self.principal.setFocus(Qt.FocusReason.OtherFocusReason)

    @staticmethod
    def _aide() -> QWidget:
        """Sous chaque écran, le Discord (Ludo, 2026-12-11 : l'aide du Discord conseillée partout) : une copie qui
        ne passe pas, une édition inconnue ou une question s'y règlent avec l'équipe."""
        ligne = QWidget()
        transparent(ligne, "aideImport")
        h = QHBoxLayout(ligne)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(10)
        h.addWidget(_icone("discord", 18, visuel.OR))
        h.addWidget(visuel.libelle(tr("Une question, une copie qui ne passe pas ?"), 14, visuel.GRIS_CLAIR))
        lien_discord = visuel.lien_or(tr("Le Discord vous répond"))
        lien_discord.setProperty("role", "discordImport")   # le nom « lien » reste : la feuille le vise
        lien_discord.clicked.connect(lambda: open_url(DISCORD_URL))
        h.addWidget(lien_discord)
        return ligne

    def _dessiner_etapes(self, ou: int) -> None:
        _vider(self._etapes)
        for i, nom in enumerate((tr("Apporter"), tr("Vérifier"), tr("Importer"))):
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

    def _pied(self, lay: QVBoxLayout, principal: tuple[str, Callable[[], object]] | None,
              second: tuple[str, Callable[[], object]] | None = None, note: str = "") -> None:
        lay.addSpacing(6)
        rangee = QHBoxLayout()
        rangee.setSpacing(16)
        if principal is not None:
            self.principal = visuel.bouton_nomme(principal[0], "partirCourse", 17, cinzel_gras=True)
            self.principal.clicked.connect(lambda: principal[1]())
            rangee.addWidget(self.principal)
        if second is not None:
            b = visuel.bouton_nomme(second[0], "boutonCadre")
            b.clicked.connect(lambda: second[1]())
            rangee.addWidget(b)
        rangee.addWidget(visuel.libelle(note, 13, visuel.GRIS, retour=True), 1)
        lay.addLayout(rangee)

    def _ecran_apporter(self, lay: QVBoxLayout) -> None:
        lay.addWidget(visuel.grand_titre(tr("D'où vient votre jeu ?"), 24, visuel.OR_CLAIR))
        if self.session.erreur:
            lay.addWidget(visuel.alerte(self.session.erreur))
        choix = QGridLayout()
        choix.setSpacing(12)
        groupe = QButtonGroup(self._corps)
        self.sources: dict[str, QPushButton] = {}
        for col, (cle, icone, nom, texte) in enumerate((
                (DISQUE, "disque", tr("Le disque dans le lecteur"),
                 tr("Disque trouvé : {}").format(self._disques[0].nom or self._disques[0].racine) if self._disques
                 else tr("Aucun disque trouvé.")),
                (IMAGE, "images", tr("Une image du disque"), tr("Un fichier .iso, ou un .bin avec son .cue.")),
                (ARCHIVE, "archive", tr("Une archive du jeu"),
                 tr("Un fichier .7z ou .zip, même en plusieurs parties.")),
                (DOSSIER, "dossier", tr("Le jeu déjà installé"),
                 tr("Un dossier : une ancienne installation, ou une copie d'un autre PC.")))):
            b = QPushButton()
            b.setObjectName("tuileChoix")
            b.setCheckable(True)
            b.setChecked(cle == self._type)
            b.setEnabled(cle != DISQUE or bool(self._disques))
            b.setAutoDefault(False)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setAccessibleName(nom)
            b.setAccessibleDescription(texte)
            b.setMinimumHeight(172)     # quatre tuiles : trois lignes de texte sous le titre
            col_lay = QVBoxLayout(b)
            col_lay.setContentsMargins(16, 16, 16, 16)
            col_lay.setSpacing(8)
            rond = _icone(icone, 26, visuel.OR)
            rond.setStyleSheet("background: rgba(214, 167, 44, 0.10); border-radius: 22px;")
            rond.setFixedSize(44, 44)
            rond.setAlignment(Qt.AlignmentFlag.AlignCenter)
            for w in (rond, visuel.libelle(nom, 17, visuel.CREME, retour=True),
                      visuel.libelle(texte, 13, visuel.GRIS_CLAIR, retour=True)):
                w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                col_lay.addWidget(w)
            col_lay.addStretch()
            b.clicked.connect(lambda _c=False, cle=cle: self.choisir(cle))
            groupe.addButton(b)
            choix.addWidget(b, 0, col)
            choix.setColumnStretch(col, 1)
            self.sources[cle] = b
        lay.addLayout(choix)
        lay.addWidget(self._copie_choisie())
        lay.addWidget(_encart("bonneNouvelle", "cadenas", visuel.VERT, "", tr(
            "Votre copie n'est jamais modifiée. Accio la lit et bâtit le jeu dans son propre dossier.")))
        self._pied(lay, (tr("Vérifier ma copie"), self._verifier), (tr("Annuler"), self.reject),
                   tr("Rien ne se télécharge avant votre accord."))
        if self.principal is not None:
            self.principal.setEnabled(self._source is not None)

    def _copie_choisie(self) -> QFrame:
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
        f, lay = visuel.cadre("tuileCourse", (16, 14, 16, 14), 8)
        lay.addWidget(visuel.libelle(titre if self._source is not None else vide, 13, visuel.GRIS))
        if self._source is not None:
            rangee = QHBoxLayout()
            rangee.setSpacing(10)
            texte = (f"{disque.racine}  ·  {disque.nom}" if self._type == DISQUE and disque is not None and disque.nom
                     else str(self._source))
            chemin = visuel.temps("", 14)
            chemin.setObjectName("cheminImport")
            chemin.setFixedHeight(40)
            chemin.setMinimumWidth(1)
            chemin.setToolTip(texte)
            chemin.setText(texte)
            rangee.addWidget(chemin, 1)
            if bouton:
                autre = visuel.bouton_nomme(bouton, "boutonCadreOr")
                autre.clicked.connect(self._parcourir)
                rangee.addWidget(autre)
            lay.addLayout(rangee)
        elif bouton:
            autre = visuel.bouton_nomme(bouton, "boutonCadreOr")
            autre.clicked.connect(self._parcourir)
            lay.addWidget(autre, alignment=Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(visuel.libelle(aide, 13, visuel.GRIS, retour=True))
        return f

    def _ecran_lecture(self, lay: QVBoxLayout) -> None:
        """La maquette : le titre et le compte sur une ligne, la barre, le fichier lu, et ce que fait la lecture."""
        tete = QHBoxLayout()
        tete.addWidget(visuel.grand_titre(tr("Lecture de votre copie"), 24, visuel.OR_CLAIR), 1)
        self._compte = visuel.temps("", 15)
        tete.addWidget(self._compte, 0, Qt.AlignmentFlag.AlignBaseline)
        lay.addLayout(tete)
        self._barre = QProgressBar()
        self._barre.setRange(0, 1000)
        self._barre.setTextVisible(False)
        lay.addWidget(self._barre)
        self._fichier = visuel.temps("", 13, visuel.GRIS)
        self._fichier.setMinimumWidth(1)
        lay.addWidget(self._fichier)
        lay.addWidget(_encart("tuileCourse", "infos", visuel.GRIS_CLAIR, "", tr(
            "Chaque fichier est comparé au nôtre : un fichier identique vient de votre copie, les autres se "
            "téléchargeront.")))
        self._pied(lay, None, (tr("Annuler"), self.session.revenir),
                   tr("Rien n'est encore copié ni téléchargé."))

    def _ecran_refus(self, lay: QVBoxLayout, analyse: ip.Analyse) -> None:
        titre, texte = refus(analyse.refus, self.game.name)
        lay.addWidget(_encart("alerteCourse", "attention", "#e8968a", titre, texte))
        autre = (tr("Choisir une autre copie"), self.session.revenir)
        if self._poids_du_jeu:
            self._pied(lay, (tr("Télécharger le jeu · {}").format(self._poids_du_jeu), self._telecharger), autre,
                       tr("Rien n'a été copié ni téléchargé."))
        else:   # plus d'archive à proposer : l'équipe aide à trouver la copie qui passe
            self._pied(lay, autre, (tr("Demander sur le Discord"), lambda: open_url(DISCORD_URL)),
                       tr("Rien n'a été copié ni téléchargé."))

    def _ecran_bilan(self, lay: QVBoxLayout) -> None:
        """La maquette : à gauche la copie reconnue et ce qui vient d'où, à droite le poids, le dossier et le geste."""
        analyse = self.session.analyse
        if analyse is None:
            return
        tete = QHBoxLayout()
        tete.setSpacing(14)
        titre = visuel.grand_titre(tr("Votre copie est reconnue"), 24, visuel.OR_CLAIR)
        titre.setWordWrap(False)
        tete.addWidget(titre)
        sous_titre = (self.session.preparation.titre_edition(analyse.edition) if analyse.edition is not None
                      else tr("Un dossier installé par Accio") if analyse.depuis_accio else "")
        if sous_titre:
            tete.addWidget(visuel.libelle(sous_titre, 14, visuel.GRIS_CLAIR), 1, Qt.AlignmentFlag.AlignBaseline)
        else:
            tete.addStretch(1)
        lay.addLayout(tete)
        if self.session.erreur:
            lay.addWidget(visuel.alerte(tr("L'import s'est arrêté, rien n'a été posé : {}").format(self.session.erreur)))
        if analyse.edition is None and not analyse.depuis_accio:
            lay.addWidget(_encart("infoImport", "infos", _BLEU, "", tr(
                "Une édition que nous ne connaissons pas encore : tout ce qui est identique vient de votre copie.")))
        tuiles = QGridLayout()
        tuiles.setSpacing(12)
        n, m = len(analyse.plan.du_joueur), len(analyse.plan.a_telecharger)
        tuiles.addWidget(_provenance("bonneNouvelle", "disque", visuel.VERT, tr("Depuis votre copie"), trn(
            n, "{} fichier", "{} fichiers").format(n) + " · " + format_bytes(analyse.octets_du_joueur), tr(
            "Cartes, musiques, textures et voix : identiques aux nôtres, rien à télécharger.")), 0, 0)
        apport = (tr("Votre copie porte déjà tout, correctif compris.") if not m
                  else tr("Le correctif d'Accio dans sa dernière version.") if analyse.depuis_accio
                  else tr("Le correctif d'Accio, le programme qui démarre sous Windows 10 et 11, et ce qu'aucun "
                          "disque ne porte, comme les autres langues."))
        tuiles.addWidget(_provenance("tuileCourse", "telechargement", visuel.OR, tr("D'Accio"), trn(
            m, "{} fichier", "{} fichiers").format(m) if m else tr("Rien"), apport), 0, 1)
        tuiles.setColumnStretch(0, 1)
        tuiles.setColumnStretch(1, 1)
        lay.addLayout(tuiles)
        if analyse.illisibles:
            lay.addWidget(visuel.libelle(trn(
                len(analyse.illisibles), "{} archive de votre copie n'a pas pu être lue.",
                "{} archives de votre copie n'ont pas pu être lues.").format(len(analyse.illisibles)), 13, visuel.GRIS,
                retour=True))
        self._cote = self._cote_du_bilan(analyse)
        self._chiffrer()

    def _cote_du_bilan(self, analyse: ip.Analyse) -> QWidget:
        cote = QWidget()
        transparent(cote, "coteImport")
        cote.setFixedWidth(LARGEUR_COTE)
        col = QVBoxLayout(cote)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(12)
        poids_, lay = visuel.cadre("panneauOr", (18, 18, 18, 18), 12)
        lay.addWidget(surtitre(tr("À télécharger")))
        self.poids = visuel.temps("", 34, visuel.OR_CLAIR)
        lay.addWidget(self.poids)
        self._place = visuel.libelle("", 13, visuel.ROUGE, retour=True)
        self._place.hide()
        lay.addWidget(self._place)
        lay.addWidget(visuel.libelle(tr("Le jeu entier pèse {}.").format(format_bytes(analyse.octets_du_jeu)), 13,
                                     visuel.GRIS, retour=True))
        col.addWidget(poids_)
        dossier, lay = visuel.cadre("panneauCourse", (18, 14, 18, 14), 8)
        lay.addWidget(visuel.libelle(tr("Installé dans"), 13, visuel.GRIS))
        # Un chemin n'a pas d'espace : une coupure invisible après chaque séparateur le fait passer à la ligne là.
        chemin = self.session.install_path / self.session.preparation.dossier_jeu
        lay.addWidget(visuel.libelle(str(chemin).replace("\\", "\\\u200b").replace("/", "/\u200b"), 13, visuel.CREME, retour=True))
        col.addWidget(dossier)
        col.addStretch(1)
        self.principal = visuel.bouton_nomme(tr("Réessayer") if self.session.erreur else tr("Importer le jeu"),
                                             "partirCourse", 18, cinzel_gras=True)
        self.principal.clicked.connect(self._importer)
        col.addWidget(self.principal)
        autre = visuel.lien_or(tr("Choisir une autre copie"))
        autre.clicked.connect(self.session.revenir)
        col.addWidget(autre, alignment=Qt.AlignmentFlag.AlignHCenter)
        return cote

    def _ecran_import(self, lay: QVBoxLayout) -> None:
        """La maquette : le titre et le compte, la barre, puis une ligne par étape (repère, nom, détail, état)."""
        analyse = self.session.analyse
        n, m = (len(analyse.plan.du_joueur), len(analyse.plan.a_telecharger)) if analyse is not None else (0, 0)
        tete = QHBoxLayout()
        tete.addWidget(visuel.grand_titre(tr("Import en cours"), 24, visuel.OR_CLAIR), 1)
        self._compte = visuel.temps("", 15)
        tete.addWidget(self._compte, 0, Qt.AlignmentFlag.AlignBaseline)
        lay.addLayout(tete)
        self._barre = QProgressBar()
        self._barre.setRange(0, 1000)
        self._barre.setTextVisible(False)
        lay.addWidget(self._barre)
        etapes = (
            (TELECHARGEMENT, tr("Téléchargement de ce qui manque"), trn(m, "{} fichier", "{} fichiers").format(m)),
            (POSE, tr("Copie des fichiers"), trn(n + m, "{} fichier", "{} fichiers").format(n + m)),
            (VERIFICATION, tr("Vérification de chaque fichier"),
             tr("Le jeu n'est déclaré installé que si tout est identique au nôtre.")))
        for cle, texte, detail in etapes:
            if cle == TELECHARGEMENT and not (analyse is not None and analyse.paquets):
                continue
            ligne, h = visuel.cadre("ligneClassee", (4, 14, 4, 14), 14, horizontal=True)
            repere = QLabel()
            repere.setFixedSize(22, 22)
            repere.setAlignment(Qt.AlignmentFlag.AlignCenter)
            h.addWidget(repere)
            col = QVBoxLayout()
            col.setSpacing(2)
            nom = visuel.libelle(texte, 16, visuel.GRIS_CLAIR)
            col.addWidget(nom)
            col.addWidget(visuel.libelle(detail, 13, visuel.GRIS, retour=True))
            h.addLayout(col, 1)
            etat = visuel.temps("", 13, visuel.GRIS)
            h.addWidget(etat)
            lay.addWidget(ligne)
            self._lignes[cle] = (repere, nom, etat)
        self._marquer(next(iter(self._lignes), ""))
        self._pied(lay, None, (tr("Annuler l'import"), self.session.revenir), tr(
            "Vous pouvez parcourir le launcher pendant l'import. Annulé, il ne laisse rien dans le dossier du jeu."))

    def _marquer(self, ici: str) -> None:
        """Les étapes avant `ici` sont faites, `ici` est en cours, les suivantes à venir."""
        ordre = list(self._lignes)
        rang = ordre.index(ici) if ici in ordre else 0
        for i, cle in enumerate(ordre):
            repere, nom, etat = self._lignes[cle]
            if i < rang:
                repere.setStyleSheet("")
                repere.setPixmap(pixmap_icone("coche", 20, QColor(visuel.VERT)))
                etat.setText(tr("fait"))
                etat.setStyleSheet(f"color: {visuel.VERT}; background: transparent;")
            elif i == rang:
                repere.setStyleSheet("")
                repere.setPixmap(pixmap_icone("chrono", 20, QColor(visuel.OR)))
                etat.setText(tr("en cours"))
                etat.setStyleSheet(f"color: {visuel.CREME}; background: transparent;")
            else:
                repere.clear()
                repere.setStyleSheet("border: 1.5px solid #4a4a66; border-radius: 10px; background: transparent;")
                etat.setText(tr("à venir"))
                etat.setStyleSheet(f"color: {visuel.GRIS}; background: transparent;")
            nom.setStyleSheet(f"color: {visuel.CREME if i <= rang else visuel.GRIS_CLAIR}; background: transparent;")

    def _ecran_fini(self, lay: QVBoxLayout) -> None:
        analyse = self.session.analyse
        n = len(analyse.plan.du_joueur) + len(analyse.plan.a_telecharger) if analyse is not None else 0
        lay.addWidget(_encart("bonneNouvelle", "coche", visuel.VERT, tr("Votre copie est importée"), trn(
            n, "{} fichier vérifié, identique au nôtre. Le jeu n'a plus besoin de votre copie.",
            "{} fichiers vérifiés, identiques aux nôtres. Le jeu n'a plus besoin de votre copie.").format(n)))
        self._pied(lay, (tr("Jouer"), self._jouer), (tr("Revenir au jeu"), self.accept))

    # ── Ce que dit la session ──

    def _avance(self, etape: str, fait: int, total: int) -> None:
        if self._barre is None or self._compte is None:
            return
        self._barre.setValue(int(fait * 1000 // total) if total else 0)
        self._compte.setText(f"{fait} %" if etape == EXTRACTION else f"{format_bytes(fait)} / {format_bytes(total)}")
        ici = TELECHARGEMENT if etape == EXTRACTION else etape
        if ici in self._lignes:
            self._marquer(ici)

    def _lit(self, fichier: str) -> None:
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
        """Une tuile : la source retenue. Une image ou un dossier pas encore montrés se demandent tout de suite."""
        self._type = cle
        if cle != DISQUE and cle not in self._chemins:
            self._parcourir()
            return
        self._source = self._chemins.get(cle)
        self._montrer()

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
            self._chemins[self._type] = Path(chemin)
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
