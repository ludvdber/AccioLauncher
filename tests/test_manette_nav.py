"""Naviguer dans le launcher à la manette.

Aucun test ne lit une vraie manette (conftest._jamais_la_vraie_manette rend un
lecteur muet) : la logique se teste sur des relevés fabriqués, dont ceux de la
DS4 de Ludo (054C:09CC, 2026-10-03), et l'interface sur de vrais widgets avec
un faux lecteur.
"""
import ctypes
import struct
import sys

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QApplication, QDialog, QLineEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from src.core import manette_lecture as lec
from src.core.manette_lecture import Etat, Repetition


class TestPov:
    @pytest.mark.parametrize("pov, attendu", [
        (0, lec.HAUT), (9000, lec.DROITE), (18000, lec.BAS), (27000, lec.GAUCHE),
        (4500, lec.DROITE), (13500, lec.BAS), (31500, lec.HAUT), (3000, lec.HAUT),
    ])
    def test_une_seule_direction(self, pov, attendu):
        assert lec.directions_du_pov(pov) == {attendu}

    def test_centre(self):
        assert lec.directions_du_pov(0xFFFF) == frozenset()


def _caps():
    caps = lec._JOYCAPSW()
    caps.wXmax = caps.wYmax = caps.wRmax = 65535
    return caps


def _info(boutons=0, pov=0xFFFF, x=32767, y=32767, r=32767):
    info = lec._JOYINFOEX()
    info.dwButtons, info.dwPOV, info.dwXpos, info.dwYpos, info.dwRpos = boutons, pov, x, y, r
    return info


class TestWinmm:
    def test_ds4_croix_valide_rond_revient(self):
        """Numéros VUS sur la DS4 de Ludo : croix = bouton 2 (bit 1), rond = 3 (bit 2)."""
        assert lec.etat_winmm(_info(1 << 1), _caps(), lec.PLAYSTATION).appuis == {lec.VALIDER}
        assert lec.etat_winmm(_info(1 << 2), _caps(), lec.PLAYSTATION).appuis == {lec.RETOUR}
        # Carré (bouton 1) ne fait rien sur une PlayStation…
        assert lec.etat_winmm(_info(1 << 0), _caps(), lec.PLAYSTATION).appuis == frozenset()

    def test_xbox_a_valide_b_revient(self):
        assert lec.etat_winmm(_info(1 << 0), _caps(), lec.XBOX).appuis == {lec.VALIDER}
        assert lec.etat_winmm(_info(1 << 1), _caps(), lec.XBOX).appuis == {lec.RETOUR}

    def test_l1_r1_et_croix_directionnelle(self):
        e = lec.etat_winmm(_info((1 << 4) | (1 << 5), pov=27000), _caps(), lec.PLAYSTATION)
        assert e.appuis == {lec.PRECEDENT, lec.SUIVANT, lec.GAUCHE}

    def test_axes_normalises(self):
        """Repos de la DS4 de Ludo : R 31 743 → à peine -3 %, sous la zone morte."""
        e = lec.etat_winmm(_info(x=0, y=65535, r=31743), _caps(), lec.PLAYSTATION)
        assert e.stick_x == -1.0 and e.stick_y == 1.0
        assert lec.defilement_utile(e.defilement) == 0.0

    def test_axe_sans_course_ne_divise_pas_par_zero(self):
        assert lec.etat_winmm(_info(), lec._JOYCAPSW(), lec.XBOX).stick_x == 0.0


class TestPeripheriquesDeJeu:
    @pytest.mark.parametrize("page, usage, attendu", [
        (1, 4, True), (1, 5, True), (1, 8, True), (2, 2, True), (5, 1, True),
        (1, 2, False), (1, 6, False), (12, 1, False), (0xFF00, 1, False)])
    def test_ce_qui_est_une_manette(self, page, usage, attendu):
        assert lec.est_de_jeu(page, usage) is attendu

    @pytest.mark.skipif(sys.platform != "win32", reason="Raw Input")
    def test_les_structures_ont_la_taille_de_windows(self):
        assert ctypes.sizeof(lec._RAWINPUTDEVICELIST) == 2 * ctypes.sizeof(ctypes.c_void_p)
        assert ctypes.sizeof(lec._RID_DEVICE_INFO) == 32
        assert lec.peripheriques_de_jeu() is not None

    @pytest.mark.skipif(sys.platform != "win32", reason="WinMM")
    @pytest.mark.parametrize("vus, sondes", [(frozenset(), 0), (frozenset({"054C:09CC"}), 16), (None, 16)])
    def test_winmm_n_est_pas_touche_sans_manette(self, monkeypatch, vus, sondes):
        """#132 : le launcher s'est arrêté dans WinMM chez un joueur sans manette. Windows muet : on sonde."""
        monkeypatch.setattr(lec, "peripheriques_de_jeu", lambda: vus)
        lecteur = lec.LecteurWindows()
        appels = []
        monkeypatch.setattr(lecteur, "_lire_un", lambda ident: appels.append(ident))
        lecteur.lire(10.0)
        assert len(appels) == sondes


class TestStick:
    def test_seuil_et_hysteresis(self):
        assert lec.directions_du_stick(0.5, 0, frozenset()) == frozenset()
        assert lec.directions_du_stick(0.7, 0, frozenset()) == {lec.DROITE}
        # Allumée, elle tient jusqu'à 40 % : un stick près du seuil ne clignote pas.
        assert lec.directions_du_stick(0.5, 0, frozenset({lec.DROITE})) == {lec.DROITE}
        assert lec.directions_du_stick(0.3, 0, frozenset({lec.DROITE})) == frozenset()

    def test_diagonale_l_axe_le_plus_pousse(self):
        assert lec.directions_du_stick(-0.7, 0.9, frozenset()) == {lec.BAS}
        assert lec.directions_du_stick(-0.9, -0.7, frozenset()) == {lec.GAUCHE}

    def test_diagonale_tenue_ne_bascule_pas_au_bruit(self):
        """Grand audit, constat 12 : pile en diagonale, un centième de bruit
        faisait alterner droite et bas à chaque lecture, chaque bascule étant un
        nouvel appui. La direction allumée garde son axe tant que l'autre ne la
        dépasse pas nettement."""
        r = Repetition()
        actions = []
        for k in range(20):
            bruit = 0.01 if k % 2 else -0.01
            actions += r.actions(Etat(stick_x=0.70 + bruit, stick_y=0.70 - bruit), k * 0.016)
        assert len(actions) == 1          # le premier échantillon décide, puis plus rien
        # Un vrai changement de direction passe toujours.
        assert lec.directions_du_stick(0.2, 0.9, frozenset({lec.DROITE})) == {lec.BAS}
        assert lec.directions_du_stick(-0.8, 0.1, frozenset({lec.DROITE})) == {lec.GAUCHE}

    def test_defilement(self):
        assert lec.defilement_utile(0.2) == 0.0
        assert lec.defilement_utile(1.0) == 1.0
        assert lec.defilement_utile(-1.0) == -1.0


class TestRepetition:
    def test_un_appui_une_action(self):
        r = Repetition()
        assert r.actions(Etat(frozenset({lec.VALIDER})), 0.0) == [lec.VALIDER]
        assert r.actions(Etat(frozenset({lec.VALIDER})), 5.0) == []     # tenu : pas de répétition
        assert r.actions(Etat(), 5.1) == []                              # rien au relâchement
        assert r.actions(Etat(frozenset({lec.VALIDER})), 5.2) == [lec.VALIDER]

    def test_une_direction_tenue_repete_comme_une_touche(self):
        r = Repetition()
        tenu = Etat(frozenset({lec.DROITE}))
        assert r.actions(tenu, 0.0) == [lec.DROITE]
        assert r.actions(tenu, 0.39) == []
        assert r.actions(tenu, 0.40) == [lec.DROITE]
        assert r.actions(tenu, 0.50) == []
        assert r.actions(tenu, 0.51) == [lec.DROITE]

    def test_le_stick_repete_aussi(self):
        r = Repetition()
        assert r.actions(Etat(stick_y=1.0), 0.0) == [lec.BAS]
        assert r.actions(Etat(stick_y=1.0), 0.4) == [lec.BAS]

    def test_reprendre_rend_muet_ce_qui_est_deja_tenu(self):
        """Retour d'un jeu, croix encore enfoncée : elle n'agit pas dans le launcher."""
        r = Repetition()
        r.reprendre(Etat(frozenset({lec.VALIDER, lec.DROITE})))
        assert r.actions(Etat(frozenset({lec.VALIDER, lec.DROITE})), 0.0) == []
        assert r.actions(Etat(frozenset({lec.VALIDER, lec.DROITE})), 9.0) == []
        assert r.actions(Etat(frozenset({lec.VALIDER, lec.RETOUR})), 9.1) == [lec.RETOUR]
        assert r.actions(Etat(), 9.2) == []
        assert r.actions(Etat(frozenset({lec.VALIDER})), 9.3) == [lec.VALIDER]


def test_deux_manettes_naviguent_ensemble():
    e = lec.fusionner([Etat(frozenset({lec.VALIDER}), stick_x=0.2),
                       Etat(frozenset({lec.RETOUR}), stick_x=-0.9)])
    assert e.appuis == {lec.VALIDER, lec.RETOUR} and e.stick_x == -0.9
    assert lec.fusionner([]) == Etat()


def _evenement(type_, numero, valeur):
    return struct.pack("<IhBB", 0, valeur, type_, numero)


class TestLinux:
    AXES = {0: lec.ABS_X, 1: lec.ABS_Y, 4: lec.ABS_RY, 6: lec.ABS_HAT0X, 7: lec.ABS_HAT0Y}

    def test_evenements(self):
        m = lec.ManetteJs(axes=self.AXES)
        m.appliquer(_evenement(lec.JS_EVENT_BUTTON | lec.JS_EVENT_INIT, 0, 0)
                    + _evenement(lec.JS_EVENT_BUTTON, 0, 1)
                    + _evenement(lec.JS_EVENT_AXIS, 6, -32767)
                    + _evenement(lec.JS_EVENT_AXIS, 4, 32767)
                    + b"\x01\x02")                         # morceau d'événement : ignoré
        e = m.etat()
        assert e.appuis == {lec.VALIDER, lec.GAUCHE} and e.defilement == 1.0

    def test_axe_inconnu_ignore_et_diagonale_horizontale(self):
        m = lec.ManetteJs(axes=self.AXES)
        m.appliquer(_evenement(lec.JS_EVENT_AXIS, 9, 32767)
                    + _evenement(lec.JS_EVENT_AXIS, 6, 32767)
                    + _evenement(lec.JS_EVENT_AXIS, 7, 32767))
        assert m.etat().appuis == {lec.DROITE}

    def test_lecteur_sur_un_faux_dossier(self, tmp_path):
        """Un fichier ordinaire : `read` rend tout puis rien, et l'ioctl échoue → axes par défaut."""
        (tmp_path / "js0").write_bytes(_evenement(lec.JS_EVENT_BUTTON, 1, 1))
        (tmp_path / "event3").write_bytes(b"")             # pas un js : jamais ouvert
        lecteur = lec.LecteurLinux(tmp_path)
        try:
            assert lecteur.lire(0.0).appuis == {lec.RETOUR}
            assert lecteur.nombre() == 1
            lecteur._dossier = tmp_path / "debranchee"     # Windows verrouille un fichier ouvert
            assert lecteur.lire(5.0) == Etat() and lecteur.nombre() == 0
        finally:
            for fd, _ in lecteur._ouvertes.values():
                import os
                os.close(fd)

    def test_dossier_absent(self, tmp_path):
        assert lec.LecteurLinux(tmp_path / "rien").lire(0.0) == Etat()


def test_lecteur_muet():
    m = lec.LecteurMuet()
    m.prechauffer()
    assert m.lire(0.0) == Etat() and m.nombre() == 0


# ──────────────────── Interface ────────────────────

class _FauxLecteur:
    def __init__(self):
        self.etat = Etat()

    def prechauffer(self):
        pass

    def lire(self, _maintenant):
        return self.etat

    def nombre(self):
        return 1


@pytest.fixture
def nav(qtbot):
    from src.ui.manette_nav import NavigationManette
    temps = [0.0]
    n = NavigationManette(QApplication.instance(), _FauxLecteur(), horloge=lambda: temps[0])
    n.temps = temps
    yield n
    n.set_actif(False)
    n.deleteLater()


@pytest.fixture
def fenetre(qtbot):
    w = QWidget()
    lay = QVBoxLayout(w)
    boutons = [QPushButton(f"b{i}") for i in range(3)]
    for b in boutons:
        lay.addWidget(b)
    qtbot.addWidget(w)
    w.show()
    w.activateWindow()
    qtbot.waitUntil(lambda: QApplication.activeWindow() is w)
    boutons[0].setFocus(Qt.FocusReason.OtherFocusReason)
    qtbot.waitUntil(boutons[0].hasFocus)
    return w, boutons


class TestNavigation:
    def test_bas_et_haut_deplacent_le_focus_avec_l_anneau(self, nav, fenetre):
        _w, b = fenetre
        nav.agir(lec.BAS)
        assert b[1].hasFocus()
        nav.agir(lec.HAUT)
        assert b[0].hasFocus()

    def test_valider_appuie_sur_le_bouton(self, nav, fenetre, qtbot):
        _w, b = fenetre
        with qtbot.waitSignal(b[0].clicked, timeout=1000):
            nav.agir(lec.VALIDER)

    def test_retour_ferme_le_dialogue(self, nav, qtbot):
        d = QDialog()
        qtbot.addWidget(d)
        d.show()
        d.activateWindow()
        qtbot.waitUntil(lambda: QApplication.activeWindow() is d)
        with qtbot.waitSignal(d.rejected, timeout=1000):
            nav.agir(lec.RETOUR)

    def test_un_champ_texte_valide_par_entree_sans_ecrire_d_espace(self, nav, qtbot):
        w = QWidget()
        champ = QLineEdit(w)
        qtbot.addWidget(w)
        w.show()
        w.activateWindow()
        qtbot.waitUntil(lambda: QApplication.activeWindow() is w)
        champ.setFocus()
        qtbot.waitUntil(champ.hasFocus)
        with qtbot.waitSignal(champ.returnPressed, timeout=1000):
            nav.agir(lec.VALIDER)
        assert champ.text() == ""

    def test_lecture_complete_et_retour_de_jeu(self, nav, fenetre, qtbot):
        """Premier relevé : on note ce qui est tenu, sans agir ; ensuite, l'appui agit."""
        _w, b = fenetre
        nav._lecteur.etat = Etat(frozenset({lec.BAS}))
        nav._lire()
        assert b[0].hasFocus()                 # tenu au retour : muet
        nav._lecteur.etat = Etat()
        nav.temps[0] = 1.0
        nav._lire()
        nav._lecteur.etat = Etat(frozenset({lec.BAS}))
        nav.temps[0] = 1.1
        nav._lire()
        assert b[1].hasFocus()

    def test_stick_droit_fait_defiler(self, nav, qtbot):
        zone = QScrollArea()
        contenu = QWidget()
        contenu.setMinimumHeight(3000)
        bouton = QPushButton("dans la zone", contenu)
        zone.setWidget(contenu)
        zone.resize(200, 200)
        qtbot.addWidget(zone)
        zone.show()
        bouton.setFocus()
        nav._reprendre = False
        nav._lecteur.etat = Etat(defilement=1.0)
        nav._lire()
        assert zone.verticalScrollBar().value() > 0

    def test_arret_quand_desactive(self, nav):
        nav.set_actif(True)
        nav.set_actif(False)
        assert not nav._timer.isActive() and not nav.actif

    def test_sans_cible_rien_ne_casse(self, nav, monkeypatch):
        from src.ui import manette_nav
        monkeypatch.setattr(manette_nav.NavigationManette, "_cible", staticmethod(lambda: None))
        nav.agir(lec.VALIDER)


def test_la_suite_ne_lit_jamais_la_vraie_manette():
    assert isinstance(lec.lecteur(), lec.LecteurMuet)


def _boutons_de_fenetre(fenetre):
    """Réduire, agrandir, fermer : les QPushButton nus de la barre du haut."""
    from src.ui.title_bar import TitleBar, _BoutonFenetre
    return fenetre.findChild(TitleBar).findChildren(_BoutonFenetre)


class TestDansLaVraieFenetre:
    """Ce que Ludo a vécu le 2026-10-07 avec sa DS4, rejoué sur la vraie fenêtre.

    La croix au démarrage RÉDUISAIT le launcher (le focus était sur « Réduire »
    de la barre de titre) ; une fois sur la barre de volume, plus rien n'en
    faisait sortir et chaque direction changeait le volume.
    """

    @pytest.fixture
    def fenetre_reelle(self, make_window, qtbot, nav):
        win = make_window()
        win.show()
        win.activateWindow()
        qtbot.waitUntil(lambda: QApplication.activeWindow() is win, timeout=3000)
        return win

    def test_les_boutons_de_fenetre_ne_sont_pas_dans_l_anneau(self, fenetre_reelle):
        boutons = _boutons_de_fenetre(fenetre_reelle)
        assert len(boutons) == 3
        assert all(b.focusPolicy() == Qt.FocusPolicy.NoFocus for b in boutons)

    def test_les_onglets_sont_dans_l_anneau(self, fenetre_reelle):
        assert fenetre_reelle._btn_stats.focusPolicy() != Qt.FocusPolicy.NoFocus

    def test_la_croix_au_demarrage_lance_l_action_principale(self, fenetre_reelle, nav, qtbot):
        """Le premier focus est sur l'action du jeu (audit UI, 2026-11-13) : la croix la presse."""
        panneau = fenetre_reelle._detail._action_panel
        qtbot.waitUntil(lambda: QApplication.focusWidget() is not None
                        and QApplication.focusWidget().objectName() in ("btnPlay", "btnImport"))
        bouton = QApplication.focusWidget()
        appels = []
        bouton.clicked.connect(lambda: appels.append(1))
        panneau.blockSignals(True)          # la page d'import ne s'ouvre pas
        try:
            nav.agir(lec.VALIDER)
        finally:
            panneau.blockSignals(False)
        assert appels == [1]
        assert fenetre_reelle.isVisible() and not fenetre_reelle.isMinimized()

    def test_aucun_appui_vers_le_bas_ne_tombe_sur_la_fenetre(self, fenetre_reelle, nav):
        boutons = _boutons_de_fenetre(fenetre_reelle)
        for _ in range(30):
            nav.agir(lec.BAS)
            assert QApplication.focusWidget() not in boutons
        assert fenetre_reelle.isVisible() and not fenetre_reelle.isMinimized()

    def test_on_sort_d_un_curseur_horizontal_sans_changer_sa_valeur(self, nav, qtbot):
        from PyQt6.QtWidgets import QSlider
        w = QWidget()
        lay = QVBoxLayout(w)
        curseur = QSlider(Qt.Orientation.Horizontal)
        curseur.setValue(50)
        apres = QPushButton("après")
        lay.addWidget(curseur)
        lay.addWidget(apres)
        qtbot.addWidget(w)
        w.show()
        w.activateWindow()
        qtbot.waitUntil(lambda: QApplication.activeWindow() is w)
        curseur.setFocus()
        qtbot.waitUntil(curseur.hasFocus)
        nav.agir(lec.BAS)
        assert apres.hasFocus() and curseur.value() == 50
        nav.agir(lec.HAUT)
        nav.agir(lec.DROITE)                     # ← → règlent toujours la valeur
        assert curseur.value() > 50

    def test_on_sort_du_rail_des_parametres(self, fenetre_reelle, nav, qtbot):
        """Le rail était une QListWidget : ↑/↓ y restaient, la page hors d'atteinte."""
        fenetre_reelle._on_settings()
        page = fenetre_reelle._pages.page
        rail = page._nav
        rail.boutons[0].setFocus(Qt.FocusReason.OtherFocusReason)
        qtbot.waitUntil(rail.boutons[0].hasFocus, timeout=3000)
        for _ in range(rail.count()):
            nav.agir(lec.BAS)
        focus = QApplication.focusWidget()
        assert page._pages.isAncestorOf(focus), focus
        assert rail.currentRow() == 0, "passer ne change pas de rubrique"
        fenetre_reelle._pages.fermer()

    def test_a_choisit_une_rubrique_du_rail(self, fenetre_reelle, nav, qtbot):
        fenetre_reelle._on_settings()
        page = fenetre_reelle._pages.page
        page._nav.boutons[3].setFocus(Qt.FocusReason.OtherFocusReason)
        qtbot.waitUntil(page._nav.boutons[3].hasFocus, timeout=3000)
        nav.agir(lec.VALIDER)
        assert page._nav.currentRow() == 3 and page._pages.currentIndex() == 3
        fenetre_reelle._pages.fermer()

    def test_un_rail_exclusif_s_atteint_en_entier_et_se_quitte_par_ses_bords(self, nav, qtbot):
        """Audit du 2026-11-13 : un groupe exclusif (rail des Paramètres et des Réglages,
        emplacements du folio…) n'est qu'UN arrêt de Tab ; à la manette, ↓ sautait
        de la première rubrique dans la page : « Intégrations », où se règle la
        manette elle-même, restait hors d'atteinte.

        Le filtre de focus est posé, comme au démarrage (`main.py`) : sans lui, ↑ depuis la page
        rentrait par le DERNIER choix, et ce test ne passait que s'il tournait avant un test qui
        le posait (`test_focus_visible`), dans le même processus (audit du 2026-11-18)."""
        from PyQt6.QtWidgets import QButtonGroup
        from src.ui import focus_visible
        focus_visible.install(QApplication.instance())
        w = QWidget()
        lay = QVBoxLayout(w)
        groupe = QButtonGroup(w)
        groupe.setExclusive(True)
        rail = []
        for nom in ("Général", "Son et image", "Intégrations", "À propos"):
            b = QPushButton(nom)
            b.setCheckable(True)
            groupe.addButton(b)
            lay.addWidget(b)
            rail.append(b)
        apres = QPushButton("Ouvrir")
        lay.addWidget(apres)
        rail[0].setChecked(True)
        qtbot.addWidget(w)
        w.show()
        w.activateWindow()
        qtbot.waitUntil(lambda: QApplication.activeWindow() is w)
        rail[0].setFocus(Qt.FocusReason.OtherFocusReason)
        qtbot.waitUntil(rail[0].hasFocus)
        for attendu in rail[1:]:
            nav.agir(lec.BAS)
            assert attendu.hasFocus(), QApplication.focusWidget().text()
        nav.agir(lec.BAS)                        # dernier choix : on sort vers la page
        assert apres.hasFocus()
        nav.agir(lec.HAUT)
        assert rail[0].hasFocus(), "on rentre dans le rail par la rubrique cochée"
        assert rail[0].isChecked(), "passer ne change pas de rubrique : A choisit"

    def test_on_sort_de_la_liste_des_copies_par_ses_extremites(self, nav, qtbot):
        from src.core.game_data import GameData
        from src.ui.copies_dialog import CopiesDialog
        jeu = GameData(id="hp2", name="Harry Potter II", year=2002, description="",
                       developer="", executable="HP2/system/Game.exe", cover_image="",
                       latest_version="1.0", recommended_version="1.0")
        dlg = CopiesDialog(jeu)
        qtbot.addWidget(dlg)
        dlg._liste.clear()
        dlg._liste.addItems(["a", "b", "c"])
        dlg.show()
        dlg.activateWindow()
        qtbot.waitUntil(lambda: QApplication.activeWindow() is dlg, timeout=3000)
        dlg._liste.setFocus()
        qtbot.waitUntil(dlg._liste.hasFocus, timeout=3000)

        dlg._liste.setCurrentRow(0)
        nav.agir(lec.BAS)                        # au milieu : ↓ reste une flèche
        assert dlg._liste.hasFocus() and dlg._liste.currentRow() == 1
        dlg._liste.setCurrentRow(2)
        nav.agir(lec.BAS)                        # dernière ligne : vers les boutons
        assert not dlg._liste.hasFocus() and dlg._liste.currentRow() == 2

        dlg._liste.setFocus()
        qtbot.waitUntil(dlg._liste.hasFocus, timeout=3000)
        dlg._liste.setCurrentRow(0)
        nav.agir(lec.HAUT)                       # première ligne : on remonte d'un cran
        assert not dlg._liste.hasFocus() and dlg._liste.currentRow() == 0

    def test_un_menu_ouvert_garde_ses_fleches(self, nav, qtbot):
        """La liste d'une QComboBox ouverte est aussi une QAbstractItemView : on n'en sort pas."""
        from PyQt6.QtWidgets import QComboBox
        w = QWidget()
        lay = QVBoxLayout(w)
        liste = QComboBox()
        liste.addItems(["8x", "4x"])
        lay.addWidget(liste)
        lay.addWidget(QPushButton("après"))
        qtbot.addWidget(w)
        w.show()
        w.activateWindow()
        qtbot.waitUntil(lambda: QApplication.activeWindow() is w)
        liste.setFocus()
        qtbot.waitUntil(liste.hasFocus)
        liste.showPopup()
        qtbot.waitUntil(lambda: QApplication.activePopupWidget() is not None)
        vue = liste.view()
        vue.setCurrentIndex(vue.model().index(1, 0))
        nav.agir(lec.BAS)
        assert QApplication.activePopupWidget() is not None
        liste.hidePopup()

    def test_une_grille_garde_ses_fleches_haut_bas(self, nav, qtbot):
        """Constat tra2 : dans la grille des captures, ↓ envoyait Tab (la voisine
        de droite) au lieu de la rangée du dessous."""
        from src.ui.manette_nav import GARDE_FLECHES

        class _Case(QPushButton):
            def __init__(self):
                super().__init__("case")
                self.touches = []

            def keyPressEvent(self, event):
                self.touches.append(event.key())
                event.accept()

        w = QWidget()
        lay = QVBoxLayout(w)
        case = _Case()
        case.setProperty(GARDE_FLECHES, True)
        apres = QPushButton("après")
        lay.addWidget(case)
        lay.addWidget(apres)
        qtbot.addWidget(w)
        w.show()
        w.activateWindow()
        qtbot.waitUntil(lambda: QApplication.activeWindow() is w)
        case.setFocus()
        qtbot.waitUntil(case.hasFocus)
        nav.agir(lec.BAS)
        nav.agir(lec.HAUT)
        assert case.hasFocus() and case.touches == [Qt.Key.Key_Down, Qt.Key.Key_Up]
        case.setProperty(GARDE_FLECHES, False)
        nav.agir(lec.BAS)
        assert apres.hasFocus(), "sans la propriété : Tab, comme avant"

    def test_une_liste_fermee_ne_change_pas_en_passant(self, nav, qtbot):
        from PyQt6.QtWidgets import QComboBox
        w = QWidget()
        lay = QVBoxLayout(w)
        liste = QComboBox()
        liste.addItems(["8x", "4x", "aucun"])
        apres = QPushButton("après")
        lay.addWidget(liste)
        lay.addWidget(apres)
        qtbot.addWidget(w)
        w.show()
        w.activateWindow()
        qtbot.waitUntil(lambda: QApplication.activeWindow() is w)
        liste.setFocus()
        qtbot.waitUntil(liste.hasFocus)
        nav.agir(lec.BAS)
        assert apres.hasFocus() and liste.currentIndex() == 0


class TestMiseEnEvidence:
    """Ludo, 2026-10-07, à la manette : « tout n'est pas mis en évidence clairement,
    surtout côté paramètres graphiques et dropdown ». Quatre causes, mesurées sur capture."""

    def test_le_focus_d_ouverture_s_allume_au_premier_appui(self, nav, fenetre):
        from src.ui.focus_visible import PROPRIETE
        _w, b = fenetre                       # focus posé SANS le clavier : pas d'anneau
        assert not b[0].property(PROPRIETE)
        nav.agir(lec.RETOUR)                  # un appui qui ne déplace pas le focus
        assert b[0].hasFocus() and b[0].property(PROPRIETE)

    def test_la_ligne_choisie_d_une_liste_obeit_au_style(self, qtbot):
        from PyQt6.QtWidgets import QStyledItemDelegate
        from src.ui.settings_panel import _COMBO_STYLE
        from src.ui.utils import liste_deroulante
        liste = liste_deroulante()
        qtbot.addWidget(liste)
        liste.setStyleSheet(_COMBO_STYLE)
        # Le délégué standard, qui lit la feuille de style. Celui d'une QComboBox
        # nue (QComboMenuDelegate) ignore ::item:selected : la ligne choisie
        # restait du même bleu que les autres.
        assert isinstance(liste.view().itemDelegate(), QStyledItemDelegate)
        assert "::item:selected" in _COMBO_STYLE

    def test_l_anneau_de_l_interrupteur_est_hors_de_la_piste(self, qtbot):
        from src.ui.toggle_switch import ToggleSwitch
        t = ToggleSwitch(True)
        qtbot.addWidget(t)
        # Or sur or quand il était dans la piste : il faut de la place autour.
        assert t.width() >= t._TRACK_W + 6 and t.height() >= t._TRACK_H + 6

    def test_une_zone_defilante_n_est_pas_un_arret(self, qtbot):
        from src.ui.utils import zone_defilable
        zone = zone_defilable(QWidget())
        qtbot.addWidget(zone)
        assert zone.focusPolicy() == Qt.FocusPolicy.NoFocus
