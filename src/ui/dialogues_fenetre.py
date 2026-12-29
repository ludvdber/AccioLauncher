"""Les deux questions que pose la fenêtre principale.

Extrait de `main_window` (plafond de lignes). Ce sont des QUESTIONS, donc de
vrais dialogues (les toasts sont pour ce qui n'attend rien), et toutes deux
affichent du texte venu de l'extérieur : `FenetreMessage` et `EditionSpeciale`
le posent toujours en texte brut. Boutons NOMMÉS, jamais `StandardButton` (règle 116, docs/claude/REGLES.md).
"""

from collections.abc import Iterable

from PyQt6.QtCore import Qt

from src.core import nouveautes
from src.core.game_data import GameData
from src.core.i18n import tr
from src.ui.edition_speciale import EditionSpeciale
from src.ui.fenetre_message import FenetreMessage


def _boite(parent, titre: str, texte: str, detail: str, conserve: str = "") -> FenetreMessage:
    boite = FenetreMessage(parent)
    boite.setWindowTitle(titre)
    boite.setTextFormat(Qt.TextFormat.PlainText)   # sans effet ici : le dit quand même
    boite.setText(texte)
    boite.setInformativeText(detail)
    if conserve:
        boite.setConserve(conserve)
    return boite


def proposer_mise_a_jour(parent, version: str, gazette: str, auto: bool, jeux: Iterable[GameData] = ()) -> bool:
    """« Mettre à jour ? » : True si accepté.

    On demande de remplacer un exécutable : ce que la version APPORTE passe avant la façon dont elle s'installe.
    `gazette` est le `nouveautes.json` de cette version (`updater`). Absent ou illisible, la question se pose
    sans lui, dans la fenêtre de message ordinaire : on n'invente rien.
    """
    mecanique = (tr("Le launcher se met à jour et redémarre tout seul.") if auto
                 else tr("La page de téléchargement va s'ouvrir dans votre navigateur."))
    libelle = tr("Mettre à jour") if auto else tr("Télécharger")
    contenu = nouveautes.lire(gazette, version) if gazette else None
    if contenu is not None:
        edition = EditionSpeciale(parent, contenu, mecanique, libelle, jeux)
        accepte = edition.exec() == EditionSpeciale.DialogCode.Accepted
        edition.deleteLater()
        return accepte
    boite = _boite(parent, tr("Mise à jour disponible"),
                   tr("Accio Launcher v{} est disponible !").format(version), mecanique)
    accepter = boite.addButton(libelle, FenetreMessage.ButtonRole.AcceptRole)
    boite.addButton(tr("Plus tard"), FenetreMessage.ButtonRole.RejectRole)
    boite.setDefaultButton(accepter)
    boite.exec()
    return boite.clickedButton() is accepter


def confirmer_fermeture(parent, nom_du_jeu: str | None, phase: str) -> bool:
    """« Quitter pendant une opération ? » — True si on ferme quand même.

    Le message DIFFÈRE selon la phase, parce que la perte diffère : un
    téléchargement reprend où il s'est arrêté (`.part` + `Range`), une
    pose est à refaire, sans retélécharger. « Êtes-vous sûr ? » sans dire ce qu'on risque fait deviner, et qui devine clique.
    """
    boite = _boite(
        parent, tr("Opération en cours"),
        # L'opération en tête : « « HP4 » est en cours » se lisait « une partie est lancée » (f11).
        ((tr("Le téléchargement de « {} » est en cours.") if phase == "download"
          else tr("L'installation de « {} » est en cours.")).format(nom_du_jeu) if nom_du_jeu
         else tr("Un téléchargement est en cours.") if phase == "download"
         else tr("Une installation est en cours.")),
        tr("Rien n'est perdu : relancez l'opération, le téléchargement reprendra où il s'est arrêté.")
        if phase == "download" else
        tr("L'opération sera à refaire depuis le début. Ce qui est déjà téléchargé est conservé."))
    quitter = boite.addButton(tr("Quitter quand même"), FenetreMessage.ButtonRole.DestructiveRole)
    boite.setDefaultButton(boite.addButton(tr("Continuer"), FenetreMessage.ButtonRole.RejectRole))
    boite.exec()
    return boite.clickedButton() is quitter
