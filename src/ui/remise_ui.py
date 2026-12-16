"""Mettre à jour et réparer un jeu par les paquets (1.6) : ce que l'interface demande au joueur.

L'opération vit dans `GameOperations` (`mettre_a_jour`, `repair`) et `core/import_remise`. Une mise à jour ne demande que
son accord. Une réparation compare d'abord chaque fichier (`remise_prevue`), puis dit ce qu'elle a trouvé : ce qu'Accio
publie se télécharge, le reste (les fichiers de l'éditeur) vient de la copie du joueur, ou manque et la réparation est
partielle (Ludo, 2026-12-14).
"""

from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING

from PyQt6.QtWidgets import QFileDialog, QMessageBox

from src.core.formatting import format_size
from src.core.game_data import GameData
from src.core.i18n import tr, trn
from src.ui.fenetre_message import message

if TYPE_CHECKING:
    from src.core.import_remise import Prevision
    from src.ui.game_detail import GameDetailView

_NOMS_AFFICHES = 6


def par_paquets(game: GameData) -> bool:
    if game.import_ is None:
        return False
    from src.core import import_preparation     # différé : le lecteur Rust, inutile au démarrage
    return import_preparation.par_paquets(game)


def jeu_ouvert(view: GameDetailView) -> bool:
    """Refuse d'un toast tant qu'un jeu tourne : Windows tient ses fichiers, l'échange échouerait."""
    en_cours = view.partie_en_cours()
    if en_cours:
        view.notify.emit(tr("Fermez {} d'abord.").format(en_cours))
    return bool(en_cours)


# ── Les phrases de « Vérifier / réparer » ──

def phrase_reparer(game: GameData) -> str:
    if par_paquets(game):
        return tr("Chaque fichier de {} va être comparé à l'original. Rien n'est remplacé sans votre accord.\n\n"
                  "Les sauvegardes et vos réglages ne sont pas touchés.").format(game.name)
    return tr("{} va être retéléchargé puis réinstallé par-dessus.\n\n"
              "Les sauvegardes et la configuration ne sont pas touchées.").format(game.name)


def bouton_reparer(game: GameData) -> str:
    return tr("Vérifier les fichiers") if par_paquets(game) else tr("Retélécharger le jeu")


def phrase_si_fichiers(game: GameData) -> str:
    """La fin de « Remettre la configuration » : quoi faire si le problème vient des fichiers du jeu."""
    if par_paquets(game):
        return tr("Si le problème vient des fichiers du jeu, « Vérifier les fichiers » compare chacun à l'original "
                  "et remplace ceux qui sont abîmés.")
    return tr("Si le problème vient des fichiers du jeu, « Retélécharger le jeu » télécharge à nouveau l'archive "
              "et la réinstalle par-dessus.")


# ── La mise à jour ──

def accepte_la_mise_a_jour(view: GameDetailView, game: GameData) -> bool:
    if jeu_ouvert(view):
        return False
    visee = view.manager.version_visee(game)
    ver = game.get_version(visee)
    changes = "\n".join(f"• {c}" for c in ver.changes) if ver is not None else ""
    texte = tr("Mettre à jour de v{} vers v{} ?").format(view.manager.installed_version(game.id) or "?", visee)
    if changes:
        texte += "\n\n" + tr("Changements :\n{}").format(changes)
    texte += "\n\n" + (tr("Seuls les fichiers qui changent sont téléchargés.") if par_paquets(game) else
                       tr("La version actuelle sera remplacée une fois le téléchargement terminé."))
    return message(view, QMessageBox.Icon.Question, tr("Mise à jour disponible"), texte,
                   (tr("Mettre à jour"), tr("Plus tard")), 1) == 0


# ── Le bilan d'une réparation ──

def bilan(view: GameDetailView, game: GameData, prevision: Prevision) -> None:
    """Après la comparaison, l'opération attend la réponse : toute sortie d'ici la poursuit ou l'abandonne."""
    remise, abimes = prevision.remise, prevision.abimes
    if not abimes and not remise.introuvables:
        _rien_d_abime(view, game, prevision)
    elif remise.introuvables:
        _demander_la_copie(view, game, prevision)
    elif message(view, QMessageBox.Icon.Question, tr("Réparer {}").format(game.name),
                 _compte(len(abimes)) + "\n" + _noms(f.chemin for f in abimes) + _poids(prevision),
                 (tr("Réparer"), tr("Annuler")), 0, tr("Vos sauvegardes et vos réglages sont conservés.")) == 0:
        view.ops.poser_la_remise()
    else:
        view.ops.abandonner_la_remise()


def _rien_d_abime(view: GameDetailView, game: GameData, prevision: Prevision) -> None:
    titre, n = tr("{} est en bon état").format(game.name), len(prevision.remise.a_poser)
    if not n:
        view.ops.abandonner_la_remise()
        message(view, QMessageBox.Icon.Information, titre, tr("Chaque fichier est identique à l'original."))
        return
    choix = message(view, QMessageBox.Icon.Information, titre,
                    trn(n, "Un seul fichier diffère de l'original, parce que le launcher l'adapte à vos réglages. "
                           "Si le jeu a un problème, vous pouvez le remettre à neuf : vos réglages seront reportés.",
                        "{} fichiers diffèrent de l'original, parce que le launcher les adapte à vos réglages. "
                        "Si le jeu a un problème, vous pouvez les remettre à neuf : vos réglages seront reportés."
                        ).format(n),
                    (tr("Remettre à neuf"), tr("Fermer")), 1)
    if choix == 0:
        view.ops.poser_la_remise()
    else:
        view.ops.abandonner_la_remise()


def _demander_la_copie(view: GameDetailView, game: GameData, prevision: Prevision) -> None:
    remise = prevision.remise
    n = len(remise.introuvables)
    texte = _compte(len(prevision.abimes)) + "\n\n" if len(prevision.abimes) > n else ""
    texte += trn(n, "Un fichier du jeu d'origine est à reprendre, et Accio ne le distribue pas :",
                 "{} fichiers du jeu d'origine sont à reprendre, et Accio ne les distribue pas :").format(n)
    texte += "\n" + _noms(f.chemin for f in remise.introuvables) + "\n\n"
    texte += (tr("La copie choisie ne les contient pas tous. Essayez-en une autre.") if prevision.copie is not None
              else tr("Montrez votre copie du jeu : le disque, son image, une archive ou un dossier."))
    actions = [(tr("Dossier ou disque"), lambda: _copie(view, game, dossier=True)),
               (tr("Image ou archive"), lambda: _copie(view, game, dossier=False))]
    if remise.a_poser:
        texte += "\n\n" + tr("Sans elle, la réparation est partielle : seuls les fichiers d'Accio sont remis.")
        actions.append((tr("Sans ma copie"), view.ops.poser_la_remise))
    choix = message(view, QMessageBox.Icon.Warning, tr("Réparer {}").format(game.name), texte,
                    (*(nom for nom, _ in actions), tr("Annuler")), 0,
                    tr("Vos sauvegardes et vos réglages sont conservés."))
    if 0 <= choix < len(actions):
        actions[choix][1]()
    else:
        view.ops.abandonner_la_remise()


def _copie(view: GameDetailView, game: GameData, *, dossier: bool) -> None:
    from src.ui.page_import import FILTRE_ARCHIVES, FILTRE_IMAGES
    if dossier:
        chemin = QFileDialog.getExistingDirectory(view, tr("Le dossier de {}").format(game.name), str(Path.home()))
    else:
        chemin, _ = QFileDialog.getOpenFileName(view, tr("Votre copie de {}").format(game.name), str(Path.home()),
                                                tr("Images et archives ({})").format(f"{FILTRE_IMAGES} {FILTRE_ARCHIVES}"))
    if chemin:
        view.ops.remettre_avec_copie(Path(chemin))
    else:
        bilan_a_nouveau = view.ops.prevision
        if bilan_a_nouveau is not None:
            bilan(view, game, bilan_a_nouveau)


def _compte(n: int) -> str:
    return trn(n, "Un fichier est abîmé ou manquant.", "{} fichiers sont abîmés ou manquants.").format(n)


def _noms(chemins: Iterable[str]) -> str:
    tous = list(chemins)
    lignes = [f"• {c}" for c in tous[:_NOMS_AFFICHES]]
    reste = len(tous) - _NOMS_AFFICHES
    if reste > 0:
        lignes.append(trn(reste, "… et {} autre", "… et {} autres").format(reste))
    return "\n".join(lignes)


def _poids(prevision: Prevision) -> str:
    octets = prevision.remise.octets_a_telecharger
    return "\n\n" + tr("À télécharger : {}.").format(format_size(max(1, round(octets / 1024 ** 2)))) if octets else ""


# ── Après coup, et le dossier sans programme ──

def partielle(view: GameDetailView, game: GameData, manquants: int) -> None:
    view.notify.emit(trn(manquants, "Il manque encore un fichier à {} : « Vérifier / réparer » peut le reprendre de votre copie.",
                         "Il manque encore {n} fichiers à {} : « Vérifier / réparer » peut les reprendre de votre copie."
                         ).format(game.name, n=manquants))


def dossier_deja_la(view: GameDetailView, game: GameData) -> None:
    """« J'ai déjà le jeu », mais son dossier est là sans son programme : un import ne remplace jamais un dossier
    présent, une réparation le complète."""
    from src.ui import game_detail_handlers as h     # ici et pas en tête : il importe ce module
    from src.ui.fichiers_manquants import ouvrir_dossier_du_jeu
    choix = message(view, QMessageBox.Icon.Warning, tr("Le dossier de {} est déjà là").format(game.name),
                    tr("Il ne manque que le programme du jeu, ou plusieurs fichiers. Un antivirus l'a peut-être mis en "
                       "quarantaine : restaurez-le, puis ajoutez le dossier des jeux à ses exclusions.\n\n"
                       "Accio peut aussi comparer ce dossier à l'original et remettre ce qui manque."),
                    (tr("Vérifier et réparer"), tr("Ouvrir le dossier du jeu"), tr("Annuler")), 0)
    if choix == 0:
        # Re-gardé : la boîte a pu rester ouverte pendant qu'autre chose démarrait.
        if not h._preparation_bloque(view) and not h._occupe(view) and not jeu_ouvert(view):
            view.ops.repair(game)
    elif choix == 1:
        ouvrir_dossier_du_jeu(view, game)
