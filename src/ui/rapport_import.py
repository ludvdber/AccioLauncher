"""« Copier le rapport » d'un import : tout ce qu'il faut à l'équipe pour dire pourquoi une copie ne passe pas (1.6).

Un refus ou un échec tenait en une phrase, et le Discord devait redemander l'édition, la source et les fichiers. Le
rapport porte la liste des fichiers lus avec leurs empreintes : elle suffit à reconnaître une édition inconnue et à
l'ajouter à la table, sans demander sa copie au joueur. Posé sur le Bureau et dans le presse-papiers comme fichier, comme
« Rapport du jeu » : un Ctrl+V le joint sur Discord.
"""

import logging
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from PyQt6.QtGui import QGuiApplication

from src.core import diagnostic
from src.core.import_copie import FichierCible, Piece

if TYPE_CHECKING:
    from src.ui.import_copie_ui import SessionImport

log = logging.getLogger(__name__)

# Un DVD compte trois mille fichiers ; au-delà, ce n'est plus la copie d'un jeu (un dossier choisi trop haut).
_FICHIERS_MAX = 8000


def nom_du_fichier(jeu: str) -> str:
    return f"Accio Launcher - {jeu} - import.txt"


def _genre(source: Path | None) -> str:
    if source is None:
        return "aucune"
    if source.parent == source:
        return "disque"
    return f"fichier {source.suffix.lower() or 'sans extension'}" if source.is_file() else "dossier"


def _nom(chemin: str) -> str:
    return PurePosixPath(chemin.replace("\\", "/").replace("!", "/")).name.lower()


def _attendus(absents: Iterable[FichierCible], pieces: Iterable[Piece]) -> list[str]:
    """Chaque fichier que personne ne fournit, et ceux de la copie qui portent le même nom."""
    par_nom: dict[str, list[Piece]] = {}
    for p in pieces:
        par_nom.setdefault(_nom(p.origine), []).append(p)
    lignes = []
    for f in absents:
        lignes.append(f"- {f.chemin} : attendu {f.taille} octets, {f.sha256}")
        lignes += [f"    dans la copie : {p.origine}, {p.taille} octets, {p.sha256}" for p in par_nom.get(_nom(f.chemin), [])]
        if _nom(f.chemin) not in par_nom:
            lignes.append("    absent de la copie")
    return lignes


def texte(session: SessionImport) -> str:
    """Le rapport, sans nom d'utilisateur. En français quelle que soit la langue : c'est l'équipe qui le lit."""
    analyse, preparation, pieces = session.analyse, session.preparation, session.pieces
    lignes = [f"Import de {session.game.name} ({session.game.id}), cible {preparation.version}",
              datetime.now().strftime("%Y-%m-%d %H:%M"), diagnostic.identite(),
              f"Source : {_genre(session.source)}, {session.source.name if session.source is not None else ''}",
              f"Fichiers lus : {len(pieces)}, {sum(p.taille for p in pieces)} octets"]
    if session.erreur:
        lignes.append("Erreur : " + session.erreur.replace("\n", " "))
    if session.detail:
        lignes.append(f"Détail : {session.detail}")
    if analyse is not None:
        portes = frozenset().union(*(p.contenu for p in preparation.paquets))
        absents = [f for f in analyse.plan.a_telecharger if f.sha256 not in portes]
        lignes += [f"Refus : {analyse.refus or 'non'}", f"Édition : {analyse.edition or 'inconnue'}",
                   f"Copie d'Accio : {'oui' if analyse.depuis_accio else 'non'}",
                   f"Reconnu comme : {session.autre.id if session.autre is not None else session.game.id}",
                   f"Fichiers du jeu dans la copie : {len(analyse.plan.du_joueur)} sur {len(preparation.cible)}",
                   *(f"Illisible : {i}" for i in analyse.illisibles)]
        lignes += ["", f"=== Fichiers que rien ne fournit : {len(absents)} ===", *_attendus(absents, pieces)]
    lignes += ["", "=== Fichiers lus ===", *(f"{p.sha256} {p.taille} {p.origine}" for p in pieces[:_FICHIERS_MAX])]
    if len(pieces) > _FICHIERS_MAX:
        lignes.append(f"… et {len(pieces) - _FICHIERS_MAX} autres")
    return diagnostic.scrub_user_paths("\n".join(lignes))


def copier(session: SessionImport) -> bool:
    """Sur le Bureau et dans le presse-papiers ; faux si le fichier n'a pas pu s'écrire (le texte est copié)."""
    from src.ui.about_page import dossier_du_rapport, presse_papiers
    contenu = texte(session)
    chemin: Path | None = dossier_du_rapport() / nom_du_fichier(session.game.id)
    try:
        chemin.write_text(contenu, encoding="utf-8")
    except OSError as exc:
        log.warning("Rapport d'import non écrit (%s) : %s", chemin, exc)
        chemin = None
    resume = contenu.split("\n===", 1)[0].strip()
    QGuiApplication.clipboard().setMimeData(presse_papiers(resume, chemin))
    return chemin is not None
