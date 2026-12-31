"""Personnages et Bestiaire des Collections : les fiches embarquées, les images lues dans le jeu, la page."""

import pytest

from src.core import encyclopedie, textures_ue1


JEUX = ("hp1", "hp2", "hp3", "hp4", "hp5", "hp6")
JEUX_PAR_RUBRIQUE = {encyclopedie.PERSONNAGES: (*JEUX, "qwc"), encyclopedie.BESTIAIRE: JEUX}


class TestFiches:
    def test_les_jeux_de_chaque_rubrique(self):
        for rubrique, jeux in JEUX_PAR_RUBRIQUE.items():
            assert encyclopedie.jeux(rubrique) == jeux

    def test_chaque_texte_dans_chaque_langue(self):
        langues = {"fr", "en", "es"}
        for rubrique, jeux in JEUX_PAR_RUBRIQUE.items():
            for jeu in jeux:
                for f in encyclopedie.fiches(rubrique, jeu):
                    for texte in (f.nom, f.sous_titre, f.texte):
                        assert not isinstance(texte, str), f.cle
                        assert {k for k, v in texte if v.strip()} >= langues, (jeu, f.cle)

    def test_cles_uniques_par_jeu(self):
        for rubrique, jeux in JEUX_PAR_RUBRIQUE.items():
            for jeu in jeux:
                cles = [f.cle for f in encyclopedie.fiches(rubrique, jeu)]
                assert len(cles) == len(set(cles)), (rubrique, jeu)

    def test_une_creature_ne_vit_qu_au_bestiaire(self):
        """Touffu en double dans les deux rubriques « n'a pas de sens » (Ludo, 2026-10-27)."""
        for jeu in JEUX:
            personnages = {f.modele or f.cle for f in encyclopedie.fiches(encyclopedie.PERSONNAGES, jeu)}
            betes = {f.modele or f.cle for f in encyclopedie.fiches(encyclopedie.BESTIAIRE, jeu)}
            assert not personnages & betes, jeu
        assert "touffu" not in {f.cle for f in encyclopedie.fiches(encyclopedie.PERSONNAGES, "hp1")}

    def test_pas_d_image_pour_hp5_et_hp6(self):
        """Option 1 : leurs seules images sont des visages photographiés dépliés."""
        for rubrique in (encyclopedie.PERSONNAGES, encyclopedie.BESTIAIRE):
            for jeu in ("hp5", "hp6"):
                assert all(f.image is None for f in encyclopedie.fiches(rubrique, jeu))

    def test_un_fichier_absent_ne_casse_rien(self, tmp_path):
        assert encyclopedie.charger.__wrapped__(tmp_path / "absent.json") == {}


class TestImages:
    def test_sans_le_jeu(self, tmp_path):
        harry = encyclopedie.fiches(encyclopedie.PERSONNAGES, "hp1")[0]
        assert harry.image is not None
        assert encyclopedie.image(tmp_path / "System", harry) is None

    def test_le_fichier_se_trouve_sans_tenir_compte_de_la_casse(self, tmp_path):
        (tmp_path / "HP3" / "Textures").mkdir(parents=True)
        (tmp_path / "HP3" / "Textures" / "hp3_menu.utx").write_bytes(b"")
        image = encyclopedie.ImageJeu("textures/HP3_Menu.utx", "Pixie", 32)
        assert encyclopedie.chemin_image(tmp_path / "HP3" / "system", image) == \
            tmp_path / "HP3" / "Textures" / "hp3_menu.utx"

    def test_palette_en_bvra_et_indice_zero_masque(self):
        tex = textures_ue1.TexturePaletee(2, 1, bytes([0, 1]), ((10, 20, 30, 255), (40, 50, 60, 255)), True)
        assert encyclopedie.bgra_de_palette(tex) == (2, 1, bytes([30, 20, 10, 0, 60, 50, 40, 255]))

    def test_recadrer(self):
        pixels = bytes(range(4 * 4 * 3))          # 4 × 3, un octet différent par canal
        w, h, px = encyclopedie.recadrer((4, 3, pixels), (1, 1, 2, 2))
        assert (w, h) == (2, 2)
        assert px == pixels[20:28] + pixels[36:44]

    def test_recadrage_hors_image(self):
        assert encyclopedie.recadrer((4, 3, bytes(48)), (5, 0, 2, 2)) is None


pytest.importorskip("pytestqt")


class _Media:
    def __init__(self, dossier=None, avance=100):
        self._dossier = dossier
        self._avance = avance
        if dossier is not None:
            from src.ui.vignettes_fiches import Vignettes
            self.vignettes = Vignettes(self.dossier_exe, lambda: dossier / "cache")

    def dossier_exe(self, jeu):
        return self._dossier

    def nom(self, jeu):
        return jeu.upper()

    def avance(self, jeu):
        return self._avance

    def ouvert(self, jeu, seuil):
        from src.core import discographie
        return discographie.ouvert_au_seuil(seuil, self._avance)


class TestVue:
    def test_une_fiche_par_personnage_et_un_emblème_sans_le_jeu(self, qtbot):
        from src.ui.encyclopedie_page import VueEncyclopedie
        vue = VueEncyclopedie(_Media(), encyclopedie.PERSONNAGES)
        qtbot.addWidget(vue)
        vue.montrer("hp5")
        assert len(vue.fiches) == len(encyclopedie.fiches(encyclopedie.PERSONNAGES, "hp5"))
        assert not vue.en_attente() and not any(f.a_une_vignette for f in vue.fiches)
        vue.fermer()

    def test_un_jeu_sans_fiche_le_dit(self, qtbot):
        from PyQt6.QtWidgets import QLabel

        from src.ui.encyclopedie_page import EtatVide, VueEncyclopedie
        vue = VueEncyclopedie(_Media(), encyclopedie.BESTIAIRE)
        qtbot.addWidget(vue)
        vue.montrer("hp7a")
        assert vue.fiches == []
        assert "Pas encore de fiche pour ce jeu." in {lab.text() for lab in vue.findChildren(QLabel)}
        assert vue.findChild(EtatVide) is not None
        vue.fermer()

    def test_changer_de_jeu_ne_laisse_aucune_ancienne_fiche(self, qtbot):
        """Les fiches de HP6 restaient à l'écran sous « Aucune fiche » de HP7
        (Ludo, 2026-10-27) : le flux retiré gardait ses widgets."""
        from PyQt6.QtWidgets import QFrame

        from src.ui.encyclopedie_page import VueEncyclopedie
        vue = VueEncyclopedie(_Media(), encyclopedie.BESTIAIRE)
        qtbot.addWidget(vue)
        vue.show()

        def montrees():
            # Par le nom d'objet : une fiche dont l'enveloppe Python est
            # perdue revient en QFrame, `findChildren(_Fiche)` ne la voit plus.
            return [f for f in vue.findChildren(QFrame, "carteJeu") if f.isVisible()]
        vue.montrer("hp6")
        vue.montrer("hp7b")
        assert montrees() == []
        vue.montrer("hp1")
        qtbot.waitUntil(lambda: len(montrees()) == len(vue.fiches), timeout=2000)
        vue.fermer()

    def test_une_fiche_s_ouvre_avec_l_histoire(self, qtbot):
        """Comme la musique (Ludo, 2026-10-27) : fermée sans nom ni modèle
        avant son seuil, ouverte après, et tout le jeu à 75 %."""
        from PyQt6.QtWidgets import QLabel

        from src.ui.encyclopedie_page import VueEncyclopedie

        def fermees(avance):
            vue = VueEncyclopedie(_Media(avance=avance), encyclopedie.BESTIAIRE)
            qtbot.addWidget(vue)
            vue.montrer("hp1")
            noms = {lab.text() for f in vue.fiches if not f.ouverte for lab in f.findChildren(QLabel)}
            vue.fermer()
            return {f.fiche.cle for f in vue.fiches if not f.ouverte}, noms
        cles, noms = fermees(None)
        assert {"troll", "touffu", "norbert"} <= cles and "gnome" not in cles
        assert "Touffu" not in noms and "À découvrir" in noms
        assert "troll" not in fermees(50)[0] and "touffu" in fermees(50)[0]
        assert fermees(75)[0] == set()

    def test_chaque_seuil_est_un_pourcentage(self):
        for rubrique, jeux in JEUX_PAR_RUBRIQUE.items():
            for jeu in jeux:
                for f in encyclopedie.fiches(rubrique, jeu):
                    assert 0 <= f.seuil <= 75, (jeu, f.cle)
                    if jeu in ("hp4", "hp6"):      # l'avancement ne s'y lit pas
                        assert f.seuil == 0, (jeu, f.cle)

    def test_le_texte_replie_tient_dans_la_fiche(self, qtbot):
        """La hauteur souhaitée suit le texte replié : une longue description
        n'est plus coupée par le `FlowLayout` (rendu du 2026-10-26)."""
        from src.ui.encyclopedie_page import _Fiche
        courte = encyclopedie.Fiche("a", "A", "b", "c", None)
        longue = encyclopedie.Fiche("a", "A", "b", "mot " * 120, None)
        f1, f2 = _Fiche(encyclopedie.BESTIAIRE, courte), _Fiche(encyclopedie.BESTIAIRE, longue)
        qtbot.addWidget(f1)
        qtbot.addWidget(f2)
        assert f2.sizeHint().height() > f1.sizeHint().height() + 60


class TestModeles:
    def test_hp1_a_hp3_ont_un_modele_par_fiche(self):
        for rubrique in (encyclopedie.PERSONNAGES, encyclopedie.BESTIAIRE):
            for jeu, dossier in (("hp1", "System/"), ("hp2", "System/"), ("hp3", "Animations/")):
                for f in encyclopedie.fiches(rubrique, jeu):
                    assert f.modele is not None, (rubrique, jeu, f.cle)
                    assert f.modele.fichier.startswith(dossier)
            assert all(f.modele is None for f in encyclopedie.fiches(rubrique, "hp4"))

    def test_hp5_et_hp6_un_corps_et_la_tete_des_eleves(self):
        """2026-10-31 : les Personnages de HP5 et HP6 en 3D (FPM d'EA). Les huit
        de HP5 sans modèle dans les archives restent en texte."""
        sans = {"hp5": {"kreattur", "bellatrix", "maugrey", "kingsley", "lucius", "trelawney", "fred", "dudley"},
                "hp6": set()}
        for jeu, archive in (("hp5", "data2.big"), ("hp6", "data3.big")):
            fiches = encyclopedie.fiches(encyclopedie.PERSONNAGES, jeu)
            assert {f.cle for f in fiches if f.modele is None} == sans[jeu]
            for f in fiches:
                if f.modele is not None:
                    assert f.modele.fichier == archive
                    assert f.modele.nom.startswith("events/body_models/body_") and f.modele.nom.endswith(".str.shd")
                    assert not f.modele.tete or f.modele.tete.startswith("heads/head_models/head_")
            harry = next(f for f in fiches if f.cle == "harry")
            assert harry.modele.tete == "heads/head_models/head_harry.str.shd"
            assert all(f.modele is None for f in encyclopedie.fiches(encyclopedie.BESTIAIRE, jeu))

    def test_hp6_vignettes_en_petit_et_la_seule_fiche_montree_en_grand(self, qtbot, tmp_path, monkeypatch):
        """Passer à HP6 décodait 21 modèles en pleine taille (Ludo, 2026-10-31 : « ultra lent »),
        puis les 21 en petit à CHAQUE ouverture (2026-11-16 : 2,7 s) : les vignettes se font une
        fois, en 128 pixels, et seul le modèle de la fiche montrée se lit, en grand."""
        from src.core import maillages_ue1
        from src.ui.encyclopedie_page import VueEncyclopedie
        triangle = maillages_ue1.Maillage(((0.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
                                          (maillages_ue1.Face((0, 1, 2), ((0, 0), (1, 0), (0, 1)), 0),),
                                          (maillages_ue1.Materiau("", 0),))
        lus: list[tuple[str, int]] = []

        def lire(dossier, fiche, cote=512):
            lus.append((fiche.cle, cote))
            return triangle, {}, None
        monkeypatch.setattr(maillages_ue1, "de_la_fiche", lire)
        media = _Media(tmp_path)
        vue = VueEncyclopedie(media, encyclopedie.PERSONNAGES)
        qtbot.addWidget(vue)
        vue.montrer("hp6")
        qtbot.waitUntil(lambda: not vue.en_attente(), timeout=10000)
        cles = sorted(f.cle for f in encyclopedie.fiches(encyclopedie.PERSONNAGES, "hp6"))
        assert sorted(cle for cle, cote in lus if cote == 128) == cles, "chaque vignette en petit, une fois"
        assert [cle for cle, cote in lus if cote == 512] == ["harry"], "en grand : la fiche montrée, elle seule"
        assert all(f.a_une_vignette for f in vue.fiches)
        assert vue.scene.modele.modele is triangle and vue.fiches[0].property("choisie") is True
        ron = next(f for f in vue.fiches if f.fiche.cle == "ron")
        vue.choisir(ron)
        qtbot.waitUntil(lambda: not vue.en_attente(), timeout=5000)
        vue.choisir(ron)
        assert lus.count(("ron", 512)) == 1, "déjà montrée : rien n'est relu"
        harry = next(f for f in vue.fiches if f.fiche.cle == "harry")
        vue.choisir(harry)
        qtbot.waitUntil(lambda: not vue.en_attente(), timeout=5000)
        assert lus.count(("harry", 512)) == 2, "un seul modèle gardé : Harry est relu"
        vue.fermer()
        # Rouvrir la page : les vignettes sont en mémoire, aucune n'est refaite.
        lus.clear()
        autre = VueEncyclopedie(media, encyclopedie.PERSONNAGES)
        qtbot.addWidget(autre)
        autre.montrer("hp6")
        assert all(f.a_une_vignette for f in autre.fiches), "posées à l'ouverture, sans attendre"
        qtbot.waitUntil(lambda: not autre.en_attente(), timeout=5000)
        assert lus == [("harry", 512)]
        autre.fermer()

    def test_la_fiche_choisie_montre_son_modele(self, qtbot, tmp_path, monkeypatch):
        from src.core import maillages_ue1
        from src.ui.encyclopedie_page import VueEncyclopedie
        triangle = maillages_ue1.Maillage(((0.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
                                          (maillages_ue1.Face((0, 1, 2), ((0, 0), (1, 0), (0, 1)), 0),),
                                          (maillages_ue1.Materiau("", 0),))
        monkeypatch.setattr(maillages_ue1, "de_la_fiche", lambda dossier, fiche, cote=512: (triangle, {}, None))
        monkeypatch.setattr(encyclopedie, "image", lambda dossier, fiche: None)
        vue = VueEncyclopedie(_Media(tmp_path), encyclopedie.PERSONNAGES)
        qtbot.addWidget(vue)
        vue.montrer("hp1")
        qtbot.waitUntil(lambda: not vue.en_attente(), timeout=5000)
        assert vue.scene is not None and vue.scene.modele.modele is triangle
        assert vue.fiches[0].property("choisie") is True
        # Une fiche sans image a reçu la vignette de son modèle.
        assert all(f.a_une_vignette for f in vue.fiches)
        # La feuille de la page des Collections, qui porte le cadre de la fiche choisie.
        from src.ui.mediatheque_page import _STYLE
        from src.ui.theme import themed
        vue.setStyleSheet(themed(_STYLE))
        avant = vue.fiches[3].grab().toImage()
        vue.choisir(vue.fiches[3])
        assert vue.fiches[3].property("choisie") and not vue.fiches[0].property("choisie")
        # Et ça se VOIT : une propriété juste peut laisser l'image inchangée (audit UI f20).
        apres = vue.fiches[3].grab().toImage()
        assert apres != avant, "la fiche choisie ne change pas d'aspect"
        assert vue.scene._commandes.isHidden()                  # sans mouvement, pas de bouton
        vue.fermer()

    @staticmethod
    def _vue_animee(qtbot, tmp_path, monkeypatch):
        from src.core import maillages_ue1
        from src.ui.encyclopedie_page import VueEncyclopedie
        triangle = maillages_ue1.Maillage(((0.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
                                          (maillages_ue1.Face((0, 1, 2), ((0, 0), (1, 0), (0, 1)), 0),),
                                          (maillages_ue1.Materiau("", 0),))
        mouvements = (maillages_ue1.Mouvement("Jump", "None", 0.3, 9, (), ()),
                      maillages_ue1.Mouvement("mouth_rest", "None", 1.0, 2, (), ()),
                      maillages_ue1.Mouvement("breath", "None", 2.0, 60, (), ()))
        animation = maillages_ue1.Animation("skAnims", mouvements)
        monkeypatch.setattr(maillages_ue1, "de_la_fiche", lambda dossier, fiche, cote=512: (triangle, {}, animation))
        monkeypatch.setattr(encyclopedie, "image", lambda dossier, fiche: None)
        vue = VueEncyclopedie(_Media(tmp_path), encyclopedie.PERSONNAGES)
        qtbot.addWidget(vue)
        vue.montrer("hp1")
        qtbot.waitUntil(lambda: not vue.en_attente(), timeout=5000)
        return vue

    def test_choisir_un_mouvement_le_lance(self, qtbot, tmp_path, monkeypatch):
        vue = self._vue_animee(qtbot, tmp_path, monkeypatch)
        scene = vue.scene
        liste = scene.mouvements
        assert scene.modele.mouvement is None
        liste.setCurrentIndex(liste.findData("Jump"))
        assert scene.modele.mouvement == "Jump" and scene.bouton_animer.accessibleName() == "Figer"
        scene.bouton_animer.click()
        # Rechoisir la ligne déjà affichée : l'index ne bouge pas, le mouvement part quand même.
        liste.activated.emit(liste.currentIndex())
        assert scene.modele.mouvement == "Jump"
        vue.fermer()

    def test_la_rangee_des_mouvements_est_centree_et_plafonnee(self, qtbot, tmp_path, monkeypatch, mise_en_page_stable):
        vue = self._vue_animee(qtbot, tmp_path, monkeypatch)
        vue.resize(1800, 900)
        vue.show()
        qtbot.waitExposed(vue)
        mise_en_page_stable(vue)
        scene = vue.scene
        liste, rond = scene.mouvements, scene.bouton_animer
        assert liste.width() <= 320
        milieu = (liste.geometry().left() + rond.geometry().right()) / 2
        assert abs(milieu - scene._commandes.width() / 2) <= 2
        vue.fermer()

    def test_le_bouton_animer_lance_et_fige_le_mouvement(self, qtbot, tmp_path, monkeypatch):
        vue = self._vue_animee(qtbot, tmp_path, monkeypatch)
        scene = vue.scene
        assert scene is not None and not scene._commandes.isHidden()
        # Traduits à l'écran, le nom du jeu en donnée ; le visage (« mouth_rest ») écarté.
        liste = scene.mouvements
        assert [liste.itemText(i) for i in range(liste.count())] == ["Sauter", "Respirer"]
        assert [liste.itemData(i) for i in range(liste.count())] == ["Jump", "breath"]
        assert liste.currentData() == "breath"                 # l'attente d'abord
        assert scene.modele.mouvement is None
        assert not scene.bouton_animer.text(), "une icône, pas un mot"
        scene.bouton_animer.click()
        assert scene.modele.mouvement == "breath" and scene.bouton_animer.accessibleName() == "Figer"
        liste.setCurrentIndex(liste.findData("Jump"))          # changer en cours de route
        assert scene.modele.mouvement == "Jump"
        scene.bouton_animer.click()
        assert scene.modele.mouvement is None and scene.bouton_animer.accessibleName() == "Animer"
        vue.choisir(vue.fiches[1])                              # une autre fiche : tout repart figé
        assert scene.modele.mouvement is None and scene.bouton_animer.toolTip() == "Animer"
        vue.fermer()


class TestAuClavier:
    """Audit du 2026-10-29 : les fiches à modèle se choisissaient au clic
    seulement (règles 15 et 119)."""

    def test_une_fiche_a_modele_se_choisit_au_clavier(self, qtbot):
        from PyQt6.QtCore import Qt

        from src.ui.encyclopedie_page import _Fiche
        fiche = encyclopedie.Fiche("a", "A", "b", "c", None, encyclopedie.ModeleJeu("System/X.u", "m"))
        carte = _Fiche(encyclopedie.PERSONNAGES, fiche)
        qtbot.addWidget(carte)
        assert carte.focusPolicy() == Qt.FocusPolicy.StrongFocus
        with qtbot.waitSignal(carte.choisie, timeout=1000):
            qtbot.keyClick(carte, Qt.Key.Key_Return)
        with qtbot.waitSignal(carte.choisie, timeout=1000):
            qtbot.keyClick(carte, Qt.Key.Key_Space)

    def test_une_fiche_sans_modele_s_atteint_sans_se_choisir(self, qtbot):
        """Audit UI, 2026-11-13 : les fiches de HP4 n'ont pas de modèle ; aucune ne prenait le
        focus, et le bas de la liste restait hors de vue au clavier. Elle s'atteint, sans rien
        ouvrir ; une fiche encore fermée, elle, ne s'atteint pas."""
        from PyQt6.QtCore import Qt

        from src.ui.encyclopedie_page import _Fiche
        carte = _Fiche(encyclopedie.BESTIAIRE, encyclopedie.Fiche("a", "A", "b", "c", None))
        qtbot.addWidget(carte)
        assert carte.focusPolicy() == Qt.FocusPolicy.StrongFocus
        choisies = []
        carte.choisie.connect(choisies.append)
        qtbot.keyClick(carte, Qt.Key.Key_Return)
        assert choisies == []
        fermee = _Fiche(encyclopedie.BESTIAIRE, encyclopedie.Fiche("a", "A", "b", "c", None), ouverte=False)
        qtbot.addWidget(fermee)
        assert fermee.focusPolicy() == Qt.FocusPolicy.NoFocus


def test_avec_la_visionneuse_la_carte_ne_garde_que_l_image_et_le_nom(qtbot):
    """Audit UI col3 : le texte de la fiche choisie était posé deux fois, dans la carte et sous
    le modèle, et des cartes de 150 px n'en laissaient voir que 5 sur 26."""
    from PyQt6.QtWidgets import QLabel
    from src.core.i18n import dans_la_langue
    from src.ui.encyclopedie_page import _Fiche
    fiche = next(f for f in encyclopedie.fiches(encyclopedie.PERSONNAGES, "hp5") if f.texte)
    longue, courte = _Fiche(encyclopedie.PERSONNAGES, fiche), _Fiche(encyclopedie.PERSONNAGES, fiche, compacte=True)
    for carte in (longue, courte):
        qtbot.addWidget(carte)
    textes = {lb.text() for lb in courte.findChildren(QLabel) if lb.text()}
    assert textes == {dans_la_langue(fiche.nom)}
    assert courte.sizeHint().height() <= 90 < longue.sizeHint().height()



class TestModelesGardes:
    def test_revenir_sur_un_jeu_ne_relit_pas_ses_modeles(self, tmp_path, monkeypatch):
        """f23 : revenir sur HP2 dans Personnages relisait HPModels.u entier (37 Mo)."""
        from src.core import maillages_ue1
        (tmp_path / "System").mkdir()
        (tmp_path / "System" / "HPModels.u").write_bytes(b"\0" * 64)
        lus = []
        modele = maillages_ue1.Maillage((), (), ())
        monkeypatch.setattr(maillages_ue1, "maillage", lambda chemin, nom: lus.append(nom) or modele)
        monkeypatch.setattr(maillages_ue1, "textures", lambda chemin, m: {})
        monkeypatch.setattr(maillages_ue1, "animation", lambda chemin, nom: None)
        maillages_ue1.liberer()
        fiche = encyclopedie.Fiche("a", "A", "b", "c", None, encyclopedie.ModeleJeu("System/HPModels.u", "skHarry"))
        dossier = tmp_path / "System"
        premier = maillages_ue1.de_la_fiche(dossier, fiche)
        assert maillages_ue1.de_la_fiche(dossier, fiche) is premier and lus == ["skHarry"]
        maillages_ue1.liberer()                 # un jeu démarre
        maillages_ue1.de_la_fiche(dossier, fiche)
        assert lus == ["skHarry", "skHarry"]
        maillages_ue1.liberer()
