"""« Rapport du jeu », dans la rubrique Fichiers des réglages d'un jeu.

Contrairement au rapport global (Paramètres → À propos), il ne parle que du jeu : en-tête (launcher, système, matériel,
écrans, version du jeu), réglages actuels, journaux de la dernière partie, puis des lancements gardés
(`core/journaux_jeux`). Écrit dans `_Launcher/logs/` et mis au presse-papiers comme fichier : un Ctrl+V le joint sur Discord
ou dans une issue GitHub.
"""
from datetime import datetime
from pathlib import Path

from PyQt6.QtGui import QGuiApplication

from src.core import diagnostic, diagnostic_plantage, journaux_jeux, rapports
from src.core.game_data import GameData, dossier_de
from src.core.i18n import tr, tr_rapport
from src.ui.reglages_rubriques import ActionFichier
from src.ui.utils import presse_papiers


def nom_du_fichier(game: GameData) -> str:
    # Nom FIXE par jeu : chaque copie remplace la précédente, rien ne s'accumule.
    return f"Accio Launcher - {game.id} - rapport.txt"


def entete(game: GameData, version: str | None) -> list[str]:
    ecrans = [diagnostic.ecran(e.size().width(), e.size().height(), e.devicePixelRatio())
              for e in QGuiApplication.screens()]
    return [tr_rapport("Rapport de {} ({}) · version du jeu {}").format(game.name, game.id, version or "?"),
            datetime.now().strftime("%Y-%m-%d %H:%M"), diagnostic.identite(), *diagnostic.materiel(),
            *(tr_rapport("Écran : {}").format(e) for e in ecrans)]


def enregistrer(manager, game: GameData) -> Path | None:
    tete = entete(game, manager.installed_version(game.id))
    dossier = manager.config.install_path / dossier_de(game.executable)
    tete += diagnostic_plantage.lignes_de_rapport([(game.id, dossier)])
    return rapports.ecrire(nom_du_fichier(game), journaux_jeux.rapport(game, manager.config, tete))


def copier(view, game: GameData) -> None:
    chemin = enregistrer(view.manager, game)
    if chemin is None:
        view.notify.emit(tr("Le rapport n'a pas pu être écrit."))
        return
    QGuiApplication.clipboard().setMimeData(presse_papiers("\n".join(entete(game, None)[:1]), chemin))
    view.notify.emit(tr("Rapport de {} copié : un Ctrl+V le joint sur Discord ou GitHub.").format(game.name))


def action(view, game: GameData) -> ActionFichier:
    return ActionFichier(tr("Rapport du jeu"), lambda: copier(view, game),
                         tr("Les réglages en place et les journaux des derniers lancements, "
                            "prêts à joindre à une demande d'aide."), tr("Copier"))
