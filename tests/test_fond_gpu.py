"""Le fond de l'accueil sur la carte graphique (`fond_gpu`), derrière son interrupteur."""

import pytest
from PyQt6.QtCore import QSize

from src.core.config import ASSETS_DIR
from src.ui import fond_gpu

pytestmark = pytest.mark.skipif(not fond_gpu.QUICK_DISPONIBLE, reason="Qt Quick absent")

# La première image peinte : la machine Windows de la CI n'a pas de carte graphique, Qt Quick y dessine
# en logiciel ; 5 s y ont manqué aux trois tests ci-dessous (2026-11-23), puis à l'un d'eux (2026-11-25),
# sous pytest -n auto. L'attente finit dès que l'image est là : rien de plus lent ailleurs.
PREMIERE_IMAGE_MS = 30_000


def test_allume_par_defaut_sous_windows_seulement(monkeypatch):
    monkeypatch.delenv("ACCIO_FOND_GPU", raising=False)
    monkeypatch.setattr(fond_gpu.sys, "platform", "win32")
    assert fond_gpu.actif()
    monkeypatch.setattr(fond_gpu.sys, "platform", "linux")
    assert not fond_gpu.actif()
    monkeypatch.setenv("ACCIO_FOND_GPU", "1")
    assert fond_gpu.actif()
    monkeypatch.setattr(fond_gpu.sys, "platform", "win32")
    monkeypatch.setenv("ACCIO_FOND_GPU", "0")
    assert not fond_gpu.actif()


def test_une_fenetre_avec_le_fond_gpu(make_window, monkeypatch):
    monkeypatch.setenv("ACCIO_FOND_GPU", "1")
    win = make_window()
    assert isinstance(win._detail._bg, fond_gpu.FondGPU)
    assert isinstance(win._particles, fond_gpu.ParticulesGPU)
    assert isinstance(win._carousel._gpu, fond_gpu.EtoilesGPU)
    win._carousel.select_next()
    win._particles.apply_season("noel")


def test_la_scene_charge_et_expose_sa_sortie_video(qtbot):
    fond = fond_gpu.FondGPU()
    qtbot.addWidget(fond)
    assert not fond.errors()
    assert fond.sortie_video() is not None


def test_les_voiles_viennent_du_fournisseur(qtbot):
    fond = fond_gpu.FondGPU()
    qtbot.addWidget(fond)
    fond.resize(800, 500)
    fond.invalidate_cache()
    ident = fond._racine.property("voiles").toString().removeprefix("image://accio/")
    image, taille = fond._fournisseur.requestImage(ident, QSize())
    assert not image.isNull() and taille.width() >= 800


def test_un_bandeau_trop_petit_est_etendu_une_illustration_16_9_non(qtbot, tmp_path):
    from PyQt6.QtGui import QColor, QImage
    petit = QImage(1920, 620, QImage.Format.Format_RGB32)
    petit.fill(QColor(0, 0, 255))
    petit.save(str(tmp_path / "bandeau.png"))
    fond = fond_gpu.FondGPU()
    qtbot.addWidget(fond)
    fond.resize(1400, 860)
    fond.set_image(tmp_path / "bandeau.png")
    assert fond._racine.property("etendu")
    fond.set_image(ASSETS_DIR / "backgrounds" / "hp4_bg.jpg")
    assert not fond._racine.property("etendu")


@pytest.mark.parametrize("jeu", ["hp1", "hp2", "hp3", "hp4", "hp5", "hp6", "hp7a", "hp7b"])
@pytest.mark.parametrize(("w", "h", "dpr"), [(1400, 620, 1.25), (1920, 820, 1.0), (2560, 1100, 1.0)])
def test_les_fonds_du_depot_gardent_le_cadrage_d_origine(jeu, w, h, dpr):
    """Ludo, 2026-11-02 : en étendu, l'image remontait et laissait du noir dessous.
    Agrandis, les huit fonds couvrent la fiche au cadrage centré de la 1.3.1,
    de la fenêtre par défaut à 125 % jusqu'à un écran 2560 × 1440 plein."""
    from PyQt6.QtGui import QImageReader

    from src.ui.background_widget import BackgroundWidget, doit_etendre
    taille = QImageReader(str(ASSETS_DIR / "backgrounds" / f"{jeu}_bg.jpg")).size()
    assert not doit_etendre(taille.width(), taille.height(), w, h, dpr, BackgroundWidget.MAX_SCALE)


def test_l_etendu_prolonge_l_image_dans_son_flou_pas_dans_du_noir(qtbot, tmp_path):
    """Sous le bandeau, la copie floue de l'image, plus une couleur unie : l'image
    est verte à gauche et bleue à droite, une couleur unie ne garderait pas les deux."""
    from PyQt6.QtGui import QColor, QImage, QPainter
    petit = QImage(1920, 620, QImage.Format.Format_RGB32)
    petit.fill(QColor(0, 0, 255))
    p = QPainter(petit)
    p.fillRect(0, 0, 960, 620, QColor(0, 255, 0))
    p.end()
    petit.save(str(tmp_path / "bandeau.png"))
    fond = fond_gpu.FondGPU()
    qtbot.addWidget(fond)
    fond.resize(1400, 860)
    fond.invalidate_cache()
    fond.set_image(tmp_path / "bandeau.png")
    fond.show()
    assert fond._racine.property("etendu")

    def teintes_du_flou():
        # La copie floue est une AUTRE image, chargée à part, après l'image nette :
        # attendre l'image nette suffisait sous Windows, pas sur le runner Linux
        # (rendu logiciel), qui capturait le bas encore vide (#060610, #03030d).
        rendu = fond.grabFramebuffer()
        # Les voiles assombrissent la gauche (sous le texte) : on compare les teintes, pas les niveaux.
        gauche, droite = rendu.pixelColor(400, 600), rendu.pixelColor(1100, 600)
        assert (gauche.green() - gauche.blue()) > (droite.green() - droite.blue()) + 15, (gauche.name(), droite.name())
    qtbot.waitUntil(teintes_du_flou, timeout=PREMIERE_IMAGE_MS)


def test_le_fondu_de_l_etendu_descend_sans_rayure(qtbot, tmp_path):
    """Audit du 2026-11-02 : les bandes du fondu, hautes de `ceil(pas) + 1`, se
    chevauchaient ; une ligne sur deux ou trois perdait un tiers de son contraste
    (66, 66, 41, 64…). Des colonnes noires et blanches : le contraste d'une
    ligne ne fait que baisser en descendant dans le fondu."""
    from PyQt6.QtGui import QColor, QImage, QPainter
    image = QImage(1920, 620, QImage.Format.Format_RGB32)
    image.fill(QColor(0, 0, 0))
    p = QPainter(image)
    for x in range(0, 1920, 32):
        p.fillRect(x, 0, 16, 620, QColor(255, 255, 255))
    p.end()
    image.save(str(tmp_path / "bandeau.png"))
    fond = fond_gpu.FondGPU()
    qtbot.addWidget(fond)
    fond.resize(1400, 860)
    fond.invalidate_cache()
    fond.set_image(tmp_path / "bandeau.png")
    fond.show()
    assert fond._racine.property("etendu")

    def contraste(rendu, y):
        return sum(abs(rendu.pixelColor(x, y).red() - rendu.pixelColor(x + 16, y).red())
                   for x in range(800, 1200, 8)) / 50

    qtbot.waitUntil(lambda: contraste(fond.grabFramebuffer(), 300) > 40, timeout=PREMIERE_IMAGE_MS)
    rendu = fond.grabFramebuffer()
    lignes = [contraste(rendu, y) for y in range(rendu.height())]
    debut = next(y for y in range(rendu.height() // 3, rendu.height()) if lignes[y] < lignes[y - 1] - 1)
    remontees = [y for y in range(debut, rendu.height()) if lignes[y] > lignes[y - 1] + 2]
    assert not remontees, [(y, round(lignes[y - 1]), round(lignes[y])) for y in remontees[:5]]


def test_au_changement_de_jeu_l_ancien_fond_reste_ou_il_etait(qtbot, tmp_path):
    """Ludo, 2026-11-02 : en cliquant sur un autre jeu, l'ancien fond reprenait sa
    place de départ (sans zoom, sans parallaxe, sans voile) avant le fondu. Au
    premier instant du fondu, l'image doit être celle d'avant le clic."""
    from PyQt6.QtGui import QColor, QImage, QPainter
    image = QImage(1600, 1000, QImage.Format.Format_RGB32)
    image.fill(QColor(20, 40, 160))
    p = QPainter(image)
    for k in range(0, 1600, 100):          # des bandes : un décalage se voit
        p.fillRect(k, 0, 50, 1000, QColor(220, 180, 40))
    p.end()
    image.save(str(tmp_path / "a.png"))
    autre = QImage(1600, 1000, QImage.Format.Format_RGB32)
    autre.fill(QColor(0, 0, 0))
    autre.save(str(tmp_path / "b.png"))

    fond = fond_gpu.FondGPU()
    qtbot.addWidget(fond)
    fond.resize(800, 500)
    fond.invalidate_cache()
    fond.set_image(tmp_path / "a.png")
    fond.show()
    # Un fond qui a vécu : zoomé et décalé par la souris.
    fond._zoom = 1.12
    fond._poser("zoom", fond._zoom)
    fond._parallax_cx, fond._parallax_cy = 15.0, -8.0
    fond._poser("parallaxeX", -15.0)
    fond._poser("parallaxeY", 8.0)
    def _bandes_visibles():
        img = fond.grabFramebuffer()
        return max(img.pixelColor(x, 200).red() for x in range(300, 500)) > 80
    qtbot.waitUntil(_bandes_visibles, timeout=PREMIERE_IMAGE_MS)     # l'image se charge sans bloquer
    avant = fond.grabFramebuffer()

    fond.begin_crossfade()
    fond.bg_opacity = 0.0
    fond.set_image(tmp_path / "b.png")
    fond.start_zoom_loop()
    qtbot.wait(200)
    pendant = fond.grabFramebuffer()
    ecarts = sum(1 for x in range(0, 800, 7) for y in range(0, 500, 7)
                 if abs(avant.pixelColor(x, y).red() - pendant.pixelColor(x, y).red()) > 12)
    assert ecarts < 40, f"{ecarts} points ont bougé au premier instant du fondu"
    fond.pause()


def test_meme_interface_que_l_ancien_fond(qtbot):
    from src.ui.background_widget import BackgroundWidget
    publiques = {n for n in vars(BackgroundWidget) if not n.startswith("_") and n not in ("paintEvent",)}
    manquantes = {n for n in publiques if not hasattr(fond_gpu.FondGPU, n)}
    assert not manquantes


def test_les_fonds_sont_decodes_d_avance(qtbot, tmp_path):
    from src.core.config import ASSETS_DIR
    fond = fond_gpu.FondGPU()
    qtbot.addWidget(fond)
    fond.resize(800, 500)
    presents = sorted((ASSETS_DIR / "backgrounds").glob("*_bg.jpg"))[:2]
    fond.precharger([*presents, tmp_path / "absent.jpg"])
    gardees = fond._racine.property("prechargees")
    assert len(gardees) == 2, "un fond absent n'est pas demandé"
    assert gardees[0]["source"].endswith(presents[0].name)
    # Le mode de remplissage et la taille de décodage font partie de la clé du cache de
    # Qt Quick : autres que ceux de la couche, et l'image préchargée ne sert jamais
    # (97 ms par changement).
    qml = (ASSETS_DIR / "qml" / "FondAccueil.qml").read_text(encoding="utf-8")
    bloc = qml[qml.index("model: racine.prechargees"):qml.index("Sous-couche du fondu")]
    assert "fillMode: Image.PreserveAspectCrop" in bloc
    assert "sourceSize: modelData.taille" in bloc
    couche = qml[qml.index("component Couche"):qml.index("Bandeau étendu")]
    assert "sourceSize: couche.taille" in couche and "fillMode: Image.PreserveAspectCrop" in couche
    # Le bandeau étendu aussi (écrans 1440p et plus) : l'image nette et ses bandes.
    bandeau = qml[qml.index("id: bandeau"):qml.index("Tous les fonds décodés")]
    assert bandeau.count("sourceSize: couche.taille") == bandeau.count("Image {") == 2
    assert bandeau.count("fillMode: Image.PreserveAspectCrop") == 2


def test_la_sous_couche_ne_relit_pas_l_image_d_avant(qtbot, monkeypatch, tmp_path):
    """Elle charge sans attendre : régler son cadrage pendant qu'elle porte encore l'image du jeu
    PRÉCÉDENT la redécodait pour rien, 100 ms à chaque changement de jeu (2026-12-30)."""
    from PyQt6.QtGui import QColor, QImage
    fond = fond_gpu.FondGPU()
    qtbot.addWidget(fond)
    fond.resize(800, 500)
    image = QImage(400, 300, QImage.Format.Format_RGB32)
    image.fill(QColor(200, 0, 0))
    image.save(str(tmp_path / "a.png"))
    fond.set_image(tmp_path / "a.png")
    fond.begin_crossfade()
    poses = []
    vraie = fond._poser
    monkeypatch.setattr(fond, "_poser", lambda nom, valeur: (poses.append((nom, valeur)), vraie(nom, valeur)))
    fond.begin_crossfade()
    assert poses[0][0] == "ancienne" and poses[0][1].isEmpty()
    assert poses[-1][0] == "ancienne" and poses[-1][1].toLocalFile().endswith("a.png")


def test_le_fond_affiche_demande_la_taille_prechargee(qtbot, monkeypatch):
    """f115, f127 : décodés à la taille du plus grand écran, et la couche demande la MÊME
    taille que le préchargement, sans quoi le cache ne la retrouve pas."""
    from PyQt6.QtCore import QSize
    from src.core.config import ASSETS_DIR
    monkeypatch.setattr(fond_gpu, "ecran_le_plus_grand", lambda: QSize(1366, 768))
    fond = fond_gpu.FondGPU()
    qtbot.addWidget(fond)
    fond.resize(800, 500)
    chemin = sorted((ASSETS_DIR / "backgrounds").glob("*_bg.jpg"))[0]
    fond.precharger([chemin])
    prechargee = fond._racine.property("prechargees")[0]["taille"]
    fond.set_image(chemin)
    assert fond._racine.property("sourceTaille") == prechargee
    assert prechargee.width() < 3840, "un écran 1366 × 768 n'a pas besoin des 3840 px"
    fond.begin_crossfade()
    assert fond._racine.property("ancienneTaille") == prechargee


def test_les_particules_vivent_dans_la_scene(qtbot):
    from src.core.season import profil
    fond = fond_gpu.FondGPU()
    qtbot.addWidget(fond)
    fond.resize(800, 500)
    particules = fond_gpu.ParticulesGPU(fond)
    particules.apply_season("noel")
    liste = fond._racine.property("particules")
    assert len(liste) == profil("noel").nombre
    assert {p["forme"] for p in liste} >= {"flocon", "point"}
    particules.hide()
    assert not fond._racine.property("particulesVisibles")


def test_les_formes_sont_peintes_par_les_gestes_de_l_almanach():
    for forme in ("flocon", "enveloppe", "flamme"):
        image = fond_gpu._image_forme(f"{forme}/240,220,180/6.00")
        assert not image.isNull()
        assert any(image.pixelColor(x, y).alpha() for x in range(image.width()) for y in range(image.height()))


def test_les_etoiles_du_carrousel_avancent_sans_repeindre_la_bande(qtbot, monkeypatch):
    from src.ui.carousel import Carousel
    from tests.test_carousel import _FakeManager, _make_game
    monkeypatch.setenv("ACCIO_FOND_GPU", "1")
    c = Carousel([_make_game("a"), _make_game("b")], _FakeManager())
    qtbot.addWidget(c)
    c.resize(900, 192)
    c.show()
    assert c._gpu is not None and not c._gpu.errors()
    assert c._gpu.geometry() == c.rect()
    assert len(c._gpu._racine.property("etoiles")) == len(c._stars)
    repeint = []
    monkeypatch.setattr(c, "update", lambda *a: repeint.append(a))
    c._tick_stars()
    c._tick_stars()
    assert c._star_phase > 0
    assert c._gpu._racine.property("phase") == pytest.approx(c._star_phase)
    assert not repeint


def test_sans_la_scene_les_etoiles_restent_peintes_par_le_carrousel(qtbot, monkeypatch):
    from src.ui.carousel import Carousel
    from tests.test_carousel import _FakeManager, _make_game
    monkeypatch.setenv("ACCIO_FOND_GPU", "1")
    monkeypatch.setattr(fond_gpu.EtoilesGPU, "valide", lambda self: False)
    c = Carousel([_make_game("a")], _FakeManager())
    qtbot.addWidget(c)
    assert c._gpu is None
