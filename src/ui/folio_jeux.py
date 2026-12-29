"""Les pages du folio de HP2 à HP8 et de Quidditch, sur le modèle de celle de HP1 (`FolioPage`,
dont elles héritent le rail des parties). Tout est lu dans les sauvegardes
(`core/folio_*.py`) et dans le jeu installé ; seuls les noms des sorts de HP6
sont écrits ici (`_SORTS_HP6`). Détail : ARCHITECTURE_UI.md.
"""

import unicodedata
from concurrent.futures import ThreadPoolExecutor
from html import escape
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QRectF, QSize, Qt, QTimer, QUrl
from PyQt6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (
    QBoxLayout,
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.core import (
    folio,
    folio_hp2,
    folio_hp3,
    folio_hp4,
    folio_hp5,
    folio_hp6,
    folio_hp7,
    folio_qwc,
    sauvegardes,
    sons_cartes_hp4,
)
from src.core.config import cache_pour
from src.core.i18n import get_language, tr, trn
from src.ui.carte_3d import Carte3D
from src.ui.composants import ENCRE, ENCRE_DISCRETE, ENCRE_DOUCE, police, surtitre, survol, texte, transparent, LARGEUR_RAIL
from src.ui.flow_layout import FlowLayout
from src.ui.fond_sonore import MULTIMEDIA_DISPONIBLE, QAudioOutput, QMediaPlayer
from src.ui.fonts import cinzel
from src.ui.focus_visible import forme
from src.ui.icon_button import pixmap_icone
from src.ui.folio_page import (
    _CarteSorcier,
    _ECART_CASES,
    _IMAGE_FICHE,
    _Jauge,
    _MARGE_FICHE,
    _tuile,
    case_de_folio,
    en_tete,
    FolioPage,
    image_bgra,
    nom_emplacement,
    pixmap_texture,
    Rangee,
)
from src.ui.theme import accent_qcolor, bg_qcolor, current as current_theme
from src.ui.utils import zone_defilable

_SERIE_PLEINE = 5     # au-delà, une série prend la rangée entière


def page_folio(game, install_path: Path, parent: QWidget | None = None,
               integree: bool = False, config=None) -> FolioPage:
    """La page du folio qui va avec le jeu (`folio.JEUX`)."""
    classe = {"hp2": FolioPageHP2, "hp3": FolioPageHP3, "hp4": FolioPageHP4, "hp5": FolioPageHP5,
              "hp7a": FolioPageHP7, "hp7b": FolioPageHP7, "qwc": FolioPageQWC,
              "hp6": FolioPageHP6}.get(game.id, FolioPage)
    page = classe(game, install_path, parent, integree=integree)
    page.config = config
    return page


def _pastille(nom: str, glyphe: QPixmap | None, appris: bool) -> QFrame:
    """Un sort : son glyphe (la forme tracée en jeu) et son nom ; en
    pointillés s'il reste à apprendre (même style que les sorts de HP1)."""
    cadre = QFrame()
    cadre.setObjectName("sortAppris" if appris else "sortAVenir")
    cadre.setFixedHeight(34)          # avec ou sans glyphe, la même ligne
    h = QHBoxLayout(cadre)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(6)
    if glyphe is not None and appris:
        image = QLabel()
        image.setStyleSheet("background: transparent; border: none; padding: 0;")
        image.setPixmap(glyphe)
        h.addWidget(image)
    nom_ = texte(nom, 14, "#f2e6c4" if appris else ENCRE_DISCRETE)
    nom_.setFont(police(14, gras=appris))
    nom_.setStyleSheet(nom_.styleSheet() + " border: none; padding: 0;")
    h.addWidget(nom_)
    cadre.setAccessibleName(nom + ", " + (tr("appris") if appris else tr("pas encore appris")))
    return cadre


def _objet(nom: str, nombre: int, icone: QPixmap | None) -> QFrame:
    """Un objet de l'inventaire : icône du jeu, nombre, nom."""
    cadre = QFrame()
    cadre.setObjectName("objet")
    h = QHBoxLayout(cadre)
    h.setContentsMargins(12, 8, 16, 8)
    h.setSpacing(10)
    if icone is not None:
        image = QLabel()
        transparent(image)
        image.setPixmap(icone)
        h.addWidget(image)
    v = QVBoxLayout()
    v.setSpacing(0)
    chiffre = texte(str(nombre), 18, current_theme().accent_light)
    chiffre.setFont(police(18, gras=True))
    v.addWidget(chiffre)
    v.addWidget(texte(nom, 12, ENCRE_DOUCE))
    h.addLayout(v)
    return cadre


_MEDAILLE = 48


def _rond(image: tuple[int, int, bytes] | None, cote: int, dpr: float,
          acquis: bool = True) -> QPixmap | None:
    """Une image de badge de HP6 dans un disque, en gris s'il reste à remporter."""
    pix = image_bgra(image, cote, dpr)
    if pix is None:
        return None
    rond = QPixmap(round(cote * dpr), round(cote * dpr))
    rond.setDevicePixelRatio(dpr)
    rond.fill(Qt.GlobalColor.transparent)
    if not acquis:
        gris = pix.toImage().convertToFormat(QImage.Format.Format_Grayscale8)
        pix = QPixmap.fromImage(gris)
        pix.setDevicePixelRatio(dpr)
    p = QPainter(rond)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    chemin = QPainterPath()
    chemin.addEllipse(QRectF(0.5, 0.5, cote - 1, cote - 1))
    p.setClipPath(chemin)
    p.setOpacity(1.0 if acquis else 0.35)
    p.drawPixmap(0, 0, pix)
    p.end()
    return rond


def _medaille(image: tuple[int, int, bytes], acquis: bool, textes: tuple[str, str] | None,
              dpr: float) -> QLabel:
    """Un badge de HP6 : son image ronde, en gris s'il reste à remporter
    (« Les badges grisés n'ont pas encore été remportés », dit le jeu), et
    son nom avec la façon de l'obtenir au survol."""
    rond = _rond(image, _MEDAILLE, dpr, acquis)
    if rond is None:
        rond = QPixmap(round(_MEDAILLE * dpr), round(_MEDAILLE * dpr))
        rond.setDevicePixelRatio(dpr)
        rond.fill(Qt.GlobalColor.transparent)
    medaille = QLabel()
    medaille.setFixedSize(_MEDAILLE, _MEDAILLE)
    transparent(medaille)
    medaille.setPixmap(rond)
    etat = tr("remporté") if acquis else tr("pas encore remporté")
    if textes is not None:
        nom, comment = textes
        medaille.setToolTip(f"<b>{escape(nom)}</b><br>{escape(comment)}<br><i>{escape(etat)}</i>")
        medaille.setAccessibleName(f"{nom}, {etat}")
    else:
        medaille.setAccessibleName(etat)
    return medaille


def _rangee(*tuiles: QFrame) -> QHBoxLayout:
    rang = QHBoxLayout()
    rang.setContentsMargins(0, 0, 0, 0)
    rang.addWidget(Rangee(*tuiles))
    return rang


# Une page faite de compteurs ne s'étire pas au-delà : à 1920 px, « 40 » finissait à
# 1 400 px de « Ennemis vaincus » (HP7), « 1 / 4 » à 600 px de « Fantômes » (HP5).
_LARGEUR_LECTURE = 1000


def _page(hote: QVBoxLayout, construire, droite: QWidget | None = None,
          largeur_max: int = 0) -> tuple[QWidget, QScrollArea]:
    """Le corps d'une page sans grille : une colonne qui défile, et `droite`
    fixe à côté (la carte choisie de HP4, comme la fiche de HP1). La zone revient
    à la page (`_zone`) : sa hauteur de défilement se garde d'une partie à l'autre.

    Du haut vers le bas (règle 143) : le corps est posé, caché, dans `hote`, la zone autour
    de la page VIDE, puis `construire` la remplit. Remplie puis rattachée, chacun de ses
    widgets (les ~130 cartes de HP4) repassait son style : 109 ms de l'ouverture du folio."""
    corps = QWidget()
    h = QHBoxLayout(corps)
    h.setContentsMargins(0, 0, 0, 0)
    page = QWidget()
    transparent(page, "pageFolio")
    lay = QVBoxLayout(page)
    lay.setContentsMargins(36, 30, 36, 28)
    lay.setSpacing(0)
    if largeur_max:
        page.setMaximumWidth(largeur_max)
    zone = zone_defilable(page)
    h.addWidget(zone, stretch=1)
    if droite is not None:
        h.addWidget(droite)
    corps.hide()                    # montré par `FolioPage._afficher`, une fois rempli
    hote.addWidget(corps)
    construire(lay)
    lay.addStretch(1)
    return corps, zone


# ── HP3 ──

class FolioPageHP3(FolioPage):
    """Cartes par série, friandises, défis de sortilège."""

    _colonnes = 10
    _case_min = 30     # dix colonnes : à 980 px, 56 puis 32 px par case débordaient

    def _charger(self) -> None:
        self.releves = folio_hp3.emplacements(sauvegardes.fichiers(self.game.sauvegardes))
        self._cat = folio_hp3.catalogue(self._system, get_language())
        lus = [r for r in self.releves if r.lu]
        self._plus = (max(lus, key=lambda r: (len(r.cartes), r.dragees))
                      if len(self.releves) > 1 and lus else None)

    def _entree(self, releve) -> tuple[str, datetime | None, str]:
        return nom_emplacement(releve), releve.modifie, ""

    def _icone(self, nom: str, cote: int = 40) -> QPixmap | None:
        """Une image de `HP3_Menu.utx`, rognée à sa partie visible."""
        return self._icone_gardee((nom, cote), lambda: image_bgra(
            folio_hp3.image_menu(self._system, nom), cote, self.devicePixelRatioF(), rogner=True))

    def _construire(self, releve) -> QWidget:
        if releve is None or not releve.lu:
            return super()._construire(releve)
        corps = QWidget()
        h = QHBoxLayout(corps)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        page = QWidget()
        transparent(page, "pageFolio")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(36, 30, 36, 28)
        lay.setSpacing(0)
        self._zone = zone_defilable(page)
        self._zone.viewport().installEventFilter(self)
        h.addWidget(self._zone, stretch=1)
        self._cases = []

        total = len(self._cat.cartes) or releve.total_cartes or folio_hp3.CARTES
        lay.addLayout(_rangee(
            _tuile(f"{len(releve.cartes)} / {total}", tr("Cartes trouvées"),
                   len(releve.cartes) / total, self._icone(folio_hp3.ICONES["cartes"])),
            _tuile(str(releve.dragees), tr("Dragées surprises"), None,
                   self._icone(folio_hp3.ICONES["dragees"])),
            _tuile(str(releve.pasties), tr("Patacitrouilles"), None,
                   self._icone(folio_hp3.ICONES["pasties"])),
            _tuile(str(releve.gateaux), tr("Fondants du chaudron"), None,
                   self._icone(folio_hp3.ICONES["gateaux"]))))
        defis = folio_hp3.defis(releve, self._cat.defis)
        if defis:
            lay.addSpacing(12)
            lay.addWidget(self._defis(defis))
        lay.addSpacing(26)

        if not self._cat.cartes:
            lay.addWidget(texte(tr("Les noms et les images des cartes se lisent dans le jeu "
                                   "installé."), 14, "#c9c7da", retour=True))
            lay.addStretch()
            return corps
        lay.addWidget(texte(tr("Pointillés : pas encore trouvée"), 12, ENCRE_DOUCE))
        lay.addSpacing(10)
        self._groupe_cartes = QButtonGroup(corps)
        self._groupe_cartes.setExclusive(True)
        lay.addLayout(self._series(releve))
        lay.addStretch()
        h.addWidget(self._colonne_fiche())
        trouvees = [i for i, c in enumerate(self._cat.cartes, 1) if c.classe in releve.cartes]
        self._cases[(trouvees[0] if trouvees else 1) - 1].setChecked(True)
        self._ajuster_cases()
        return corps

    def _defis(self, defis: list[folio_hp3.Defi]) -> QFrame:
        cadre = QFrame()
        cadre.setObjectName("coupe")
        g = QGridLayout(cadre)
        g.setContentsMargins(20, 14, 20, 16)
        g.setHorizontalSpacing(24)
        g.setVerticalSpacing(8)
        g.addWidget(surtitre(tr("Défis de sortilège")), 0, 0, 1, 3)
        or_clair = current_theme().accent_light
        for rang, d in enumerate(defis, 1):
            # Le bouclier du défi, tel que le menu du jeu le dessine.
            bouclier = image_bgra(folio_hp3.image_bouclier(self._system, d.ident), 40,
                                  self.devicePixelRatioF())
            if bouclier is not None:
                image = QLabel()
                transparent(image)
                image.setPixmap(bouclier)
                g.addWidget(image, rang, 0)
            g.addWidget(texte(d.nom, 14, ENCRE, retour=True), rang, 1)
            # Les deux comptes l'un sous l'autre : sur une ligne, le cadre
            # imposait 528 px à une fenêtre de 980 (2026-10-17).
            comptes = QVBoxLayout()
            comptes.setSpacing(2)
            comptes.addWidget(texte(tr("Boucliers {} / {}").format(d.boucliers, d.boucliers_total),
                                    13, or_clair))
            if d.secrets_total:
                comptes.addWidget(texte(
                    tr("Zones secrètes {} / {}").format(d.secrets, d.secrets_total), 13, or_clair))
            g.addLayout(comptes, rang, 2)
        g.setColumnStretch(1, 1)
        return cadre

    def _series(self, releve) -> QGridLayout:
        """Les séries sur une grille de dix colonnes : 15 cartes = une rangée
        pleine, deux séries de 5 côte à côte."""
        grille = QGridLayout()
        grille.setHorizontalSpacing(_ECART_CASES)
        grille.setVerticalSpacing(18)
        numeros = {c.code or c.classe: i for i, c in enumerate(self._cat.cartes, 1)}
        rang, colonne = 0, 0
        for serie in self._cat.series:
            pleine = len(serie.cartes) > _SERIE_PLEINE
            if pleine and colonne:
                rang, colonne = rang + 1, 0
            bloc = QVBoxLayout()
            bloc.setSpacing(8)
            trouvees = sum(1 for c in serie.cartes if c.classe in releve.cartes)
            # Le pentagone de la série, celui des onglets du folio du jeu.
            bloc.addLayout(en_tete(serie.titre, self._icone(f"Card{serie.code}", 24),
                                   f"{trouvees} / {len(serie.cartes)}"))
            cases = QGridLayout()
            cases.setSpacing(_ECART_CASES)
            largeur = 10 if pleine else _SERIE_PLEINE
            for k, carte in enumerate(serie.cartes):
                numero = numeros[carte.code or carte.classe]
                trouvee = carte.classe in releve.cartes
                vignette = (folio_hp3.image_carte(self._system, carte.code, grande=False)
                            if trouvee else None)
                case = _CarteSorcier(numero, carte, trouvee, vignette)
                case.toggled.connect(lambda oui, n=numero: oui and self._montrer_carte(n))
                self._groupe_cartes.addButton(case)
                cases.addWidget(case, k // largeur, k % largeur)
                self._cases.append(case)
            cases.setColumnStretch(largeur, 1)
            bloc.addLayout(cases)
            grille.addLayout(bloc, rang, colonne, 1, 2 if pleine else 1)
            if pleine or colonne:
                rang, colonne = rang + 1, 0
            else:
                colonne = 1
        grille.setColumnStretch(2, 1)
        # L'ordre des cases suit le catalogue : `_cases[numero - 1]`.
        self._cases.sort(key=lambda c: c.numero)
        return grille

    def _montrer_carte(self, numero: int) -> None:
        carte = self._cat.cartes[numero - 1]
        trouvee = self.releve is not None and carte.classe in self.releve.cartes
        # Une carte pas trouvée ne montre pas son image : ce serait la dévoiler.
        image = folio_hp3.image_carte(self._system, carte.code) if trouvee else None
        self._fiche_image.setVisible(image is not None)
        if image is not None:
            cote = min(_IMAGE_FICHE, self._fiche.width() - 2 * _MARGE_FICHE - 1)   # 1 : le liseré
            self._fiche_image.setFixedHeight(cote)
            self._fiche_image.setPixmap(pixmap_texture(image, cote, self.devicePixelRatioF()))
        if trouvee:
            self._fiche_nom.setText(carte.nom)
            self._fiche_dates.setText(carte.dates)
            self._fiche_texte.setText(carte.texte)
        else:
            self._fiche_nom.setText(tr("Pas encore trouvée"))
            self._fiche_dates.setText("")
            self._fiche_texte.setText(tr("Elle se cache quelque part dans le château, ou chez "
                                         "un marchand."))
        self.carte_montree = numero


# ── HP2 ──

class FolioPageHP2(FolioPage):
    """Les 101 cartes par catégorie (bronze, argent, or), les dragées, la Coupe
    des quatre maisons de HP1 ; le niveau nommé dans la langue du jeu."""

    _colonnes = 10
    _case_min = 30

    def _charger(self) -> None:
        self.releves = folio_hp2.emplacements(self.game.sauvegardes)
        self._cat = folio_hp2.catalogue(self._system, get_language())
        self._plus = folio.le_plus_avance(self.releves)
        self._blasons = {m: folio_hp2.image_menu(self._system, nom)
                         for m, nom in folio_hp2.BLASONS.items()}

    def _icone(self, cle: str, cote: int = 40, paquet: str = "hp2_menu.utx") -> QPixmap | None:
        """Une icône du jeu : une clé de `ICONES`, ou un nom de texture."""
        def lire() -> QPixmap | None:
            tex = folio_hp2.image_menu(self._system, folio_hp2.ICONES.get(cle, cle), paquet)
            return (pixmap_texture(tex, cote, self.devicePixelRatioF(), rogner=True)
                    if tex is not None else None)
        return self._icone_gardee((cle, cote, paquet), lire)

    def _sorts_et_objets(self, lay: QVBoxLayout, releve) -> None:
        """Les sorts du livre (glyphes du jeu), puis la potion et les ingrédients
        que la sauvegarde suit, avec leurs noms dans la langue du launcher."""
        lay.addWidget(surtitre(tr("Sorts appris")))
        lay.addSpacing(10)
        ligne = FlowLayout(spacing=8)
        for classes, nom, glyphe in folio_hp2.SORTS:
            appris = any(c in releve.sorts for c in classes)
            ligne.addWidget(_pastille(nom, self._icone(glyphe, 22, "spellshapes.utx") if appris
                                      else None, appris))
        lay.addLayout(ligne)
        lay.addSpacing(26)
        if not releve.objets:
            return
        noms = folio_hp2.noms_objets(self._system, get_language())
        lay.addWidget(surtitre(tr("Potion et ingrédients")))
        lay.addSpacing(10)
        ligne = FlowLayout(spacing=8)
        for item, _cle, repli, icone in folio_hp2.OBJETS:
            if item in releve.objets:
                ligne.addWidget(_objet(noms.get(item) or tr(repli), releve.objets[item],
                                       self._icone(icone, 32)))
        lay.addLayout(ligne)
        lay.addSpacing(26)

    def _entree(self, releve) -> tuple[str, datetime | None, str]:
        return (nom_emplacement(releve), releve.modifie,
                folio_hp2.lieu(self._system, get_language(), releve.titre, releve.carte))

    def _image(self, releve) -> Path | None:
        return folio_hp2.image_sauvegarde(releve.chemin)

    def _construire(self, releve) -> QWidget:
        if releve is None or not releve.lu:
            return super()._construire(releve)
        corps = QWidget()
        h = QHBoxLayout(corps)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        page = QWidget()
        transparent(page, "pageFolio")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(36, 30, 36, 28)
        lay.setSpacing(0)
        self._zone = zone_defilable(page)
        self._zone.viewport().installEventFilter(self)
        h.addWidget(self._zone, stretch=1)
        self._cases = []

        tuiles = [_tuile(f"{len(releve.cartes)} / {folio_hp2.CARTES}", tr("Cartes trouvées"),
                         len(releve.cartes) / folio_hp2.CARTES, self._icone("cartes")),
                  _tuile(str(releve.dragees), tr("Dragées surprises"), None,
                         self._icone("dragees"))]
        if releve.etoiles is not None:
            tuiles.append(_tuile(str(releve.etoiles), tr("Étoiles des défis"), None,
                                 self._icone("etoiles")))
        if releve.defis is not None:
            haut, plafond = releve.defis
            # Le plafond dans le libellé : « 300 / 500 » ne tenait pas dans une
            # tuile sur quatre à 1400 px.
            tuiles.append(_tuile(str(haut), tr("Points aux défis, sur {}").format(plafond),
                                 haut / plafond, self._icone("defis")))
        if releve.duel:
            tuiles.append(_tuile(str(releve.duel), tr("Rang au club de duel"), None,
                                 self._icone("duel")))
        lay.addLayout(_rangee(*tuiles))
        lay.addSpacing(12)
        lay.addWidget(self._coupe(releve))
        lay.addSpacing(26)
        self._sorts_et_objets(lay, releve)

        if not self._cat:
            lay.addWidget(texte(tr("Les noms et les images des cartes se lisent dans le jeu "
                                   "installé."), 14, "#c9c7da", retour=True))
            lay.addStretch()
            return corps
        lay.addWidget(texte(tr("Pointillés : pas encore trouvée"), 12, ENCRE_DOUCE))
        lay.addSpacing(10)
        self._groupe_cartes = QButtonGroup(corps)
        self._groupe_cartes.setExclusive(True)
        titres = {folio_hp2.BRONZE: tr("Cartes de bronze"),
                  folio_hp2.ARGENT: tr("Cartes d'argent"),
                  folio_hp2.OR: tr("Cartes d'or")}
        for categorie in folio_hp2.CATEGORIES:
            cartes = sorted((c for c in self._cat.values() if c.categorie == categorie),
                            key=lambda c: c.numero)
            trouvees = sum(1 for c in cartes if c.numero in releve.cartes)
            lay.addLayout(en_tete(titres[categorie], self._icone(categorie, 26),
                                  f"{trouvees} / {len(cartes)}"))
            lay.addSpacing(8)
            grille = QGridLayout()
            grille.setSpacing(_ECART_CASES)
            for k, carte in enumerate(cartes):
                trouvee = carte.numero in releve.cartes
                vignette = folio_hp2.image_carte(self._system, carte) if trouvee else None
                case = _CarteSorcier(carte.numero, carte, trouvee, vignette)
                case.toggled.connect(lambda oui, n=carte.numero: oui and self._montrer_carte(n))
                self._groupe_cartes.addButton(case)
                grille.addWidget(case, k // self._colonnes, k % self._colonnes)
                self._cases.append(case)
            grille.setColumnStretch(self._colonnes, 1)
            lay.addLayout(grille)
            lay.addSpacing(20)
        lay.addStretch()
        h.addWidget(self._colonne_fiche())
        par_numero = {c.numero: c for c in self._cases}
        premiere = min((n for n in releve.cartes if n in par_numero), default=min(par_numero))
        par_numero[premiere].setChecked(True)
        self._ajuster_cases()
        return corps

    def _montrer_carte(self, numero: int) -> None:
        carte = self._cat.get(numero)
        trouvee = self.releve is not None and numero in self.releve.cartes
        # Une carte pas trouvée ne montre pas son image : ce serait la dévoiler.
        image = folio_hp2.image_carte(self._system, carte) if trouvee and carte else None
        self._fiche_image.setVisible(image is not None)
        if image is not None:
            cote = min(_IMAGE_FICHE, self._fiche.width() - 2 * _MARGE_FICHE - 1)   # 1 : le liseré
            self._fiche_image.setFixedHeight(cote)
            self._fiche_image.setPixmap(pixmap_texture(image, cote, self.devicePixelRatioF()))
        if trouvee and carte is not None:
            self._fiche_nom.setText(carte.nom)
            self._fiche_dates.setText(carte.dates)
            self._fiche_texte.setText(carte.texte)
        else:
            self._fiche_nom.setText(tr("Pas encore trouvée"))
            self._fiche_dates.setText("")
            en_vente = self.releve is not None and numero in self.releve.marchands
            self._fiche_texte.setText(
                tr("Un marchand la propose : elle s'achète avec des dragées.") if en_vente
                else tr("Elle se cache quelque part dans le château, ou chez un marchand."))
        self.carte_montree = numero


# ── HP4 ──

_VIGNETTE_HP4 = 30                      # hauteur d'une case ; une carte de personnage est deux fois plus large
_GRANDE_CARTE = QSize(420, 230)         # la carte de personnage fait 512 × 256 : jamais agrandie
_PETITE_CARTE = 260                     # largeur de la carte choisie sur une fenêtre étroite


def _illustration(system: Path, jeu: folio_hp4.JeuCartes, rang: int,
                  taille: QSize | None) -> QImage | None:
    """L'illustration d'une carte, réduite à `taille` (px physiques) ou entière.
    Appelée sur le fil de décodage : une QImage, jamais une QPixmap."""
    # Le niveau de détail juste au-dessus de la taille montrée : le double du côté voulu borne
    # le premier niveau qui tient (chaque niveau divise par deux), jamais agrandi ensuite.
    cote = 512 if taille is None else min(512, 2 * max(taille.width(), taille.height()))
    image = folio_hp4.image_carte(system, jeu, rang, cote)
    if image is None:
        return None
    largeur, hauteur, pixels = image
    brute = QImage(pixels, largeur, hauteur, largeur * 4, QImage.Format.Format_ARGB32)
    if taille is None:
        return brute.copy()          # la copie garde ses pixels : `pixels` peut s'en aller
    return brute.scaled(taille, Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation)


class _VignetteHP4(QPushButton):
    """Une carte d'un jeu de la boutique : son illustration si elle est
    possédée, une carte vide bordée d'or si le jeu ne l'illustre pas, des
    pointillés si elle reste à obtenir (la montrer serait la dévoiler)."""

    def __init__(self, jeu: folio_hp4.JeuCartes, rang: int, possedee: bool, taille: QSize,
                 titre_jeu: str) -> None:
        super().__init__()
        self.jeu, self.rang, self.possedee, self.titre_jeu = jeu, rang, possedee, titre_jeu
        self._image: QImage | None = None
        self._pix: QPixmap | None = None
        case_de_folio(self)
        forme(self, 3)          # l'anneau du clavier épouse la vignette
        self.setFixedSize(taille)
        self.setAccessibleName(f"{titre_jeu}, " + (tr("Obtenue") if possedee
                                                   else tr("Pas encore obtenue")))

    def poser(self, image: QImage | None) -> None:
        self._image, self._pix = image, None
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cadre = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        choisie = self.isChecked()
        or_vif = accent_qcolor(255)
        if self._image is not None:
            if self._pix is None:
                self._pix = QPixmap.fromImage(self._image)
                self._pix.setDevicePixelRatio(self.devicePixelRatioF())
            chemin = QPainterPath()
            chemin.addRoundedRect(cadre, 3, 3)
            p.setClipPath(chemin)
            p.drawPixmap(cadre, self._pix, QRectF(self._pix.rect()))
            p.setClipping(False)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(or_vif, 2) if choisie else Qt.PenStyle.NoPen)
        elif self.possedee:
            p.setBrush(bg_qcolor(255))
            p.setPen(QPen(or_vif if choisie else accent_qcolor(150), 2 if choisie else 1))
        else:
            p.setBrush(Qt.BrushStyle.NoBrush)
            stylo = QPen(or_vif if choisie else QColor(255, 255, 255, 46), 2 if choisie else 1)
            stylo.setStyle(Qt.PenStyle.DashLine)
            p.setPen(stylo)
        p.drawRoundedRect(cadre, 3, 3)
        survol(p, self, 3)
        p.end()


class FolioPageHP4(FolioPage):
    """Les trois emplacements de `HPGOF` : rang, boucliers, maîtrise, quêtes.

    Les mêmes écrans que la pensine (touche I) ; les noms viennent du jeu
    installé dans la langue du launcher, sinon du français par `tr()`."""

    _ETAT_DE_PAGE = FolioPage._ETAT_DE_PAGE + (
        "_colonne_hp4", "_grande", "_carte_jeu", "_carte_nom", "_carte_texte", "_carte_etat",
        "_vignettes", "_carte_montree_hp4")

    def _charger(self) -> None:
        self.releves = [p for chemin in sauvegardes.fichiers(self.game.sauvegardes).values()
                        for p in folio_hp4.releve(chemin)]
        self._table = folio_hp4.textes(self._system, get_language())
        self._table_jeu = folio_hp4.textes_jeu(self._system, get_language())
        self._index_jeu = folio_hp4.index_jeu(self._system, get_language()) if self._table_jeu else {}
        dpr = self.devicePixelRatioF()
        self._dragee = image_bgra(folio_hp4.image_dragee(self._system), 36, dpr, rogner=True)
        # Les objets de la pensine sans leurs volutes : la bande du milieu.
        self._bouclier = image_bgra(folio_hp4.image_menu(self._system, "boucliers"), 40, dpr,
                                    rogner=True, colonnes=(0.27, 0.73))
        self._carte = image_bgra(folio_hp4.image_menu(self._system, "cartes"), 30, dpr,
                                 rogner=True, colonnes=(0.27, 0.73))
        # Les illustrations des cartes, 0,08 s chacune : décodées sur un fil à
        # part et posées au fil de l'eau, comme les vignettes de la galerie.
        self._fil = ThreadPoolExecutor(max_workers=1, thread_name_prefix="folio_hp4")
        self._attendues: list = []
        self._grande_attendue = None
        self._son_attendu = None
        self._lecteur_son = None
        self._carte_montree_hp4 = None
        self._chargeur = QTimer(self)
        self._chargeur.setInterval(30)
        self._chargeur.timeout.connect(self._poser_pretes)

    def _chemin(self, partie) -> Path | None:
        return None      # un fichier, plusieurs emplacements : pas de temps par partie

    def _nom(self, ref: folio_hp4.Nom) -> str:
        return folio_hp4.nom(self._table, ref) or tr(ref[1])

    def _nom_jeu(self, ref: folio_hp4.Nom) -> str:
        return folio_hp4.nom(self._table_jeu, ref) or tr(ref[1])

    def _entree(self, partie) -> tuple[str, datetime | None, str]:
        rang = partie.nom_rang
        return (tr("Emplacement {}").format(partie.emplacement), partie.ecrite,
                self._nom(rang) if rang else "")

    def _depart(self):
        return max(self.releves, key=lambda p: p.ecrite or datetime.min, default=None)

    def _construire(self, partie) -> QWidget:
        if partie is None:
            return super()._construire(None)

        # La carte choisie, FIXE à droite : sous la grille, il fallait
        # descendre la choisir puis remonter la voir (Ludo, 2026-10-27).
        colonne = self._colonne_carte()

        def contenu(lay: QVBoxLayout) -> None:
            rang = partie.nom_rang
            tuiles = [_tuile(f"{partie.boucliers} / {folio_hp4.BOUCLIERS}",
                             self._nom(folio_hp4.TITRES["boucliers"]),
                             partie.boucliers / folio_hp4.BOUCLIERS, self._bouclier)]
            if rang:
                tuiles.insert(0, _tuile(self._nom(rang), self._nom(folio_hp4.TITRES["classement"])))
            tuiles.append(_tuile(str(partie.dragees), tr("Dragées surprises"), None,
                                 self._dragee))
            lay.addLayout(_rangee(*tuiles))
            if partie.maitrise:
                lay.addSpacing(12)
                lay.addWidget(_CoteACote(
                    self._jauges(folio_hp4.TITRES["sortileges"], folio_hp4.SORTILEGES, partie),
                    self._jauges(folio_hp4.TITRES["sorts"], folio_hp4.SORTS, partie, colonnes=2)))
            if partie.quetes:
                lay.addSpacing(12)
                lay.addWidget(self._quetes(partie.quetes))
            lay.addSpacing(12)
            lay.addWidget(self._cartes(partie.cartes))

        corps, self._zone = _page(self._hote, contenu, colonne)
        return corps

    def _largeur_colonne(self) -> int:
        return max(_PETITE_CARTE, min(_GRANDE_CARTE.width(),
                                      int((self.width() - LARGEUR_RAIL) * 0.36))) + 2 * _MARGE_FICHE

    def _taille_carte(self, colonne: int) -> QSize:
        largeur = colonne - 2 * _MARGE_FICHE
        # Presque carrée : une carte de créature est en hauteur, celle d'un
        # personnage deux fois plus large que haute ; les deux y tiennent.
        return QSize(largeur, round(largeur * 0.85))

    def _colonne_carte(self) -> QFrame:
        """La carte choisie en grand, qui s'incline sous la souris comme dans
        le jeu, et ce qu'on en sait dessous."""
        self._colonne_hp4 = QFrame()
        self._colonne_hp4.setObjectName("fiche")
        largeur = self._largeur_colonne()
        self._colonne_hp4.setFixedWidth(largeur)
        contenu = QWidget()
        transparent(contenu, "contenuFiche")
        fiche = QVBoxLayout(contenu)
        fiche.setContentsMargins(_MARGE_FICHE, 30, _MARGE_FICHE, 24)
        fiche.setSpacing(4)
        self._grande = Carte3D()
        self._grande.setFixedSize(self._taille_carte(largeur))
        fiche.addWidget(self._grande)
        fiche.addSpacing(10)
        self._carte_jeu = surtitre("")
        self._carte_nom = texte("", 18, ENCRE, retour=True)
        self._carte_nom.setFont(cinzel(13, bold=True))
        self._carte_texte = texte("", 14, "#c9c7da", retour=True)
        self._carte_etat = texte("", 13, current_theme().accent_light, retour=True)
        fiche.addWidget(self._carte_jeu)
        fiche.addSpacing(4)
        fiche.addWidget(self._carte_nom)
        fiche.addWidget(self._carte_texte)
        fiche.addSpacing(6)
        fiche.addWidget(self._carte_etat)
        fiche.addStretch()
        v = QVBoxLayout(self._colonne_hp4)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(zone_defilable(contenu))
        return self._colonne_hp4

    def _revenir_sur_la_page(self) -> None:
        colonne = getattr(self, "_colonne_hp4", None)
        if colonne is not None and colonne.width() != self._largeur_colonne():
            colonne.setFixedWidth(self._largeur_colonne())
            self._grande.setFixedSize(self._taille_carte(self._largeur_colonne()))

    def _quitter_la_page(self) -> None:
        self._arreter_son()

    def _cle_carte(self) -> object:
        vignette = getattr(self, "_carte_montree_hp4", None)
        return (vignette.jeu.image, vignette.rang) if vignette is not None else None

    def _reprendre_carte(self, cle: object) -> None:
        meme = next((v for v in getattr(self, "_vignettes", ()) if (v.jeu.image, v.rang) == cle), None)
        if meme is not None:
            meme.setChecked(True)

    def _cartes(self, cartes: frozenset[int]) -> QFrame:
        """Le Folio Universitas : les jeux de la boutique, chaque carte possédée
        avec son illustration ; la carte choisie est dans la colonne de droite."""
        # Les vignettes d'une partie quittée en cours de décodage se posent quand
        # même : sa page est gardée, on peut y revenir (`FolioPage._afficher`).
        cadre = QFrame()
        cadre.setObjectName("coupe")
        lay = QVBoxLayout(cadre)
        lay.setContentsMargins(20, 14, 20, 18)
        lay.setSpacing(10)
        jeux = [j for _, groupe in folio_hp4.GROUPES_CARTES for j in groupe]
        total = sum(1 for j in jeux for c in j.cartes if c in cartes)
        lay.addLayout(en_tete(self._nom_jeu(folio_hp4.TITRES_CARTES["folio"]), self._carte,
                              (tr("{} carte") if total == 1 else tr("{} cartes")).format(total)))

        self._groupe_cartes = QButtonGroup(cadre)
        self._groupe_cartes.setExclusive(True)
        self._vignettes: list[_VignetteHP4] = []
        or_clair = current_theme().accent_light
        dpr = self.devicePixelRatioF()
        for titre, groupe in folio_hp4.GROUPES_CARTES:
            nom_groupe = titre if isinstance(titre, str) else self._nom_jeu(titre)
            dans = sum(1 for j in groupe for c in j.cartes if c in cartes)
            sur = sum(len(j.cartes) for j in groupe)
            lay.addSpacing(8)
            ligne = QHBoxLayout()
            ligne.setSpacing(10)
            ligne.addWidget(texte(nom_groupe, 15, ENCRE if dans else ENCRE_DOUCE))
            ligne.addWidget(texte(f"{dans} / {sur}", 13,
                                  or_clair if dans == sur else ENCRE if dans else ENCRE_DOUCE))
            ligne.addStretch()
            lay.addLayout(ligne)
            jeux_du_groupe = FlowLayout(spacing=16)
            for k, jeu in enumerate(groupe, 1):
                jeux_du_groupe.addWidget(self._jeu(nom_groupe, jeu, k, cartes, dpr))
            lay.addLayout(jeux_du_groupe)

        possedees = [v for v in self._vignettes if v.possedee and v.rang < v.jeu.images]
        (possedees or self._vignettes)[0].setChecked(True)
        if self._attendues:
            self._chargeur.start()
        return cadre

    def _jeu(self, nom_groupe: str, jeu: folio_hp4.JeuCartes, numero: int,
             cartes: frozenset[int], dpr: float) -> QWidget:
        """Un jeu de la boutique : son titre, son compte, ses cartes en ligne."""
        bloc = QWidget()
        transparent(bloc, "blocCartes")
        v = QVBoxLayout(bloc)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        titre = self._nom_jeu(jeu.titre).format(numero)
        dans = sum(1 for c in jeu.cartes if c in cartes)
        v.addWidget(texte(f"{titre} · {dans} / {len(jeu.cartes)}", 12, ENCRE_DOUCE))
        # Les cartes passent à la ligne : sept cartes de personnage en ligne
        # (486 px) rognaient la page à droite sous 1 250 px de large.
        rangee = FlowLayout(spacing=4)
        paysage = jeu.image.startswith(("wc_hry", "wc_ron", "wc_hermione"))
        taille = QSize(_VIGNETTE_HP4 * (2 if paysage else 1), _VIGNETTE_HP4)
        for rang, carte in enumerate(jeu.cartes):
            vignette = _VignetteHP4(jeu, rang, carte in cartes, taille, f"{nom_groupe} · {titre}")
            vignette.toggled.connect(lambda oui, vi=vignette: oui and self._montrer_carte_hp4(vi))
            self._groupe_cartes.addButton(vignette)
            self._vignettes.append(vignette)
            rangee.addWidget(vignette)
            if vignette.possedee and rang < jeu.images:
                physique = QSize(round(taille.width() * dpr), round(taille.height() * dpr))
                self._attendues.append((vignette, self._fil.submit(
                    _illustration, self._system, jeu, rang, physique)))
        v.addLayout(rangee)
        return bloc

    def _montrer_carte_hp4(self, vignette: _VignetteHP4) -> None:
        """La carte choisie en grand, décodée hors du fil de l'interface."""
        self._carte_montree_hp4 = vignette
        self._carte_jeu.setText(vignette.titre_jeu.upper())
        # Nom et description : la boutique du jeu les montre avant l'achat ;
        # l'illustration, elle, reste réservée aux cartes obtenues.
        nom_carte, description = folio_hp4.texte_carte(self._table_jeu,
                                                        vignette.jeu.cartes[vignette.rang],
                                                        self._index_jeu)
        self._carte_nom.setText(nom_carte)
        self._carte_nom.setVisible(bool(nom_carte))
        self._carte_texte.setText(description)
        self._carte_texte.setVisible(bool(description))
        illustree = vignette.rang < vignette.jeu.images
        if not vignette.possedee:
            etat = tr("Pas encore obtenue")
        elif illustree:
            etat = tr("Obtenue")
        else:
            etat = tr("Obtenue, sans illustration dans le jeu")
        self._carte_etat.setText(etat)
        self._grande.poser(None)
        self._grande_attendue = None
        if vignette.possedee and illustree:
            self._grande_attendue = (vignette, self._fil.submit(
                _illustration, self._system, vignette.jeu, vignette.rang, None))
            self._chargeur.start()
        # Le son de la scène, comme la boutique du jeu à l'ouverture d'une carte
        # (créatures, éternuement de Ron…) ; seize jeux n'en ont pas.
        self._arreter_son()
        if vignette.possedee and self.config is not None and not self.config.son_coupe:
            self._son_attendu = (vignette, self._fil.submit(
                sons_cartes_hp4.son_carte, self._system, vignette.jeu.flux))
            self._chargeur.start()

    def _poser_pretes(self) -> None:
        restantes = []
        for vignette, futur in self._attendues:
            if not futur.done():
                restantes.append((vignette, futur))
            elif not futur.cancelled() and futur.exception() is None:
                vignette.poser(futur.result())
        self._attendues = restantes
        if self._grande_attendue is not None and self._grande_attendue[1].done():
            vignette, futur = self._grande_attendue
            self._grande_attendue = None
            if (vignette is self._carte_montree_hp4 and not futur.cancelled()
                    and futur.exception() is None):
                self._grande.poser(futur.result())
        if self._son_attendu is not None and self._son_attendu[1].done():
            vignette, futur = self._son_attendu
            self._son_attendu = None
            if (vignette is self._carte_montree_hp4 and not futur.cancelled()
                    and futur.exception() is None and futur.result()):
                self._jouer_son(vignette.jeu.flux, futur.result())
        if not self._attendues and self._grande_attendue is None and self._son_attendu is None:
            self._chargeur.stop()

    def _jouer_son(self, flux: str, donnees: bytes) -> None:
        """Le WAV décodé, écrit une fois dans le cache puis lu au volume de la musique."""
        if not MULTIMEDIA_DISPONIBLE or self.config is None or self.config.son_coupe:
            return
        chemin = cache_pour(self.config.install_path) / "sons_cartes_hp4" / f"{flux}.wav"
        try:
            if not chemin.is_file():
                chemin.parent.mkdir(parents=True, exist_ok=True)
                chemin.write_bytes(donnees)
        except OSError:
            return
        sortie = QAudioOutput(self)
        sortie.setVolume(self.config.volume_musique / 100.0)
        lecteur = QMediaPlayer(self)
        lecteur.setAudioOutput(sortie)
        lecteur.setSource(QUrl.fromLocalFile(str(chemin)))
        lecteur.play()
        self._lecteur_son = (lecteur, sortie)

    def _arreter_son(self) -> None:
        self._son_attendu = None
        if self._lecteur_son is not None:
            lecteur, sortie = self._lecteur_son
            self._lecteur_son = None
            lecteur.setSource(QUrl())                     # pas `stop()` : règle 135
            lecteur.deleteLater()
            sortie.deleteLater()

    def arreter(self) -> None:
        """Plus rien à décoder ni à jouer pour cette page (fermée, ou remplacée au
        Carnet) : le son d'une carte se tait d'abord, sinon il continuait quand
        le Carnet changeait de jeu."""
        self._arreter_son()
        self._chargeur.stop()
        self._fil.shutdown(wait=False, cancel_futures=True)

    def done(self, resultat: int) -> None:
        self.arreter()
        super().done(resultat)

    def _jauges(self, titre: folio_hp4.Nom, jauges, partie, colonnes: int = 1) -> QFrame:
        """Une jauge par sort, comme la page de la pensine ; les dix sorts sur
        deux colonnes, à côté des quatre sortilèges (une seule laissait un
        cadre de sortilèges à moitié vide)."""
        cadre = QFrame()
        cadre.setObjectName("coupe")
        g = QGridLayout(cadre)
        g.setContentsMargins(20, 14, 20, 16)
        g.setHorizontalSpacing(14)
        g.setVerticalSpacing(8)
        g.addWidget(surtitre(self._nom(titre)), 0, 0, 1, 3 * colonnes - 1)
        hauteur = -(-len(jauges) // colonnes)
        for k, (indice, ref, maximum) in enumerate(jauges):
            rang, col = 1 + k % hauteur, 3 * (k // hauteur)
            part = folio_hp4.part(partie, indice, maximum)
            g.addWidget(texte(self._nom(ref), 13, ENCRE if part else ENCRE_DOUCE), rang, col)
            g.addWidget(_Jauge(part), rang, col + 1, Qt.AlignmentFlag.AlignVCenter)
            g.setColumnStretch(col + 1, 1)
        for c in range(1, colonnes):
            g.setColumnMinimumWidth(3 * c - 1, 12)
        # Deux cadres côte à côte : le court reste en haut. Pas d'étirement de
        # rangée : il rendait la grille extensible, et les deux cadres prenaient
        # tout le bas de la page.
        g.setAlignment(Qt.AlignmentFlag.AlignTop)
        return cadre

    def _quetes(self, quetes: tuple[folio_hp4.Quete, ...]) -> QFrame:
        """Les objets à trouver, toutes les quêtes d'une même sorte additionnées."""
        cadre = QFrame()
        cadre.setObjectName("coupe")
        g = QGridLayout(cadre)
        g.setContentsMargins(20, 14, 20, 16)
        # Écarts serrés : les deux colonnes tiennent dans la page d'une fenêtre de 980 px.
        g.setHorizontalSpacing(12)
        g.setVerticalSpacing(8)
        g.addWidget(surtitre(self._nom(folio_hp4.TITRES["quetes"])), 0, 0, 1, 5)
        or_clair = current_theme().accent_light
        moitie = (len(quetes) + 1) // 2
        for k, q in enumerate(quetes):
            rang, col = 1 + k % moitie, 3 * (k // moitie)
            couleur = ENCRE if q.trouves else ENCRE_DOUCE
            g.addWidget(texte(self._nom(q.nom), 13, couleur, retour=True), rang, col)
            g.addWidget(texte(f"{q.trouves} / {q.total}", 13,
                              or_clair if q.trouves == q.total else couleur),
                        rang, col + 1, Qt.AlignmentFlag.AlignRight)
        g.setColumnStretch(0, 1)
        g.setColumnStretch(3, 1)
        g.setColumnMinimumWidth(2, 12)
        return cadre


# ── HP5 ──

class FolioPageHP5(FolioPage):
    """Les trois parties du fichier `HPOOTP` : avancement et points de découverte."""

    def _charger(self) -> None:
        self.releves = [p for chemin in sauvegardes.fichiers(self.game.sauvegardes).values()
                        for p in folio_hp5.releve(chemin)]

    def _chemin(self, partie) -> Path | None:
        return None      # les trois parties de `HPOOTP` partagent un fichier

    def _entree(self, partie) -> tuple[str, datetime | None, str]:
        lieu = tr("{} % terminé").format(partie.pourcentage) if partie.pourcentage is not None else ""
        return tr("Partie {}").format(partie.emplacement), partie.ecrite, lieu

    def _depart(self):
        return max(self.releves, key=lambda p: p.ecrite or datetime.min, default=None)

    def _image(self, partie) -> QImage | None:
        """La vignette du chapitre, celle de l'écran « Continuer aventure »."""
        image = folio_hp5.image_chapitre(self._system, partie.chapitre)
        if image is None:
            return None
        largeur, hauteur, pixels = image
        return QImage(pixels, largeur, hauteur, largeur * 4, QImage.Format.Format_ARGB32).copy()

    def _construire(self, partie) -> QWidget:
        if partie is None:
            return super()._construire(None)

        def contenu(lay: QVBoxLayout) -> None:
            tuiles = []
            if partie.pourcentage is not None:
                tuiles.append(_tuile(f"{partie.pourcentage} %", tr("de l'histoire terminée"),
                                     partie.pourcentage / 100))
            if partie.decouverte is not None:
                tuiles.append(_tuile(
                    f"{partie.decouverte:,} / {folio_hp5.DECOUVERTE_MAX:,}".replace(",", "\u202f"),
                    tr("Points de découverte"), partie.decouverte / folio_hp5.DECOUVERTE_MAX,
                    image_bgra(folio_hp5.image_decouverte(self._system), 36,
                               self.devicePixelRatioF())))
            lay.addLayout(_rangee(*tuiles))
            if partie.compteurs is not None:
                lay.addSpacing(12)
                lay.addWidget(self._informations(partie.compteurs))

        corps, self._zone = _page(self._hote, contenu, largeur_max=_LARGEUR_LECTURE)
        return corps

    @staticmethod
    def _informations(compteurs: tuple[int, ...]) -> QFrame:
        """L'écran « Informations sur le jeu », en deux colonnes."""
        cadre = QFrame()
        cadre.setObjectName("coupe")
        g = QGridLayout(cadre)
        g.setContentsMargins(20, 14, 20, 16)
        g.setHorizontalSpacing(16)
        g.setVerticalSpacing(8)
        g.addWidget(surtitre(tr("Informations sur le jeu")), 0, 0, 1, 5)
        or_clair = current_theme().accent_light
        moitie = (len(compteurs) + 1) // 2
        for k, (c, n) in enumerate(zip(folio_hp5.COMPTEURS, compteurs, strict=True)):
            rang, col = 1 + k % moitie, 3 * (k // moitie)
            valeur = (f"{n * 100 // c.total} %" if c.en_pourcentage else f"{n} / {c.total}")
            g.addWidget(texte(tr(c.libelle), 13, ENCRE if n else ENCRE_DOUCE, retour=True),
                        rang, col)
            g.addWidget(texte(valeur, 13, or_clair if n else ENCRE_DOUCE), rang, col + 1,
                        Qt.AlignmentFlag.AlignRight)
        g.setColumnStretch(0, 1)
        g.setColumnStretch(3, 1)
        g.setColumnMinimumWidth(2, 24)
        return cadre


# ── HP6 ──

# Les sorts comme les livres les nomment, dans la langue du launcher.
_SORTS_HP6 = {"Expelliarmus": "Expelliarmus", "Stupefy": "Stupéfix", "Lumos": "Lumos",
              "Reparo": "Reparo", "Leviosa": "Wingardium Leviosa", "Accio": "Accio",
              "Incendio": "Incendio", "Protego": "Protego", "Petrificus": "Petrificus Totalus",
              "LeviCorpus": "Levicorpus", "Depulso": "Depulso"}


class FolioPageHP6(FolioPage):
    """Écussons, mini-écussons, chapitre, sorts et badges de chaque partie.

    Trois emplacements, un dossier chacun (`HPHBP0` à `HPHBP2`) : le catalogue
    ≤ 0.51 ne lisait que le premier (Firox, Discord, 2026-11-02 : la partie de
    sa copine, pas la sienne)."""

    def _charger(self) -> None:
        self.releves = []
        # Une partie par fichier, mais la partie ne porte pas son chemin.
        self._chemins: dict[int, Path] = {}
        for _rel, chemin in sorted(sauvegardes.fichiers(self.game.sauvegardes).items()):
            partie = folio_hp6.releve(chemin)
            if partie is not None:
                self.releves.append(partie)
                self._chemins[id(partie)] = chemin

    def _chemin(self, partie) -> Path | None:
        return self._chemins.get(id(partie))

    def _entree(self, partie) -> tuple[str, datetime | None, str]:
        lieu = tr("Chapitre {}").format(partie.chapitre) if partie.chapitre else ""
        # Un seul emplacement occupé : pas de numéro, qui laisserait croire à d'autres.
        if len(self.releves) > 1:
            return tr("Partie {}").format(partie.emplacement), partie.ecrite, lieu
        return tr("Partie"), partie.ecrite, lieu

    def _depart(self):
        """La dernière partie jouée, comme le résumé de l'accueil (`folio_hp6.resume`)."""
        return max(self.releves, key=lambda p: p.ecrite or datetime.min, default=None)

    def _construire(self, partie) -> QWidget:
        if partie is None:
            return super()._construire(None)

        def contenu(lay: QVBoxLayout) -> None:
            # Le « 3 / 25 (372) » du menu de pause ; la jauge va du palier
            # atteint au suivant, comme celle du jeu.
            atteints, vers_suivant = folio_hp6.palier(partie.mini_ecussons)
            if atteints < len(folio_hp6.PALIERS):
                detail = trn(partie.mini_ecussons, "{} ramassé, prochain palier à {}",
                             "{} ramassés, prochain palier à {}").format(
                    partie.mini_ecussons, folio_hp6.PALIERS[atteints])
            else:
                detail = trn(partie.mini_ecussons, "{} ramassé", "{} ramassés").format(partie.mini_ecussons)
            dpr = self.devicePixelRatioF()
            tuiles = [
                _tuile(f"{partie.ecussons} / {folio_hp6.ECUSSONS}", tr("Écussons de Poudlard"),
                       partie.ecussons / folio_hp6.ECUSSONS,
                       image_bgra(folio_hp6.image_menu(self._system, "ecussons"), 44, dpr)),
                _tuile(f"{atteints} / {len(folio_hp6.PALIERS)}",
                       tr("Paliers de mini-écussons") + "\n" + detail, vers_suivant,
                       image_bgra(folio_hp6.image_menu(self._system, "mini"), 44, dpr))]
            if partie.badges_total:
                # Le dernier badge remporté, dans l'ordre de l'écran du jeu.
                gagne = next((cle for cle, _, _ in reversed(folio_hp6.BADGES)
                              if cle in partie.acquis), None)
                images = folio_hp6.images_badges(self._system) if gagne else {}
                tuiles.append(_tuile(f"{partie.badges} / {partie.badges_total}", tr("Badges"),
                                     partie.badges / partie.badges_total,
                                     _rond(images.get(gagne), 40, dpr) if gagne else None))
            lay.addLayout(_rangee(*tuiles))
            if partie.sorts:
                lay.addSpacing(26)
                lay.addLayout(en_tete(tr("Sorts appris"),
                                      compte=f"{len(partie.sorts)} / {len(_SORTS_HP6)}"))
                lay.addSpacing(10)
                # Tous les sorts, ceux à venir en pointillés, comme HP1 ; le flux
                # suit la largeur (un rang de quatre laissait Leviosa seul).
                coche = pixmap_icone("coche", 14, QColor(current_theme().accent_light))
                ligne = FlowLayout(spacing=8)
                for sort, nom in _SORTS_HP6.items():
                    ligne.addWidget(_pastille(tr(nom), coche, sort in partie.sorts))
                lay.addLayout(ligne)
            lay.addSpacing(26)
            lay.addWidget(_BadgesEtLieux(self._badges(partie),
                                         self._lieux(folio_hp6.par_lieu(partie.trouves))))

        corps, self._zone = _page(self._hote, contenu)
        return corps

    def _badges(self, partie) -> QWidget | None:
        """Les trente badges en trois séries, comme l'écran « Badges » du jeu,
        avec ses images, ses noms et ses explications ; rien sans le jeu."""
        images = folio_hp6.images_badges(self._system)
        if not images:
            return None
        textes = folio_hp6.textes_badges(self._system, get_language())
        dpr = self.devicePixelRatioF()
        colonne = QWidget()
        transparent(colonne, "colonneBadges")
        lay = QVBoxLayout(colonne)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(surtitre(tr("Badges")))
        for prefixe, serie in folio_hp6.SERIES:
            cles = [cle for cle, _, _ in folio_hp6.BADGES if cle.startswith(prefixe)]
            lay.addSpacing(10)
            gagnes = sum(1 for cle in cles if cle in partie.acquis)
            lay.addWidget(texte(f"{tr(serie)}  ·  {gagnes} / {len(cles)}", 13, ENCRE_DOUCE))
            lay.addSpacing(6)
            ligne = FlowLayout(spacing=6)
            for cle in cles:
                if cle in images:
                    ligne.addWidget(_medaille(images[cle], cle in partie.acquis,
                                              textes.get(cle), dpr))
            lay.addLayout(ligne)
        lay.addStretch()
        return colonne

    @staticmethod
    def _lieux(lieux: list[folio_hp6.Lieu]) -> QFrame:
        """Les écussons lieu par lieu, en deux colonnes : où chercher encore.
        Les lieux à fouiller d'abord, les lieux finis grisés à la fin ; le
        cadre prend la largeur de ses colonnes, sans vide entre nom et compte."""
        cadre = QFrame()
        cadre.setObjectName("coupe")
        cadre.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Maximum)
        g = QGridLayout(cadre)
        g.setContentsMargins(20, 14, 20, 16)
        g.setHorizontalSpacing(16)
        g.setVerticalSpacing(6)
        g.addWidget(surtitre(tr("Écussons par lieu")), 0, 0, 1, 5)
        noms = _lieux_ordonnes(lieux)
        moitie = (len(noms) + 1) // 2
        for k, (nom, lieu) in enumerate(noms):
            rang, col = 1 + k % moitie, 3 * (k // moitie)
            fini = lieu.trouves == lieu.total
            couleur = ENCRE_DISCRETE if fini else ENCRE
            etiquette = texte(nom, 13, couleur, retour=True)
            etiquette.setObjectName("lieuFini" if fini else "lieuAFouiller")
            g.addWidget(etiquette, rang, col)
            g.addWidget(texte(f"{lieu.trouves} / {lieu.total}", 13, couleur),
                        rang, col + 1, Qt.AlignmentFlag.AlignRight)
        g.setColumnMinimumWidth(2, 32)
        return cadre


def _lieux_ordonnes(lieux: list[folio_hp6.Lieu]) -> list[tuple[str, folio_hp6.Lieu]]:
    """Les lieux où il reste à chercher d'abord, les lieux finis ensuite ;
    chaque groupe par ordre alphabétique dans la langue affichée, accents
    ignorés (« Écussons » ne doit pas tomber après « Volière »)."""
    return sorted(((tr(lieu.libelle), lieu) for lieu in lieux),
                  key=lambda paire: (paire[1].trouves == paire[1].total,
                                     unicodedata.normalize("NFKD", paire[0]).casefold()))


class _CoteACote(QWidget):
    """Deux cadres côte à côte (le second deux fois plus large) quand ils y tiennent,
    l'un sous l'autre sinon : les Sorts de HP4 perdaient leur seconde colonne sous
    1 250 px de large, sans moyen de la faire défiler (audit UI, 2026-11-13)."""

    _ECART = 12

    def __init__(self, gauche: QWidget, droite: QWidget) -> None:
        super().__init__()
        transparent(self, "coteACote")
        self._gauche, self._droite = gauche, droite
        self._boite = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self._boite.setContentsMargins(0, 0, 0, 0)
        self._boite.setSpacing(self._ECART)
        self._boite.addWidget(gauche, stretch=1)
        self._boite.addWidget(droite, stretch=2)

    def _seuil(self) -> int:
        return (self._gauche.minimumSizeHint().width() + self._droite.minimumSizeHint().width()
                + self._ECART)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt)
        hauteur = super().minimumSizeHint().height()
        return QSize(max(self._gauche.minimumSizeHint().width(),
                         self._droite.minimumSizeHint().width()), hauteur)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        voulu = (QBoxLayout.Direction.LeftToRight if self.width() >= self._seuil()
                 else QBoxLayout.Direction.TopToBottom)
        if voulu != self._boite.direction():
            self._boite.setDirection(voulu)


class _BadgesEtLieux(QWidget):
    """Les badges de HP6 à gauche, la carte des lieux à droite quand la page
    est large ; l'un sous l'autre sinon. Empilés, les 43 lieux tombaient sous
    la ligne de flottaison à 1920 × 1080, avec 1 000 px vides à droite des
    badges (constat car5, 2026-11-12)."""

    COTE_A_COTE = 1040      # largeur de la page, rail ôté, d'une fenêtre de ~1 400 px
    _HYSTERESE = 24         # la barre de défilement qui paraît ne fait pas basculer

    def __init__(self, badges: QWidget | None, lieux: QFrame) -> None:
        super().__init__()
        transparent(self, "badgesEtLieux")
        self._badges = badges
        self._boite = QBoxLayout(QBoxLayout.Direction.TopToBottom, self)
        self._boite.setContentsMargins(0, 0, 0, 0)
        self._boite.setSpacing(18)
        if badges is not None:
            self._boite.addWidget(badges, stretch=1)
        self._boite.addWidget(lieux, alignment=Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self._noms = [lab for lab in lieux.findChildren(QLabel)
                      if lab.objectName() in {"lieuFini", "lieuAFouiller"}]
        # Ce que prend le cadre hors des deux colonnes de noms : marges,
        # espacements, la gouttière et les deux colonnes de comptes.
        g = lieux.layout()
        marges = g.contentsMargins()
        comptes = [lab.sizeHint().width() for lab in lieux.findChildren(QLabel)
                   if "/" in lab.text() and lab not in self._noms]
        self._hors_noms = (marges.left() + marges.right() + 4 * g.horizontalSpacing()
                           + 32 + 2 * max(comptes, default=0))
        # Les minima des noms suivent la largeur reçue : sans ce plancher
        # explicite, ils deviendraient celui de la page, qui ne pourrait plus
        # rétrécir (barre de défilement horizontale dès qu'on réduit la fenêtre).
        lieux.setMinimumWidth(1)

    def cote_a_cote(self) -> bool:
        return self._boite.direction() == QBoxLayout.Direction.LeftToRight

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        largeur = self.width()
        if self._badges is not None:
            if self.cote_a_cote():
                voulu = largeur >= self.COTE_A_COTE - self._HYSTERESE
            else:
                voulu = largeur >= self.COTE_A_COTE
            if voulu != self.cote_a_cote():
                self._boite.setDirection(QBoxLayout.Direction.LeftToRight if voulu
                                         else QBoxLayout.Direction.TopToBottom)
                self._boite.setSpacing(40 if voulu else 18)
        self._poser_noms(int(largeur * 0.45) if self.cote_a_cote() else largeur)

    def _poser_noms(self, place: int) -> None:
        """Un nom tient sur une ligne tant que la place le permet : la largeur
        que Qt devine d'un libellé à la ligne (~150 px) coupait « Couloir de
        la Salle sur Demande » en deux à 1920 px, 22 rangées sur deux lignes."""
        par_colonne = max(0, (place - self._hors_noms) // 2)
        for lab in self._noms:
            voulu = min(lab.fontMetrics().horizontalAdvance(lab.text()) + 2, par_colonne)
            if lab.minimumWidth() != voulu:
                lab.setMinimumWidth(voulu)


# ── HP7 et HP8 ──

class FolioPageHP7(FolioPage):
    """`auto.sav` des deux Reliques de la Mort : missions annexes, niveau et,
    pour la partie 1, les combats."""

    def _charger(self) -> None:
        self.releves = [p for p in (folio_hp7.releve(c) for c in
                                    sauvegardes.fichiers(self.game.sauvegardes).values())
                        if p is not None]

    def _entree(self, partie) -> tuple[str, datetime | None, str]:
        return tr("Partie"), partie.ecrite, ""

    def _depart(self):
        return max(self.releves, key=lambda p: p.ecrite or datetime.min, default=None)

    def _message_debut(self) -> str:
        # Ni cartes ni points dans HP7 et HP8 (grand audit du 2026-11-02).
        return tr("Partie tout juste commencée : rien à montrer encore.")

    def _construire(self, partie) -> QWidget:
        if partie is None or not partie.lu:
            # Sans table de noms : la page vide de la base, avec SON message.
            return super()._construire(partie)

        def contenu(lay: QVBoxLayout) -> None:
            tuiles = []
            if partie.missions:
                total = len(partie.missions)
                tuiles.append(_tuile(f"{partie.missions_terminees} / {total}",
                                     tr("Missions annexes terminées"),
                                     partie.missions_terminees / total))
            niveau = partie.entier("PlayerLevel")
            if niveau:
                tuiles.append(_tuile(str(niveau), tr("Niveau")))
            if tuiles:
                lay.addLayout(_rangee(*tuiles))
            combats = [(libelle, partie.entier(nom)) for nom, libelle in folio_hp7.COMBATS
                       if partie.entier(nom) is not None]
            if combats:
                lay.addSpacing(12)
                lay.addWidget(self._combats(combats))

        corps, self._zone = _page(self._hote, contenu, largeur_max=_LARGEUR_LECTURE)
        return corps

    @staticmethod
    def _combats(combats: list[tuple[str, int | None]]) -> QFrame:
        cadre = QFrame()
        cadre.setObjectName("coupe")
        g = QGridLayout(cadre)
        g.setContentsMargins(20, 14, 20, 16)
        g.setHorizontalSpacing(16)
        g.setVerticalSpacing(8)
        g.addWidget(surtitre(tr("Combats")), 0, 0, 1, 2)
        or_clair = current_theme().accent_light
        for rang, (libelle, n) in enumerate(combats, 1):
            g.addWidget(texte(tr(libelle), 13, ENCRE if n else ENCRE_DOUCE, retour=True), rang, 0)
            g.addWidget(texte(str(n or 0), 13, or_clair if n else ENCRE_DOUCE), rang, 1,
                        Qt.AlignmentFlag.AlignRight)
        g.setColumnStretch(0, 1)
        return cadre


class FolioPageQWC(FolioPage):
    """La Coupe du Monde de Quidditch : records, les six défis, et l'album des 104 cartes par équipe."""

    _GOUTTIERE = 24    # entre deux équipes nationales, six cartes chacune

    def _charger(self) -> None:
        chemins = sorted(sauvegardes.fichiers(self.game.sauvegardes).values())
        self.releves = [p for n, c in enumerate(chemins, 1) if (p := folio_qwc.releve(c, n)) is not None]
        self._cat = folio_qwc.catalogue(self._system, get_language())
        self._images: dict[tuple[int, int], dict[int, folio_qwc.Image]] = {}

    def _illustration(self, carte: folio_qwc.Carte, reduction: int) -> folio_qwc.Image | None:
        cle = (carte.groupe, reduction)
        if cle not in self._images:
            self._images[cle] = folio_qwc.images(self._system, *cle)
        return self._images[cle].get(carte.rang)

    def _entree(self, partie) -> tuple[str, datetime | None, str]:
        # Un fichier par langue jouée, au titre du jeu dans cette langue.
        nom = tr("Partie") if len(self.releves) == 1 else partie.chemin.name.removeprefix("Harry Potter - ")
        return nom, partie.ecrite, ""

    def _depart(self):
        return max(self.releves, key=lambda p: p.ecrite, default=None)

    def _message_debut(self) -> str:
        return tr("Partie tout juste commencée : rien à montrer encore.")

    def _construire(self, partie) -> QWidget:
        if partie is None or not partie.lu:
            return super()._construire(partie)
        self._cases = []

        def contenu(lay: QVBoxLayout) -> None:
            or_ = accent_qcolor(255)
            lay.addLayout(_rangee(
                _tuile(f"{partie.cartes} / {folio_qwc.CARTES}", tr("Cartes gagnées"),
                       partie.cartes / folio_qwc.CARTES, pixmap_icone("images", 30, or_)),
                _tuile(str(partie.records), tr("Records battus"), None, pixmap_icone("medaille", 30, or_)),
                _tuile(f"{sum(d.temps is not None for d in partie.defis)} / {len(partie.defis)}",
                       tr("Défis terminés"), None, pixmap_icone("chrono", 30, or_))))
            if partie.defis:
                lay.addSpacing(12)
                lay.addWidget(self._defis(partie.defis))
            lay.addSpacing(26)
            if not self._cat.cartes:
                lay.addWidget(texte(tr("Les noms et les images des cartes se lisent dans le jeu "
                                       "installé."), 14, "#c9c7da", retour=True))
                return
            lay.addWidget(texte(tr("Pointillés : pas encore gagnée. Cliquez dessus pour savoir comment l'obtenir."),
                                12, ENCRE_DOUCE, retour=True))
            lay.addSpacing(10)
            self._groupe_cartes = QButtonGroup(self)
            lay.addLayout(self._album(partie))

        if not self._cat.cartes:
            corps, self._zone = _page(self._hote, contenu, largeur_max=_LARGEUR_LECTURE)
            return corps
        corps, self._zone = _page(self._hote, contenu, self._colonne_fiche())
        self._zone.viewport().installEventFilter(self)
        gagnee = next((c for c in self._cases if c.trouvee), self._cases[0])
        gagnee.setChecked(True)
        self._ajuster_cases()
        return corps

    def _album(self, partie: folio_qwc.Partie) -> QGridLayout:
        """Une maison par rangée, puis Poudlard et la Coupe du Monde, puis les équipes nationales deux par deux."""
        grille = QGridLayout()
        grille.setHorizontalSpacing(self._GOUTTIERE)
        grille.setVerticalSpacing(18)
        noms = {folio_qwc.POUDLARD: tr("Poudlard"), folio_qwc.MONDE: tr("Coupe du Monde")}
        places = [(groupe, rang, 0) for rang, groupe in enumerate(folio_qwc.MAISONS_A_L_ECRAN)]
        paires = [folio_qwc.MONDE, folio_qwc.POUDLARD, *range(folio_qwc.POUDLARD + 1, folio_qwc.MONDE)]
        places += [(groupe, len(places) + k // 2, k % 2) for k, groupe in enumerate(paires)]
        for groupe, rang, colonne in places:
            cartes = sorted((c for c in self._cat.cartes if c.groupe == groupe), key=lambda c: c.rang)
            gagnees = sum((c.groupe, c.rang) in partie.possedees for c in cartes)
            bloc = QVBoxLayout()
            bloc.setSpacing(8)
            bloc.addLayout(en_tete(noms.get(groupe) or self._cat.equipes[groupe], None, f"{gagnees} / {len(cartes)}"))
            cases = QGridLayout()
            cases.setSpacing(_ECART_CASES)
            for k, carte in enumerate(cartes):
                gagnee = (carte.groupe, carte.rang) in partie.possedees
                case = _CarteSorcier(carte.numero, carte, gagnee, self._illustration(carte, 4) if gagnee else None)
                case.toggled.connect(lambda oui, n=carte.numero: oui and self._montrer_carte(n))
                self._groupe_cartes.addButton(case)
                cases.addWidget(case, 0, k)
                self._cases.append(case)
            cases.setColumnStretch(len(cartes), 1)
            bloc.addLayout(cases)
            bloc.addStretch()
            grille.addLayout(bloc, rang, colonne, 1, 2 if groupe in folio_qwc.MAISONS else 1)
        grille.setColumnStretch(0, 1)
        grille.setColumnStretch(1, 1)
        return grille

    def _ajuster_cases(self) -> None:
        """Une rangée pleine partout : dix cartes pour une maison, deux fois six pour les autres."""
        marges = self._zone.widget().layout().contentsMargins()
        dispo = self._zone.viewport().width() - marges.left() - marges.right()
        maison = (dispo - 9 * _ECART_CASES) // 10
        paire = (dispo - self._GOUTTIERE - 10 * _ECART_CASES) // 12
        for case in self._cases:
            voulu = maison if self._cat.cartes[case.numero - 1].groupe in folio_qwc.MAISONS else paire
            cote = max(20, min(self._case_max, voulu))
            if case.width() != cote:
                case.setFixedSize(cote, cote)

    def _montrer_carte(self, numero: int) -> None:
        carte = self._cat.cartes[numero - 1]
        gagnee = self.releve is not None and (carte.groupe, carte.rang) in self.releve.possedees
        # Une carte pas gagnée ne montre pas son image ; le jeu, lui, dit comment l'obtenir.
        image = self._illustration(carte, 1) if gagnee else None
        self._fiche_image.setVisible(image is not None)
        if image is not None:
            cote = min(_IMAGE_FICHE, self._fiche.width() - 2 * _MARGE_FICHE - 1)   # 1 : le liseré
            self._fiche_image.setFixedHeight(cote)
            pix = image_bgra(image, cote, self.devicePixelRatioF())
            if pix is not None:
                self._fiche_image.setPixmap(pix)
        self._fiche_nom.setText(carte.nom)
        self._fiche_dates.setText(tr("Gagnée") if gagnee else tr("Pas encore gagnée"))
        self._fiche_texte.setText(carte.comment)
        self.carte_montree = numero

    @staticmethod
    def _defis(defis: tuple[folio_qwc.Defi, ...]) -> QFrame:
        """Votre temps et les trois records à battre (une carte chacun), en or une fois battus."""
        noms = (tr("Passes"), tr("Tacles et tirs"), tr("Attrapeur"), tr("Batteurs et Cognards"),
                tr("Mouvements spéciaux"), tr("Combos"))
        cadre = QFrame()
        cadre.setObjectName("coupe")
        g = QGridLayout(cadre)
        g.setContentsMargins(20, 14, 20, 16)
        g.setHorizontalSpacing(16)
        g.setVerticalSpacing(8)
        g.addWidget(surtitre(tr("Défis des maisons")), 0, 0, 1, 5)
        droite = Qt.AlignmentFlag.AlignRight
        for colonne, nom in enumerate((tr("Votre temps"), tr("Record équipe"), tr("Record maison"),
                                       tr("Record école")), 1):
            entete = texte(nom, 13, ENCRE_DOUCE, retour=True)
            entete.setAlignment(droite)
            g.addWidget(entete, 1, colonne)
        or_clair = current_theme().accent_light
        for rang, defi in enumerate(defis, 2):
            fait = defi.temps is not None
            nom = noms[defi.numero - 1] if defi.numero <= len(noms) else tr("Défi {}").format(defi.numero)
            g.addWidget(texte(nom, 14, ENCRE if fait else ENCRE_DOUCE, retour=True), rang, 0)
            g.addWidget(texte(folio_qwc.chrono(defi.temps) if fait else "–", 13,
                              ENCRE if fait else ENCRE_DOUCE), rang, 1, droite)
            for colonne, temps in enumerate(reversed(defi.a_battre), 2):
                battu = fait and defi.temps < temps
                g.addWidget(texte(folio_qwc.chrono(temps), 13, or_clair if battu else ENCRE_DOUCE),
                            rang, colonne, droite)
        g.setColumnStretch(0, 1)
        return cadre
