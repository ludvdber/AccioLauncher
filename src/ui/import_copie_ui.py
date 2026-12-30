"""« Importer mon jeu » (« Apportez votre copie ») : la session d'un import, de la fiche au jeu installé.

Depuis la fiche d'un jeu NON installé dont la table d'empreintes est là (`import_preparation.disponible`). L'écran est `page_import.ImportPage` ; ici, ce qui lui survit : un
import en cours continue quand le joueur ferme la page pour parcourir le launcher, et le lien de la fiche y ramène.

`SessionImport` tient le fil `core/import_fil.ImportCopie` et dit où il en est (`etat`) ; la page ne fait que le montrer.
La fin de l'import range le jeu comme une installation : configs de `post_install`, rangement, origines gardées,
état et version.
"""

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QMessageBox

from src.core import import_maj
from src.core import import_preparation as ip
from src.core import reglages_conserves
from src.core.config import cache_pour
from src.core.game_data import GameData
from src.core.game_manager import GameManager, GameState
from src.core.i18n import tr
from src.core.import_copie import ImportRefuse, Piece
from src.core.import_fil import ImportCopie
from src.core.post_install import apply_config_files, ranger_dans_sous_dossier
from src.core.thread_utils import arreter_a_la_fermeture, liberer_apres_fin
from src.ui import filtres_globaux, remise_ui
from src.ui.fenetre_message import message

if TYPE_CHECKING:
    from src.ui.game_detail import GameDetailView

log = logging.getLogger(__name__)

# Où en est la session.
APPORTER, LECTURE, BILAN, IMPORT, FINI = "apporter", "lecture", "bilan", "import", "fini"
# Un fil annulé qui ne répond pas dans le délai, gardé jusqu'à sa fin (comme `GameOperations._zombies`) : un nouvel
# import du même jeu attend, il ne repartirait pas sur les `.part` qu'il tient encore.
_ZOMBIES: list[ImportCopie] = []


def zombie_de(jeu: str) -> bool:
    return any(z.preparation.jeu == jeu and z.isRunning() for z in _ZOMBIES)


class SessionImport(QObject):
    change = pyqtSignal()                                    # `etat` ou `erreur` a changé
    progress = pyqtSignal(str, "qlonglong", "qlonglong")     # étape, fait, total
    lecture = pyqtSignal(str)                                # le fichier en train d'être lu
    importe = pyqtSignal()

    def __init__(self, game: GameData, preparation: ip.Preparation, install_path: Path,
                 manager: GameManager | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.game, self.preparation, self.install_path = game, preparation, Path(install_path)
        self._manager = manager               # le catalogue, pour reconnaître la copie d'un autre jeu
        self.etat = APPORTER
        self.erreur = ""
        self.analyse: ip.Analyse | None = None
        self.source: Path | None = None       # la copie montrée, pour le récapitulatif de la page
        self.autre: GameData | None = None    # sur un refus « autre jeu » : le jeu que la copie porte
        self.autre_a_importer = False         # … pas encore installé, et son import est proposé
        self.pieces: list[Piece] = []         # les fichiers lus et la cause technique, pour `rapport_import`
        self.detail = ""
        self.antivirus = False                # l'échec montré vient de l'antivirus
        self.page_ouverte = False             # sinon la fiche dit elle-même un échec
        self._fil: ImportCopie | None = None

    @property
    def manager(self) -> GameManager | None:
        return self._manager

    @property
    def en_import(self) -> bool:
        return self.etat == IMPORT

    def verifier(self, source: Path) -> None:
        """La première passe : lire la copie et dire ce qu'elle apporte."""
        self.revenir()
        self.source, self.pieces, self.detail = source, [], ""
        if zombie_de(self.game.id):
            self._passer(APPORTER, tr("Un import précédent se termine encore : réessayez dans un instant."))
            return
        fil = ImportCopie(self.preparation, source, self.install_path,
                          cache_pour(self.install_path) / "import" / self.game.id)
        fil.progress.connect(self.progress)
        fil.lecture.connect(self.lecture)
        fil.error.connect(self._echec)
        fil.analyse_finished.connect(self._analyse_prete)
        fil.import_finished.connect(self._importe)
        self._fil = fil
        self._passer(LECTURE)
        fil.start()

    def importer(self) -> None:
        """La seconde passe, après le bilan ; rejouable après un échec, la copie n'est pas relue."""
        if self._fil is None or self.etat != BILAN or self.analyse is None or self.analyse.refus:
            return
        self._fil.wait(1000)      # la première passe a émis sa fin juste avant de rendre la main
        self._passer(IMPORT)
        self._fil.importer()

    def revenir(self) -> None:
        """Annuler ce qui tourne et revenir au choix de la copie."""
        self._lacher()
        self.analyse = None
        self.autre, self.autre_a_importer = None, False
        self._passer(APPORTER)

    def fermer_le_launcher(self) -> None:
        """À la fermeture du launcher : annuler et attendre, dans les délais communs, puis relâcher la copie (une archive
        extraite pour la lire pèse des gigaoctets)."""
        fil = self._fil
        if fil is not None:
            fil.cancel()
            if arreter_a_la_fermeture(fil, "Import"):
                fil.fermer()

    def _passer(self, etat: str, erreur: str = "", antivirus: bool = False) -> None:
        self.etat, self.erreur, self.antivirus = etat, erreur, antivirus
        self.change.emit()

    def _analyse_prete(self, analyse: ip.Analyse) -> None:
        self.analyse = analyse
        self.pieces = self._fil.pieces_lues() if self._fil is not None else []
        if analyse.refus == ip.AUTRE_JEU and self._fil is not None and self._manager is not None:
            self._fil.wait(1000)      # la passe a émis sa fin juste avant de rendre la main
            autres = {e.game.id: e.game for e in self._manager.get_games() if e.game.id != self.game.id}
            tables = {i: t for i, g in autres.items() if (t := ip.table_du_jeu(g)) is not None}
            self.autre = autres.get(self._fil.jeu_porte(tables) or "")
            self.autre_a_importer = (self.autre is not None and not self._manager.is_installed(self.autre.id)
                                     and ip.disponible(self.autre))
        self._passer(BILAN)

    def _echec(self, texte: str) -> None:
        self.detail = self._fil.detail if self._fil is not None else ""
        antivirus = self._fil is not None and self._fil.antivirus
        if self.etat == IMPORT:
            self._passer(BILAN, texte, antivirus)
            return
        self._lacher(sur_sa_fin=True)
        self._passer(APPORTER, texte, antivirus)

    def _importe(self, _chemin: str) -> None:
        self._lacher(sur_sa_fin=True)
        self._passer(FINI)
        self.importe.emit()

    def _lacher(self, sur_sa_fin: bool = False) -> None:
        """Déconnecte le fil et relâche la copie du joueur : depuis un de ses signaux de fin, `liberer_apres_fin`
        (règle 133) ; sinon l'annuler, l'attendre 3 s, et le garer s'il ne répond pas."""
        fil, self._fil = self._fil, None
        if fil is None:
            return
        for signal, slot in ((fil.progress, self.progress), (fil.lecture, self.lecture), (fil.error, self._echec),
                             (fil.analyse_finished, self._analyse_prete), (fil.import_finished, self._importe)):
            try:
                signal.disconnect(slot)
            except TypeError:
                pass
        if sur_sa_fin:
            fil.fermer()
            liberer_apres_fin(fil)
            return
        if fil.isRunning():
            fil.cancel()
            if not fil.wait(3000):
                _ZOMBIES.append(fil)
                fil.finished.connect(lambda: _ZOMBIES.remove(fil) if fil in _ZOMBIES else None)
                return
        fil.fermer()


def ouvrir(view: GameDetailView) -> None:
    """« Importer mon jeu » sur la fiche : la page, à la place de la bibliothèque, ou celle de l'import en cours, ou de
    celui qui a échoué une fois sa page fermée."""
    from src.ui import game_detail_handlers as handlers
    from src.ui.page_import import ImportPage
    game = view.game
    if game is None:
        return
    session = view.session_import
    a_reprendre = session is not None and session.game.id == game.id and bool(session.en_import or session.erreur)
    if (session is None or not session.en_import or not a_reprendre) and handlers._occupe(view):
        return
    if session is None or not a_reprendre:
        if session is not None:
            session.revenir()
        table = ip.table_du_jeu(game)
        if table is None:
            return
        try:
            preparation = ip.preparer(game, table)
        except ImportRefuse as exc:
            log.warning("Import de %s impossible : %s", game.id, exc)
            message(view, QMessageBox.Icon.Warning, tr("J'ai déjà {}").format(game.name),
                    tr("L'import de ce jeu n'est pas possible avec cette version du launcher."))
            return
        if (view.manager.config.install_path / preparation.dossier_jeu).exists():
            remise_ui.dossier_deja_la(view, game)
            return
        session = SessionImport(game, preparation, view.manager.config.install_path, view.manager, view)
        session.change.connect(lambda s=session: _reserver(view, s))
        session.importe.connect(lambda s=session: finir(view, s))
        view.session_import = session
    session.page_ouverte = True
    page = filtres_globaux.batie(lambda: ImportPage(session, view))
    page.finished.connect(lambda _r, s=session: _page_fermee(view, s))
    page.jouer.connect(lambda: handlers.on_play(view))
    page.langue.connect(lambda code: handlers._appliquer_langue(view, code))
    page.reglages.connect(lambda: handlers.on_game_settings(view))
    page.vers_autre_jeu.connect(lambda autre, source, importer: _vers_autre_jeu(view, autre, source, importer))
    if view.receivers(view.page_demandee):
        view.page_demandee.emit(page)
    else:
        page.exec()


def _vers_autre_jeu(view: GameDetailView, autre: GameData, source: Path | None, importer: bool) -> None:
    """La copie apportée est celle d'un autre jeu : sa fiche, et si son import est proposé, cet import avec la même
    copie, relue pour lui."""
    view.jeu_demande.emit(autre.id)          # le carrousel le sélectionne : la fiche passe à ce jeu, aussitôt
    if not importer or source is None or view.game is None or view.game.id != autre.id:
        return
    ouvrir(view)
    session = view.session_import
    if session is not None and session.game.id == autre.id and session.etat == APPORTER:
        session.verifier(source)


def _reserver(view: GameDetailView, session: SessionImport) -> None:
    """Pendant un import, rien d'autre ne se télécharge et fermer le launcher le demande (`GameOperations.is_busy`).
    Un échec, page fermée, se dit sur la fiche : la session l'attend, « J'ai déjà le jeu » y ramène."""
    view.ops.importe = session.game if session.en_import else None
    if session.etat == BILAN and session.erreur and not session.page_ouverte:
        view.refresh_actions()
        phrase = tr("L'import s'est arrêté, rien n'a été posé : {}").format(" ".join(session.erreur.split()))
        view.notify.emit(f"{session.game.name}\n{phrase}")


def _page_fermee(view: GameDetailView, session: SessionImport) -> None:
    """Un import en cours continue ; le reste (lecture, bilan) s'arrête avec la page."""
    session.page_ouverte = False
    if session.en_import:
        view.refresh_actions()
        return
    session.revenir()
    if view.session_import is session:
        view.session_import = None


def finir(view: GameDetailView, session: SessionImport) -> None:
    """Le jeu est posé : rangement, configurations, réglages d'origine, état et version."""
    game, dossier = session.game, session.preparation.dossier_jeu
    install = session.install_path
    # Ranger d'abord : les configs se lisent dans l'arborescence définitive.
    if game.post_install.sous_dossier:
        ranger_dans_sous_dossier(install / dossier, game.post_install.sous_dossier)
    apply_config_files(install, dossier, [(cf.source, cf.destination) for cf in game.post_install.config_files],
                       garder_existants=True)
    reglages_conserves.garder_les_origines(game, install)
    view.manager.set_game_state(game.id, GameState.INSTALLED)
    version = game.version_importee
    view.manager.save_installed_version(game.id, version)
    import_maj.garder_le_releve(game.id, version, session.preparation.cible)
    view.session_import = None
    view._refresh()
    view.state_changed.emit()
    fini = tr("{} importé : chaque fichier a été vérifié.").format(game.name)
    view.status_message.emit(fini)      # sinon la barre du bas garde le message d'avant (« … désinstallé »)
    view.jeu_importe.emit(game, fini)
