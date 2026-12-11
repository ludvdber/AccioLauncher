"""La page « Apporter votre copie » (1.6) : maquette validée par Ludo le 2026-12-03, trois étapes dans le bandeau.

1. Apporter : le disque dans le lecteur, une image, ou un dossier installé. 2. Vérifier : la lecture, puis le bilan (ce
qui vient de la copie, ce qu'Accio télécharge, les langues). 3. Importer : copie, téléchargement, vérification.

La page ne fait que montrer une `import_copie_ui.SessionImport` : fermée pendant un import, elle ne l'arrête pas, et une
autre page ouverte sur la même session reprend où il en est. Un refus dit pourquoi et propose une autre copie ; le
téléchargement du jeu, lui, est sur la fiche.
"""

import shutil
from collections.abc import Callable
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
from src.ui import course_visuel as visuel
from src.ui.bandeau_jeu import bandeau_du_jeu
from src.ui.composants import (
    MARGES_PAGE,
    TAILLE_MINIMALE_PAGE,
    bouton_retour,
    colonne_centree,
    feuille_de_style,
    filtre,
    surtitre,
    transparent,
)
from src.ui.entree_focus import entree_suit_le_focus
from src.ui.flow_layout import FlowLayout
from src.ui.icon_button import pixmap_icone
from src.ui.import_copie_ui import APPORTER, BILAN, FINI, IMPORT, LECTURE, SessionImport
from src.ui.theme import themed
from src.ui.utils import zone_defilable

LARGEUR_PANNEAU = 1040
FILTRE_IMAGES = "*.iso *.bin *.cue"
DISQUE, IMAGE, DOSSIER = "disque", "image", "dossier"
_BLEU = "#9ab8e8"
_STYLE = themed("""
QDialog { background: #060611; }
QFrame#infoImport { background: rgba(120, 150, 220, 0.08); border: 1px solid rgba(140, 170, 230, 0.4);
                    border-radius: 8px; }
QFrame#etapeImport { background: rgba(10, 10, 22, 0.72); border: 1px solid #34345a; border-radius: 16px; }
QFrame#etapeImport[ici="true"] { background: rgba(214, 167, 44, 0.16); border-color: #d6a72c; }
QProgressBar { background: #1a1a30; border: none; border-radius: 5px; min-height: 10px; max-height: 10px; }
QProgressBar::chunk { background: #d6a72c; border-radius: 5px; }
""")
# Les chercheurs de disque encore en marche quand leur page se ferme (un lecteur qui se met en rotation) : jamais
# détruits avant leur fin.
_CHERCHEURS: list[ChercheDisque] = []


def nom_langue(code: str) -> str:
    return {"fr": tr("Français"), "en": tr("Anglais"), "de": tr("Allemand"), "it": tr("Italien"), "es": tr("Espagnol"),
            "pt": tr("Portugais"), "br": tr("Portugais du Brésil"), "nl": tr("Néerlandais"), "sv": tr("Suédois"),
            "da": tr("Danois"), "no": tr("Norvégien")}.get(code, code)


def refus(code: str, nom_du_jeu: str) -> tuple[str, str]:
    """Le titre et la phrase d'un refus."""
    return {
        ip.AUTRE_JEU: (tr("Cette copie n'est pas celle de ce jeu"),
                       tr("Aucun des fichiers que toutes les éditions de {} partagent n'y est. C'est peut-être un autre "
                          "jeu de la série : il s'importe depuis sa propre fiche.").format(nom_du_jeu)),
        ip.PROGRAMME_PROTEGE: (tr("Ce disque ne démarre plus sur Windows 10 et 11"),
                               tr("C'est bien ce jeu, mais la protection de son disque est refusée par Windows. Accio ne "
                                  "sait pas encore l'importer.")),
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


class ImportPage(QDialog):
    jouer = pyqtSignal()

    def __init__(self, session: SessionImport, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        entree_suit_le_focus(self)
        self.session = session
        self.game = session.game
        self._disques: list[Disque] = []
        self._source: Path | None = None
        self._type = DOSSIER
        self._langues: set[str] = set()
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
        self._lignes: dict[str, tuple[QLabel, QLabel]] = {}
        self.principal: QPushButton | None = None
        etat = self.session.etat
        self._dessiner_etapes({APPORTER: 0, LECTURE: 1, BILAN: 1, IMPORT: 2, FINI: 3}[etat])
        panneau, lay = visuel.cadre("panneauCourse", (28, 24, 28, 24), 16)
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
        h.addStretch(1)
        h.addWidget(panneau, 100)
        h.addStretch(1)
        self._lay.addWidget(rangee)
        self._lay.addStretch()
        if self.principal is not None:
            self.principal.setFocus(Qt.FocusReason.OtherFocusReason)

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
            b.setMinimumHeight(150)
            col_lay = QVBoxLayout(b)
            col_lay.setContentsMargins(16, 14, 16, 14)
            col_lay.setSpacing(8)
            for w in (_icone(icone, 26, visuel.OR), visuel.libelle(nom, 17, visuel.CREME, retour=True),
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
        if self._source is not None:
            lay.addWidget(visuel.tuile(tr("Votre copie"), str(self._source))[0])
        lay.addWidget(_encart("bonneNouvelle", "cadenas", visuel.VERT, "", tr(
            "Votre copie n'est jamais modifiée. Accio la lit et bâtit le jeu dans son propre dossier.")))
        self._pied(lay, (tr("Vérifier ma copie"), self._verifier), (tr("Annuler"), self.reject),
                   tr("Rien ne se télécharge avant votre accord."))
        if self.principal is not None:
            self.principal.setEnabled(self._source is not None)

    def _ecran_lecture(self, lay: QVBoxLayout) -> None:
        lay.addWidget(visuel.grand_titre(tr("Lecture de votre copie"), 24, visuel.OR_CLAIR))
        self._ajouter_barre(lay)
        self._fichier = visuel.libelle("", 13, visuel.GRIS)
        self._fichier.setMinimumWidth(1)
        lay.addWidget(self._fichier)
        self._pied(lay, None, (tr("Annuler"), self.session.revenir), tr("Rien n'est encore copié ni téléchargé."))

    def _ecran_refus(self, lay: QVBoxLayout, analyse: ip.Analyse) -> None:
        titre, texte = refus(analyse.refus, self.game.name)
        lay.addWidget(_encart("alerteCourse", "attention", "#e8968a", titre, texte))
        self._pied(lay, (tr("Choisir une autre copie"), self.session.revenir),
                   (tr("Revenir au jeu"), self.reject), tr("Rien n'a été copié ni téléchargé."))

    def _ecran_bilan(self, lay: QVBoxLayout) -> None:
        analyse = self.session.analyse
        if analyse is None:
            return
        lay.addWidget(visuel.grand_titre(tr("Votre copie est reconnue"), 24, visuel.OR_CLAIR))
        if self.session.erreur:
            lay.addWidget(visuel.alerte(tr("L'import s'est arrêté, rien n'a été posé : {}").format(self.session.erreur)))
        if analyse.edition is not None:
            lay.addWidget(visuel.libelle(self.session.preparation.titre_edition(analyse.edition), 14,
                                         visuel.GRIS_CLAIR, retour=True))
        else:
            lay.addWidget(_encart("infoImport", "infos", _BLEU, "", tr(
                "Une édition que nous ne connaissons pas encore : tout ce qui est identique vient de votre copie.")))
        tuiles = QGridLayout()
        tuiles.setSpacing(12)
        n = len(analyse.plan.du_joueur)
        tuiles.addWidget(visuel.tuile(tr("Depuis votre copie"), trn(n, "{} fichier, {}", "{} fichiers, {}").format(
            n, format_bytes(analyse.octets_du_joueur)), valeur_px=18, valeur_temps=True, encre=visuel.VERT)[0], 0, 0)
        tuile, self.poids = visuel.tuile(tr("À télécharger"), "", valeur_px=18, valeur_temps=True, encre=visuel.OR_CLAIR)
        tuiles.addWidget(tuile, 0, 1)
        lay.addLayout(tuiles)
        if analyse.langues:
            lay.addWidget(surtitre(tr("Langues du jeu")))
            pastilles = FlowLayout(spacing=8)
            self.cases: dict[str, QPushButton] = {}
            for langue in analyse.langues:
                case = filtre(f"{nom_langue(langue.code)} · " + (
                    tr("sur votre copie") if langue.du_joueur else format_bytes(langue.taille)), grand=True)
                case.setChecked(langue.du_joueur or langue.code in self._langues)
                case.setEnabled(not langue.du_joueur)
                case.toggled.connect(lambda oui, code=langue.code: self._cocher(code, oui))
                self.cases[langue.code] = case
                pastilles.addWidget(case)
            lay.addLayout(pastilles)
        if analyse.illisibles:
            lay.addWidget(visuel.libelle(trn(
                len(analyse.illisibles), "{} archive de votre copie n'a pas pu être lue.",
                "{} archives de votre copie n'ont pas pu être lues.").format(len(analyse.illisibles)), 13, visuel.GRIS,
                retour=True))
        lay.addWidget(visuel.libelle(tr("Installé dans {}").format(
            self.session.install_path / self.session.preparation.dossier_jeu), 13, visuel.GRIS, retour=True))
        self._pied(lay, (tr("Réessayer") if self.session.erreur else tr("Importer le jeu"), self._importer),
                   (tr("Choisir une autre copie"), self.session.revenir))
        self._chiffrer()

    def _ecran_import(self, lay: QVBoxLayout) -> None:
        lay.addWidget(visuel.grand_titre(tr("Import en cours"), 24, visuel.OR_CLAIR))
        self._ajouter_barre(lay)
        telecharge = self.session.analyse is not None and bool(self.session.analyse.paquets)
        for cle, texte in ((TELECHARGEMENT, tr("Téléchargement de ce qui manque")), (POSE, tr("Copie des fichiers")),
                           (VERIFICATION, tr("Vérification de chaque fichier"))):
            if cle == TELECHARGEMENT and not telecharge:
                continue
            rangee = QHBoxLayout()
            nom, etat = visuel.libelle(texte, 16, visuel.GRIS_CLAIR), visuel.libelle(tr("à venir"), 13, visuel.GRIS)
            rangee.addWidget(nom, 1)
            rangee.addWidget(etat)
            lay.addLayout(rangee)
            self._lignes[cle] = (nom, etat)
        self._pied(lay, None, (tr("Annuler l'import"), self.session.revenir), tr(
            "Vous pouvez parcourir le launcher pendant l'import. Annulé, il ne laisse rien dans le dossier du jeu."))

    def _ecran_fini(self, lay: QVBoxLayout) -> None:
        analyse = self.session.analyse
        n = len(analyse.plan.du_joueur) + len(analyse.plan.a_telecharger) if analyse is not None else 0
        lay.addWidget(_encart("bonneNouvelle", "coche", visuel.VERT, tr("Votre copie est importée"), trn(
            n, "{} fichier vérifié. Le jeu n'a plus besoin de votre disque.",
            "{} fichiers vérifiés. Le jeu n'a plus besoin de votre disque.").format(n)))
        self._pied(lay, (tr("Jouer"), self._jouer), (tr("Revenir au jeu"), self.accept))

    def _ajouter_barre(self, lay: QVBoxLayout) -> None:
        self._barre = QProgressBar()
        self._barre.setRange(0, 1000)
        self._barre.setTextVisible(False)
        self._compte = visuel.temps("", 15)
        lay.addWidget(self._compte)
        lay.addWidget(self._barre)

    # ── Ce que dit la session ──

    def _avance(self, etape: str, fait: int, total: int) -> None:
        if self._barre is None or self._compte is None:
            return
        self._barre.setValue(int(fait * 1000 // total) if total else 0)
        self._compte.setText(f"{fait} %" if etape == EXTRACTION else f"{format_bytes(fait)} / {format_bytes(total)}")
        ordre = list(self._lignes)
        ici = TELECHARGEMENT if etape == EXTRACTION else etape
        if ici not in ordre:
            return
        for i, cle in enumerate(ordre):
            nom, etat = self._lignes[cle]
            rang = ordre.index(ici)
            etat.setText(tr("fait") if i < rang else tr("en cours") if i == rang else tr("à venir"))

    def _lit(self, fichier: str) -> None:
        if self._fichier is not None:
            metrique = self._fichier.fontMetrics()
            self._fichier.setText(metrique.elidedText(fichier, Qt.TextElideMode.ElideMiddle, self._fichier.width()))

    def _chiffrer(self) -> None:
        """Le poids à télécharger, et la place : sans elle, pas d'import."""
        analyse = self.session.analyse
        if analyse is None or self.principal is None:
            return
        self.poids.setText(poids(analyse.octets_a_telecharger) if analyse.paquets
                           else tr("Rien : tout vient de votre copie"))
        besoin = analyse.octets_du_jeu + analyse.octets_a_telecharger
        dossier = next((d for d in (self.session.install_path, *self.session.install_path.parents) if d.exists()), None)
        libre = shutil.disk_usage(dossier).free if dossier is not None else besoin
        self.principal.setEnabled(libre >= besoin)
        if libre < besoin:
            self.poids.setText(tr("Place insuffisante : {} libres, il en faut {}.").format(
                format_bytes(libre), format_bytes(besoin)))

    # ── Les gestes ──

    def choisir(self, cle: str) -> None:
        depart = str(Path.home())
        if cle == DISQUE:
            chemin = str(self._disques[0].racine) if self._disques else ""
        elif cle == IMAGE:
            chemin, _ = QFileDialog.getOpenFileName(self, tr("L'image du disque de {}").format(self.game.name), depart,
                                                    tr("Images de disque ({})").format(FILTRE_IMAGES))
        else:
            chemin = QFileDialog.getExistingDirectory(self, tr("Le dossier de {}").format(self.game.name), depart)
        if chemin:
            self._type, self._source = cle, Path(chemin)
        self._montrer()

    def _verifier(self) -> None:
        if self._source is not None:
            self._langues.clear()
            self.session.verifier(self._source)

    def _cocher(self, code: str, oui: bool) -> None:
        (self._langues.add if oui else self._langues.discard)(code)
        self.session.choisir_langues(self._langues)
        self._chiffrer()

    def _importer(self) -> None:
        self.session.importer(self._langues)

    def _jouer(self) -> None:
        self.accept()
        self.jouer.emit()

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
