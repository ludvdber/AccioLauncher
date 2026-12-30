"""Le folio de HP1 : lecture de la sauvegarde, textes du jeu, page.

Les sauvegardes sont FABRIQUÉES sur le modèle relevé chez Ludo le 2026-10-14
(bloc texte d'Harry au milieu d'un binaire, `GameSaveInfoN` à côté).
"""

from dataclasses import replace
import os
import struct
from datetime import datetime
from pathlib import Path

import pytest

from src.core import folio
from src.core.i18n import set_language
from src.core.formatting import date_locale
from tests.test_textures_ue1 import _compact

BLOC = (b"\x00\x01\x07Player\x00u\nClass=HarryPotter.Harry Name=Harry0\r\n{\r\n"
        b"numHousePointsHarry=155\r\nnumHousePointsGryffindor=155\r\n"
        b"numHousePointsSlytherin=173\r\nnumHousePointsHufflepuff=93\r\n"
        b"numHousePointsRavenclaw=111\r\nnumBeans=112\r\n"
        b"WizardCards[0]=(bHasCard=True)\r\nWizardCards[3]=(bHasCard=True)\r\n"
        b"WizardCards[24]=(bHasCard=True)\r\nWizardCards[25]=(bHasCard=True)\r\n"
        b"Weapon=baseWand4\r\nbaseWand'LEV_TUT3B.baseWand4'\r\n}\r\n"
        b"Class=HPBase.baseWand Name=baseWand4\r\n{\r\n}\r\n\x00x\x1c")

MENU = ("[Wizards]\r\n"
        "wizard_card_new_01=Merlin. Moyen Age, dates inconnues. Le plus célèbre sorcier.\r\n"
        "wizard_card_new_04=Albus Dumbledore.  ??? - vit encore. Directeur.\r\n"
        "wizard_card_new_28=Hengist de Woodcroft. Moyen Age. Ecosse. fondant.\r\n"
        "wizard_card_new_28b=Hengist de Woodcroft. Moyen Age. Ecosse, fondant.\r\n"
        "title_lev2_hogfront=Parc de Poudlard\r\n"
        "[Autre]\r\nwizard_card_new_01=\r\ntitle_lev2_hogfront=\r\n")


def _info(niveau: bytes) -> bytes:
    return b"~\x00\x00\x00\x00\x00\x00\x00\x9b\x00\x00\x00\xff\xff\xff\xff" + \
        bytes([len(niveau) + 1]) + niveau + b"\x00"


def _save(dossier: Path, n: int, contenu: bytes, niveau: bytes, quand: datetime) -> Path:
    dossier.mkdir(parents=True, exist_ok=True)
    chemin = dossier / f"Save{n}.usa"
    chemin.write_bytes(b"\x00" * 300 + contenu + b"\x00" * 300)
    (dossier / f"GameSaveInfo{n}").write_bytes(_info(niveau))
    os.utime(chemin, (quand.timestamp(), quand.timestamp()))
    return chemin


class TestLecture:
    def test_le_bloc_d_harry(self):
        bloc = folio.lire_bloc_hp1(BLOC)
        assert bloc["points"] == {"gryffondor": 155, "serpentard": 173,
                                  "serdaigle": 111, "poufsouffle": 93}
        assert bloc["dragees"] == 112 and bloc["points_harry"] == 155
        assert bloc["cartes"] == frozenset({1, 4, 25}), "emplacements 1 à 25, le 26e est ignoré"

    def test_sans_bloc_rien_n_est_invente(self):
        assert folio.lire_bloc_hp1(b"\x00" * 1000) is None

    def test_une_propriete_absente_vaut_zero(self):
        """Unreal n'écrit que ce qui diffère de la valeur par défaut."""
        bloc = folio.lire_bloc_hp1(b"Class=HarryPotter.Harry Name=Harry0\r\n{\r\nnumBeans=3\r\n}")
        assert bloc["points"][folio.SERDAIGLE] == 0 and bloc["cartes"] == frozenset()

    def test_le_niveau_de_game_save_info(self, tmp_path):
        info = tmp_path / "GameSaveInfo0"
        info.write_bytes(_info(b"LEV2_HOGFRONT"))
        assert folio.niveau_hp1(info) == "LEV2_HOGFRONT"
        info.write_bytes(b"\x00" * 12 + b"\xff\xff\xff\xff\x09Lev_Tut1\x00")
        assert folio.niveau_hp1(info) == "Lev_Tut1"

    def test_un_point_de_sauvegarde_garde_son_niveau(self, tmp_path):
        """`savePointID` vaut -1 hors d'un point : ses quatre FF ne sont pas un
        marqueur, et un point à 2 ne doit pas effacer le niveau."""
        info = tmp_path / "GameSaveInfo0"
        info.write_bytes(b"\x00" * 12 + b"\x02\x00\x00\x00\x0eLEV2_HOGFRONT\x00")
        assert folio.info_hp1(info) == ("LEV2_HOGFRONT", 2)
        info.write_bytes(_info(b"Lev_Tut1"))
        assert folio.info_hp1(info) == ("Lev_Tut1", -1)

    @pytest.mark.parametrize("brut", [b"", b"\xff\xff\xff\xff", b"\xff\xff\xff\xff\x05a/b\x00x"])
    def test_un_info_fautif_rend_vide(self, tmp_path, brut):
        info = tmp_path / "GameSaveInfo0"
        info.write_bytes(brut)
        assert folio.niveau_hp1(info) == ""

    def test_l_image_du_menu_de_chargement(self, tmp_path):
        """`FESlotPage.uc` : niveau ET point, puis le niveau, puis l'image par
        défaut ; casse ignorée, comme le jeu."""
        jeu = tmp_path / "HP1"
        (jeu / "System").mkdir(parents=True)
        images = jeu / "save"
        images.mkdir()
        for nom in ("SGS lev2_hogfront.bmp", "SGS lev2_hogfront2.bmp", "DefaultGameSnap.bmp"):
            (images / nom).write_bytes(b"BM")
        docs = tmp_path / "Save"
        docs.mkdir()
        save = docs / "Save0.usa"
        save.write_bytes(b"")
        info = docs / "GameSaveInfo0"
        info.write_bytes(_info(b"LEV2_HOGFRONT"))
        assert folio.image_sauvegarde_hp1(jeu / "System", save).name == "SGS lev2_hogfront.bmp"
        info.write_bytes(b"\x00" * 12 + b"\x02\x00\x00\x00\x0eLEV2_HOGFRONT\x00")
        assert folio.image_sauvegarde_hp1(jeu / "System", save).name == "SGS lev2_hogfront2.bmp"
        info.write_bytes(_info(b"Lev5_Final"))
        assert folio.image_sauvegarde_hp1(jeu / "System", save).name == "DefaultGameSnap.bmp"
        assert folio.image_sauvegarde_hp1(tmp_path / "absent" / "System", save) is None

    def test_les_sorts_suivent_l_histoire(self):
        """Ludo est au parc (après les leçons de Flipendo, Alohomora et
        Wingardium Leviosa, avant celle d'Incendio)."""
        assert folio.sorts_hp1("LEV2_HOGFRONT") == [
            ("Flipendo", True), ("Alohomora", True), ("Wingardium Leviosa", True),
            ("Incendio", False), ("Lumos", False)]

    def test_pendant_la_lecon_le_sort_n_est_pas_affirme(self):
        assert folio.sorts_hp1("Lev_Tut1") == [(n, False) for n, _ in folio.SORTS_HP1]
        assert all(appris for _, appris in folio.sorts_hp1("Lev5_Final"))
        assert folio.sorts_hp1("Lev3_Intro")[-1] == ("Lumos", False)
        assert folio.sorts_hp1("") is None and folio.sorts_hp1("Entry") is None

    def test_emplacements_dans_l_ordre_du_menu(self, tmp_path):
        d = tmp_path / "Save"
        _save(d, 1, b"rien", b"Lev_Tut1", datetime(2026, 4, 3))
        _save(d, 0, BLOC, b"LEV2_HOGFRONT", datetime(2026, 3, 8))
        releves = folio.emplacements_hp1({p.name: p for p in d.glob("Save*.usa")})
        assert [(r.emplacement, r.lu, r.niveau) for r in releves] == [
            (1, True, "LEV2_HOGFRONT"), (2, False, "Lev_Tut1")]
        assert folio.le_plus_avance(releves).emplacement == 1

    def test_un_seul_emplacement_n_a_rien_a_departager(self, tmp_path):
        d = tmp_path / "Save"
        _save(d, 0, BLOC, b"X", datetime(2026, 3, 8))
        assert folio.le_plus_avance(folio.emplacements_hp1({"Save0.usa": d / "Save0.usa"})) is None

    def test_qui_mene(self, tmp_path):
        d = tmp_path / "Save"
        _save(d, 0, BLOC, b"X", datetime(2026, 3, 8))
        (releve,) = folio.emplacements_hp1({"Save0.usa": d / "Save0.usa"})
        assert releve.en_tete() == (folio.SERPENTARD, 18)


class TestTextesDuJeu:
    def test_cartes_et_lieux_en_windows_1252(self, tmp_path):
        system = tmp_path / "System"
        system.mkdir()
        (system / "HPmenu.fre").write_bytes(MENU.encode("cp1252"))
        (system / "HPMenu.int").write_bytes(b"wizard_card_new_01=Merlin. Medieval. Famous.\r\n")
        cartes, titres = folio.textes_hp1(folio.fichier_textes(system, "fr"))
        # L'ordre du FOLIO du jeu, pas celui du fichier de textes : l'emplacement 1
        # est Dumbledore (texte 04), le 2 Merlin (texte 01), le 20 Hengist (texte 28).
        assert cartes[2] == folio.Carte(2, "Merlin", "Moyen Age, dates inconnues",
                                        "Le plus célèbre sorcier.")
        assert cartes[1].dates == "Vit encore", "pas de « ??? » pour une naissance inconnue"
        assert cartes[20].texte == "Ecosse, fondant.", "la variante corrigée « b » l'emporte"
        assert folio.lieu(titres, "LEV2_HOGFRONT") == "Parc de Poudlard"

    def test_sans_la_langue_l_anglais(self, tmp_path):
        system = tmp_path / "System"
        system.mkdir()
        (system / "HPMenu.int").write_bytes(b"wizard_card_new_01=Merlin. Medieval. Famous.\r\n")
        assert folio.fichier_textes(system, "es").name == "HPMenu.int"

    def test_jeu_absent(self, tmp_path):
        assert folio.textes_hp1(folio.fichier_textes(tmp_path / "rien", "fr")) == ({}, {})


class TestResumeDeLaFiche:
    """Ce qui remplace la description : la dernière partie LISIBLE, et son lieu."""

    @staticmethod
    def _system(tmp_path: Path) -> Path:
        system = tmp_path / "System"
        system.mkdir()
        (system / "HPmenu.fre").write_bytes(MENU.encode("cp1252"))
        return system

    def test_la_derniere_lisible_et_son_lieu(self, tmp_path):
        saves = tmp_path / "Save"
        _save(saves, 0, BLOC, b"LEV2_HOGFRONT", datetime(2026, 3, 8))
        _save(saves, 1, b"rien", b"Lev_Tut1", datetime(2026, 10, 1))
        fichiers = {p.name: p for p in saves.glob("Save*.usa")}
        resume = folio.resume_hp1(fichiers, self._system(tmp_path), "fr")
        assert resume is not None
        assert resume.releve.emplacement == 1, "un début de jeu plus récent ne compte pas"
        assert resume.lieu == "Parc de Poudlard"

    def test_rien_de_lisible_la_description_reste(self, tmp_path):
        saves = tmp_path / "Save"
        _save(saves, 0, b"rien", b"Lev_Tut1", datetime(2026, 10, 1))
        fichiers = {p.name: p for p in saves.glob("Save*.usa")}
        assert folio.resume_hp1(fichiers, self._system(tmp_path), "fr") is None

    def test_sans_sauvegarde(self, tmp_path):
        assert folio.resume_hp1({}, self._system(tmp_path), "fr") is None

    def test_sans_les_textes_du_jeu_pas_de_lieu(self, tmp_path):
        saves = tmp_path / "Save"
        _save(saves, 0, BLOC, b"LEV2_HOGFRONT", datetime(2026, 3, 8))
        fichiers = {p.name: p for p in saves.glob("Save*.usa")}
        resume = folio.resume_hp1(fichiers, tmp_path / "absent", "fr")
        assert resume is not None and resume.lieu == ""


def _paquet_harry(props: dict[str, int], cartes: dict[int, bool] | None = None,
                  pile: bool = False, texte: bytes = b"") -> bytes:
    """Une sauvegarde FABRIQUÉE sur le modèle de `SaveN.usa` (relevé le
    2026-10-15) : un paquet Unreal dont l'export de classe `Harry` porte ses
    propriétés binaires. `texte` : le bloc de voyage, posé après le paquet."""
    noms = ["None", "HarryPotter", "Class", "Harry", "Harry0", "WizardCards",
            "WizardList", *props]
    n = {nom: i for i, nom in enumerate(noms)}
    corps = b""
    if pile:   # cadre d'état : nœud, nœud d'état, masque, action latente
        corps += _compact(0) + _compact(0) + b"\x00" * 12
    for nom, valeur in props.items():
        corps += _compact(n[nom]) + bytes([0x22]) + struct.pack("<i", valeur)
    for indice, eue in (cartes or {}).items():
        # Structure (genre 10), taille sur un octet, bit « tableau » si indice > 0.
        info = 0x5A | (0x80 if indice else 0)
        corps += (_compact(n["WizardCards"]) + bytes([info]) + _compact(n["WizardList"])
                  + bytes([5]) + (bytes([indice]) if indice else b"")
                  + struct.pack("<i", 100 + indice) + bytes([eue]))
    corps += _compact(n["None"])

    d = bytearray(b"\x00" * 36)
    pos_objet = len(d)
    d += corps
    pos_noms = len(d)
    for nom in noms:
        d += _compact(len(nom) + 1) + nom.encode() + b"\x00" + struct.pack("<I", 0)
    pos_imports = len(d)
    d += (_compact(n["HarryPotter"]) + _compact(n["Class"]) + struct.pack("<i", 0)
          + _compact(n["Harry"]))
    pos_exports = len(d)
    d += (_compact(-1) + _compact(0) + struct.pack("<i", 0) + _compact(n["Harry0"])
          + struct.pack("<I", 0x02000000 if pile else 0) + _compact(len(corps))
          + _compact(pos_objet))
    d[0:36] = struct.pack("<IIIIIIIII", 0x9E2A83C1, 69, 1, len(noms), pos_noms,
                          1, pos_exports, 1, pos_imports)
    return bytes(d) + texte


class TestActeurHarry:
    """Le bloc texte est écrit au dernier changement de niveau : 112 dragées
    quand le jeu en compte 126 (partie de Ludo, 2026-10-15). L'acteur, lui, est
    l'état au moment de la sauvegarde."""

    VALEURS = {"numHousePointsHarry": 155, "numHousePointsGryffindor": 155,
               "numHousePointsSlytherin": 173, "numHousePointsHufflepuff": 93,
               "numHousePointsRavenclaw": 111, "numBeans": 126}

    def test_l_acteur_l_emporte_sur_le_bloc_en_retard(self, tmp_path):
        chemin = tmp_path / "Save0.usa"
        chemin.write_bytes(_paquet_harry(self.VALEURS, {0: True, 3: True, 5: False},
                                         texte=BLOC))
        releve = folio.releve_hp1(chemin)
        assert releve.lu and releve.dragees == 126, "pas les 112 du bloc de voyage"
        assert releve.points == {"gryffondor": 155, "serpentard": 173,
                                 "serdaigle": 111, "poufsouffle": 93}
        assert releve.points_harry == 155
        assert releve.cartes == frozenset({1, 4}), "bHasCard faux : pas trouvée"

    def test_avec_un_cadre_d_etat(self):
        bloc = folio.lire_harry_hp1(_paquet_harry({"numBeans": 7}, pile=True))
        assert bloc["dragees"] == 7

    def test_au_tout_debut_du_jeu_rien_a_lire(self, tmp_path):
        """Save1 et Save2 de Ludo : l'acteur existe, sans aucune propriété."""
        chemin = tmp_path / "Save1.usa"
        chemin.write_bytes(_paquet_harry({}))
        assert folio.lire_harry_hp1(chemin.read_bytes()) is None
        assert not folio.releve_hp1(chemin).lu

    def test_acteur_illisible_le_bloc_en_repli(self, tmp_path):
        chemin = tmp_path / "Save0.usa"
        chemin.write_bytes(_paquet_harry(self.VALEURS)[:60] + BLOC)
        assert folio.lire_harry_hp1(chemin.read_bytes()) is None
        assert folio.releve_hp1(chemin).dragees == 112

    def test_la_sauvegarde_rapide(self, tmp_path):
        chemin = tmp_path / "Save9.usa"
        chemin.write_bytes(_paquet_harry({"numBeans": 1}))
        releve = folio.releve_hp1(chemin)
        assert releve.rapide and releve.emplacement == 10
        assert not folio.releve_hp1(_save(tmp_path, 0, BLOC, b"X", datetime(2026, 3, 8))).rapide

    def test_relu_quand_le_fichier_change(self, tmp_path):
        chemin = tmp_path / "Save0.usa"
        chemin.write_bytes(_paquet_harry({"numBeans": 1}))
        os.utime(chemin, (1_700_000_000, 1_700_000_000))
        assert folio.releve_hp1(chemin).dragees == 1
        chemin.write_bytes(_paquet_harry({"numBeans": 2}))
        os.utime(chemin, (1_700_000_100, 1_700_000_100))
        assert folio.releve_hp1(chemin).dragees == 2


pytest.importorskip("pytestqt")


@pytest.fixture
def hp1(tmp_path, monkeypatch):
    """Un HP1 installé et ses sauvegardes, dans tmp_path."""
    from src.core import sauvegardes
    from src.core.game_data import GameData
    set_language("fr")
    monkeypatch.setattr(sauvegardes, "racines", lambda: {"documents": tmp_path / "Docs"})
    jeu = GameData.from_dict({
        "id": "hp1", "name": "Harry Potter à l'École des Sorciers", "year": 2001,
        "description": "d", "developer": "d", "executable": "HP1/System/HP.exe",
        "cover_image": "c.jpg",
        "saves": {"root": "documents", "folders": ["Harry Potter/Save"],
                  "files": "Save*.usa", "first": 0}})
    system = tmp_path / "Jeux" / "HP1" / "System"
    system.mkdir(parents=True)
    (system / "HPmenu.fre").write_bytes(MENU.encode("cp1252"))
    return jeu, tmp_path / "Jeux", tmp_path / "Docs" / "Harry Potter" / "Save"


class TestVenusDuReleve:
    """Le temps de chaque sauvegarde et les succès, passés du Relevé au folio (2026-10-24)."""

    def test_plus_de_succes_au_folio(self, qtbot, hp1):
        """Ils sont dans la rubrique Défis du Carnet ; en bas du folio, ils
        faisaient double emploi (Ludo, 2026-10-27)."""
        from PyQt6.QtWidgets import QLabel
        from src.ui.folio_page import FolioPage
        jeu, install, saves = hp1
        _save(saves, 0, BLOC, b"LEV2_HOGFRONT", datetime(2026, 3, 8))
        page = FolioPage(jeu, install)
        qtbot.addWidget(page)
        assert "Succès" not in {lbl.text() for lbl in page.findChildren(QLabel)}

    def test_le_temps_de_la_sauvegarde_sur_sa_ligne(self, qtbot, hp1, monkeypatch):
        from PyQt6.QtWidgets import QLabel
        from src.core import sauvegardes
        from src.ui.folio_page import FolioPage
        jeu, install, saves = hp1
        _save(saves, 0, BLOC, b"LEV2_HOGFRONT", datetime(2026, 3, 8))
        vraies = sauvegardes.vues

        def avec_temps(*args, **kwargs):
            return [replace(v, temps=2 * 3600 + 5 * 60) for v in vraies(*args, **kwargs)]
        monkeypatch.setattr(sauvegardes, "vues", avec_temps)
        page = FolioPage(jeu, install)
        qtbot.addWidget(page)
        textes = [lbl.text() for ligne in page._lignes.values() for lbl in ligne.findChildren(QLabel)]
        assert any(t.endswith("de jeu") for t in textes), textes


class TestPage:
    def test_les_emplacements_ne_se_chevauchent_jamais(self, qtbot, hp1):
        """Audit du 2026-11-13 : empilés à même le rail, sans défilement, les
        emplacements s'imprimaient les uns sur les autres quand la hauteur manquait
        (HP1 et 4 sauvegardes à 980×660). Mesure : le bas de chaque ligne visible
        ne dépasse jamais le haut de la suivante."""
        from PyQt6.QtCore import QPoint, Qt
        from src.ui.folio_page import FolioPage
        jeu, install, saves = hp1
        for n in range(7):
            _save(saves, n, BLOC, b"LEV2_HOGFRONT", datetime(2026, 3, 1 + n))
        from PyQt6.QtWidgets import QWidget
        hote = QWidget()                    # comme dans Pages : une page ENFANT, sans taille minimale
        qtbot.addWidget(hote)
        hote.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        hote.resize(980, 560)               # la place sous la barre de titre à 980×660
        page = FolioPage(jeu, install)
        page.setParent(hote)
        page.setMinimumSize(0, 0)
        page.setGeometry(0, 0, 980, 560)
        hote.show()
        qtbot.wait(20)
        lignes = sorted(page._lignes.values(), key=lambda w: w.mapTo(page, QPoint(0, 0)).y())
        assert len(lignes) == 7
        for haut, bas in zip(lignes, lignes[1:], strict=False):
            y_fin = haut.mapTo(page, QPoint(0, haut.height())).y()
            y_debut = bas.mapTo(page, QPoint(0, 0)).y()
            assert y_fin <= y_debut, f"{y_fin} > {y_debut}"
            assert haut.height() >= haut.minimumHeight()

    def test_changer_de_partie_garde_la_carte_et_le_defilement(self, qtbot, hp1):
        """Ludo, 2026-11-13 : « pourquoi tout se redessine au lieu de garder ce qui est commun
        aux deux ? » La page se pose d'un coup, à la même hauteur, sur la même carte."""
        from src.ui.folio_page import FolioPage
        jeu, install, saves = hp1
        _save(saves, 0, BLOC, b"LEV2_HOGFRONT", datetime(2026, 3, 8))
        _save(saves, 1, BLOC, b"LEV2_HOGFRONT", datetime(2026, 10, 1))
        page = FolioPage(jeu, install)
        qtbot.addWidget(page)
        page.resize(980, 560)
        page.show()
        qtbot.wait(20)
        page._cases[4].click()
        barre = page._zone.verticalScrollBar()
        assert barre.maximum() > 0, "la page doit défiler pour que le test dise quelque chose"
        barre.setValue(barre.maximum())
        haut = barre.value()
        peintes = []
        page.setUpdatesEnabled = lambda oui, vrai=page.setUpdatesEnabled: (
            peintes.append(oui), vrai(oui))[1]
        page.choisir(1)
        # Mise en page finie AVANT de repeindre : rendre la main à la boucle montrait
        # une image aux cases serrées, puis la page sautait (audit UI, 2026-11-13).
        assert peintes == [False, True] and page.updatesEnabled()
        assert page.releve.emplacement == 1
        assert page.carte_montree == 5 and page._cases[4].isChecked()
        assert page._zone.verticalScrollBar().value() == haut

    def test_une_partie_deja_vue_n_est_pas_rebatie(self, qtbot, hp1, monkeypatch):
        """Détruire puis rebâtir la page figeait la fenêtre 0,4 à 0,75 s sur HP4 à chaque
        clic, même sur une partie déjà vue (audit UI, 2026-11-13)."""
        from src.ui.folio_page import FolioPage
        jeu, install, saves = hp1
        _save(saves, 0, BLOC, b"LEV2_HOGFRONT", datetime(2026, 3, 8))
        _save(saves, 1, BLOC, b"LEV2_HOGFRONT", datetime(2026, 10, 1))
        page = FolioPage(jeu, install)
        qtbot.addWidget(page)
        premiere = page._corps
        page.choisir(1)
        bati = []
        monkeypatch.setattr(page, "_construire", lambda r: bati.append(r))
        page.choisir(2)
        assert bati == [] and page._corps is premiere and premiere.isVisibleTo(page)
        page._cases[2].click()
        assert page.carte_montree == 3

    def test_ouvre_sur_la_derniere_jouee(self, qtbot, hp1):
        from src.ui.folio_page import FolioPage
        jeu, install, saves = hp1
        _save(saves, 0, BLOC, b"LEV2_HOGFRONT", datetime(2026, 3, 8))
        _save(saves, 1, BLOC.replace(b"numBeans=3", b"numBeans=1"), b"Lev_Tut1", datetime(2026, 10, 1))
        page = FolioPage(jeu, install)
        qtbot.addWidget(page)
        assert page.releve.emplacement == 2, "la plus récente, pas la plus avancée"

    def test_la_sauvegarde_rapide_porte_son_nom(self, qtbot, hp1):
        """`Save9.usa` (F5) : pas « Emplacement 10 », que le jeu n'a pas."""
        from src.ui.folio_page import FolioPage
        jeu, install, saves = hp1
        _save(saves, 0, BLOC, b"LEV2_HOGFRONT", datetime(2026, 3, 8))
        _save(saves, 9, BLOC, b"LEV2_HOGFRONT", datetime(2026, 3, 9))
        page = FolioPage(jeu, install)
        qtbot.addWidget(page)
        noms = [ligne.accessibleName().split(",")[0] for ligne in page._lignes.values()]
        assert noms == ["Emplacement 1", "Sauvegarde rapide"]

    def test_une_derniere_illisible_cede_a_une_lisible(self, qtbot, hp1):
        from src.ui.folio_page import FolioPage
        jeu, install, saves = hp1
        _save(saves, 0, b"rien", b"Lev_Tut1", datetime(2026, 10, 1))
        _save(saves, 1, BLOC, b"LEV2_HOGFRONT", datetime(2026, 3, 8))
        page = FolioPage(jeu, install)
        qtbot.addWidget(page)
        assert page.releve.emplacement == 2
        assert page.phrase_coupe.text() == "Serpentard mène de 18 points"
        assert page.carte_montree == 1 and page._fiche_nom.text() == "Albus Dumbledore"

    def test_une_carte_pas_trouvee_ne_se_devoile_pas(self, qtbot, hp1):
        from src.ui.folio_page import FolioPage
        jeu, install, saves = hp1
        _save(saves, 0, BLOC, b"X", datetime(2026, 3, 8))
        page = FolioPage(jeu, install)
        qtbot.addWidget(page)
        page._cases[1].click()   # emplacement 2 (Merlin), pas trouvé
        assert page._fiche_nom.text() == "Pas encore trouvée"
        assert "célèbre" not in page._fiche_texte.text()
        assert page._fiche_image.isHidden(), "l'image la dévoilerait"

    def test_la_carte_trouvee_montre_son_image_du_jeu(self, qtbot, hp1):
        from src.ui.folio_page import FolioPage
        from tests.test_textures_ue1 import paquet
        jeu, install, saves = hp1
        (install / "HP1" / "System" / "HPMenu.u").write_bytes(paquet("WizCardDumbledoreBigTexture"))
        _save(saves, 0, BLOC, b"X", datetime(2026, 3, 8))
        page = FolioPage(jeu, install)
        qtbot.addWidget(page)
        assert page.carte_montree == 1 and not page._fiche_image.isHidden()
        assert not page._fiche_image.pixmap().isNull()

    def test_sans_le_jeu_pas_d_image_mais_la_fiche(self, qtbot, hp1):
        from src.ui.folio_page import FolioPage
        jeu, install, saves = hp1
        _save(saves, 0, BLOC, b"X", datetime(2026, 3, 8))
        page = FolioPage(jeu, install)
        qtbot.addWidget(page)
        assert page._fiche_image.isHidden() and page._fiche_nom.text() == "Albus Dumbledore"

    def test_debut_de_jeu_il_le_dit(self, qtbot, hp1):
        from PyQt6.QtWidgets import QLabel
        from src.ui.folio_page import FolioPage
        jeu, install, saves = hp1
        _save(saves, 0, b"rien", b"Lev_Tut1", datetime(2026, 10, 1))
        page = FolioPage(jeu, install)
        qtbot.addWidget(page)
        textes = " ".join(lbl.text() for lbl in page.findChildren(QLabel))
        assert "tout juste commencée" in textes and "Hall" not in textes

    def test_sans_sauvegarde(self, qtbot, hp1):
        from PyQt6.QtWidgets import QLabel
        from src.ui.folio_page import FolioPage
        jeu, install, _saves = hp1
        page = FolioPage(jeu, install)
        qtbot.addWidget(page)
        assert any("Aucune sauvegarde" in lbl.text() for lbl in page.findChildren(QLabel))

    def test_integree_sans_retour(self, qtbot, hp1):
        """Dans le Carnet, qui porte le retour : le rail n'en a pas."""
        from PyQt6.QtWidgets import QPushButton
        from src.ui.folio_page import FolioPage
        jeu, install, _saves = hp1
        page = FolioPage(jeu, install, integree=True)
        qtbot.addWidget(page)
        assert page.findChild(QPushButton, "retour") is None

    @pytest.mark.parametrize(("dispo", "colonnes"), [
        (500, 5), (1100, 5), (1250, 7), (1800, 9), (4000, 13)])
    def test_les_colonnes_suivent_la_largeur(self, dispo, colonnes):
        """Grand écran : la grille prend la place (capture de Ludo, un tiers
        vide à droite), en rangées équilibrées."""
        from src.ui.folio_page import colonnes_hp1
        assert colonnes_hp1(dispo) == colonnes

    def test_la_grille_se_replace_en_grand(self, qtbot, hp1):
        from src.ui.folio_page import FolioPage
        jeu, install, saves = hp1
        _save(saves, 0, BLOC, b"X", datetime(2026, 3, 8))
        page = FolioPage(jeu, install)
        qtbot.addWidget(page)
        page.resize(2600, 1000)
        page.show()
        qtbot.waitUntil(lambda: page._colonnes_hp1 > 5)
        grille = page._grille_hp1
        lignes = {grille.getItemPosition(grille.indexOf(c))[0] for c in page._cases}
        assert len(lignes) < 5 and len(page._cases) == 25

    def test_rien_n_est_ecrit_dans_les_sauvegardes(self, qtbot, hp1):
        from src.ui.folio_page import FolioPage
        jeu, install, saves = hp1
        chemin = _save(saves, 0, BLOC, b"X", datetime(2026, 3, 8))
        avant = (chemin.read_bytes(), chemin.stat().st_mtime)
        page = FolioPage(jeu, install)
        qtbot.addWidget(page)
        assert (chemin.read_bytes(), chemin.stat().st_mtime) == avant


class TestDepuisLeReleve:
    def test_le_bouton_du_folio_passe_au_folio(self, qtbot, tmp_path, monkeypatch):
        from src.core.config import Config
        from src.core.game_manager import GameManager
        from src.ui.stats_dialog import StatsDialog
        monkeypatch.setattr("src.core.config.CONFIG_FILE_PATH", tmp_path / "c.json")
        manager = GameManager(Config(install_path=tmp_path / "g", cache_path=tmp_path / "c"))
        jeux = [e.game.id for e in manager.get_games() if e.game.id in folio.JEUX]
        if not jeux:
            pytest.skip("aucun jeu du folio dans ce catalogue")
        demandes = []
        dlg = StatsDialog(manager, folio=demandes.append)
        qtbot.addWidget(dlg)
        dlg.ouvrir_folio(jeux[0])
        assert demandes == [jeux[0]]


class TestLigneEmplacement:
    def _ligne(self, qtbot, nom, quand, vignette=None, temps=""):
        from src.ui.folio_page import _LigneEmplacement
        ligne = _LigneEmplacement(nom, quand, "Poudlard", False, vignette, temps)
        qtbot.addWidget(ligne)
        return ligne

    def test_le_lecteur_d_ecran_entend_la_date_et_le_temps(self, qtbot):
        ligne = self._ligne(qtbot, "Partie 2", datetime(2026, 10, 21), temps="3 h 10")
        nom = ligne.accessibleName()
        assert "Partie 2" in nom and "21 octobre 2026" in nom and "3 h 10 de jeu" in nom

    @pytest.mark.parametrize("avec_vignette", [True, False])
    def test_la_date_toujours_sous_le_titre(self, qtbot, avec_vignette):
        """Une ligne sur trois montait la date à côté du titre selon sa longueur ;
        sans vignette (HP7), toujours à côté (Ludo, 2026-10-27)."""
        from PyQt6.QtGui import QPixmap
        from PyQt6.QtWidgets import QLabel
        vignette = QPixmap(64, 64) if avec_vignette else None
        for jour in (1, 21, 23):
            ligne = self._ligne(qtbot, f"Partie {jour}", datetime(2026, 10, jour), vignette)
            ligne.resize(300, ligne.minimumHeight())
            ligne.show()
            titre = next(lbl for lbl in ligne.findChildren(QLabel) if lbl.text().startswith("Partie"))
            date = next(lbl for lbl in ligne.findChildren(QLabel) if "octobre" in lbl.text())
            assert date.y() > titre.y(), jour


def test_entree_choisit_une_case_comme_espace(qtbot):
    """Audit UI f25 : au Folio, Espace choisissait une case et Entrée ne faisait rien."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QPushButton
    from src.ui.folio_page import case_de_folio
    case = QPushButton()
    case_de_folio(case)
    qtbot.addWidget(case)
    qtbot.keyClick(case, Qt.Key.Key_Return)
    assert case.isChecked()


class TestSauvegardeAbimee:
    @pytest.mark.timeout(20)
    def test_des_en_tetes_sans_fin_ne_figent_rien(self):
        # Chaque en-tête relançait une recherche jusqu'au bout du fichier : des minutes pour quelques Mo.
        assert folio.lire_bloc_hp1(b"Class=HarryPotter.Harry Name=Harry0\r\n{\r\n" * 100_000) is None

    def test_un_nombre_de_cinq_mille_chiffres(self):
        neufs = b"9" * 5000
        bloc = folio.lire_bloc_hp1(b"Class=HarryPotter.Harry Name=Harry0\r\n{\r\nnumBeans=" + neufs
                                   + b"\r\nWizardCards[" + neufs + b"]=(bHasCard=True)\r\n}")
        assert bloc is not None and bloc["dragees"] == 0 and not bloc["cartes"]

    @pytest.mark.parametrize("secondes", [1e18, -1e18, float("nan")])
    def test_une_date_impossible(self, secondes):
        assert date_locale(secondes) == datetime(1970, 1, 1)

    def test_la_date_nulle_de_windows(self):
        # Impossible sous Windows, vraie date ailleurs.
        assert date_locale(-11644473600.0).year in (1600, 1601, 1970)

    def test_un_fichier_disparu_depuis_sa_lecture(self, tmp_path):
        assert folio.date_du_fichier(tmp_path / "HPGOF") == datetime.min
