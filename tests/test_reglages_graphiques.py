"""Les réglages graphiques de HP3, écrits en place dans son fichier de configuration.

Le fichier d'essai reprend la forme du vrai (HP3 v1.2, relevé le 2026-10-07) :
clés alignées sur une colonne, CRLF, `ForceVerticalSync` dans `[Glide]` ET
`[DirectX]`, `RTTexturesForceScaleAndMSAA` dans `[DirectXExt]`.
"""
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import Qt

from src.core import reglages_graphiques as rg
from src.core.game_data import GameData
from tests.rubriques import toutes

CONF = (
    "[General]\r\n"
    "OutputAPI                            = bestavailable\r\n"
    "\r\n"
    "[GeneralExt]\r\n"
    ";               FPSLimit: An integer or rational (fractional) value, 0 = unlimited\r\n"
    "FPSLimit                             = 60\r\n"
    "Environment                          = \r\n"
    "\r\n"
    "[Glide]\r\n"
    "ForceVerticalSync                   = true\r\n"
    "Antialiasing                        = appdriven\r\n"
    "\r\n"
    "[DirectX]\r\n"
    "Filtering                           = 16\r\n"
    "Resolution                          = max\r\n"
    "Antialiasing                        = 8x\r\n"
    "ForceVerticalSync                   = true\r\n"
    "\r\n"
    "[DirectXExt]\r\n"
    "RTTexturesForceScaleAndMSAA         = true\r\n"
    "SmoothedDepthSampling               = true\r\n"
)
R = rg.REGLAGES


def _lectures(monkeypatch, chemin):
    """Les lectures de `chemin` (toute lecture d'un fichier de réglages passe par `Path.read_bytes`)."""
    lues = []
    vraie = Path.read_bytes

    def lire(self):
        if self == chemin:
            lues.append(1)
        return vraie(self)
    monkeypatch.setattr(Path, "read_bytes", lire)
    return lues


def _ecritures(monkeypatch):
    ecrites = []
    vraie = rg._ecrire
    monkeypatch.setattr(rg, "_ecrire", lambda *a: (ecrites.append(1), vraie(*a)))
    return ecrites


@pytest.fixture
def conf(tmp_path):
    chemin = tmp_path / "HP3" / "system" / "dgVoodoo.conf"
    chemin.parent.mkdir(parents=True)
    chemin.write_bytes(CONF.encode("ascii"))
    return chemin


class TestLecture:
    def test_valeurs_livrees(self, conf):
        lu = {i: rg.lire(conf, r).valeur for i, r in R.items()}
        assert lu == {"graph_resolution": "max", "graph_antialiasing": "8x",
                      "graph_textures_rendu": True, "graph_filtrage": "16",
                      "graph_limite": "60", "graph_vsync": True}

    def test_valeur_posee_a_la_main(self, conf):
        conf.write_bytes(CONF.replace("= 8x", "= 16x").encode())
        etat = rg.lire(conf, R["graph_antialiasing"])
        assert etat.valeur == "16x" and etat.personnalise


class TestEcriture:
    def test_seule_la_valeur_change(self, conf):
        rg.ecrire(conf, R["graph_antialiasing"], "4x")
        attendu = CONF.replace("Antialiasing                        = 8x",
                               "Antialiasing                        = 4x")
        assert conf.read_bytes() == attendu.encode()          # alignement et CRLF gardés

    def test_la_synchro_de_directx_pas_celle_de_glide(self, conf):
        rg.ecrire(conf, R["graph_vsync"], False)
        texte = conf.read_bytes().decode()
        glide, directx = texte.split("[DirectX]\r\n", 1)
        assert "ForceVerticalSync                   = true" in glide
        assert "ForceVerticalSync                   = false" in directx

    def test_textures_de_rendu_dans_directxext(self, conf):
        rg.ecrire(conf, R["graph_textures_rendu"], False)
        assert "RTTexturesForceScaleAndMSAA         = false\r\n" in conf.read_bytes().decode()

    @pytest.mark.parametrize("valeur", ["0", "120", "144"])
    def test_jamais_plus_de_60_images(self, conf, valeur):
        """Au-delà de 60, diablotin figé et portraits fermés (notes/HP3.md)."""
        with pytest.raises(ValueError):
            rg.ecrire(conf, R["graph_limite"], valeur)
        assert conf.read_bytes() == CONF.encode()

    def test_aucun_choix_au_dela_de_60(self):
        assert all(int(v) <= 60 for v in R["graph_limite"].choix)

    def test_cle_absente_ajoutee_dans_sa_section(self, conf):
        conf.write_bytes(CONF.replace("Filtering                           = 16\r\n", "").encode())
        rg.ecrire(conf, R["graph_filtrage"], "8")
        texte = conf.read_bytes().decode()
        directx = texte.split("[DirectX]\r\n", 1)[1].split("[DirectXExt]")[0]
        assert "Filtering                            = 8\r\n" in directx

    def test_origine_gardee_puis_remise(self, conf):
        rg.ecrire(conf, R["graph_antialiasing"], "off")
        rg.ecrire(conf, R["graph_resolution"], "max_fhd")
        assert rg.chemin_origine(conf).read_bytes() == CONF.encode()   # avant la 1re retouche
        rg.remettre_origine(conf)
        assert conf.read_bytes() == CONF.encode()


    def test_une_section_retiree_n_empeche_pas_la_remise(self, conf):
        """`_poser` levait ValueError, qui sortait du slot sans message (audit du 2026-11-02)."""
        rg.ecrire(conf, R["graph_limite"], "30")
        texte = conf.read_bytes().decode()
        conf.write_bytes(texte.split("[DirectX]")[0].encode())
        rg.remettre_origine(conf)
        assert "FPSLimit                             = 60" in conf.read_bytes().decode()


class TestUneOuverture:
    """Banc du 2026-11-19 : un préréglage lisait le fichier, tout juste écrit, neuf fois et l'écrivait
    quatre fois ; la page à son ouverture, sept fois. Le fichier du test vient d'être écrit : `lecture_ini`
    ne le garde pas, chaque lecture compte (le pire cas)."""

    def test_plusieurs_reglages_une_lecture_une_ecriture(self, conf, monkeypatch):
        lues, ecrites = _lectures(monkeypatch, conf), _ecritures(monkeypatch)
        valeurs = rg.ecrire_tout(conf, [(R["graph_antialiasing"], "4x"), (R["graph_vsync"], False)])
        assert valeurs == {"graph_antialiasing": "4x", "graph_vsync": False}
        assert len(lues) == 1 and len(ecrites) == 1
        texte = conf.read_bytes().decode()
        assert "Antialiasing                        = 4x" in texte
        assert "ForceVerticalSync                   = false" in texte

    def test_une_valeur_refusee_n_ecrit_rien(self, conf):
        with pytest.raises(ValueError):
            rg.ecrire_tout(conf, [(R["graph_antialiasing"], "4x"), (R["graph_limite"], "144")])
        assert conf.read_bytes() == CONF.encode()

    def test_tous_les_reglages_d_une_lecture(self, conf, monkeypatch):
        lues = _lectures(monkeypatch, conf)
        valeurs = rg.MagasinGraphique(conf).lire_tout(R.values())
        assert len(lues) == 1
        assert valeurs == {ident: rg.lire(conf, r).valeur for ident, r in R.items()}

    def test_apres_un_choix_y_a_t_il_a_remettre_sans_relire(self, conf, monkeypatch):
        magasin = rg.MagasinGraphique(conf)
        magasin.ecrire_tout([(R["graph_antialiasing"], "4x")])
        lues = _lectures(monkeypatch, conf)
        assert magasin.a_change() is True
        assert lues == []
        # Changé depuis (date reculée) : la réponse gardée ne vaut plus, le fichier est relu.
        conf.write_bytes(CONF.encode("ascii"))
        os.utime(conf, ns=(1_000_000_000, 1_000_000_000))
        assert magasin.a_change() is False
        assert len(lues) == 1      # relu pour le comparer à sa copie d'origine


class TestRepliApresEchec:
    """Après « SetRenderTarget failed » : un cran plus bas à la fois (P3-001)."""

    def test_l_echelle_complete(self, conf):
        crans = []
        while (repli := rg.repli_apres_echec(conf)) is not None:
            reglage, avant, apres = repli
            crans.append((reglage.ident, avant, apres))
            rg.ecrire(conf, reglage, apres)
        assert crans == [("graph_antialiasing", "8x", "4x"),
                         ("graph_antialiasing", "4x", "off"),
                         ("graph_textures_rendu", True, False)]

    def test_une_valeur_posee_a_la_main_descend_a_4x(self, conf):
        conf.write_bytes(CONF.replace("= 8x", "= 16x").encode())
        assert rg.repli_apres_echec(conf)[1:] == ("16x", "4x")

    def test_fichier_illisible_rien_a_proposer(self, tmp_path):
        assert rg.repli_apres_echec(tmp_path / "absent.conf") is None

    def test_sur_intel_les_ombres_puis_l_anticrenelage(self, conf):
        reglage, avant, apres = rg.repli_apres_echec(conf, intel=True)
        assert (reglage.ident, avant, apres) == ("graph_textures_rendu", True, False)
        rg.ecrire(conf, reglage, apres)
        assert rg.repli_apres_echec(conf, intel=True)[1:] == ("8x", "4x")


class TestPuceIntel:
    def test_une_puce_intel_parmi_d_autres(self):
        from src.core import diagnostic
        assert diagnostic.puce_intel(["NVIDIA GeForce RTX 4070 · pilote 581.57",
                                      "Intel(R) UHD Graphics 770 · pilote 31.0.101.5186"])
        assert not diagnostic.puce_intel(["AMD Radeon RX 7800 XT · pilote 25.8.1"])
        assert not diagnostic.puce_intel([])


class TestDisponible:
    def test_windows_seulement(self, conf, monkeypatch):
        monkeypatch.setattr(rg.sys, "platform", "linux")
        assert not rg.disponible(conf)
        monkeypatch.setattr(rg.sys, "platform", "win32")
        assert rg.disponible(conf)
        assert not rg.disponible(conf.with_name("absent.conf"))


def test_chaque_texte_est_traduit():
    """Les textes de la table passent par `tr()` dynamiquement : le test
    d'i18n, qui lit les `tr("…")` littéraux, ne les voit pas."""
    textes = set()
    for r in R.values():
        textes |= {r.libelle, r.aide, r.zero} | {n for _v, n in r.noms_choix if n}
    for code in ("en", "es"):
        cles = json.loads(Path(f"src/data/i18n/{code}.json").read_text(encoding="utf-8"))["strings"]
        manquants = sorted(t for t in textes if t and t not in cles and not t.lstrip("×")[0].isdigit())   # « 1920×1080 », « ×8 » : sans mots
        assert not manquants, (code, manquants)


class TestFenetre:
    """Depuis le 2026-11-19, les réglages graphiques de HP3 vivent dans la page Image (`page_image`),
    comme ceux du correctif des autres jeux : catégories, fiche, préréglages."""

    @pytest.fixture
    def dlg(self, qtbot, conf, tmp_path, monkeypatch):
        return self._dialogue(qtbot, tmp_path, monkeypatch)

    @staticmethod
    def _dialogue(qtbot, tmp_path, monkeypatch):
        from src.ui.game_settings_dialog import GameSettingsDialog
        monkeypatch.setattr(rg.sys, "platform", "win32")
        jeu = GameData.from_dict({
            "id": "hp3", "name": "HP3", "year": 2004, "description": "d", "developer": "d",
            "executable": "HP3/system/hppoa.exe", "cover_image": "c.jpg"})
        manager = SimpleNamespace(game_language=lambda g: None, langues_disponibles=lambda g: (),
                                  config=SimpleNamespace(install_path=tmp_path, resolution_jeu={}, taille_texte={}, reprise={}))
        d = GameSettingsDialog(jeu, manager, lambda code: True)
        qtbot.addWidget(d)
        return d

    def test_la_fluidite_vit_dans_la_page_image(self, dlg):
        """Audit UI reg21 : plus de page Performances ; ses réglages sont sous l'image, en « Fluidité »."""
        assert "image" in dlg._onglets and "perfs" not in dlg._onglets
        page = dlg._page_img
        assert set(page.reglages) == set(R)
        assert page.categorie_de("graph_limite") == page.categorie_de("graph_vsync") == "fluidite"
        assert page.categorie_de("graph_antialiasing") == "qualite"

    def test_un_interrupteur_ne_repete_pas_son_nom_en_infobulle(self, dlg):
        """f60 : la bulle redisait mot pour mot le nom écrit à gauche ; le nom accessible reste."""
        from src.ui.toggle_switch import ToggleSwitch
        interrupteurs = [dlg._page_img.ligne(i).controle for i in R]
        interrupteurs = [c for c in interrupteurs if isinstance(c, ToggleSwitch)]
        assert interrupteurs
        assert all(c.accessibleName() and c.toolTip() != c.accessibleName() for c in interrupteurs)

    def test_choisir_ecrit_aussitot(self, dlg, conf):
        page = dlg._page_img
        assert page.valeur("graph_antialiasing") == "8x"
        assert not dlg._bouton_reset.isEnabled()
        page.regler("graph_antialiasing", "4x")
        assert "Antialiasing                        = 4x" in conf.read_bytes().decode()
        assert dlg._bouton_reset.isEnabled()

    def test_un_prereglage_ecrit_ses_quatre_reglages(self, dlg, conf):
        page = dlg._page_img
        assert page.onglet_prereglages is not None
        page.choisir_prereglage("legere")
        texte = conf.read_bytes().decode()
        assert "Resolution                          = max_fhd" in texte
        assert "Antialiasing                        = off" in texte
        assert "RTTexturesForceScaleAndMSAA         = false" in texte
        page.choisir_prereglage("maximale")
        assert conf.read_bytes() == CONF.encode(), "Maximale = l'installation"

    def test_un_fichier_une_ouverture_par_geste(self, qtbot, conf, tmp_path, monkeypatch):
        """Ouvrir la page : une lecture ; un préréglage : une lecture, une écriture (règle « UN fichier =
        UNE ouverture »). Le fichier vient d'être écrit : aucune lecture n'est gardée. Sa copie d'origine,
        comme l'installation la pose, dit les valeurs Accio."""
        rg.chemin_origine(conf).write_bytes(conf.read_bytes())
        lues, ecrites = _lectures(monkeypatch, conf), _ecritures(monkeypatch)
        page = self._dialogue(qtbot, tmp_path, monkeypatch)._page_img
        assert len(lues) == 1
        lues.clear()
        page.choisir_prereglage("legere")
        assert len(lues) == 1 and len(ecrites) == 1
        assert page.valeur("graph_antialiasing") == "off"

    def test_retablir_l_origine(self, dlg, conf):
        page = dlg._page_img
        page.regler("graph_vsync", False)
        assert "ForceVerticalSync                   = false" in conf.read_bytes().decode()
        dlg._confirmer_origine = lambda _pages: True   # la vraie question : test_reglages_finitions
        dlg._bouton_reset.click()
        assert conf.read_bytes() == CONF.encode()
        assert page.valeur("graph_vsync") is True
        assert page.ligne("graph_vsync").controle.isChecked()

    def test_avec_un_reglage_du_correctif_l_image_reste(self, qtbot, conf, tmp_path, monkeypatch):
        """HP3 déclare `son_arriere_plan_hp3` et `compteur_fps_hp3` (dinput8.ini) : la page Image
        garde ses réglages graphiques et gagne le compteur, la coupure du son a sa ligne dans « Jeu »."""
        from src.ui.game_settings_dialog import GameSettingsDialog
        monkeypatch.setattr(rg.sys, "platform", "win32")
        (conf.parent / "dinput8.ini").write_bytes(
            b"[Accio.Overlay]\r\nShowFPS=0\r\n[Accio.Window]\r\nMuteInBackground=0\r\n")
        jeu = GameData.from_dict({
            "id": "hp3", "name": "HP3", "year": 2004, "description": "d", "developer": "d",
            "executable": "HP3/system/hppoa.exe", "cover_image": "c.jpg",
            "fix_settings": ["son_arriere_plan_hp3", "compteur_fps_hp3"]})
        manager = SimpleNamespace(game_language=lambda g: None, langues_disponibles=lambda g: (),
                                  config=SimpleNamespace(install_path=tmp_path, resolution_jeu={}, taille_texte={}, reprise={}))
        d = toutes(GameSettingsDialog(jeu, manager, lambda code: True))
        qtbot.addWidget(d)
        assert set(d._page_img.reglages) == set(R) | {"compteur_fps_hp3"}
        d._page_img.regler("compteur_fps_hp3", True)
        assert b"ShowFPS=1\r\n" in (conf.parent / "dinput8.ini").read_bytes()
        assert "son_arriere_plan_hp3" in d._controles
        qtbot.mouseClick(d._controles["son_arriere_plan_hp3"], Qt.MouseButton.LeftButton)
        assert b"MuteInBackground=1\r\n" in (conf.parent / "dinput8.ini").read_bytes()

    def test_fichier_en_lecture_seule(self, dlg, monkeypatch):
        def refus(*_a):
            raise OSError("verrouillé")
        monkeypatch.setattr(rg, "_ecrire", refus)
        page = dlg._page_img
        page.regler("graph_limite", "30")
        assert page.valeur("graph_limite") == "60"                    # remis sur le fichier
        assert "réglages graphiques" in dlg._erreur.text()
        assert "voodoo" not in dlg._erreur.text().lower()


class TestPrereglages:
    def test_maximale_est_l_installation_livree(self):
        """Les valeurs livrées de HP3 v1.2 (`notes/HP3.md`, « Réglages livrés »)."""
        _i, _n, _t, maximale = next(p for p in rg.PREREGLAGES if p[0] == "maximale")
        assert maximale == {"graph_resolution": "max", "graph_antialiasing": "8x",
                            "graph_textures_rendu": True, "graph_filtrage": "16"}

    def test_chaque_valeur_est_proposee(self):
        for _i, _n, _t, valeurs in rg.PREREGLAGES:
            for ident, v in valeurs.items():
                r = R[ident]
                assert (v in r.choix) if r.choix else isinstance(v, bool), (ident, v)

    def test_jamais_la_limite_d_images(self):
        """HP3 ne doit jamais dépasser 60 images/s : aucun préréglage n'y touche."""
        assert all("graph_limite" not in v for _i, _n, _t, v in rg.PREREGLAGES)

def test_l_oeil_ne_marque_que_ce_qui_se_voit_le_plus():
    """f118 : « œil = le plus visible » sur les quatre réglages d'image ne distinguait rien."""
    image = [r for r in rg.REGLAGES.values() if r.onglet == "image"]
    assert {r.ident for r in image if r.se_voit} == {"graph_resolution", "graph_antialiasing"}
    assert len(image) > 2
