"""« J'ai déjà le jeu » (1.6, « Apportez votre copie ») : le dialogue, et l'orchestration d'un import.

Depuis la fiche d'un jeu NON installé, et seulement quand une table d'empreintes décrit l'archive que la fiche
installerait (`import_preparation.disponible`). Le joueur montre un dossier (CD monté, jeu installé, copie) ou une
image `.iso`, `.bin`, `.cue` ; le fil `core/import_fil.ImportCopie` relève ses fichiers, puis le dialogue dit :

- l'édition reconnue, ou « édition inconnue » (seuls les fichiers communs à toutes les éditions sont repris) ;
- la part qui vient du disque, et ce qu'il faut télécharger avec son POIDS (celui des paquets choisis, règle du poids
  annoncé) ;
- ce qui n'a pas pu être lu sur le disque (un cabinet ou un zip abîmé : ses fichiers se téléchargent) ;
- sur un refus (pas ce jeu, ou rien de reconnu sous `SEUIL_REFUS`), pourquoi, et « Télécharger le jeu » : le
  téléchargement normal.

« Importer » lance la seconde passe du même fil. La fin de l'import fait ce que fait la fin d'une installation
(`GameOperations._on_install_finished`) : configs de `post_install`, rangement, origines gardées, état et version.
"""

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QProgressBar, QVBoxLayout, QWidget

from src.core import import_preparation as ip
from src.core import reglages_conserves
from src.core.config import cache_pour
from src.core.formatting import format_bytes
from src.core.game_data import GameData
from src.core.game_manager import GameState
from src.core.i18n import tr, trn
from src.core.import_copie import ImportRefuse
from src.core.import_fil import EXTRACTION, INVENTAIRE, POSE, TELECHARGEMENT, ImportCopie
from src.core.post_install import apply_config_files, ranger_dans_sous_dossier
from src.core.thread_utils import liberer_apres_fin
from src.ui.composants import bouton, feuille_de_style
from src.ui.entree_focus import entree_suit_le_focus
from src.ui.fenetre_message import message
from src.ui.fonts import body_font, cinzel
from src.ui.theme import themed

if TYPE_CHECKING:
    from src.ui.game_detail import GameDetailView

log = logging.getLogger(__name__)

_FENETRE = "QDialog { background: #0d0d1a; border: 1px solid rgba(214,167,44,0.3); }"
_BARRE = ("QProgressBar { background: #141428; border: 1px solid #2a2a48; border-radius: 4px; height: 8px; }"
          "QProgressBar::chunk { background: #d6a72c; border-radius: 3px; }")
_GRIS = "color: #8a8aaa; background: transparent;"
_TEXTE = "color: #e0e0f0; background: transparent;"
_OR = "color: #d6a72c; background: transparent;"
_ROUGE = "color: #e07a6a; background: transparent;"
FILTRE_IMAGES = "*.iso *.bin *.cue"
# Ce que le dialogue a décidé.
IMPORTE, TELECHARGER = "importe", "telecharger"
# Un fil annulé qui ne répond pas dans le délai, gardé jusqu'à sa fin (comme `GameOperations._zombies`) : un nouvel
# import du même jeu attend, il ne repartirait pas sur les `.part` qu'il tient encore.
_ZOMBIES: list[ImportCopie] = []


def _libelle(texte: str, style: str = _TEXTE, taille: int = 12) -> QLabel:
    lbl = QLabel(texte)
    lbl.setTextFormat(Qt.TextFormat.PlainText)
    lbl.setWordWrap(True)
    lbl.setFont(body_font(taille))
    lbl.setStyleSheet(themed(style))
    return lbl


def raison(code: str) -> str:
    return {
        ip.AUTRE_JEU: tr("Ce disque n'est pas celui de ce jeu : aucun des fichiers que toutes ses éditions partagent "
                         "n'y est."),
        ip.RIEN_DE_RECONNU: tr("Presque rien de ce disque n'est reconnu : l'import n'apporterait rien."),
    }.get(code, code)


def etape(code: str) -> str:
    return {INVENTAIRE: tr("Lecture du disque…"), TELECHARGEMENT: tr("Téléchargement de ce qui manque…"),
            EXTRACTION: tr("Extraction…"), POSE: tr("Copie et vérification de chaque fichier…")}.get(code, "")


def zombie_de(jeu: str) -> bool:
    return any(z.preparation.jeu == jeu and z.isRunning() for z in _ZOMBIES)


class ImportCopieDialog(QDialog):
    """Choisir la source, lire ce qu'elle apporte, importer. `issue` dit ce qui a été décidé."""

    def __init__(self, game: GameData, preparation: ip.Preparation, install_path: Path,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        entree_suit_le_focus(self)
        self.game, self.preparation, self.install_path = game, preparation, Path(install_path)
        self.issue = ""
        self.analyse: ip.Analyse | None = None
        self._fil: ImportCopie | None = None
        self.setWindowTitle(tr("J'ai déjà {}").format(game.name))
        self.setMinimumWidth(560)
        self.setStyleSheet(themed(_FENETRE) + feuille_de_style())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 16)
        layout.setSpacing(10)
        titre = _libelle(tr("J'ai déjà {}").format(game.name), _OR)
        titre.setFont(cinzel(14, bold=True))
        layout.addWidget(titre)
        layout.addWidget(_libelle(tr(
            "Montrez le disque du jeu (le dossier du CD, ou une image .iso, .bin ou .cue), ou un dossier où il est "
            "installé. Seuls les fichiers identiques aux nôtres sont repris ; le reste se télécharge. Rien n'est "
            "modifié chez vous.")))
        choix = QHBoxLayout()
        self.bouton_dossier = bouton(tr("Choisir un dossier…"))
        self.bouton_dossier.clicked.connect(self._choisir_dossier)
        self.bouton_image = bouton(tr("Choisir une image…"))
        self.bouton_image.clicked.connect(self._choisir_image)
        for b in (self.bouton_dossier, self.bouton_image):
            b.setAutoDefault(False)
            choix.addWidget(b)
        choix.addStretch()
        layout.addLayout(choix)
        self.resultat = _libelle("", _TEXTE)
        self.resultat.hide()
        layout.addWidget(self.resultat)
        self.refus = _libelle("", _ROUGE)
        self.refus.hide()
        layout.addWidget(self.refus)
        self._barre = QProgressBar()
        self._barre.setRange(0, 1000)
        self._barre.setTextVisible(False)
        self._barre.setStyleSheet(themed(_BARRE))
        self._barre.hide()
        layout.addWidget(self._barre)
        self.etat = _libelle("", _GRIS, 11)
        self.etat.hide()
        layout.addWidget(self.etat)
        pied = QHBoxLayout()
        pied.addStretch()
        self.bouton_telecharger = bouton(tr("Télécharger le jeu"))
        self.bouton_telecharger.clicked.connect(self._telecharger)
        self.bouton_telecharger.hide()
        self.bouton_importer = bouton(tr("Importer"), principal=True)
        self.bouton_importer.clicked.connect(self._importer)
        self.bouton_importer.setEnabled(False)
        fermer = bouton(tr("Fermer"))
        fermer.clicked.connect(self.reject)
        for b in (self.bouton_telecharger, self.bouton_importer, fermer):
            b.setAutoDefault(False)
            pied.addWidget(b)
        layout.addLayout(pied)

    # ── La source ──

    def _choisir_dossier(self) -> None:
        chemin = QFileDialog.getExistingDirectory(self, tr("Le disque ou le dossier de {}").format(self.game.name),
                                                  str(Path.home()))
        if chemin:
            self.analyser_source(Path(chemin))

    def _choisir_image(self) -> None:
        chemin, _ = QFileDialog.getOpenFileName(self, tr("L'image du disque de {}").format(self.game.name),
                                                str(Path.home()), tr("Images de disque ({})").format(FILTRE_IMAGES))
        if chemin:
            self.analyser_source(Path(chemin))

    def analyser_source(self, source: Path) -> None:
        self._lacher_fil()
        self.analyse = None
        for w in (self.resultat, self.refus, self.bouton_telecharger):
            w.hide()
        self.bouton_importer.setEnabled(False)
        if zombie_de(self.game.id):
            self._montrer_etat(tr("Une importation précédente se termine encore : réessayez dans un instant."))
            return
        fil = ImportCopie(self.preparation, source, self.install_path,
                          cache_pour(self.install_path) / "import" / self.game.id)
        fil.progress.connect(self._progression)
        fil.error.connect(self._erreur)
        fil.analyse_finished.connect(self._analyse_prete)
        fil.import_finished.connect(self._importe)
        self._fil = fil
        self._choix_actifs(False)
        self._montrer_etat(etape(INVENTAIRE))
        fil.start()

    # ── Ce que dit le fil ──

    def _progression(self, code: str, fait: int, total: int) -> None:
        self._barre.show()
        self._barre.setValue(int(fait * 1000 // total) if total else 0)
        self.etat.setText(etape(code))

    def _analyse_prete(self, analyse: ip.Analyse) -> None:
        self.analyse = analyse
        self._barre.hide()
        self.etat.hide()
        self._choix_actifs(True)
        lignes = [tr("Édition reconnue : {}").format(self.preparation.titre_edition(analyse.edition))
                  if analyse.edition is not None else
                  tr("Édition inconnue : seuls les fichiers communs à toutes les éditions sont repris.")]
        if analyse.refus:
            self.refus.setText(raison(analyse.refus))
            self.refus.show()
            self.bouton_telecharger.show()
        else:
            n = len(analyse.plan.du_joueur)
            lignes.append(trn(n, "Depuis votre disque : {} fichier, {}.", "Depuis votre disque : {} fichiers, {}.")
                          .format(n, format_bytes(analyse.octets_du_disque)))
            lignes.append(tr("À télécharger : {}.").format(format_bytes(analyse.octets_a_telecharger))
                          if analyse.paquets else tr("Rien à télécharger : tout vient de votre disque."))
            self.bouton_importer.setEnabled(True)
        if analyse.illisibles:
            lignes.append(trn(len(analyse.illisibles),
                              "{} archive du disque n'a pas pu être lue : ses fichiers se téléchargent.",
                              "{} archives du disque n'ont pas pu être lues : leurs fichiers se téléchargent.")
                          .format(len(analyse.illisibles)))
        self.resultat.setText("\n".join(lignes))
        self.resultat.show()

    def _erreur(self, texte: str) -> None:
        self._lacher_fil(sur_sa_fin=True)
        self._barre.hide()
        self._choix_actifs(True)
        self.bouton_importer.setEnabled(False)
        self._montrer_etat(tr("L'import s'est arrêté, rien n'a été posé : {}").format(texte))

    def _importe(self, _chemin: str) -> None:
        self._lacher_fil(sur_sa_fin=True)
        self.issue = IMPORTE
        self.accept()

    # ── Les gestes ──

    def _importer(self) -> None:
        if self._fil is None or self.analyse is None or self.analyse.refus:
            return
        self.bouton_importer.setEnabled(False)
        self._choix_actifs(False)
        self._montrer_etat(etape(TELECHARGEMENT if self.analyse.paquets else POSE))
        self._fil.importer()

    def _telecharger(self) -> None:
        self.issue = TELECHARGER
        self.accept()

    def _choix_actifs(self, actifs: bool) -> None:
        self.bouton_dossier.setEnabled(actifs)
        self.bouton_image.setEnabled(actifs)

    def _montrer_etat(self, texte: str) -> None:
        self.etat.setText(texte)
        self.etat.show()

    def _lacher_fil(self, sur_sa_fin: bool = False) -> None:
        """Déconnecte le fil et relâche la source du joueur : depuis un de ses signaux de fin, `liberer_apres_fin`
        (règle 133) ; sinon l'annuler, l'attendre 3 s, et le garer s'il ne répond pas."""
        fil, self._fil = self._fil, None
        if fil is None:
            return
        for signal, slot in ((fil.progress, self._progression), (fil.error, self._erreur),
                             (fil.analyse_finished, self._analyse_prete), (fil.import_finished, self._importe)):
            try:
                signal.disconnect(slot)
            except TypeError:
                pass
        if sur_sa_fin:
            liberer_apres_fin(fil)
        elif fil.isRunning():
            fil.cancel()
            if not fil.wait(3000):
                _ZOMBIES.append(fil)
                fil.finished.connect(lambda: _ZOMBIES.remove(fil) if fil in _ZOMBIES else None)
                return
        fil.fermer()

    def done(self, code: int) -> None:
        self._lacher_fil()
        super().done(code)


def ouvrir(view: GameDetailView) -> None:
    """« J'ai déjà le jeu » sur la fiche : le dialogue, puis l'installation enregistrée, ou le téléchargement normal."""
    from src.ui import game_detail_handlers as handlers
    game = view.game
    if game is None or view._ops.is_busy:
        return
    table = ip.table_du_jeu(game.id)
    if table is None:
        return
    try:
        preparation = ip.preparer(game, table)
    except ImportRefuse as exc:
        log.warning("Import de %s impossible : %s", game.id, exc)
        message(view, QMessageBox.Icon.Warning, tr("J'ai déjà {}").format(game.name),
                tr("L'import de ce jeu n'est pas possible avec cette version du launcher."))
        return
    dlg = ImportCopieDialog(game, preparation, view.manager.config.install_path, view)
    dlg.exec()
    if dlg.issue == IMPORTE:
        finir(view, game, preparation)
    elif dlg.issue == TELECHARGER:
        handlers.on_download(view)


def finir(view: GameDetailView, game: GameData, preparation: ip.Preparation) -> None:
    """Ce que fait la fin d'une installation (`GameOperations._on_install_finished`), pour un jeu importé."""
    install = view.manager.config.install_path
    # Le même ordre que `Installer.run` : ranger d'abord, les configs se lisent dans l'arborescence définitive.
    if game.post_install.sous_dossier:
        ranger_dans_sous_dossier(install / preparation.dossier_jeu, game.post_install.sous_dossier)
    apply_config_files(install, preparation.dossier_jeu,
                       [(cf.source, cf.destination) for cf in game.post_install.config_files], garder_existants=True)
    reglages_conserves.garder_les_origines(game, install)
    view.manager.set_game_state(game.id, GameState.INSTALLED)
    view.manager.save_installed_version(game.id)
    view._refresh()
    view.state_changed.emit()
    view.status_message.emit(tr("{} importé : chaque fichier a été vérifié.").format(game.name))
