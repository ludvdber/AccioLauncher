"""« Copier le rapport » d'un import : tout ce qu'il faut à l'équipe pour dire pourquoi une copie ne passe pas.

Il porte la liste des fichiers lus avec leurs empreintes : elle suffit à reconnaître une édition inconnue et à
l'ajouter à la table, sans demander sa copie au joueur. Écrit dans `_Launcher/logs/` et mis au presse-papiers comme fichier, comme
« Rapport du jeu » : un Ctrl+V le joint sur Discord.
"""

from collections.abc import Iterable
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from PyQt6.QtGui import QGuiApplication

from src.core import diagnostic, rapports
from src.core.i18n import tr_rapport
from src.core.import_copie import FichierCible, Piece

if TYPE_CHECKING:
    from src.ui.import_copie_ui import SessionImport

# Un DVD compte trois mille fichiers ; au-delà, ce n'est plus la copie d'un jeu (un dossier choisi trop haut).
_FICHIERS_MAX = 8000


def nom_du_fichier(jeu: str) -> str:
    return f"Accio Launcher - {jeu} - import.txt"


def _genre(source: Path | None) -> str:
    if source is None:
        return tr_rapport("aucune")
    if source.parent == source:
        return tr_rapport("disque")
    if not source.is_file():
        return tr_rapport("dossier")
    return tr_rapport("fichier {}").format(source.suffix.lower() or tr_rapport("sans extension"))


def _nom(chemin: str) -> str:
    return PurePosixPath(chemin.replace("\\", "/").replace("!", "/")).name.lower()


def _attendus(absents: Iterable[FichierCible], pieces: Iterable[Piece]) -> list[str]:
    """Chaque fichier que personne ne fournit, et ceux de la copie qui portent le même nom."""
    par_nom: dict[str, list[Piece]] = {}
    for p in pieces:
        par_nom.setdefault(_nom(p.origine), []).append(p)
    lignes = []
    for f in absents:
        lignes.append(tr_rapport("- {} : attendu {} octets, {}").format(f.chemin, f.taille, f.sha256))
        lignes += [tr_rapport("    dans la copie : {}, {} octets, {}").format(p.origine, p.taille, p.sha256)
                   for p in par_nom.get(_nom(f.chemin), [])]
        if _nom(f.chemin) not in par_nom:
            lignes.append(tr_rapport("    absent de la copie"))
    return lignes


def texte(session: SessionImport) -> str:
    """Le rapport, sans nom d'utilisateur ; en français ou en anglais (`i18n.tr_rapport`)."""
    analyse, preparation, pieces = session.analyse, session.preparation, session.pieces
    lignes = [tr_rapport("Import de {} ({}), cible {}").format(session.game.name, session.game.id, preparation.version),
              datetime.now().strftime("%Y-%m-%d %H:%M"), diagnostic.identite(),
              tr_rapport("Source : {}, {}").format(
                  _genre(session.source), session.source.name if session.source is not None else ""),
              tr_rapport("Fichiers lus : {}, {} octets").format(len(pieces), sum(p.taille for p in pieces))]
    if session.erreur:
        lignes.append(tr_rapport("Erreur : {}").format(session.erreur.replace("\n", " ")))
    if session.detail:
        lignes.append(tr_rapport("Détail : {}").format(session.detail))
    if analyse is not None:
        portes = frozenset().union(*(p.contenu for p in preparation.paquets))
        absents = [f for f in analyse.plan.a_telecharger if f.sha256 not in portes]
        lignes += [tr_rapport("Refus : {}").format(analyse.refus or tr_rapport("non")),
                   tr_rapport("Édition : {}").format(analyse.edition or tr_rapport("inconnue")),
                   tr_rapport("Copie d'Accio : {}").format(tr_rapport("oui") if analyse.depuis_accio else tr_rapport("non")),
                   tr_rapport("Reconnu comme : {}").format((session.autre or session.game).id),
                   tr_rapport("Fichiers du jeu dans la copie : {} sur {}").format(
                       len(analyse.plan.du_joueur), len(preparation.cible)),
                   *(tr_rapport("Illisible : {}").format(i) for i in analyse.illisibles)]
        lignes += ["", tr_rapport("=== Fichiers que rien ne fournit : {} ===").format(len(absents)), *_attendus(absents, pieces)]
    lignes += ["", tr_rapport("=== Fichiers lus ==="), *(f"{p.sha256} {p.taille} {p.origine}" for p in pieces[:_FICHIERS_MAX])]
    if len(pieces) > _FICHIERS_MAX:
        lignes.append(tr_rapport("… et {} autres").format(len(pieces) - _FICHIERS_MAX))
    return diagnostic.scrub_user_paths("\n".join(lignes))


def copier(session: SessionImport) -> bool:
    """Dans le dossier des rapports et au presse-papiers ; faux si le fichier n'a pas pu s'écrire (le texte est copié)."""
    from src.ui.utils import presse_papiers
    contenu = texte(session)
    chemin = rapports.ecrire(nom_du_fichier(session.game.id), contenu)
    resume = contenu.split("\n===", 1)[0].strip()
    QGuiApplication.clipboard().setMimeData(presse_papiers(resume, chemin))
    return chemin is not None
