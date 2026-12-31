"""Un modèle 3D du jeu qu'on fait tourner à la souris, comme les skins sur NameMC.

Le modèle vient de la copie du joueur (`maillages_ue1`), en pose de référence.

Les personnages sont modélisés bras en croix : les os des bras sont tournés
vers le bas (`maillages_ue1.bras_baisses`) et les points recalculés à chaque
image, ce qui donne aussi la respiration.

Deux rendus. Par la carte graphique (`modele_3d_gpu`, 7 à 11 ms par image)
quand OpenGL s'ouvre ; sinon par QPainter, sur le processeur (plateforme
`offscreen` des tests, machine sans pilote, toute erreur de dessin) : chaque
face est un triangle rempli par sa texture (une brosse dont la transformation
envoie les UV sur le triangle à l'écran), du plus loin au plus proche, avec un
ombrage plat, 22 à 66 ms par image.

Glisser : tourner. Molette : zoom. Double-clic : vue de face. Lâché, le modèle
garde un peu d'élan ; au repos il tourne lentement et respire. Le minuteur ne
vit que si le widget est visible. Le premier de ces gestes émet `manipule`
(une seule fois) : la scène efface alors sa phrase d'aide.

Le décor : un halo d'or très doux derrière le modèle et un disque de sol clair sous
ses pieds, deux dégradés peints SOUS le modèle. Le halo ne vit que dans le widget
(les vignettes gardent le disque) et ne dépend que de la taille : peint une fois
dans une pixmap.

Les mouvements du jeu (`maillages_ue1.Animation`) se rejouent en boucle par
`animer(nom)` ; les bras baissés et la respiration ne valent que pour la pose
de référence.
"""

import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PyQt6.QtCore import QPointF, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QGuiApplication,
    QBrush,
    QColor,
    QImage,
    QMouseEvent,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
    QShowEvent,
    QHideEvent,
    QTransform,
    QWheelEvent,
)
from PyQt6.QtWidgets import QWidget

from src.core import effets, maillages_ue1
from src.core.maillages_ue1 import Animation, Maillage, Mouvement
from src.ui.theme import accent_qcolor

if TYPE_CHECKING:
    from src.ui.modele_3d_gpu import RenduGPU

log = logging.getLogger(__name__)

LACET_DEPART = 20.0      # degrés : trois quarts, le relief se voit tout de suite
# Le mouvement montré d'abord : une attente qui boucle bien, par ordre de préférence.
_REPOS = ("breath", "idle", "stand", "fidget", "look", "wait", "hover", "fly", "walk")
TANGAGE_MAX = 35.0       # degrés, vers le haut comme vers le bas
_ZOOM = (0.6, 2.5)
_ECART_REPOS = 0.3       # en tailles du modèle : au-delà, ses mouvements se recentrent
_MARGE_CADRE = 1.04      # le cadre du modèle, un rien plus grand que lui : un geste ample n'en sort pas
_PAS_DU_CADRE = 32       # pixels : le cadre grandit par paliers, sans refaire son image à chaque cran de zoom
_INTERVALLE = 16          # ms entre deux images (60 par seconde) ; le double au repos
_ROTATION_REPOS = 0.35   # degrés par image à 60 images/s quand personne ne touche au modèle
_ATTENTE_REPOS = 120     # images (~2 s) après un geste avant de reprendre la rotation
_FREIN = 0.92            # part de l'élan gardée à chaque image
_DISTANCE = 3.2          # distance de la caméra, en hauteurs du modèle
_BRAS = 74.0             # degrés sous l'horizontale pour un modèle posé en croix
_LUMIERE = (0.55, -0.35, 0.75)   # vers la lumière : devant, à gauche, en haut


def _norme(v: tuple[float, float, float]) -> tuple[float, float, float]:
    n = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]) or 1.0
    return v[0] / n, v[1] / n, v[2] / n


_L = _norme(_LUMIERE)

# Le décor : assez pour poser le modèle, jamais une tache.
_HALO = 46               # alpha de l'or au cœur du halo
_SOL_CENTRE = 42         # alpha du blanc au centre du disque de sol
_SOL_MILIEU = 22         # alpha de l'or à mi-rayon du disque


@dataclass(frozen=True)
class Camera:
    """Le placement du modèle à l'écran : lacet et tangage (cosinus, sinus),
    centre et échelle du modèle, souffle, distance, focale et centre de l'écran
    en pixels logiques. Le rendu QPainter projette avec, le rendu GPU le passe
    tel quel à son shader."""
    cl: float
    sl: float
    ct: float
    st: float
    centre: tuple[float, float, float]
    k: float
    souffle: float
    distance: float
    focale: float
    ox: float
    oy: float


def transformation_affine(source: tuple[QPointF, QPointF, QPointF],
                          cible: tuple[QPointF, QPointF, QPointF]) -> QTransform | None:
    """La transformation qui envoie le triangle `source` sur `cible` ; None si
    `source` est plat (deux UV confondus)."""
    s0, s1, s2 = source
    d0, d1, d2 = cible
    e1x, e1y, e2x, e2y = s1.x() - s0.x(), s1.y() - s0.y(), s2.x() - s0.x(), s2.y() - s0.y()
    f1x, f1y, f2x, f2y = d1.x() - d0.x(), d1.y() - d0.y(), d2.x() - d0.x(), d2.y() - d0.y()
    det = e1x * e2y - e2x * e1y
    if abs(det) < 1e-9:
        return None
    a11 = (f1x * e2y - f2x * e1y) / det
    a12 = (f2x * e1x - f1x * e2x) / det
    a21 = (f1y * e2y - f2y * e1y) / det
    a22 = (f2y * e1x - f1y * e2x) / det
    dx = d0.x() - a11 * s0.x() - a12 * s0.y()
    dy = d0.y() - a21 * s0.x() - a22 * s0.y()
    return QTransform(a11, a21, a12, a22, dx, dy)


def mouvement_de_repos(animation: Animation) -> str | None:
    """Le mouvement à montrer d'abord : une attente (« breath », « Idle »…),
    sinon le premier qui dure plus d'une image, sinon le premier ; None sans
    mouvement."""
    noms = [m.nom for m in animation.mouvements]
    if not noms:
        return None
    for prefixe in _REPOS:
        for nom in noms:
            if nom.lower().startswith(prefixe):
                return nom
    return next((m.nom for m in animation.mouvements if m.images > 1), noms[0])


def _application_active() -> bool:
    return QGuiApplication.applicationState() == Qt.ApplicationState.ApplicationActive


class Visionneuse:
    """Le tronc commun des deux rendus : le modèle posé, la caméra, l'élan, la
    souris, le minuteur. À placer AVANT la classe Qt (`Modele3D(Visionneuse,
    QWidget)`) : ses gestionnaires d'événements passent devant ceux de Qt."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)  # type: ignore[call-arg]   # la classe Qt qui suit dans le MRO
        self._modele: Maillage | None = None
        self._pix: dict[str, QPixmap] = {}
        self._images: dict[str, QImage] = {}
        self._centre = (0.0, 0.0, 0.0)
        self._ecart: tuple[float, float, float] | None = None   # voir `_ecart_du_repos`
        self._taille = 1.0
        self._bas = -0.5        # le bas du modèle sous son centre, en tailles
        self.lacet, self.tangage, self.zoom = LACET_DEPART, 8.0, 1.0
        self._elan = (0.0, 0.0)
        self._repos = 0
        self._phase = 0.0
        self._prise: QPointF | None = None
        self._bras = False
        self._face: maillages_ue1.Quat | None = None
        self._animation: Animation | None = None
        self._mouvement: Mouvement | None = None
        self._depart = 0.0              # `time.monotonic()` au lancement du mouvement
        self._minuteur = QTimer(self)
        self._minuteur.setInterval(_INTERVALLE)
        # PRÉCIS : le minuteur grossier de Windows tombe sur sa grille de
        # 15,6 ms, et une image sur deux arrivait 31 ms après la précédente.
        self._minuteur.setTimerType(Qt.TimerType.PreciseTimer)
        self._minuteur.timeout.connect(self._avancer)
        # Le launcher passé derrière une autre fenêtre : plus rien ne tourne. Sans
        # cela, la rotation au repos occupait un cœur entier (98 % mesurés).
        app = QGuiApplication.instance()
        if isinstance(app, QGuiApplication):
            app.applicationStateChanged.connect(self._sur_etat_application)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    @property
    def modele(self) -> Maillage | None:
        return self._modele

    def poser(self, modele: Maillage | None, textures: dict[str, QImage] | None = None,
              animation: Animation | None = None) -> None:
        self._modele = modele
        # Les pixmaps du rendu QPainter se font à son premier besoin : avec la
        # carte graphique, une copie de chaque texture ne servait à rien.
        self._images = dict(textures or {})
        self._pix = {}
        self._bras = modele is not None and bool(maillages_ue1.bras_baisses(modele))
        self._face = maillages_ue1.face(modele) if modele is not None else None
        self._animation = animation if modele is not None else None
        self._mouvement = None
        self._ecart = None
        points = self.points_du_moment()
        if points:
            # Cadré sur la pose montrée, pas sur la croix : sinon les bras tendus
            # rapetissent le personnage.
            bornes = [(min(p[k] for p in points), max(p[k] for p in points)) for k in range(3)]
            sol = bornes[2][0]
            if modele is not None and modele.cadre is not None:
                bornes = list(zip(*modele.cadre, strict=True))
            self._centre = ((bornes[0][0] + bornes[0][1]) / 2, (bornes[1][0] + bornes[1][1]) / 2,
                            (bornes[2][0] + bornes[2][1]) / 2)
            self._taille = max(b - a for a, b in bornes) or 1.0
            # Le sol va sous les pieds : à −0,5 seulement si la hauteur est la plus
            # grande dimension (une araignée, plus longue que haute, l'aurait vu flotter).
            self._bas = (sol - self._centre[2]) / self._taille
        self.vue_de_face()
        self._mettre_en_route()

    def vue_de_face(self) -> None:
        """De trois quarts, un peu d'en haut, comme NameMC au chargement."""
        self.lacet, self.tangage, self.zoom = LACET_DEPART, 8.0, 1.0
        self._elan = (0.0, 0.0)
        self._repos = 0
        self.update()

    # --- Mouvements du jeu ---------------------------------------------------------

    def mouvements(self) -> list[str]:
        """Les mouvements que le modèle posé sait jouer, dans l'ordre du jeu."""
        return [m.nom for m in self._animation.mouvements] if self._animation is not None else []

    @property
    def mouvement(self) -> str | None:
        """Le mouvement en cours, None quand le modèle est en pose de référence."""
        return self._mouvement.nom if self._mouvement is not None else None

    def animer(self, nom: str | None) -> bool:
        """Rejoue `nom` en boucle depuis son début ; None rend la pose de
        référence. Faux si le modèle ne connaît pas ce mouvement."""
        if nom is None:
            self._mouvement = None
            self.update()
            return True
        if self._animation is None:
            return False
        mouvement = next((m for m in self._animation.mouvements if m.nom == nom), None)
        if mouvement is None:
            return False
        self._mouvement = mouvement
        self._depart = time.monotonic()
        self._repos = 0
        self._mettre_en_route()
        self.update()
        return True

    def _ecart_du_repos(self) -> tuple[float, float, float]:
        """De combien le jeu place ses mouvements à côté de la pose de référence : l'hippogriffe de HP3 vole
        près d'une demi-hauteur trop haut, Touffu (HP1) sort de l'image de côté. Mesuré sur le mouvement de
        repos, une fois par modèle ; un petit écart, lui, appartient au mouvement."""
        if self._ecart is None:
            self._ecart = (0.0, 0.0, 0.0)
            modele, animation, mouvement = self._modele, self._animation, self._mouvement
            nom = mouvement_de_repos(animation) if animation is not None else None
            if modele is not None and animation is not None and modele.points:
                repos = next(m for m in animation.mouvements if m.nom == nom)
                self._mouvement = None      # la pose montrée : tournée de face, bras baissés
                montree = self.points_du_moment()
                self._mouvement = mouvement
                # À la fin du mouvement : le Bundimun de HP3 commence le sien sous terre.
                posee = maillages_ue1.pose(modele, repos, 0.99 * repos.duree)
                (x, y, z), (rx, ry, rz) = (zip(*p, strict=True) for p in (posee, montree))
                # De côté, le milieu des points (une pièce au loin déplacerait les bornes) ; en hauteur, les pieds.
                ecart = (sum(x) - sum(rx)) / len(x), (sum(y) - sum(ry)) / len(y), min(z) - min(rz)
                if max(abs(e) for e in ecart) > _ECART_REPOS * self._taille:
                    self._ecart = ecart
        return self._ecart

    def centre(self) -> tuple[float, float, float]:
        """Le point du modèle au milieu de l'image."""
        if self._mouvement is None:
            return self._centre
        (x, y, z), (dx, dy, dz) = self._centre, self._ecart_du_repos()
        return x + dx, y + dy, z + dz

    def instant(self) -> float:
        """Secondes écoulées depuis le lancement du mouvement."""
        return time.monotonic() - self._depart

    # --- Animation -------------------------------------------------------------

    def _mettre_en_route(self) -> None:
        if self._modele is not None and self.isVisible() and _application_active():
            self._minuteur.start()
        else:
            self._minuteur.stop()

    def _sur_etat_application(self, _etat: Qt.ApplicationState) -> None:
        self._mettre_en_route()

    def showEvent(self, event: QShowEvent | None) -> None:
        super().showEvent(event)
        self._mettre_en_route()

    def hideEvent(self, event: QHideEvent | None) -> None:
        super().hideEvent(event)
        self._minuteur.stop()

    def _avancer(self) -> None:
        # Au repos (personne ne touche, aucun mouvement du jeu), la rotation lente
        # passe à 30 images/s, à la même vitesse : à 60, elle prenait la moitié d'un
        # cœur. Un geste ou un mouvement rend les 60.
        repos = (self._prise is None and self._mouvement is None and self._repos >= _ATTENTE_REPOS
                 and abs(self._elan[0]) <= 0.05 and abs(self._elan[1]) <= 0.05)
        pas = 2 if repos else 1
        intervalle = _INTERVALLE * pas
        if self._minuteur.interval() != intervalle:
            self._minuteur.setInterval(intervalle)
        self._phase += 0.035 * pas
        if self._prise is None:
            dl, dt = self._elan
            if abs(dl) > 0.05 or abs(dt) > 0.05:
                self.tourner(dl, dt)
                self._elan = (dl * _FREIN, dt * _FREIN)
            elif self._repos >= _ATTENTE_REPOS:
                if not effets.animes() and self._mouvement is None:
                    self._minuteur.stop()   # effets coupés : immobile au repos, repart au prochain geste
                    return
                self.lacet = (self.lacet + _ROTATION_REPOS * pas) % 360
            else:
                self._repos += 1
        self._redessiner()

    def _redessiner(self) -> None:
        """Une image de plus ; `Modele3D` ne repeint que ce qui bouge."""
        self.update()

    def tourner(self, d_lacet: float, d_tangage: float) -> None:
        self.lacet = (self.lacet + d_lacet) % 360
        self.tangage = max(-TANGAGE_MAX, min(TANGAGE_MAX, self.tangage + d_tangage))

    # --- Souris ------------------------------------------------------------------

    def mousePressEvent(self, event: QMouseEvent | None) -> None:
        if event is not None and event.button() == Qt.MouseButton.LeftButton:
            self._prise = event.position()
            self._elan = (0.0, 0.0)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def _sur_geste(self) -> None:
        """Un geste de l'utilisateur (tourner, zoomer, revenir de face) ;
        `Modele3D` en fait son signal `manipule`."""

    def mouseMoveEvent(self, event: QMouseEvent | None) -> None:
        if event is None or self._prise is None:
            return
        pos = event.position()
        d = pos - self._prise
        self._prise = pos
        self._elan = (d.x() * 0.5, d.y() * 0.3)
        self.tourner(*self._elan)
        self._repos = 0
        self._sur_geste()
        self._redessiner()

    def mouseReleaseEvent(self, event: QMouseEvent | None) -> None:
        self._prise = None
        self._repos = 0
        self._mettre_en_route()   # l'élan du lâcher, même si le repos avait arrêté le minuteur
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mouseDoubleClickEvent(self, event: QMouseEvent | None) -> None:
        self.vue_de_face()
        self._sur_geste()

    def wheelEvent(self, event: QWheelEvent | None) -> None:
        if event is None:
            return
        pas = event.angleDelta().y() / 120
        self.zoom = max(_ZOOM[0], min(_ZOOM[1], self.zoom * (1.1 ** pas)))
        self._repos = 0
        self._sur_geste()
        self.update()

    # --- Rendu -------------------------------------------------------------------

    def points_du_moment(self) -> tuple[tuple[float, float, float], ...]:
        """Les points posés : bras baissés s'il était en croix, et un léger
        balancement des bras au rythme de la respiration."""
        m = self._modele
        if m is None:
            return ()
        if self._mouvement is not None:
            # La clé de la racine porte déjà l'orientation du personnage : la
            # correction `face` (déduite du squelette de référence) s'y
            # ajouterait et montrerait Rogue, Malefoy ou le troll de profil.
            return maillages_ue1.pose(m, self._mouvement, self.instant())
        if self._bras:
            retouches = maillages_ue1.bras_baisses(m, _BRAS + 2.5 * math.sin(self._phase))
            return maillages_ue1.poser(m, retouches, self._face)
        if self._face is not None:
            return maillages_ue1.tourner_points(self._face, m.points)
        return m.points

    def camera(self) -> Camera:
        """Ce qui place le modèle à l'écran, commun aux deux rendus."""
        # 0,82 de la hauteur : dans la grande visionneuse (plus large que haute),
        # les pieds du gnome touchaient le bord.
        return Camera(
            cl=math.cos(math.radians(self.lacet)), sl=math.sin(math.radians(self.lacet)),
            ct=math.cos(math.radians(self.tangage)), st=math.sin(math.radians(self.tangage)),
            centre=self.centre(), k=1.0 / self._taille,
            # Respiration : le modèle monte et descend d'un rien.
            souffle=0.008 * math.sin(self._phase), distance=_DISTANCE,
            focale=min(self.width(), self.height() * 0.82) * _DISTANCE * 0.95 * self.zoom,
            ox=self.width() / 2, oy=self.height() * 0.52)

    def projeter(self) -> list[tuple[float, float, float]]:
        """Chaque point : (x écran, y écran, profondeur vers la caméra)."""
        m = self._modele
        if m is None:
            return []
        c = self.camera()
        cl, sl, ct, st = c.cl, c.sl, c.ct, c.st
        cx, cy, cz = c.centre
        k, souffle, distance, focale, ox, oy = c.k, c.souffle, c.distance, c.focale, c.ox, c.oy
        sortie = []
        for x, y, z in self.points_du_moment():
            x, y, z = (x - cx) * k, (y - cy) * k, (z - cz) * k + souffle
            # Unreal : X devant le modèle, Y à sa gauche vu de face, Z en haut.
            xa, ya = x * cl - y * sl, x * sl + y * cl
            za, xb = z * ct + xa * st, xa * ct - z * st
            s = focale / (distance - xb)
            sortie.append((ox + ya * s, oy - za * s, xb))
        return sortie

    def rendu(self, taille: QSize, dpr: float) -> QImage:
        """Une image du modèle sur fond transparent (les vignettes des fiches)."""
        self.resize(taille)
        image = QImage(round(taille.width() * dpr), round(taille.height() * dpr),
                       QImage.Format.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(dpr)
        image.fill(Qt.GlobalColor.transparent)
        if self._modele is not None:
            p = QPainter(image)
            self.sol(p)
            self._dessiner(p)
            p.end()
        return image

    def _dessiner(self, p: QPainter) -> None:
        """Le modèle sur `p` : QPainter ici, la carte graphique dans `Modele3D`."""
        self._peindre(p)

    def _peindre(self, p: QPainter) -> None:
        m = self._modele
        if m is None:
            return
        ecran = self.projeter()
        faces = []
        for f in m.faces:
            a, b, c = (ecran[i] for i in f.sommets)
            aire = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])
            mat = m.materiaux[f.materiau]
            dos = aire <= 0
            if dos and not mat.drapeaux & maillages_ue1.PF_DEUX_FACES:
                continue
            # L'envers d'une face à deux côtés (l'intérieur d'une robe) passe
            # avant tout l'endroit : jamais par-dessus le tissu qui le cache.
            faces.append((not dos, (a[2] + b[2] + c[2]) / 3, f, a, b, c))
        faces.sort(key=lambda t: (t[0], t[1]))
        p.setPen(Qt.PenStyle.NoPen)
        for _, _, f, a, b, c in faces:
            mat = m.materiaux[f.materiau]
            poly = QPolygonF([QPointF(a[0], a[1]), QPointF(b[0], b[1]), QPointF(c[0], c[1])])
            brosse = self._brosse(mat.texture, f.uv, poly)
            translucide = bool(mat.drapeaux & maillages_ue1.PF_TRANSLUCIDE)
            p.setOpacity(0.55 if translucide else 1.0)
            # Un trait de la même brosse bouche les fentes entre deux faces.
            p.setPen(QPen(brosse, 0.9))
            p.setBrush(brosse)
            p.drawPolygon(poly)
            # Pas d'ombre sur un matériau masqué : posée sur tout le triangle,
            # elle grisait ses parties transparentes (les mèches de HP3).
            ombre = 0 if mat.drapeaux & maillages_ue1.PF_MASQUE else self._ombre(a, b, c)
            if ombre > 0:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(0, 0, 0, ombre))
                p.drawPolygon(poly)

    def _brosse(self, texture: str, uv: tuple[maillages_ue1.UV, maillages_ue1.UV, maillages_ue1.UV],
                poly: QPolygonF) -> QBrush:
        pix = self._pix.get(texture)
        if pix is None and texture in self._images:
            pix = self._pix[texture] = QPixmap.fromImage(self._images[texture])
        if pix is None:
            return QBrush(QColor(150, 140, 125))
        w, h = pix.width(), pix.height()
        (u0, v0), (u1, v1), (u2, v2) = uv
        source = (QPointF(u0 * w, v0 * h), QPointF(u1 * w, v1 * h), QPointF(u2 * w, v2 * h))
        t = transformation_affine(source, (poly[0], poly[1], poly[2]))
        if t is None:
            image = pix.toImage()
            u, v = uv[0]
            return QBrush(image.pixelColor(min(w - 1, int(u * w)), min(h - 1, int(v * h))))
        brosse = QBrush(pix)
        brosse.setTransform(t)
        return brosse

    @staticmethod
    def _ombre(a: tuple[float, float, float], b: tuple[float, float, float],
               c: tuple[float, float, float]) -> int:
        """L'assombrissement d'une face (0 à 255) selon son angle à la lumière,
        sa normale prise sur le triangle à l'écran (x, -y, profondeur)."""
        u = (b[0] - a[0], a[1] - b[1], b[2] - a[2])
        v = (c[0] - a[0], a[1] - c[1], c[2] - a[2])
        n = _norme((u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]))
        # Vers la caméra = profondeur ; lumière : (droite écran, haut, vers la caméra).
        eclairage = abs(n[0] * _L[1] * -1 + n[1] * _L[2] + n[2] * _L[0])
        return int(150 * (1 - min(1.0, 0.35 + 0.75 * eclairage)))

    def place_du_sol(self) -> tuple[float, float, float]:
        """Centre (x, y) et rayon du disque de sol, en pixels logiques : le
        point sous le centre du modèle, à la hauteur de ses pieds (`_bas`),
        projeté comme `projeter` (tangage et zoom compris)."""
        c = self.camera()
        za, xb = self._bas * c.ct, -self._bas * c.st
        echelle = c.focale / c.distance
        return c.ox, c.oy - za * c.focale / (c.distance - xb), 0.34 * echelle

    def sol(self, p: QPainter) -> None:
        """Le disque de sol sous les pieds : une lueur claire aplatie en
        ellipse, centrée sous le bas du modèle et qui suit le zoom. Pas une ombre
        noire : elle ne se voit pas sur le fond bleu nuit."""
        cx, cy, r = self.place_du_sol()
        g = QRadialGradient(QPointF(cx, cy), r)
        g.setColorAt(0, QColor(255, 255, 255, _SOL_CENTRE))
        g.setColorAt(0.45, accent_qcolor(_SOL_MILIEU))
        g.setColorAt(1, accent_qcolor(0))
        p.save()
        p.translate(cx, cy)
        p.scale(1.0, 0.22)
        p.translate(-cx, -cy)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.drawEllipse(QPointF(cx, cy), r, r)
        p.restore()


def preparer_la_carte() -> list[Callable[[], None]]:
    """De quoi montrer la première fiche sans attendre (`prechauffe`) : le pilote chargé sur un fil, puis,
    plus tard, le contexte ouvert. Vide sans le module OpenGL de Qt."""
    try:
        from src.ui import modele_3d_gpu
    except ImportError:
        return []
    return [modele_3d_gpu.reveiller, modele_3d_gpu.preparer_le_contexte]


class Modele3D(Visionneuse, QWidget):
    """La visionneuse : dessinée par la carte graphique (`modele_3d_gpu`)
    quand OpenGL s'ouvre, sinon par QPainter sur le processeur (plateforme
    `offscreen` des tests, machine sans pilote, toute erreur de dessin). Les
    vignettes des fiches (`rendu`) passent par le même `_dessiner`."""

    manipule = pyqtSignal()     # le premier geste de l'utilisateur, une seule fois

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._manipule = False
        self._halo: QPixmap | None = None
        self._halo_cle: tuple[int, int, float, int] | None = None
        self._gpu: RenduGPU | None = None
        self._gpu_essaye = False
        self._textures_gpu: dict[str, QImage] = {}
        self._rayon = 0.0               # du centre au point le plus loin, dans le repère du modèle
        self._mesures: object = None    # les points mesurés en dernier
        self._zone = QRect()            # ce que la dernière image occupait

    def poser(self, modele: Maillage | None, textures: dict[str, QImage] | None = None,
              animation: Animation | None = None) -> None:
        self._textures_gpu = dict(textures or {})
        if self._gpu is not None:
            self._gpu.poser(modele, self._textures_gpu)
        self._rayon, self._mesures = 0.0, None
        super().poser(modele, textures, animation)

    # --- Ce que le modèle occupe ------------------------------------------------------

    def _mesurer(self, points: tuple[maillages_ue1.Point, ...]) -> bool:
        """Le rayon autour du centre ; il ne fait que grandir pour un modèle. Vrai s'il a grandi."""
        if points is self._mesures or not points:
            return False
        self._mesures = points
        ecarts = (max(max(axe) - c, c - min(axe)) for axe, c in zip(zip(*points, strict=True), self.centre(), strict=True))
        rayon = math.hypot(*ecarts)
        if rayon <= self._rayon:
            return False
        self._rayon = rayon * _MARGE_CADRE
        return True

    def cadre(self, dpr: float) -> QRect:
        """Le carré de l'écran où tient le modèle, en pixels PHYSIQUES, dans le widget. L'image de la
        carte graphique se relit à chaque pas : sur toute la page, l'essentiel était du vide."""
        entier = QRect(0, 0, max(1, round(self.width() * dpr)), max(1, round(self.height() * dpr)))
        c = self.camera()
        rayon = self._rayon * c.k + abs(c.souffle)
        if not 0 < rayon < c.distance * 0.9:
            return entier
        # Une sphère vue de près déborde un peu de son rayon : sa tangente.
        demi = c.focale * rayon / math.sqrt(c.distance ** 2 - rayon ** 2) * dpr
        demi = math.ceil((demi + 2) / _PAS_DU_CADRE) * _PAS_DU_CADRE
        return QRect(round(c.ox * dpr) - demi, round(c.oy * dpr) - demi, 2 * demi, 2 * demi).intersected(entier)

    def _redessiner(self) -> None:
        if self._gpu is None or not self._rayon:
            self.update()
            return
        dpr = self.devicePixelRatioF()
        r = self.cadre(dpr)
        x, y, rayon = self.place_du_sol()
        sol = QRectF(x - rayon, y - 0.22 * rayon, 2 * rayon, 0.44 * rayon)
        zone = QRectF(r.x() / dpr, r.y() / dpr, r.width() / dpr, r.height() / dpr).united(sol)
        zone_entiere = zone.toAlignedRect().adjusted(-1, -1, 1, 1)
        self.update(zone_entiere.united(self._zone))
        self._zone = zone_entiere

    def _rendu_gpu(self) -> RenduGPU | None:
        if not self._gpu_essaye:
            self._gpu_essaye = True
            try:
                from src.ui.modele_3d_gpu import RenduGPU
                self._gpu = RenduGPU.creer()
            except ImportError:
                self._gpu = None
            if self._gpu is not None:
                self._gpu.poser(self._modele, self._textures_gpu)
                self.destroyed.connect(self._gpu.liberer)
        return self._gpu

    def rendu_par_la_carte(self) -> bool:
        """Les vignettes (`rendu`) sortent-elles de la carte graphique ? Sinon, QPainter : des
        centaines de millisecondes pour un modèle de HP5-HP6."""
        return self._rendu_gpu() is not None

    def _sur_geste(self) -> None:
        if not self._manipule:
            self._manipule = True
            self.manipule.emit()

    def paintEvent(self, event: object) -> None:
        if self._modele is None:
            return
        # Du plus loin au plus proche (règle 22) : halo, sol, modèle.
        p = QPainter(self)
        self.halo(p)
        self.sol(p)
        self._dessiner(p)
        p.end()

    def halo(self, p: QPainter) -> None:
        """La lueur d'or derrière le modèle, centrée sur lui. Elle ne dépend
        que de la taille du widget : peinte une fois dans une pixmap, posée
        telle quelle à chaque image (aucun dégradé recalculé à 60 images/s)."""
        dpr = self.devicePixelRatioF()
        cle = (self.width(), self.height(), dpr, accent_qcolor().rgb())
        if self._halo is None or self._halo_cle != cle:
            self._halo_cle = cle
            self._halo = self._peindre_halo(dpr)
        p.drawPixmap(QPointF(0, 0), self._halo)

    def _peindre_halo(self, dpr: float) -> QPixmap:
        w, h = self.width(), self.height()
        pix = QPixmap(max(1, round(w * dpr)), max(1, round(h * dpr)))
        pix.setDevicePixelRatio(dpr)
        pix.fill(Qt.GlobalColor.transparent)
        centre = QPointF(w / 2, h * 0.47)
        r = min(w, h * 0.82) * 0.55
        g = QRadialGradient(centre, r)
        g.setColorAt(0, accent_qcolor(_HALO))
        g.setColorAt(0.5, accent_qcolor(_HALO // 3))
        g.setColorAt(1, accent_qcolor(0))
        q = QPainter(pix)
        q.setPen(Qt.PenStyle.NoPen)
        q.setBrush(g)
        q.drawEllipse(centre, r, r)
        q.end()
        return pix

    def _dessiner(self, p: QPainter) -> None:
        """Le widget comme les vignettes (`rendu`) : un modèle de HP6 compte
        jusqu'à 11 000 faces, soit des centaines de millisecondes par QPainter."""
        image, place = None, QPointF(0, 0)
        if (gpu := self._rendu_gpu()) is not None:
            try:
                dpr = p.device().devicePixelRatioF() if p.device() is not None else 1.0
                points = self.points_du_moment()
                if self._mesurer(points):
                    self.update()       # plus grand que ce qui vient d'être annoncé à repeindre
                cadre = self.cadre(dpr)
                place = QPointF(cadre.x() / dpr, cadre.y() / dpr)
                image = gpu.image(points, self.camera(), cadre, dpr, (_L[0], _L[1], _L[2]))
            except Exception:   # pilote, contexte perdu, shader refusé : QPainter pour de bon
                log.warning("Modèle 3D : la carte graphique a refusé, retour au processeur", exc_info=True)
                gpu.liberer()
                self._gpu = None
        if image is None:
            self._peindre(p)
        else:
            p.drawImage(place, image)
