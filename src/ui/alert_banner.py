"""Bandeau d'avertissement de la fiche de jeu — rien à l'écran quand tout va bien.

Le seul bloc de la fiche qui MESURE : il élide sur le vrai QLabel et réserve sa
hauteur, que `GameDetailView._position_info` lit pour raccourcir la description
d'autant.
"""

import sys
from html import escape
from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFontMetrics
from PyQt6.QtWidgets import QLabel, QWidget

from src.core import compat, composants_windows, ecran_branche, fichiers_essentiels
from src.core.formatting import format_size
from src.core.game_data import GameData
from src.core.game_manager import GameManager, GameState
from src.core.i18n import tr
from src.core.system_checks import (
    DLL_COMPILATEUR, DLL_DIRECTX9, PREREQUIS, invalidate_vcredist_cache,
    prerequis_manquants,
)
from src.core.liens import GUIDE_LINUX_URL
from src.ui.utils import open_url

# Ambre-orangé : volontairement hors palette de maison. Un avertissement passé
# par `themed()` deviendrait vert chez Serpentard et bleu chez Serdaigle, où il
# ne se distinguerait plus de la décoration.
WARN = "#e8955a"
# Le lien en ambre, appuyé et sans soulignement : souligné, il faisait un
# trait orange sous la moitié de la ligne.
LIEN = '<a href="{}" style="color:{}; font-weight:600; text-decoration:none;">{}</a>'
# Le corps du message : un blanc chaud, lisible sur toutes les illustrations.
_TEXTE = "#e6dccd"

# Plafond du bandeau, en lignes. À 980×660, une ligne fait 33 px, deux 54, et une
# troisième (75) ramène la barre de défilement. Le texte vient du CATALOGUE : la
# mise en page ne peut pas dépendre de sa longueur, on élide, et le lien porte la
# suite.
_MAX_LIGNES = 2

# Marge horizontale à retrancher pour mesurer : le filet vertical et son
# rembourrage sont peints À L'INTÉRIEUR du label et mangent la place du texte.
_MARGE = 24

# Noms COURTS des prérequis, pour le bandeau : il tient sur une ligne, le
# dialogue de lancement peut se permettre la formulation longue.
_NOMS_COURTS = {
    "vcredist_x86": tr("Visual C++ x86"),
    "vcredist2005_x86": tr("Visual C++ 2005 x86"),
    "vcredist2008_x86": tr("Visual C++ 2008 x86"),
    # Le nom de la DLL, parce que c'est lui que Windows affiche quand le jeu
    # refuse de démarrer : qui a déjà vu l'erreur fait le lien.
    **{nom: tr("DirectX 9 ({})").format(f"{nom}.dll") for nom in DLL_DIRECTX9},
    "vcredist2010_x86": tr("Visual C++ 2010 x86"),
    **{nom: tr("DirectX ({})").format(f"{nom}.dll") for nom in DLL_COMPILATEUR},
}


class AlertBanner(QLabel):
    """Un seul message à la fois, par ordre de blocage, et rien sinon."""

    settings_requested = pyqtSignal()   # « Changer de dossier »
    # « Installer » les composants manquants par le launcher (Windows :
    # installateur intégré ; Linux : préfixe Wine), pas sur une page web.
    preparation_requested = pyqtSignal()
    # « Ne plus afficher » : le panneau se recompose sans le message.
    masque = pyqtSignal()

    def __init__(self, manager: GameManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._manager = manager
        # Jeu dont le bandeau parle en ce moment, pour l'adresse de « En savoir plus ».
        self._game: GameData | None = None
        # L'utilisateur est-il parti installer un prérequis ? Sert à ne
        # re-tester qu'à ce retour-là, et pas à chaque alt-tab.
        self._attend_prerequis = False
        # Mise en garde du catalogue gardée BRUTE, avec la largeur de son élision :
        # la fiche est bâtie avant l'affichage, à une largeur qui n'est pas la
        # bonne. None : le message affiché ne vient pas du catalogue.
        self._brut: tuple[str, str] | None = None
        self._largeur_elision = -1

        self.setObjectName("actionAlert")
        self.setWordWrap(True)
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setTextInteractionFlags(
            Qt.TextInteractionFlag.LinksAccessibleByMouse
            | Qt.TextInteractionFlag.LinksAccessibleByKeyboard
        )
        self.setStyleSheet(
            # Pas de fond plein : un grand rectangle ambre vide à droite du texte.
            # Le texte en clair, l'ambre réservé au filet et au lien : tout en
            # orange, la phrase criait plus fort que le bouton.
            f"QLabel {{ color: {_TEXTE}; background: transparent;"
            f" border-left: 2px solid {WARN};"
            " padding: 1px 0px 1px 12px; }"
        )
        self.linkActivated.connect(self._on_lien)
        self.hide()

    # ──────────────────── État lu par le panneau ────────────────────

    @property
    def prerequis_attendu(self) -> bool:
        """L'utilisateur est parti installer un paquet — re-tester à son retour."""
        return self._attend_prerequis

    def oublier_attente(self) -> None:
        """Consomme le drapeau et vide le cache de détection des runtimes."""
        self._attend_prerequis = False
        invalidate_vcredist_cache()

    def hauteur_reservee(self) -> int:
        """Hauteur occupée, 0 quand il n'y a rien à signaler.

        Le panneau d'info raccourcit la description d'autant, sinon la barre de
        défilement reviendrait.
        """
        return 0 if self.isHidden() or not self.text() else self.minimumHeight()

    # ──────────────────── Choix du message ────────────────────

    def mettre_a_jour(self, game: GameData | None, state: GameState, *,
                      online: bool) -> None:
        """Recompose le bandeau. Le cache si rien ne dévie.

        UN SEUL message à la fois, par ordre de blocage : deux empilés coûtent
        80 px à 980×660 et ramènent la barre de défilement.
        """
        self._game = game
        self._brut = None
        message = "" if game is None else self._message(game, state, online)
        if not message:
            self.hide()
            self.clear()
            return
        # Aucun pictogramme : Cinzel n'a pas de glyphe pour U+26A0, et le repli de
        # police de Windows change d'un poste à l'autre. Le filet ambre suffit.
        self.setText(message)
        self.show()
        self.ajuster_hauteur()

    def _message(self, game: GameData, state: GameState, online: bool) -> str:
        """Le premier avertissement qui s'applique, du plus bloquant au moins."""
        if state == GameState.NOT_INSTALLED:
            if game.importable:
                if not online:
                    return tr("Hors ligne : une connexion est nécessaire pour importer.")
                manque = self._disque(game)
                if manque:
                    return manque
            # Sous Linux sans umu ni wine, le jeu ne pourra pas démarrer : le
            # dire AVANT un import de plusieurs Go, pas après.
            if self._sans_lanceur():
                return self._message_sans_lanceur()
        elif state == GameState.INSTALLED:
            if self._sans_lanceur():
                return self._message_sans_lanceur()
            # Socle commun + ce que le catalogue déclare pour CE jeu (HP7 exige
            # Visual C++ 2005, distinct du 2015-2022).
            manquants = prerequis_manquants(("vcredist_x86", *game.requires))
            if manquants and sys.platform != "win32":
                # Dans le PRÉFIXE, et installé par le launcher : le lien ne
                # mène pas à Microsoft mais à la préparation de Wine.
                return (
                    tr("{} manquant dans Wine, requis pour lancer ce jeu.").format(
                        _NOMS_COURTS.get(manquants[0], tr("Composant Windows")))
                    + " " + LIEN.format("preparer", WARN, tr("Installer"))
                )
            paquets = composants_windows.paquets_pour(manquants)
            if len(paquets) > 1:
                # TOUS les manquants, et un seul clic pour les installer.
                return (
                    tr("{} composants Windows manquants, requis pour lancer ce jeu.").format(
                        len(paquets))
                    + " " + LIEN.format("preparer", WARN, tr("Tout installer"))
                )
            if manquants:
                return (
                    tr("{} manquant, requis pour lancer ce jeu.").format(
                        _NOMS_COURTS.get(manquants[0], tr("Composant Windows")))
                    + " " + LIEN.format("preparer" if paquets else manquants[0], WARN,
                                        tr("Installer"))
                )
        # Ni bloquant ni propre au jeu : l'écran branché sur la puce du processeur.
        ecran = self._ecran_sur_la_puce()
        if ecran:
            return ecran
        # Dernier rang : la mise en garde que le CATALOGUE attache à ce jeu, avant
        # l'import (prévenir), et une fois installé seulement si un fichier
        # essentiel a disparu (expliquer un jeu qui refuse de démarrer). Le texte
        # vient du catalogue, déjà traduit dans son bloc `i18n`, et non d'un `tr()`.
        if state == GameState.NOT_INSTALLED:
            return self._catalogue(game)
        if state == GameState.INSTALLED and fichiers_essentiels.manquants(
                game, Path(self._manager.config.install_path)):
            return self._catalogue(game)
        return ""

    def _ecran_sur_la_puce(self) -> str:
        """L'écran sur la puce intégrée, une carte dédiée sans écran (`ecran_branche`) ;
        rien une fois fermé, tant que la situation reste la même."""
        config = self._manager.config
        carte = ecran_branche.carte_ignoree()
        if carte is None:
            if config.ecran_ignore and ecran_branche.terminee():
                # Réglé depuis : un prochain mauvais branchement se redira.
                config.ecran_ignore = ""
                config.save()
            return ""
        if config.ecran_ignore == ecran_branche.signature(carte):
            return ""
        return (tr("Votre écran est branché sur la puce graphique du processeur, pas sur votre "
                   "carte graphique {} : les jeux tourneront bien plus lentement. Branchez le "
                   "câble de l'écran sur la carte graphique.").format(escape(carte.nom, quote=False))
                + " " + LIEN.format("ecran_ignore", WARN, tr("Ne plus afficher")))

    @staticmethod
    def _sans_lanceur() -> bool:
        return sys.platform != "win32" and compat.lanceur() is None

    @staticmethod
    def _message_sans_lanceur() -> str:
        return (tr("Wine introuvable, requis pour lancer ce jeu.")
                + " " + LIEN.format("guide_linux", WARN, tr("En savoir plus")))

    def _disque(self, game: GameData) -> str:
        """Avertissement d'espace disque, vide si la place suffit ou est inconnue. Le minimum : le jeu lui-même. La page
        d'import recompte avec ce que la copie du joueur apporte et ce qui se télécharge."""
        version = game.version_recommandee
        libre = self._manager.free_space_mb()
        besoin = version.size_mb if version is not None else 0
        if libre is None or libre >= besoin:
            return ""
        return (
            tr("Espace insuffisant : {} libres, il en faut environ {}.").format(
                format_size(libre), format_size(besoin))
            + " " + LIEN.format("settings", WARN, tr("Changer de dossier"))
        )

    def _catalogue(self, game: GameData) -> str:
        """Mise en garde déclarée par le catalogue pour ce jeu (vide sinon).

        Cas réel : une DLL de HP7 partie 2 mise en quarantaine par les antivirus.
        L'import réussit, puis le jeu ne démarre pas, sans que rien ne relie les deux.
        """
        texte = game.warning.strip()
        if not texte:
            return ""
        lien = ""
        if game.warning_help:
            # Aide intégrée (aide_antivirus.py) : prime sur l'adresse, la
            # réponse s'ouvre dans le launcher au lieu d'un navigateur.
            lien = " " + LIEN.format("aide", WARN, tr("Que faire ?"))
        elif game.warning_url:
            lien = " " + LIEN.format("avertissement", WARN, tr("En savoir plus"))
        self._brut = (texte, lien)
        self._largeur_elision = self._largeur_utile()
        return self._elider(texte, lien)

    # ──────────────────── Mesure ────────────────────

    def _elider(self, brut: str, lien: str) -> str:
        """Ramène le bandeau à `_MAX_LIGNES` lignes (élision par la fin).

        - ÉCHAPPÉ : le texte vient du catalogue, et un `<img src="file:///…">`
          lirait un fichier LOCAL ;
        - élidé sur le texte BRUT, échappé ensuite (`&amp;` coupé → `&am`) ;
        - `quote=False` : contenu d'élément, pas d'attribut ;
        - mesuré sur le VRAI QLabel en RichText (`heightForWidth`), lien compris :
          `QFontMetrics` disait deux lignes là où il s'en affichait trois.
        """
        def rendu(n: int | None = None) -> str:
            morceau = brut if n is None else brut[:n].rstrip() + "…"
            return escape(morceau, quote=False) + lien

        largeur = self._largeur_utile()
        if largeur <= 40 or not brut:
            return rendu()
        avant = self.text()
        plafond = _MAX_LIGNES * QFontMetrics(self.font()).lineSpacing() + 8

        def hauteur(essai: str) -> int:
            self.setMinimumHeight(0)   # sinon heightForWidth fait cliquet
            self.setText(essai)
            return self.heightForWidth(largeur)

        try:
            if hauteur(rendu()) <= plafond:
                return rendu()
            bas, haut = 0, len(brut)
            while bas < haut:
                milieu = (bas + haut + 1) // 2
                if hauteur(rendu(milieu)) <= plafond:
                    bas = milieu
                else:
                    haut = milieu - 1
            return rendu(bas or 1)
        finally:
            self.setMinimumHeight(0)
            self.setText(avant)

    def _largeur_utile(self) -> int:
        """Largeur de texte réelle — celle du PARENT, moins le filet.

        Celle du bandeau n'est juste qu'après une passe de mise en page, celle du
        panneau l'est tout de suite.
        """
        parent = self.parentWidget()
        return (parent.width() if parent is not None else self.width()) - _MARGE

    def ajuster_hauteur(self) -> None:
        """Réserve la hauteur RÉELLE du bandeau (wordWrap ⇒ plusieurs lignes).

        La mise en garde du catalogue est réélidée quand la largeur a changé.
        `sizeHint()` d'un QLabel wordWrap est calculé à une largeur arbitraire :
        sans hauteur minimale explicite, le bandeau est rogné. `setMinimumHeight(0)`
        d'abord, sinon `heightForWidth` renvoie `max(minimumHeight, calculé)` et la
        hauteur ne redescend jamais.
        """
        largeur = self._largeur_utile()
        if largeur <= 0 or not self.text():
            return
        if self._brut is not None and largeur != self._largeur_elision:
            # Depuis le texte BRUT : déjà coupé, il ne saurait plus s'allonger.
            self._largeur_elision = largeur
            self.setText(self._elider(*self._brut))
        self.setMinimumHeight(0)
        self.setMinimumHeight(self.heightForWidth(largeur))

    # ──────────────────── Liens ────────────────────

    def _on_lien(self, href: str) -> None:
        if href == "settings":
            self.settings_requested.emit()
        elif href == "preparer":
            self.preparation_requested.emit()
        elif href == "ecran_ignore":
            carte = ecran_branche.carte_ignoree()
            config = self._manager.config
            config.ecran_ignore = ecran_branche.signature(carte)
            config.save()
            self.masque.emit()
        elif href == "guide_linux":
            # Même aller-retour que « Installer » : au retour dans la fenêtre,
            # on cherche à nouveau umu et wine (`invalidate_vcredist_cache`).
            self._attend_prerequis = True
            open_url(GUIDE_LINUX_URL)
        elif href == "aide":
            # Import tardif : aide_antivirus importe WARN d'ici.
            from src.ui.aide_antivirus import AideAntivirus
            aide = AideAntivirus(Path(self._manager.config.install_path), self.window())
            # Détruite à la fermeture : sinon une boîte cachée de plus à chaque clic.
            aide.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            aide.exec()
        elif href == "avertissement":
            # Validée au PARSING du catalogue (https uniquement).
            if self._game is not None and self._game.warning_url:
                open_url(self._game.warning_url)
        elif href in PREREQUIS:
            # On re-testera au retour (cf. `prerequis_attendu`). Le lien porte
            # l'IDENTIFIANT du prérequis, donc la bonne page s'ouvre.
            self._attend_prerequis = True
            open_url(PREREQUIS[href][1])
