"""Réglages du correctif PC (HP4-HP6) : lecture, écriture en place, fenêtre de réglages."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core import reglages_correctif as rc
from src.core.game_data import GameData
from src.core.i18n import tr
from src.core.reglages_table import SORTS_RETIRES
from tests.rubriques import pages
from tests.test_mode_course import dll_versionnee

# Extrait fidèle de l'ini du NOUVEAU correctif (tools/make_ini.py), en CRLF.
INI_V2 = "\r\n".join([
    "; Accio Launcher - PC fix",
    "[Accio.Window]",
    "",
    "; Keeps the game running when it loses focus.",
    "KeepRunningInBackground=1",
    "",
    "; Frame-rate limit (0 = none).",
    "FPSLimit=100",
    "",
    "[Accio.Keys]",
    "",
    "; Example (remove the ; to use it)",
    ";MoveUp=Z",
    ";MoveLeft=Q",
    ";MoveDown=S",
    ";MoveRight=D",
    ";Charm=MouseLeft",
    ";Jinx=MouseRight",
    ";Accio=E",
    ";Extremos=R",
    "",
    "[Accio.Graphics]",
    "FXAA=0",
    "",
    "[Accio.Overlay]",
    "ShowFPS=0",
    "ShowFrameTime=0",
    "ShowGraph=0",
    "ShowCPU=0",
    "ShowGPU=0",
    "ShowVRAM=0",
    "ShowRAM=0",
    "ShowLatency=0",
    "OverlayKey=121",
    "",
])

# L'ancien wrapper, celui que portent encore les archives publiées.
INI_ANCIEN = "[MAIN]\r\nFPSLimit = 100 // max fps\r\n[FORCEWINDOWED]\r\nDoNotNotifyOnTaskSwitch = 0\r\n"

AZERTY = (("MoveUp", "Z"), ("MoveLeft", "Q"), ("MoveDown", "S"), ("MoveRight", "D"),
          ("Accio", "E"), ("Extremos", "R"), ("Charm", "MouseLeft"), ("Jinx", "MouseRight"))


@pytest.fixture
def ini(tmp_path):
    p = tmp_path / "d3d9.ini"
    p.write_bytes(INI_V2.encode("ascii"))
    return p


@pytest.fixture
def azerty(monkeypatch):
    monkeypatch.setattr(rc, "touches_preregle", lambda: AZERTY)


class TestCatalogue:
    def test_seuls_les_reglages_connus_dans_l_ordre_d_affichage(self):
        r = rc.reglages_du_jeu(["touches_zqsd", "inconnu_futur", "arriere_plan"])
        assert [x.ident for x in r] == ["arriere_plan", "touches_zqsd"]

    def test_rien_de_declare_rien_de_propose(self):
        assert rc.reglages_du_jeu(()) == ()
        assert rc.reglages_du_jeu(None) == ()

    def test_le_champ_est_lu_depuis_le_catalogue(self):
        base = {"id": "t", "name": "T", "year": 2005, "description": "d", "developer": "d",
                "executable": "T/t.exe", "cover_image": "c.jpg"}
        assert GameData.from_dict({**base, "fix_settings": ["arriere_plan", "../x", 3]}).fix_settings == ("arriere_plan",)
        # Une chaîne n'est pas une liste : sinon chacune de ses lettres deviendrait un réglage.
        assert GameData.from_dict({**base, "fix_settings": "arriere_plan"}).fix_settings == ()
        assert GameData.from_dict(base).fix_settings == ()


class TestQuelCorrectif:
    def test_nouveau_correctif_reconnu(self, ini):
        assert rc.est_nouveau_correctif(ini)

    def test_ancien_wrapper_refuse(self, tmp_path):
        p = tmp_path / "d3d9.ini"
        p.write_bytes(INI_ANCIEN.encode("ascii"))
        assert not rc.est_nouveau_correctif(p)

    def test_fichier_absent(self, tmp_path):
        assert not rc.est_nouveau_correctif(tmp_path / "d3d9.ini")


class TestEcritureEnPlace:
    def test_un_echec_ne_laisse_aucun_temporaire(self, ini, monkeypatch):
        """Audit du 2026-10-29 : sur un échec (fichier verrouillé, disque plein),
        `d3d9.ini.tmp` restait dans le dossier du jeu, et le fichier d'origine
        doit rester tel quel."""
        import errno
        import os
        avant = ini.read_bytes()

        def refuse(*_a, **_k):
            raise OSError(errno.EACCES, "verrouillé")
        monkeypatch.setattr(os, "replace", refuse)
        with pytest.raises(OSError):
            rc.ecrire(ini, rc.REGLAGES["arriere_plan"], False)
        monkeypatch.undo()
        # `.origine` est la copie voulue avant la première retouche ; rien d'autre.
        assert sorted(p.name for p in ini.parent.iterdir()) == ["d3d9.ini", "d3d9.ini.origine"]
        assert ini.read_bytes() == avant

    def test_seule_la_ligne_de_la_cle_change(self, ini):
        avant = ini.read_bytes().split(b"\r\n")
        rc.ecrire(ini, rc.REGLAGES["arriere_plan"], False)
        apres = ini.read_bytes().split(b"\r\n")
        differences = [(a, b) for a, b in zip(avant, apres, strict=False) if a != b]
        assert differences == [(b"KeepRunningInBackground=1", b"KeepRunningInBackground=0")]
        assert len(avant) == len(apres)

    def test_les_fins_de_ligne_crlf_restent(self, ini):
        rc.ecrire(ini, rc.REGLAGES["limite_fps"], 60)
        brut = ini.read_bytes()
        assert brut.count(b"\r\n") == brut.count(b"\n")

    def test_aller_retour_interrupteur(self, ini):
        r = rc.REGLAGES["arriere_plan"]
        assert rc.lire(ini, r).valeur is True
        rc.ecrire(ini, r, False)
        assert rc.lire(ini, r).valeur is False

    def test_limite_fps(self, ini):
        r = rc.REGLAGES["limite_fps"]
        assert rc.lire(ini, r) == rc.Etat(100)
        rc.ecrire(ini, r, 0)
        assert rc.lire(ini, r) == rc.Etat(0)

    def test_limite_posee_a_la_main_est_montree_pas_ecrasee(self, ini):
        ini.write_bytes(ini.read_bytes().replace(b"FPSLimit=100", b"FPSLimit=90"))
        assert rc.lire(ini, rc.REGLAGES["limite_fps"]) == rc.Etat(90, personnalise=True)

    def test_une_limite_non_proposee_est_refusee(self, ini):
        with pytest.raises(ValueError):
            rc.ecrire(ini, rc.REGLAGES["limite_fps"], 75)

    def test_cle_absente_ajoutee_dans_sa_section(self, ini):
        ini.write_bytes(ini.read_bytes().replace(b"FPSLimit=100\r\n", b""))
        rc.ecrire(ini, rc.REGLAGES["limite_fps"], 60)
        lignes = ini.read_bytes().decode().split("\r\n")
        assert "FPSLimit=60" in lignes
        assert lignes.index("FPSLimit=60") < lignes.index("[Accio.Keys]")

    def test_section_absente_leve(self, tmp_path):
        p = tmp_path / "d3d9.ini"
        p.write_bytes(INI_ANCIEN.encode("ascii"))
        with pytest.raises(ValueError):
            rc.ecrire(p, rc.REGLAGES["arriere_plan"], True)

    def test_la_ligne_active_change_pas_la_commentee_qui_la_precede(self):
        """Audit du 2026-11-16 : avec « ;FPSLimit=60 » avant « FPSLimit=100 »,
        la valeur partait sur la ligne commentée : deux lignes actives, et la
        lecture gardait 100."""
        lignes = ["[Accio.Window]", ";FPSLimit=60", "FPSLimit=100"]
        assert rc._poser(lignes, "Accio.Window", "FPSLimit", "30")
        assert lignes == ["[Accio.Window]", ";FPSLimit=60", "FPSLimit=30"]
        assert rc._valeur(lignes, "Accio.Window", "FPSLimit") == "30"

    def test_commenter_vise_la_ligne_active(self):
        lignes = ["[Accio.Window]", ";FPSLimit=60", "FPSLimit=100"]
        assert rc._poser(lignes, "Accio.Window", "FPSLimit", None)
        assert rc._valeur(lignes, "Accio.Window", "FPSLimit") is None
        assert lignes == ["[Accio.Window]", ";FPSLimit=60", ";FPSLimit=100"]

    def test_seule_une_ligne_commentee_est_decommentee(self):
        lignes = ["[Accio.Keys]", ";MoveUp=W", ""]
        assert rc._poser(lignes, "Accio.Keys", "MoveUp", "Z")
        assert lignes == ["[Accio.Keys]", "MoveUp=Z", ""]


class TestPerformances:
    def test_eteints_par_defaut_meme_sans_la_cle(self, ini):
        """Le correctif n'affiche rien tant qu'on ne le demande pas : une clé
        absente vaut 0, pas 1 comme KeepRunningInBackground."""
        ini.write_bytes(ini.read_bytes().replace(b"ShowFPS=0\r\n", b""))
        assert rc.lire(ini, rc.REGLAGES["compteur_fps"]) == rc.Etat(False)
        assert rc.lire(ini, rc.REGLAGES["panneau_perfs"]) == rc.Etat(False)

    def test_compteur_aller_retour(self, ini):
        r = rc.REGLAGES["compteur_fps"]
        rc.ecrire(ini, r, True)
        assert b"ShowFPS=1" in ini.read_bytes()
        assert rc.lire(ini, r) == rc.Etat(True)

    def test_le_panneau_allume_ses_sept_lignes_et_pas_le_compteur(self, ini):
        r = rc.REGLAGES["panneau_perfs"]
        rc.ecrire(ini, r, True)
        lignes = ini.read_bytes().decode().split("\r\n")
        for cle in ("ShowFrameTime", "ShowGraph", "ShowCPU", "ShowGPU", "ShowVRAM", "ShowRAM", "ShowLatency"):
            assert f"{cle}=1" in lignes
        assert "ShowFPS=0" in lignes and "OverlayKey=121" in lignes
        assert rc.lire(ini, r) == rc.Etat(True)
        rc.ecrire(ini, r, False)
        assert rc.lire(ini, r) == rc.Etat(False)

    def test_panneau_regle_en_partie_a_la_main(self, ini):
        ini.write_bytes(ini.read_bytes().replace(b"ShowGPU=0", b"ShowGPU=1"))
        assert rc.lire(ini, rc.REGLAGES["panneau_perfs"]) == rc.Etat(False, personnalise=True)

    def test_lissage_aller_retour(self, ini):
        r = rc.REGLAGES["lissage"]
        assert rc.lire(ini, r) == rc.Etat(False)
        rc.ecrire(ini, r, True)
        assert "FXAA=1" in ini.read_bytes().decode().split("\r\n")
        assert rc.lire(ini, r) == rc.Etat(True)


class TestAnticrenelage:
    """Le MSAA : un réglage à CHOIX, par le même mécanisme que la limite d'images."""

    R = rc.REGLAGES["anticrenelage"]

    def test_eteint_quand_la_cle_manque(self, ini):
        assert rc.lire(ini, self.R) == rc.Etat(0)

    def test_aller_retour(self, ini):
        rc.ecrire(ini, self.R, 8)
        lignes = ini.read_bytes().decode().split("\r\n")
        assert "Antialiasing=8" in lignes
        # Ajoutée dans SA section, pas ailleurs.
        assert lignes.index("[Accio.Graphics]") < lignes.index("Antialiasing=8") < lignes.index("[Accio.Overlay]")
        assert rc.lire(ini, self.R) == rc.Etat(8)
        rc.ecrire(ini, self.R, 0)
        assert rc.lire(ini, self.R) == rc.Etat(0)

    def test_seize_pose_a_la_main_montre_pas_ecrase(self, ini):
        """16 (l'ini de HP5) n'est pas proposé : il se montre tel quel."""
        ini.write_bytes(ini.read_bytes().replace(b"FXAA=0", b"FXAA=0\r\nAntialiasing=16"))
        assert rc.lire(ini, self.R) == rc.Etat(16, personnalise=True)

    def test_une_valeur_non_proposee_est_refusee(self, ini):
        with pytest.raises(ValueError):
            rc.ecrire(ini, self.R, 3)

    def test_chaque_choix_a_son_libelle(self):
        """Le premier choix (0, ou « auto ») se lit par une clé traduite ; aucun réglage à choix n'oublie ce libellé."""
        for r in rc.REGLAGES.values():
            if r.choix:
                assert r.zero and tr(r.zero) and rc.libelle_choix(r, r.choix[0]).startswith(tr(r.zero))
                assert all(rc.libelle_choix(r, v) for v in r.choix)
        assert self.R.format_choix.format(8) == "×8"
        assert rc.libelle_choix(self.R, 8) == "×8"


class TestSurechantillonnage:
    """HP5 : un facteur, dont l'« éteint » vaut 1 et non 0."""

    R = rc.REGLAGES["surechantillonnage"]

    def test_eteint_quand_la_cle_manque_ou_vaut_un(self, ini):
        assert rc.lire(ini, self.R) == rc.Etat(1)
        ini.write_bytes(ini.read_bytes().replace(b"FXAA=0", b"FXAA=0\r\nSSAAFactor=1"))
        assert rc.lire(ini, self.R) == rc.Etat(1)
        assert rc.libelle_choix(self.R, 1) == tr("Éteint")
        assert rc.libelle_choix(self.R, 2) == "×2"

    def test_aller_retour(self, ini):
        rc.ecrire(ini, self.R, 2)
        assert "SSAAFactor=2" in ini.read_bytes().decode().split("\r\n")
        assert rc.lire(ini, self.R) == rc.Etat(2)
        rc.ecrire(ini, self.R, 1)
        assert rc.lire(ini, self.R) == rc.Etat(1)

    def test_quatre_a_la_main_se_montre(self, ini):
        ini.write_bytes(ini.read_bytes().replace(b"FXAA=0", b"FXAA=0\r\nSSAAFactor=4"))
        assert rc.lire(ini, self.R) == rc.Etat(4, personnalise=True)

    def test_un_et_demi_decimal_aller_retour(self, ini):
        """×1,5 : le défaut livré de HP4 et HP6 (2026-09-28). Écrit « 1.5 » (ce que lit
        le correctif), relu tel quel, et « 2.0 » reste le choix ×2."""
        rc.ecrire(ini, self.R, 1.5)
        assert "SSAAFactor=1.5" in ini.read_bytes().decode().split("\r\n")
        assert rc.lire(ini, self.R) == rc.Etat(1.5)
        ini.write_bytes(ini.read_bytes().replace(b"SSAAFactor=1.5", b"SSAAFactor=2.0"))
        assert rc.lire(ini, self.R) == rc.Etat(2)

    def test_la_virgule_suit_la_langue(self, monkeypatch):
        monkeypatch.setattr(rc, "decimal_separator", lambda: ",")
        assert rc.libelle_choix(self.R, 1.5) == "×1,5"
        monkeypatch.setattr(rc, "decimal_separator", lambda: ".")
        assert rc.libelle_choix(self.R, 1.5) == "×1.5"


class TestBrouillard:
    """HP6 : un interrupteur ALLUMÉ quand la clé manque (le correctif garde le brouillard)."""

    R = rc.REGLAGES["brouillard"]

    def test_allume_par_defaut_puis_aller_retour(self, ini):
        ini.write_bytes(ini.read_bytes() + b"[Accio.Game]\r\nLanguage=auto\r\n")
        assert rc.lire(ini, self.R) == rc.Etat(True)
        rc.ecrire(ini, self.R, False)
        lignes = ini.read_bytes().decode().split("\r\n")
        assert lignes.index("[Accio.Game]") < lignes.index("DistanceFog=0")
        assert rc.lire(ini, self.R) == rc.Etat(False)
        rc.ecrire(ini, self.R, True)
        assert rc.lire(ini, self.R) == rc.Etat(True)


class TestModeDifficile:
    """HP6 : [Accio.Hardcore], trois facteurs dont l'« éteint » vaut 1, le jeu tel que livré
    (source/hardcore.cpp du correctif lit 1 pour une clé absente)."""

    IDENTS = ("degats_recus", "degats_infliges", "reaction_ennemis", "vie_joueur", "regeneration")

    @pytest.fixture
    def ini_dur(self, ini):
        ini.write_bytes(ini.read_bytes() + b"[Accio.Hardcore]\r\nDamageTaken=1\r\n")
        return ini

    def test_tout_le_mode_difficile_est_en_beta(self):
        hardcore = {r.ident for r in rc.REGLAGES.values() if r.section == "Accio.Hardcore"}
        assert hardcore == {*self.IDENTS, "sorts_retires", "invincible", "sorts_par_creature", "jauge_creature",
                            "points_perdus"}
        assert all(rc.REGLAGES[i].beta for i in hardcore)
        # Autres réglages en essai : le Quidditch de HP1/HP2, pas encore vu en match, et la caméra
        # fluide de HP5 (vue en partie par un script, pas encore jouée par quelqu'un), et le décor entier
        # de HP6 (ZoneCulling, vu à l'image le 2026-11-13, livré à 2), et les textures HD de
        # HP6 (TextureReplace, pack HD bêta de la 1.3.4), et la définition des ombres, « expérimentale »
        # dans l'ini livré et qui tache HP6 à ×4 (audit UI f101), et le bord des ombres flouté de HP5 et
        # HP6 (ShadowBlur, écrit le 2026-11-18, pas encore vu en jeu), et les petits objets et l'horizon
        # de HP4 (CullDistance, MaxFarClip : posés au camping fermé, pas encore vus dans un extérieur),
        # et les deux caméras de HP6 (vues au cercle de pierres, pas en combat ni dans un passage étroit),
        # et les formes et les films de Quidditch (écrits après les essais du 2026-12-17).
        assert {r.ident for r in rc.REGLAGES.values() if r.beta and r.ident not in hardcore} == {
            "quidditch", "camera_fluide", "decor_entier", "textures_hd", "ombres_nettes", "ombres_floutees",
            "petits_objets_lointains", "horizon", "camera_libre", "camera_orbite",
            "formes_quidditch", "passer_films_quidditch"}

    def test_le_bord_des_ombres_floute_attend_son_archive(self, tmp_path):
        """ShadowBlur : l'écart entre les prélèvements du flou, écrit tel quel ; aucun jeu ne le propose tant
        que la paire avant/après n'est pas jugée et que l'archive ne porte pas la DLL qui lit la clé."""
        import json
        from pathlib import Path

        r = rc.REGLAGES["ombres_floutees"]
        assert (r.section, r.cle, r.choix) == ("Accio.Graphics", "ShadowBlur", (0, 1, 2, 4))
        catalogue = json.loads((Path(rc.__file__).parents[1] / "data" / "games.json").read_text(encoding="utf-8"))
        assert not [g["id"] for g in catalogue["games"] if "ombres_floutees" in g.get("fix_settings", [])]
        ini = tmp_path / "d3d9.ini"
        ini.write_text("[Accio.Graphics]\nSoftShadows=1\nShadowBlur=0\n", encoding="utf-8")
        assert rc.lire(ini, r) == rc.Etat(0)
        rc.ecrire(ini, r, 2)
        assert "ShadowBlur=2" in ini.read_text(encoding="utf-8") and rc.lire(ini, r) == rc.Etat(2)

    def test_d_origine_quand_la_cle_manque_ou_vaut_un(self, ini_dur):
        for ident in self.IDENTS:
            assert rc.lire(ini_dur, rc.REGLAGES[ident]) == rc.Etat(1)
            assert rc.libelle_choix(rc.REGLAGES[ident], 1) == tr("D'origine")

    def test_aller_retour_avec_decimales(self, ini_dur):
        rc.ecrire(ini_dur, rc.REGLAGES["degats_recus"], 3)
        rc.ecrire(ini_dur, rc.REGLAGES["degats_infliges"], 0.33)
        rc.ecrire(ini_dur, rc.REGLAGES["reaction_ennemis"], 1.5)
        lignes = ini_dur.read_bytes().decode().split("\r\n")
        assert {"DamageTaken=3", "DamageDealt=0.33", "EnemyReaction=1.5"} <= set(lignes)
        assert lignes.index("[Accio.Hardcore]") < lignes.index("DamageDealt=0.33")
        assert rc.lire(ini_dur, rc.REGLAGES["degats_infliges"]) == rc.Etat(0.33)
        assert rc.libelle_choix(rc.REGLAGES["reaction_ennemis"], 3) == tr("Redoutables")

    def test_vie_et_regeneration_du_joueur(self, ini_dur):
        """PlayerRegen=0 est un vrai choix (« Jamais ») : hardcore.cpp le laisse descendre à 0,
        alors qu'il borne les autres facteurs à 0,1."""
        rc.ecrire(ini_dur, rc.REGLAGES["vie_joueur"], 0.5)
        rc.ecrire(ini_dur, rc.REGLAGES["regeneration"], 0)
        lignes = ini_dur.read_bytes().decode().split("\r\n")
        assert {"PlayerHealth=0.5", "PlayerRegen=0"} <= set(lignes)
        assert rc.lire(ini_dur, rc.REGLAGES["regeneration"]) == rc.Etat(0)
        assert rc.libelle_choix(rc.REGLAGES["regeneration"], 0) == tr("Jamais")
        assert rc.libelle_choix(rc.REGLAGES["vie_joueur"], 0.5) in ("×0,5", "×0.5")

    def test_vie_et_invincible_seulement_pour_hp5_regeneration_nulle_part(self):
        """Catalogue 0.59 (Ludo, 2026-11-19) : la vie de Harry (Détendu) et Récit pour HP5 ; la régénération
        de HP5 vaut 0 partout, ses crans n'y changeraient rien (C7) ; HP6 garde les siens hors catalogue."""
        from src.core.game_data import load_catalog
        for jeu in load_catalog().games:
            attendus = {"vie_joueur", "invincible"} if jeu.id == "hp5" else set()
            assert {"vie_joueur", "regeneration", "invincible"} & set(jeu.fix_settings) == attendus, jeu.id

    def test_invincible_est_une_cle_a_part_eteinte_par_defaut(self, ini_dur):
        """Pas DamageTaken=0 : une valeur illisible vaut 0 aussi, et ne doit rendre personne immortel."""
        r = rc.REGLAGES["invincible"]
        assert rc.lire(ini_dur, r) == rc.Etat(False)
        rc.ecrire(ini_dur, r, True)
        assert "Invincible=1" in ini_dur.read_bytes().decode().split("\r\n")
        assert 0 not in rc.REGLAGES["degats_recus"].choix

    def test_sorts_retires_aucun_quand_la_cle_manque_ou_est_vide(self, ini_dur):
        r = rc.REGLAGES["sorts_retires"]
        assert rc.lire(ini_dur, r) == rc.Etat("")
        assert rc.libelle_choix(r, "") == tr("Aucun")
        ini_dur.write_bytes(ini_dur.read_bytes() + b"RemovedSpells=\r\n")
        assert rc.lire(ini_dur, r) == rc.Etat("")

    def test_sorts_retires_aller_retour_et_retour_a_aucun(self, ini_dur):
        """Les noms que hardcore.cpp connaît, séparés par des virgules ; « Aucun » écrit une ligne vide."""
        r = rc.REGLAGES["sorts_retires"]
        rc.ecrire(ini_dur, r, "protego,expelliarmus")
        assert "RemovedSpells=protego,expelliarmus" in ini_dur.read_bytes().decode().split("\r\n")
        assert rc.lire(ini_dur, r) == rc.Etat("protego,expelliarmus")
        assert rc.libelle_choix(r, "protego,expelliarmus") == tr("Protego et Expelliarmus")
        rc.ecrire(ini_dur, r, "")
        assert "RemovedSpells=" in ini_dur.read_bytes().decode().split("\r\n")
        assert rc.lire(ini_dur, r) == rc.Etat("")

    def test_sorts_retires_a_la_main_se_montre(self, ini_dur):
        ini_dur.write_bytes(ini_dur.read_bytes() + b"RemovedSpells=Protego, Stupefy\r\n")
        assert rc.lire(ini_dur, rc.REGLAGES["sorts_retires"]) == rc.Etat("protego, stupefy", personnalise=True)

    def test_sorts_retires_seulement_des_noms_du_correctif(self):
        """hardcore.cpp (kSpells) saute un nom inconnu : une faute de frappe ici ne retirerait rien."""
        connus = {"protego", "expelliarmus", "petrificus", "levicorpus"}
        for valeur in rc.REGLAGES["sorts_retires"].choix[1:]:
            assert set(valeur.split(",")) <= connus

    def test_chaque_texte_de_la_table_est_traduit(self):
        """Libellés, aides, premiers choix et étiquettes passent par tr() dynamiquement : le test
        d'i18n, qui lit les tr("…") littéraux, ne les voit pas. Les noms de choix ne sont vérifiés
        que pour les sorts : ailleurs ce sont des noms de langue ou des tailles, gardés tels quels
        (« Protego » seul aussi : le nom du sort ne se traduit pas)."""
        textes = {n for _v, n in SORTS_RETIRES if " " in n}
        for r in rc.REGLAGES.values():
            textes |= {r.libelle, r.aide, r.zero} | {str(n) for _v, n in r.etiquettes}
        for code in ("en", "es"):
            cles = json.loads(Path(f"src/data/i18n/{code}.json").read_text(encoding="utf-8"))["strings"]
            manquants = sorted(t for t in textes if t and t not in cles and not t[0].isdigit())
            assert not manquants, (code, manquants)

    def test_sans_la_section_rien_n_est_ecrit(self, ini):
        """Un correctif sans le mode difficile ne lit pas ces clés : l'écriture le dit."""
        avant = ini.read_bytes()
        with pytest.raises(ValueError):
            rc.ecrire(ini, rc.REGLAGES["degats_recus"], 2)
        assert ini.read_bytes() == avant

    def test_cache_tant_que_le_correctif_ne_porte_pas_la_section(self, ini, tmp_path):
        """Le catalogue le déclare avant le correctif 2.2.0 : la v2.1.1 publiée n'a pas la section."""
        declares = rc.reglages_du_jeu(["arriere_plan", *self.IDENTS])
        assert [r.ident for r in rc.portes_par(ini, declares)] == ["arriere_plan"]
        ini.write_bytes(ini.read_bytes() + b"[Accio.Hardcore]\r\n")
        assert rc.portes_par(ini, declares) == declares

    @pytest.mark.parametrize("version, montre", [((2, 5, 0, 0), True), ((2, 6, 1, 0), True),
                                                 ((2, 4, 0, 0), False), (None, False)])
    def test_ecran_du_jeu_suit_la_version_de_la_dll(self, ini, version, montre):
        """`[Accio.Window] Monitor` est né dans une section ancienne : l'ini ne dit pas si la DLL le lit, sa
        version le dit (2.5.0 ; séance d'essais du 2026-11-27 : les archives 1.4.2 en 2.4.0 l'ignorent)."""
        if version is not None:
            dll_versionnee(ini.with_suffix(".dll"), version)
        declares = rc.reglages_du_jeu(["arriere_plan", "ecran_jeu"])
        attendus = ["ecran_jeu", "arriere_plan"] if montre else ["arriere_plan"]   # ordre de la table
        assert [r.ident for r in rc.portes_par(ini, declares)] == attendus

    def test_sans_ini_ou_avec_l_ancien_correctif_tout_reste(self, tmp_path):
        declares = rc.reglages_du_jeu(["arriere_plan", "degats_recus"])
        assert rc.portes_par(None, declares) == declares
        assert rc.portes_par(tmp_path / "absent.ini", declares) == declares
        ancien = tmp_path / "d3d9.ini"
        ancien.write_bytes(INI_ANCIEN.encode("ascii"))
        assert rc.portes_par(ancien, declares) == declares


class TestCielHp6:
    """HP6 : SkyMode, SkyHour (nombre à virgule) et SkyColor (texte RRGGBB, lu sans la casse) du correctif."""

    @pytest.fixture
    def ini_ciel(self, ini):
        ini.write_bytes(ini.read_bytes().replace(
            b"[Accio.Graphics]\r\n", b"[Accio.Graphics]\r\nSkyMode=1\r\nSkyHour=12.0\r\nSkyColor=5A9EEF\r\n", 1))
        return ini

    def test_l_ini_livre_se_lit(self, ini_ciel):
        assert rc.lire(ini_ciel, rc.REGLAGES["ciel"]) == rc.Etat(1)
        assert rc.lire(ini_ciel, rc.REGLAGES["ciel_heure"]) == rc.Etat(12)
        assert rc.lire(ini_ciel, rc.REGLAGES["ciel_couleur"]) == rc.Etat("5a9eef")

    def test_heure_a_virgule_ecrite_avec_un_point(self, ini_ciel):
        """Le correctif lit SkyHour avec atof : « 20.5 », jamais « 20,5 »."""
        rc.ecrire(ini_ciel, rc.REGLAGES["ciel_heure"], 20.5)
        assert "SkyHour=20.5" in ini_ciel.read_bytes().decode().split("\r\n")
        assert rc.lire(ini_ciel, rc.REGLAGES["ciel_heure"]) == rc.Etat(20.5)

    def test_couleur_et_mode(self, ini_ciel):
        rc.ecrire(ini_ciel, rc.REGLAGES["ciel"], 4)
        rc.ecrire(ini_ciel, rc.REGLAGES["ciel_couleur"], "ff9a5a")
        lignes = ini_ciel.read_bytes().decode().split("\r\n")
        assert "SkyMode=4" in lignes and "SkyColor=ff9a5a" in lignes
        assert rc.libelle_choix(rc.REGLAGES["ciel_couleur"], "ff9a5a") == tr("Orange")

    @pytest.mark.parametrize("brut", [b"nan", b"inf", b"-inf", b"1e999"])
    def test_un_nombre_impossible_se_lit_comme_un_texte_abime(self, ini_ciel, brut):
        """`float` accepte « nan » et « inf » : l'heure affichée levait, et la page Image ne s'ouvrait plus."""
        ini_ciel.write_bytes(ini_ciel.read_bytes().replace(b"SkyHour=12.0", b"SkyHour=" + brut))
        etat = rc.lire(ini_ciel, rc.REGLAGES["ciel_heure"])
        assert etat == rc.Etat(0, personnalise=True)

    def test_heure_et_couleur_dependent_du_ciel(self):
        assert rc.REGLAGES["ciel_heure"].depend_de == "ciel"
        assert rc.REGLAGES["ciel_couleur"].depend_de == "ciel"


class TestQuidditchHp12:
    """HP1/HP2 : QuidditchDifficulty de la section [Accio.Game] du winmm.ini (correctif 2.2.0)."""

    ANCIEN = "[Accio.Window]\r\nLog=1\r\n\r\n[Accio.Controller]\r\nXboxLayout=1\r\n"

    def test_absent_de_l_ancien_winmm_ini(self, tmp_path):
        ini = tmp_path / "winmm.ini"
        ini.write_bytes(self.ANCIEN.encode("ascii"))
        assert rc.REGLAGES["quidditch"] not in rc.portes_par(ini, (rc.REGLAGES["quidditch"],))

    def test_ecrit_et_relu(self, tmp_path):
        ini = tmp_path / "winmm.ini"
        ini.write_bytes((self.ANCIEN + "\r\n[Accio.Game]\r\nQuidditchDifficulty=0\r\n").encode("ascii"))
        assert rc.portes_par(ini, (rc.REGLAGES["quidditch"],)) == (rc.REGLAGES["quidditch"],)
        assert rc.lire(ini, rc.REGLAGES["quidditch"]) == rc.Etat(0)
        rc.ecrire(ini, rc.REGLAGES["quidditch"], 2)
        assert "QuidditchDifficulty=2" in ini.read_bytes().decode().split("\r\n")
        assert rc.libelle_choix(rc.REGLAGES["quidditch"], 2) == tr("Expert")


class TestImagesALHeure:
    """HP4-HP6 : RealFrameTime du correctif (issues #28 et #29), livré à 1 en 1.3.4 ; clé absente = 0."""

    R = rc.REGLAGES["images_a_l_heure"]

    def test_eteint_quand_la_cle_manque_puis_aller_retour(self, ini):
        ini.write_bytes(ini.read_bytes() + b"[Accio.Game]\r\nFOV=0\r\n")
        assert (self.R.section, self.R.cle) == ("Accio.Game", "RealFrameTime")
        assert rc.lire(ini, self.R) == rc.Etat(False)
        rc.ecrire(ini, self.R, True)
        lignes = ini.read_bytes().decode().split("\r\n")
        assert lignes.index("[Accio.Game]") < lignes.index("RealFrameTime=1")
        assert rc.lire(ini, self.R) == rc.Etat(True)

    def test_le_catalogue_peut_le_declarer(self):
        from tests.test_game_data import MINIMAL_GAME
        jeu = GameData.from_dict({**MINIMAL_GAME, "fix_settings": ["images_a_l_heure"]})
        assert "images_a_l_heure" in jeu.fix_settings


class TestFermetureSansPlantageHp6:
    """HP6 : ClosedFileGuard du correctif (plantage 0xC0000005 à la fermeture), livré à 1 ; clé absente = 1."""

    R = rc.REGLAGES["fermeture_sans_plantage"]

    def test_allume_quand_la_cle_manque_puis_aller_retour(self, ini):
        ini.write_bytes(ini.read_bytes() + b"[Accio.Game]\r\nFOV=0\r\n")
        assert (self.R.section, self.R.cle) == ("Accio.Game", "ClosedFileGuard")
        assert rc.lire(ini, self.R) == rc.Etat(True)
        rc.ecrire(ini, self.R, False)
        assert "ClosedFileGuard=0" in ini.read_bytes().decode().split("\r\n")
        assert rc.lire(ini, self.R) == rc.Etat(False)

    def test_le_catalogue_peut_le_declarer(self):
        from tests.test_game_data import MINIMAL_GAME
        jeu = GameData.from_dict({**MINIMAL_GAME, "fix_settings": ["fermeture_sans_plantage"]})
        assert "fermeture_sans_plantage" in jeu.fix_settings


class TestManetteGardee:
    """HP5 et HP6 : KeepPadChoice du correctif 2.6.13 (issue #60), livré à 1 ; clé absente = 1."""

    R = rc.REGLAGES["manette_gardee"]

    def test_allume_quand_la_cle_manque_puis_aller_retour(self, ini):
        ini.write_bytes(ini.read_bytes() + b"[Accio.Game]\r\nFOV=0\r\n")
        assert (self.R.section, self.R.cle) == ("Accio.Game", "KeepPadChoice")
        assert rc.lire(ini, self.R) == rc.Etat(True)
        rc.ecrire(ini, self.R, False)
        assert "KeepPadChoice=0" in ini.read_bytes().decode().split("\r\n")
        assert rc.lire(ini, self.R) == rc.Etat(False)

    @pytest.mark.parametrize(("dll", "montre"), [((2, 6, 12, 0), False), ((2, 6, 13, 0), True)])
    def test_montre_seulement_avec_un_correctif_qui_le_lit(self, ini, monkeypatch, dll, montre):
        monkeypatch.setattr(rc, "version_dll", lambda _chemin: dll)
        assert rc.dll_connait(ini, self.R) is montre


class TestCameraFluideHp5:
    """HP5 : SimulationStep du correctif 2.3.0 (issue #28) ; 0 = pas livré de 50 ms."""

    R = rc.REGLAGES["camera_fluide"]

    def test_d_origine_quand_la_cle_manque_puis_aller_retour(self, ini):
        ini.write_bytes(ini.read_bytes() + b"[Accio.Game]\r\nFOV=0\r\n")
        assert rc.lire(ini, self.R) == rc.Etat(0)
        assert rc.libelle_choix(self.R, 0) == tr("D'origine")
        rc.ecrire(ini, self.R, 16)
        lignes = ini.read_bytes().decode().split("\r\n")
        assert lignes.index("[Accio.Game]") < lignes.index("SimulationStep=16")
        assert rc.lire(ini, self.R) == rc.Etat(16)
        assert rc.libelle_choix(self.R, 16) == tr("Fluide")

    def test_le_catalogue_peut_le_declarer(self):
        """Déclaré au catalogue 0.53 avec l'archive HP5 1.6 (DLL 2.4.0) : le jeton doit passer la
        lecture du catalogue. Sur un jeu minimal, jamais sur le contenu de games.json (règle 78)."""
        from src.core.game_data import GameData
        from tests.test_game_data import MINIMAL_GAME
        jeu = GameData.from_dict({**MINIMAL_GAME, "fix_settings": ["camera_fluide", "limite_fps"]})
        assert "camera_fluide" in jeu.fix_settings


class TestTexturesHd:
    """HP5 et HP6 : [Accio.Graphics] TextureReplace du correctif (settings.cpp, texdump.cpp) ; 0 = textures du
    jeu, 1 = les .dds de accio_remplacements\\ prennent leur place."""

    R = rc.REGLAGES["textures_hd"]

    def test_la_cle_du_correctif(self):
        assert (self.R.section, self.R.cle, self.R.onglet) == ("Accio.Graphics", "TextureReplace", "image")
        assert self.R.choix == () and self.R.defaut is False   # un interrupteur, éteint comme le correctif
        assert self.R.beta and self.R.se_voit
        assert ("RAM", 1) in self.R.cout

    def test_l_aide_dit_qu_il_faut_le_pack(self):
        assert "Il faut un pack de textures" in self.R.aide and "ne change rien" in self.R.aide

    def test_eteint_quand_la_cle_manque_puis_aller_retour(self, ini):
        assert rc.lire(ini, self.R) == rc.Etat(False)
        rc.ecrire(ini, self.R, True)
        lignes = ini.read_bytes().decode().split("\r\n")
        assert lignes.index("[Accio.Graphics]") < lignes.index("TextureReplace=1")
        assert rc.lire(ini, self.R) == rc.Etat(True)
        rc.ecrire(ini, self.R, False)
        assert "TextureReplace=0" in ini.read_bytes().decode().split("\r\n")

    def test_aucun_prereglage_n_y_touche(self):
        """Il dépend d'un pack posé à la main : un préréglage ne peut pas le promettre."""
        for _i, _n, _t, valeurs in rc.PREREGLAGES:
            assert "textures_hd" not in valeurs

    def test_range_avec_les_textures(self):
        from src.core import reglages_image
        assert reglages_image.place(self.R) == ("qualite", "Textures")

    def test_traduit_en_anglais_et_en_espagnol(self):
        from src.core.config import I18N_DIR
        for langue in ("en", "es"):
            textes = json.loads((I18N_DIR / f"{langue}.json").read_text(encoding="utf-8"))["strings"]
            assert self.R.libelle in textes and self.R.aide in textes, langue


class TestForceHaloHp5:
    """HP5 : [Accio.Graphics] NativeBloomStrength du correctif (settings.cpp, glow.h) ; la part de la lueur du
    jeu posée sur l'image, 0 à 100, 100 = jeu tel que livré et clé absente. L'ini livré de HP5 porte 60
    (vu en jeu le 2026-11-12 : le liseré orangé des cheveux et des visages part dès 60)."""

    R = rc.REGLAGES["force_halo"]

    def test_la_cle_du_correctif(self):
        assert (self.R.section, self.R.cle, self.R.onglet) == ("Accio.Graphics", "NativeBloomStrength", "image")
        assert self.R.choix == (100, 60, 30, 0)   # 100 d'abord : la valeur d'une clé absente
        assert self.R.se_voit and not self.R.beta and not self.R.depend_de

    def test_libelles(self):
        assert [rc.libelle_choix(self.R, v) for v in self.R.choix] == [
            tr("D'origine"), tr("Douce"), tr("Faible"), tr("Aucune")]

    def test_d_origine_quand_la_cle_manque_puis_l_ini_livre_a_60(self, ini):
        assert rc.lire(ini, self.R) == rc.Etat(100)
        rc.ecrire(ini, self.R, 60)
        lignes = ini.read_bytes().decode().split("\r\n")
        assert lignes.index("[Accio.Graphics]") < lignes.index("NativeBloomStrength=60")
        assert rc.lire(ini, self.R) == rc.Etat(60)
        assert rc.allume(self.R, 60) and not rc.allume(self.R, 100)

    def test_aucun_prereglage_n_y_touche(self):
        """Un goût, pas un coût : les préréglages de qualité n'y touchent pas."""
        for _i, _n, _t, valeurs in rc.PREREGLAGES:
            assert "force_halo" not in valeurs

    def test_range_avec_la_lumiere(self):
        from src.core import reglages_image
        assert reglages_image.place(self.R) == ("lumiere", "Halo et rayons")

    def test_traduit_en_anglais_et_en_espagnol(self):
        from src.core.config import I18N_DIR
        for langue in ("en", "es"):
            textes = json.loads((I18N_DIR / f"{langue}.json").read_text(encoding="utf-8"))["strings"]
            for cle in (self.R.libelle, self.R.aide, *(nom for _v, nom in self.R.etiquettes)):
                assert cle in textes, (langue, cle)


class TestSonArrierePlan:
    """MuteInBackground : éteint quand la clé manque, comme le correctif."""

    def test_eteint_par_defaut_puis_allume(self, ini):
        r = rc.REGLAGES["son_arriere_plan"]
        assert rc.lire(ini, r) == rc.Etat(False)
        rc.ecrire(ini, r, True)
        assert "MuteInBackground=1" in ini.read_bytes().decode().split("\r\n")
        assert rc.lire(ini, r) == rc.Etat(True)


class TestLangueAuDemarrage:
    """HP6 : un réglage à choix TEXTUELS (la clé Language du correctif)."""

    R = rc.REGLAGES["langue_menu"]

    @pytest.fixture
    def ini_jeu(self, ini):
        ini.write_bytes(ini.read_bytes() + b"[Accio.Game]\r\nWidth=1920\r\nLanguage=auto\r\n")
        return ini

    def test_auto_par_defaut_et_quand_la_cle_manque(self, ini_jeu, ini):
        assert rc.lire(ini_jeu, self.R) == rc.Etat("auto")
        ini.write_bytes(ini.read_bytes().replace(b"Language=auto\r\n", b""))
        assert rc.lire(ini, self.R) == rc.Etat("auto")

    def test_aller_retour_en_place(self, ini_jeu):
        rc.ecrire(ini_jeu, self.R, "es")
        lignes = ini_jeu.read_bytes().decode().split("\r\n")
        assert "Language=es" in lignes and "Language=auto" not in lignes
        assert rc.lire(ini_jeu, self.R) == rc.Etat("es")
        rc.ecrire(ini_jeu, self.R, "auto")
        assert rc.lire(ini_jeu, self.R) == rc.Etat("auto")

    def test_la_casse_ne_compte_pas_comme_dans_le_correctif(self, ini_jeu):
        ini_jeu.write_bytes(ini_jeu.read_bytes().replace(b"Language=auto", b"Language=FR"))
        assert rc.lire(ini_jeu, self.R) == rc.Etat("fr")

    def test_une_valeur_a_la_main_se_montre(self, ini_jeu):
        """« windows » (laisser faire le jeu) n'est pas proposé : il se montre tel quel."""
        ini_jeu.write_bytes(ini_jeu.read_bytes().replace(b"Language=auto", b"Language=windows"))
        assert rc.lire(ini_jeu, self.R) == rc.Etat("windows", personnalise=True)
        with pytest.raises(ValueError):
            rc.ecrire(ini_jeu, self.R, "windows")

    def test_les_langues_s_ecrivent_dans_leur_propre_langue(self):
        assert rc.libelle_choix(self.R, "es") == "Español"
        assert rc.libelle_choix(self.R, "fr") == "Français"
        assert rc.libelle_choix(self.R, "auto") == tr("Celle de Windows")
        # Les 16 langues du menu de HP6, plus « auto ».
        assert len(self.R.choix) == 17 and len(set(self.R.choix)) == 17


class TestTouches:
    def test_desactive_par_defaut(self, ini, azerty):
        assert rc.lire(ini, rc.REGLAGES["touches_zqsd"]) == rc.Etat(False)

    def test_activer_decommente_les_huit_lignes(self, ini, azerty):
        r = rc.REGLAGES["touches_zqsd"]
        rc.ecrire(ini, r, True)
        lignes = ini.read_bytes().decode().split("\r\n")
        for action, touche in AZERTY:
            assert f"{action}={touche}" in lignes
        assert rc.lire(ini, r) == rc.Etat(True)
        rc.ecrire(ini, r, False)
        assert rc.lire(ini, r) == rc.Etat(False)
        assert ";MoveUp=Z" in ini.read_bytes().decode().split("\r\n")

    def test_touches_choisies_a_la_main_signalees(self, ini, azerty):
        ini.write_bytes(ini.read_bytes().replace(b";MoveUp=Z", b"MoveUp=I"))
        assert rc.lire(ini, rc.REGLAGES["touches_zqsd"]) == rc.Etat(False, personnalise=True)

    def test_hors_windows_les_positions_us(self, monkeypatch):
        """Sous Linux la disposition de Wine ne se lit pas d'ici : WASD."""
        monkeypatch.setattr(sys, "platform", "linux")
        assert dict(rc.touches_preregle())["MoveUp"] == "W"
        assert dict(rc.touches_preregle())["MoveLeft"] == "A"

    def test_le_texte_porte_les_lettres_du_clavier(self, azerty):
        libelle, aide = rc.textes(rc.REGLAGES["touches_zqsd"])
        assert "ZQSD" in libelle
        assert "ZQSD" in aide and "{" not in aide


# ── La fenêtre ──

def _jeu(tmp_path, fix_settings):
    return GameData.from_dict({
        "id": "hp4", "name": "HP4", "year": 2005, "description": "d", "developer": "d",
        "executable": "HP4/gof_f.exe", "cover_image": "c.jpg", "fix_settings": list(fix_settings)})


def _manager(tmp_path):
    return SimpleNamespace(game_language=lambda g: None, langues_disponibles=lambda g: (),
                           config=SimpleNamespace(install_path=tmp_path))


def _dialogue(qtbot, jeu, manager):
    from src.ui.game_settings_dialog import GameSettingsDialog
    dlg = GameSettingsDialog(jeu, manager, lambda code: True)
    qtbot.addWidget(dlg)
    return dlg


def _textes(dlg):
    from PyQt6.QtWidgets import QLabel
    return " ".join(lb.text() for lb in dlg.findChildren(QLabel))


class TestFenetre:
    def test_jeu_absent(self, qtbot, tmp_path):
        dlg = _dialogue(qtbot, _jeu(tmp_path, ["arriere_plan"]), _manager(tmp_path))
        assert tr("Installez le jeu pour régler son correctif.") in _textes(dlg)

    def test_jeu_absent_le_dit_une_fois_par_page(self, qtbot, tmp_path):
        """L'arrière-plan et les touches vivent dans la page « Jeu » : deux cartes y portaient la même phrase
        (audit du 2026-12-12)."""
        dlg = _dialogue(qtbot, _jeu(tmp_path, ["arriere_plan", "touches_zqsd"]), _manager(tmp_path))
        assert _textes(dlg).count(tr("Installez le jeu pour régler son correctif.")) == 1

    def test_ancien_correctif_dit_que_ca_arrive(self, qtbot, tmp_path):
        (tmp_path / "HP4").mkdir()
        (tmp_path / "HP4" / "d3d9.ini").write_bytes(INI_ANCIEN.encode("ascii"))
        dlg = _dialogue(qtbot, _jeu(tmp_path, ["arriere_plan"]), _manager(tmp_path))
        assert tr("Ces réglages arrivent avec la prochaine version du correctif "
                  "de ce jeu.") in _textes(dlg)

    def test_le_mode_difficile_n_apparait_qu_avec_sa_section(self, qtbot, tmp_path):
        from src.ui.toggle_switch import ToggleSwitch
        (tmp_path / "HP4").mkdir()
        (tmp_path / "HP4" / "d3d9.ini").write_bytes(INI_V2.encode("ascii"))
        dlg = _dialogue(qtbot, _jeu(tmp_path, ["arriere_plan", "degats_recus"]), _manager(tmp_path))
        assert [r.ident for r in dlg._reglages] == ["arriere_plan"]
        assert len(dlg.findChildren(ToggleSwitch)) == 1

    def test_un_interrupteur_ecrit_aussitot(self, qtbot, tmp_path):
        from src.ui.toggle_switch import ToggleSwitch
        (tmp_path / "HP4").mkdir()
        ini = tmp_path / "HP4" / "d3d9.ini"
        ini.write_bytes(INI_V2.encode("ascii"))
        dlg = _dialogue(qtbot, _jeu(tmp_path, ["arriere_plan"]), _manager(tmp_path))
        bascules = dlg.findChildren(ToggleSwitch)
        assert len(bascules) == 1 and bascules[0].isChecked()
        bascules[0]._basculer()
        assert b"KeepRunningInBackground=0" in ini.read_bytes()

    def test_la_limite_d_images_ecrit_aussitot(self, qtbot, tmp_path):
        (tmp_path / "HP4").mkdir()
        ini = tmp_path / "HP4" / "d3d9.ini"
        ini.write_bytes(INI_V2.encode("ascii"))
        dlg = _dialogue(qtbot, _jeu(tmp_path, ["limite_fps"]), _manager(tmp_path))
        choix = dlg._page_img.ligne("limite_fps").controle   # dans « Fluidité » (audit UI reg21)
        assert choix.valeur() == 100
        choix.boutons()[rc.REGLAGES["limite_fps"].choix.index(60)].click()
        assert b"FPSLimit=60" in ini.read_bytes()

    def test_l_anticrenelage_ecrit_aussitot(self, qtbot, tmp_path):
        (tmp_path / "HP4").mkdir()
        ini = tmp_path / "HP4" / "d3d9.ini"
        ini.write_bytes(INI_V2.encode("ascii"))
        dlg = _dialogue(qtbot, _jeu(tmp_path, ["anticrenelage"]), _manager(tmp_path))
        boutons = dlg._page_img.ligne("anticrenelage").controle
        assert boutons.valeur() == 0
        assert [b.text() for b in boutons.boutons()] == [tr("Éteint"), "×2", "×4", "×8"]
        boutons.boutons()[2].click()
        assert b"Antialiasing=4" in ini.read_bytes()

    def test_transparence_eteinte_sans_la_cle_puis_aller_retour(self, ini):
        """TransparencyAntialiasing : un interrupteur, 0 quand la clé manque
        (l'ini des archives publiées ne la porte pas), ajouté dans SA section."""
        r = rc.REGLAGES["anticrenelage_transparence"]
        assert rc.lire(ini, r) == rc.Etat(False)
        rc.ecrire(ini, r, True)
        lignes = ini.read_bytes().decode().split("\r\n")
        assert "TransparencyAntialiasing=1" in lignes
        assert (lignes.index("[Accio.Graphics]") < lignes.index("TransparencyAntialiasing=1")
                < lignes.index("[Accio.Overlay]"))
        assert rc.lire(ini, r) == rc.Etat(True)
        rc.ecrire(ini, r, False)
        assert rc.lire(ini, r) == rc.Etat(False)

    def test_tout_hp4_tient_dans_l_ecran_et_le_pied_ne_chevauche_rien(self, qtbot, tmp_path):
        """Les réglages de HP4 et son long titre : la fenêtre ne dépasse pas
        l'écran (les pages défilent), et le pied, avec « Rétablir », est SOUS la
        zone qui défile. L'ancienne boîte comptait le titre sur une ligne, et
        son bouton recouvrait les rubriques."""
        from PyQt6.QtWidgets import QPushButton
        (tmp_path / "HP4").mkdir()
        (tmp_path / "HP4" / "d3d9.ini").write_bytes(INI_V2.encode("ascii"))
        tous = ["arriere_plan", "limite_fps", "touches_zqsd", "lissage", "anticrenelage",
                "anticrenelage_transparence", "compteur_fps", "panneau_perfs"]
        jeu = GameData.from_dict({
            "id": "hp4", "name": "Harry Potter et la Coupe de Feu", "year": 2005, "description": "d",
            "developer": "d", "executable": "HP4/gof_f.exe", "cover_image": "c.jpg", "fix_settings": tous})
        dlg = _dialogue(qtbot, jeu, _manager(tmp_path))
        dlg.show()
        qtbot.waitExposed(dlg)
        assert dlg.height() <= dlg.screen().availableGeometry().height()
        (reset,) = [b for b in dlg.findChildren(QPushButton)
                    if b.text() == tr("Revenir à l'installation")]
        haut_reset = reset.mapTo(dlg, reset.rect().topLeft()).y()
        assert haut_reset > dlg._defile.geometry().bottom()
        assert haut_reset + reset.height() <= dlg.height()
        # Plus de bouton « Fermer » : le retour à la fiche est en haut du rail.
        assert not [b for b in dlg.findChildren(QPushButton) if b.text() == tr("Fermer")]
        assert [b for b in dlg.findChildren(QPushButton) if b.text() == tr("Bibliothèque")]

    def test_echec_d_ecriture_remet_le_controle_et_le_dit(self, qtbot, tmp_path, monkeypatch):
        from src.ui.toggle_switch import ToggleSwitch
        (tmp_path / "HP4").mkdir()
        (tmp_path / "HP4" / "d3d9.ini").write_bytes(INI_V2.encode("ascii"))
        dlg = _dialogue(qtbot, _jeu(tmp_path, ["arriere_plan"]), _manager(tmp_path))

        def refus(*_a):
            raise PermissionError("lecture seule")
        monkeypatch.setattr(rc, "_ecrire", refus)
        (bascule,) = dlg.findChildren(ToggleSwitch)
        bascule._basculer()
        assert bascule.isChecked()   # remis sur ce que porte le fichier
        assert not dlg._erreur.isHidden()

    def test_chaque_reglage_dans_son_onglet(self, qtbot, tmp_path):
        """« Celui qui veut juste son clavier voit des paramètres graphiques » (Ludo,
        2026-09-28) : les touches ne sont PAS sur la page de l'image, et un onglet
        sans contenu n'existe pas."""
        from src.ui.toggle_switch import ToggleSwitch
        (tmp_path / "HP4").mkdir()
        (tmp_path / "HP4" / "d3d9.ini").write_bytes(INI_V2.encode("ascii"))
        dlg = _dialogue(qtbot, _jeu(tmp_path, ["touches_zqsd", "surechantillonnage", "compteur_fps"]),
                        _manager(tmp_path))
        # Quatre rubriques au plus (audit UI reg21) : les touches dans « Jeu », avec les captures
        # (le nouveau correctif a sa touche, F12) ; le compteur d'images dans la « Fluidité » de l'Image.
        assert list(dlg._onglets) == ["image", "jeu"]
        image, jeu = pages(dlg)
        assert jeu.isAncestorOf(dlg._controles["touches_zqsd"])
        assert not image.isAncestorOf(dlg._controles["touches_zqsd"])
        assert isinstance(dlg._page_img.ligne("compteur_fps").controle, ToggleSwitch)
        dlg._onglets["jeu"].click()
        assert dlg._defile.currentIndex() == 1

    def test_les_reperes_disent_le_cout_et_ce_qui_se_voit(self, qtbot, tmp_path):
        """Trois points pour le coût, l'œil pour ce qui se voit, le détail au survol."""
        from src.ui.reglages_widgets import _Points
        (tmp_path / "HP4").mkdir()
        (tmp_path / "HP4" / "d3d9.ini").write_bytes(INI_V2.encode("ascii"))
        dlg = _dialogue(qtbot, _jeu(tmp_path, ["surechantillonnage", "arriere_plan"]), _manager(tmp_path))
        page = dlg._page_img
        bloc = page.ligne("surechantillonnage")
        (points,) = [p for p in bloc.findChildren(_Points) if p.niveau]
        assert points.niveau == 3 and tr("Carte graphique (GPU)") in points.toolTip()
        # « Se voit » est dans la fiche de droite, qui remplace l'œil de chaque ligne.
        bloc.survolee.emit("surechantillonnage")
        assert tr("Se voit nettement à l’écran.") in page.fiche.texte.text()

    def test_la_couleur_suit_le_niveau(self, qtbot, tmp_path):
        """Orange moyen, rouge extrême (Ludo, 2026-09-30) ; le faible ne se dit plus sur la
        ligne (refonte B, 2026-11-13)."""
        from src.ui.reglages_widgets import _COULEURS_COUT, _Points
        (tmp_path / "HP4").mkdir()
        (tmp_path / "HP4" / "d3d9.ini").write_bytes(INI_V2.encode("ascii"))
        dlg = _dialogue(qtbot, _jeu(tmp_path, ["surechantillonnage", "filtrage", "anticrenelage"]),
                        _manager(tmp_path))
        assert not [p for p in dlg._page_img.ligne("filtrage").findChildren(_Points) if p.niveau]
        for ident, niveau in (("anticrenelage", 2), ("surechantillonnage", 3)):
            (points,) = [p for p in dlg._page_img.ligne(ident).findChildren(_Points) if p.niveau]
            assert (points.niveau, points.couleur) == (niveau, _COULEURS_COUT[niveau])
        assert len(set(_COULEURS_COUT.values())) == 3

    def test_chaque_reglage_a_une_vraie_description(self):
        """Derrière le « ? », une description qui explique (Ludo : « une bonne description »)."""
        for r in rc.REGLAGES.values():
            _libelle, aide = rc.textes(r)
            assert len(aide) >= 40, f"{r.ident} : « {aide} »"

    def test_la_fiche_dit_tout_du_reglage_survole(self, qtbot, tmp_path):
        """Description, coût en clair et ce qu'il éteint : tout dans la fiche de droite."""
        (tmp_path / "HP4").mkdir()
        (tmp_path / "HP4" / "d3d9.ini").write_bytes(INI_V2.encode("ascii"))
        dlg = _dialogue(qtbot, _jeu(tmp_path, ["lissage", "anticrenelage", "occlusion"]),
                        _manager(tmp_path))
        page = dlg._page_img
        page.ligne("anticrenelage").survolee.emit("anticrenelage")
        assert tr("Carte graphique (GPU)") in page.fiche.notes.text() and tr("moyenne") in page.fiche.notes.text()
        assert tr("Ombres de contact").lower() in page.fiche.texte.text().lower()   # l'allumer les éteint

    def test_une_dependance_absente_du_jeu_n_est_pas_citee(self, qtbot, tmp_path):
        (tmp_path / "HP4").mkdir()
        (tmp_path / "HP4" / "d3d9.ini").write_bytes(INI_V2.encode("ascii"))
        dlg = _dialogue(qtbot, _jeu(tmp_path, ["occlusion"]), _manager(tmp_path))
        assert "FXAA" not in dlg._fiche("x", rc.REGLAGES["occlusion"])

    def test_sans_reglage_declare_la_rubrique_reste_verrouillee(self, qtbot, tmp_path):
        dlg = _dialogue(qtbot, _jeu(tmp_path, []), _manager(tmp_path))
        assert tr("BIENTÔT") in _textes(dlg)
        assert tr("Installez le jeu pour régler son correctif.") not in _textes(dlg)


def test_le_module_ne_depend_pas_de_qt():
    source = Path(rc.__file__).read_text(encoding="utf-8")
    assert "PyQt6" not in source


class TestEffetsDImage:
    """Les effets du correctif ouverts au lanceur (Ludo, 2026-09-28 : « il y a bcp
    d'options dans le ini mais quasiment aucune modifiable depuis le launcher »)."""

    def test_un_effet_s_eteint_en_place(self, ini):
        ini.write_bytes(ini.read_bytes().replace(b"FXAA=0", b"FXAA=1\r\nSSAO=1\r\nVibrance=0.30"))
        rc.ecrire(ini, rc.REGLAGES["occlusion"], False)
        assert rc.lire(ini, rc.REGLAGES["occlusion"]).valeur is False
        assert b"SSAO=0\r\n" in ini.read_bytes()

    def test_la_vivacite_livree_se_lit_comme_un_cran_nomme(self, ini):
        ini.write_bytes(ini.read_bytes().replace(b"FXAA=0", b"FXAA=1\r\nVibrance=0.30"))
        reglage = rc.REGLAGES["vivacite"]
        etat = rc.lire(ini, reglage)
        assert etat == rc.Etat(0.3)
        # Le cran porte son chiffre : une valeur réglée à la main se situe parmi eux.
        assert rc.libelle_choix(reglage, etat.valeur) == tr("Moyenne") + " (0,3)"
        assert rc.libelle_choix(reglage, 0) == tr("Aucune") + " (0)"

    def test_les_netetes_lointaines_portent_un_vrai_signe_moins(self):
        assert rc.libelle_choix(rc.REGLAGES["textures_lointaines"], -0.5) \
            == tr("Un peu plus nettes") + " (−0,5)"

    def test_une_valeur_a_la_main_se_range_entre_ses_voisins(self):
        assert rc.rang_a_la_main(rc.REGLAGES["vivacite"], 0.35) == 3      # après Moyenne (0,3)
        assert rc.rang_a_la_main(rc.REGLAGES["vert_relief"], 0.5) == 2    # 1, 0.6 | 0.5 | 0.4
        assert rc.rang_a_la_main(rc.REGLAGES["vivacite"], 0.9) == 5       # au-delà du plus fort
        assert rc.rang_a_la_main(rc.REGLAGES["ciel_heure"], 14) == 8      # crans sans ordre : à la fin

    def test_les_valeurs_livrees_sont_des_crans(self):
        """HP4/HP6 livrent 0.30 et 0.20, HP5 0.60 et 0.30 : aucun « réglé à la main »."""
        assert {0.3, 0.6} <= set(rc.REGLAGES["vivacite"].choix)
        assert {0.2, 0.3} <= set(rc.REGLAGES["contraste"].choix)
        assert 16 in rc.REGLAGES["filtrage"].choix

    def test_une_valeur_reglee_a_la_main_suit_la_virgule_de_la_langue(self):
        """« 0.28 (réglé à la main) » s'affichait avec le point de l'ini (2026-10-15)."""
        from src.core import i18n
        ancienne = i18n.get_language()
        try:
            i18n.set_language("fr")
            assert rc.texte_valeur(0.28) == "0,28"
            assert rc.texte_valeur(2.0) == "2"
            assert rc.texte_valeur(16) == "16"
            i18n.set_language("en")
            assert rc.texte_valeur(0.28) == "0.28"
        finally:
            i18n.set_language(ancienne)

    def test_le_cout_suit_la_ponctuation_de_la_langue(self):
        """f119 : « Graphics card (GPU) : extreme », l'espace française en anglais et en espagnol."""
        from src.core import i18n
        from src.ui.page_image import _html_cout
        ancienne = i18n.get_language()
        try:
            for langue, attendu in (("en", "(GPU): "), ("es", "(GPU): "), ("fr", "(GPU) : ")):
                i18n.set_language(langue)
                assert attendu in _html_cout(rc.REGLAGES["surechantillonnage"]), langue
        finally:
            i18n.set_language(ancienne)

    def test_chaque_effet_est_dans_l_onglet_image(self):
        for ident in ("filtrage", "occlusion", "halo", "rayons", "couleurs", "vivacite", "contraste"):
            assert rc.REGLAGES[ident].onglet == "image", ident


class TestRemiseALOrigine:
    """« Revenir à l'installation » : l'ini d'avant la première retouche."""

    def test_la_premiere_retouche_garde_l_origine(self, ini):
        avant = ini.read_bytes()
        assert not rc.a_une_origine(ini)
        rc.ecrire(ini, rc.REGLAGES["limite_fps"], 60)
        assert rc.chemin_origine(ini).read_bytes() == avant

    def test_la_copie_n_est_jamais_ecrasee(self, ini):
        avant = ini.read_bytes()
        rc.ecrire(ini, rc.REGLAGES["limite_fps"], 60)
        rc.ecrire(ini, rc.REGLAGES["limite_fps"], 144)
        assert rc.chemin_origine(ini).read_bytes() == avant

    def test_remet_les_reglages_et_rien_d_autre(self, ini):
        rc.ecrire(ini, rc.REGLAGES["limite_fps"], 60)
        rc.ecrire(ini, rc.REGLAGES["lissage"], True)
        # Une clé que le lanceur ne règle pas, posée après coup : elle reste.
        rc.poser_valeur(ini, "Accio.Overlay", "OverlayKey", "120")
        rc.remettre_origine(ini, (rc.REGLAGES["limite_fps"], rc.REGLAGES["lissage"]))
        assert rc.lire(ini, rc.REGLAGES["limite_fps"]).valeur == 100
        assert rc.lire(ini, rc.REGLAGES["lissage"]).valeur is False
        assert b"OverlayKey=120\r\n" in ini.read_bytes()

    def test_une_cle_absente_de_l_origine_retourne_au_defaut(self, ini):
        rc.ecrire(ini, rc.REGLAGES["occlusion"], True)   # SSAO n'existait pas
        rc.remettre_origine(ini, (rc.REGLAGES["occlusion"],))
        assert rc.lire(ini, rc.REGLAGES["occlusion"]).valeur is False
        assert b"\r\nSSAO=1" not in ini.read_bytes()

    def test_touches_et_panneau_reviennent_aussi(self, ini, azerty):
        rc.ecrire(ini, rc.REGLAGES["touches_zqsd"], True)
        rc.ecrire(ini, rc.REGLAGES["panneau_perfs"], True)
        rc.remettre_origine(ini, (rc.REGLAGES["touches_zqsd"], rc.REGLAGES["panneau_perfs"]))
        assert rc.lire(ini, rc.REGLAGES["touches_zqsd"]).valeur is False
        assert rc.lire(ini, rc.REGLAGES["panneau_perfs"]).valeur is False

    def test_le_bouton_remet_les_controles(self, qtbot, tmp_path):
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QPushButton
        dossier = tmp_path / "HP4"
        dossier.mkdir()
        (dossier / "d3d9.ini").write_bytes(INI_V2.encode("ascii"))
        dlg = _dialogue(qtbot, _jeu(tmp_path, ["lissage"]), _manager(tmp_path))
        bouton = next(b for b in dlg.findChildren(QPushButton)
                      if b.text() == tr("Revenir à l'installation"))
        assert not bouton.isEnabled()   # rien à rétablir tant que rien n'a changé
        bascule = dlg._page_img.ligne("lissage").controle
        qtbot.mouseClick(bascule, Qt.MouseButton.LeftButton)
        assert bascule.isChecked()
        assert bouton.isEnabled()
        dlg._confirmer_origine = lambda _pages: True   # la vraie question : test_reglages_finitions
        bouton.click()
        assert not bascule.isChecked()
        assert rc.lire(dossier / "d3d9.ini", rc.REGLAGES["lissage"]).valeur is False


class TestDependances:
    """Ce qu'un réglage éteint prive d'effet se grise ; MSAA et ombres de contact
    s'excluent (Ludo, 2026-09-28 : « si un paramètre désactive d'autres paramètres,
    il faut que ça se désactive aussi dans le launcher »)."""

    def test_fxaa_eteint_bloque_les_effets_et_les_couleurs(self):
        valeurs = {"lissage": False, "couleurs": True, "vivacite": 0.3, "occlusion": True}
        for ident in ("occlusion", "couleurs", "vivacite"):
            assert rc.bloque_par(rc.REGLAGES[ident], valeurs) is rc.REGLAGES["lissage"], ident

    def test_couleurs_eteintes_bloquent_vivacite_et_contraste(self):
        valeurs = {"lissage": True, "couleurs": False, "vivacite": 0.3}
        assert rc.bloque_par(rc.REGLAGES["vivacite"], valeurs) is rc.REGLAGES["couleurs"]
        assert rc.bloque_par(rc.REGLAGES["couleurs"], valeurs) is None

    def test_un_parent_absent_du_jeu_ne_bloque_rien(self):
        assert rc.bloque_par(rc.REGLAGES["occlusion"], {"occlusion": True}) is None

    @pytest.mark.parametrize(("ident", "voulu", "nom_voulu"), [
        ("ciel_heure", 3, "Heure choisie"), ("ciel_couleur", 4, "Couleur choisie")])
    def test_le_ciel_n_agit_que_sur_sa_valeur(self, ident, voulu, nom_voulu):
        """Audit UI v48 : « Bleu » laissait l'heure et la couleur actives, sans effet en jeu."""
        enfant, ciel = rc.REGLAGES[ident], rc.REGLAGES["ciel"]
        for autre in (0, 1, 2, 3, 4):
            attendu = None if autre == voulu else ciel
            assert rc.bloque_par(enfant, {"ciel": autre}) is attendu, autre
        assert rc.phrase_blocage(enfant, ciel) == f"Sans effet tant que « Ciel » n'est pas sur « {nom_voulu} »."
        assert rc.phrase_blocage(rc.REGLAGES["occlusion"], rc.REGLAGES["lissage"]) == \
            "Sans effet tant que « Adoucir les contours » est éteint."

    def test_la_transparence_suit_le_msaa(self):
        assert rc.bloque_par(rc.REGLAGES["anticrenelage_transparence"],
                             {"anticrenelage": 0}) is rc.REGLAGES["anticrenelage"]
        assert rc.bloque_par(rc.REGLAGES["anticrenelage_transparence"], {"anticrenelage": 4}) is None

    def _fenetre(self, qtbot, tmp_path, idents):
        dossier = tmp_path / "HP4"
        dossier.mkdir()
        (dossier / "d3d9.ini").write_bytes(
            INI_V2.replace("FXAA=0", "FXAA=1\r\nAntialiasing=0\r\nSSAO=1\r\nColorGrading=1").encode("ascii"))
        return _dialogue(qtbot, _jeu(tmp_path, idents), _manager(tmp_path)), dossier / "d3d9.ini"

    def test_eteindre_le_fxaa_replie_les_effets_sans_les_reecrire(self, qtbot, tmp_path):
        """Audit UI reg22 : ce qui n'a plus d'effet se replie sous son parent, il ne reste pas grisé."""
        from PyQt6.QtCore import Qt
        dlg, ini = self._fenetre(qtbot, tmp_path, ["lissage", "occlusion", "couleurs"])
        page = dlg._page_img
        occlusion, couleurs = page.ligne("occlusion"), page.ligne("couleurs")
        assert not occlusion.isHidden()
        qtbot.mouseClick(page.ligne("lissage").controle, Qt.MouseButton.LeftButton)
        assert occlusion.isHidden() and couleurs.isHidden()
        assert rc.lire(ini, rc.REGLAGES["occlusion"]).valeur is True   # rallumer rend l'effet
        qtbot.mouseClick(page.ligne("lissage").controle, Qt.MouseButton.LeftButton)
        assert not occlusion.isHidden()

    def test_choisir_le_msaa_eteint_les_ombres_de_contact(self, qtbot, tmp_path):
        dlg, ini = self._fenetre(qtbot, tmp_path, ["lissage", "anticrenelage", "occlusion"])
        page = dlg._page_img
        page.ligne("anticrenelage").controle.boutons()[2].click()
        assert rc.lire(ini, rc.REGLAGES["anticrenelage"]).valeur == 4
        assert rc.lire(ini, rc.REGLAGES["occlusion"]).valeur is False
        assert not page.ligne("occlusion").controle.isChecked()

    def test_rallumer_les_ombres_eteint_le_msaa(self, qtbot, tmp_path):
        from PyQt6.QtCore import Qt
        dlg, ini = self._fenetre(qtbot, tmp_path, ["lissage", "anticrenelage", "occlusion"])
        page = dlg._page_img
        msaa = page.ligne("anticrenelage").controle
        msaa.boutons()[2].click()
        qtbot.mouseClick(page.ligne("occlusion").controle, Qt.MouseButton.LeftButton)
        assert rc.lire(ini, rc.REGLAGES["occlusion"]).valeur is True
        assert rc.lire(ini, rc.REGLAGES["anticrenelage"]).valeur == 0
        assert msaa.valeur() == 0


INI_JEU = INI_V2 + "\r\n".join(["[Accio.Game]", "Width=1920", "Height=1080", "AspectRatio=16:9", ""])


class TestAffichage:
    """Résolution, mode, format : ouverts au lanceur le 2026-09-30, à voir en jeu."""

    def test_la_resolution_se_lit_et_s_ecrit_sur_ses_deux_cles(self, tmp_path):
        ini = tmp_path / "d3d9.ini"
        ini.write_bytes(INI_JEU.encode("ascii"))
        r = rc.REGLAGES["resolution"]
        assert rc.lire(ini, r) == rc.Etat("1920x1080")
        rc.ecrire(ini, r, "2560x1440")
        lignes = ini.read_bytes().decode().split("\r\n")
        assert "Width=2560" in lignes and "Height=1440" in lignes
        assert rc.lire(ini, r) == rc.Etat("2560x1440")

    def test_une_resolution_absente_est_celle_du_jeu_livre(self, ini):
        r = rc.REGLAGES["resolution"]
        assert rc.lire(ini, r) == rc.Etat("640x480")
        assert rc.libelle_choix(r, "640x480") == tr("D'origine (640×480)")

    def test_une_resolution_hors_liste_est_montree_pas_ecrasee(self, tmp_path):
        ini = tmp_path / "d3d9.ini"
        ini.write_bytes(INI_JEU.replace("Width=1920", "Width=3440").replace(
            "Height=1080", "Height=1440").encode("ascii"))
        assert rc.lire(ini, rc.REGLAGES["resolution"]) == rc.Etat("3440x1440", personnalise=True)
        with pytest.raises(ValueError):
            rc.ecrire(ini, rc.REGLAGES["resolution"], "3440x1440")

    def test_la_remise_a_l_origine_couvre_les_deux_cles(self, tmp_path):
        ini = tmp_path / "d3d9.ini"
        ini.write_bytes(INI_JEU.encode("ascii"))
        r = rc.REGLAGES["resolution"]
        rc.ecrire(ini, r, "1280x720")
        rc.remettre_origine(ini, [r])
        assert rc.lire(ini, r) == rc.Etat("1920x1080")

    def test_le_format_est_un_choix_textuel(self, tmp_path):
        ini = tmp_path / "d3d9.ini"
        ini.write_bytes(INI_JEU.encode("ascii"))
        r = rc.REGLAGES["format_image"]
        assert rc.lire(ini, r) == rc.Etat("16:9")
        rc.ecrire(ini, r, "21:9")
        assert "AspectRatio=21:9" in ini.read_bytes().decode().split("\r\n")

    def test_le_mode_d_affichage_se_nomme(self):
        r = rc.REGLAGES["mode_fenetre"]
        assert rc.libelle_choix(r, 1) == tr("Plein écran sans bordure")
        assert rc.libelle_choix(r, 3) == tr("Fenêtre redimensionnable")


class TestPrereglages:
    def test_reduits_aux_reglages_du_jeu(self):
        hp5 = rc.reglages_du_jeu(["lissage", "surechantillonnage", "filtrage", "occlusion", "halo"])
        prereglages = rc.prereglages_du_jeu(hp5)
        assert [p[0] for p in prereglages] == ["legere", "equilibree", "maximale"]
        for _i, _n, _t, valeurs in prereglages:
            assert set(valeurs) <= {r.ident for r in hp5}
            assert "anticrenelage" not in valeurs   # HP5 n'a pas de MSAA

    def test_trop_peu_de_reglages_pas_de_prereglage(self):
        assert rc.prereglages_du_jeu(rc.reglages_du_jeu(["lissage", "couleurs"])) == ()

    def test_le_courant_se_reconnait(self):
        prereglages = rc.prereglages_du_jeu(rc.reglages_du_jeu(
            ["lissage", "surechantillonnage", "filtrage", "occlusion"]))
        maximale = dict(next(p[3] for p in prereglages if p[0] == "maximale"))
        assert rc.prereglage_courant(prereglages, maximale) == "maximale"
        assert rc.prereglage_courant(prereglages, {**maximale, "filtrage": 8}) == ""

    def test_aucun_prereglage_ne_contredit_une_exclusion(self):
        """Le MSAA et les ombres de contact s'excluent : un préréglage ne pose pas les deux."""
        for _i, _n, _t, valeurs in rc.PREREGLAGES:
            assert not (valeurs.get("anticrenelage") and valeurs.get("occlusion"))

    def test_chaque_valeur_est_proposee_par_son_reglage(self):
        for _i, _n, _t, valeurs in rc.PREREGLAGES:
            for ident, valeur in valeurs.items():
                r = rc.REGLAGES[ident]
                assert (valeur in r.choix) if r.choix else isinstance(valeur, bool), ident


class TestPageImage:
    """L'onglet Image refait d'après la maquette « Curseurs gradués » (Ludo, 2026-11-13) : six
    catégories en onglets, des boutons, des curseurs, une fiche à droite (`ui/page_image.py`)."""

    IDENTS = ["lissage", "nettete", "surechantillonnage", "filtrage", "occlusion", "halo", "rayons"]

    def _fenetre(self, qtbot, tmp_path, idents=None):
        dossier = tmp_path / "HP4"
        dossier.mkdir()
        (dossier / "d3d9.ini").write_bytes(INI_JEU.encode("ascii"))
        dlg = _dialogue(qtbot, _jeu(tmp_path, idents or self.IDENTS), _manager(tmp_path))
        return dlg, dlg._page_img, dossier / "d3d9.ini"

    def test_les_reglages_vont_dans_leurs_categories(self, qtbot, tmp_path):
        _dlg, page, _ini = self._fenetre(qtbot, tmp_path, self.IDENTS + ["ciel", "couleurs", "vivacite"])
        assert [c.ident for c in page.categories] == ["qualite", "lumiere", "couleurs", "ciel"]
        assert page.categorie_de("surechantillonnage") == "qualite"
        assert page.categorie_de("occlusion") == "lumiere"
        assert page.categorie_de("vivacite") == "couleurs"

    def test_pas_d_infobulle_quand_la_fiche_dit_deja_tout(self, qtbot, tmp_path):
        """Ludo, 2026-11-13 : l'infobulle répétait la fiche de droite ; sans fiche (fenêtre
        étroite), elle reste le seul endroit de la description."""
        from PyQt6.QtCore import QEvent, QPoint
        from PyQt6.QtGui import QHelpEvent
        _dlg, page, _ini = self._fenetre(qtbot, tmp_path)
        ligne = page.ligne("nettete")
        bulle = QHelpEvent(QEvent.Type.ToolTip, QPoint(5, 5), ligne.mapToGlobal(QPoint(5, 5)))
        ligne.fiche_ouverte = lambda: True
        assert ligne.event(bulle) is True and ligne.eventFilter(ligne.points, bulle) is True
        ligne.fiche_ouverte = lambda: False
        assert ligne.eventFilter(ligne.points, bulle) is False
        assert ligne.toolTip(), "la description reste pour la fenêtre étroite"

    def test_la_fiche_montre_l_avant_apres_du_reglage_qui_en_a_un(self, qtbot, tmp_path, monkeypatch):
        """Les aperçus pris en jeu (`apercus_image`) : la fiche montre celui du réglage actif, du jeu
        de la page, et se cache pour un réglage qui n'en a pas."""
        from src.core import apercus_image
        from src.ui import page_image
        demandes = []

        def apercu(jeu, ident):
            demandes.append((jeu, ident))
            return (apercus_image.Apercu(tmp_path / "a.jpg", tmp_path / "b.jpg", "Coupé"),) if ident == "lissage" else ()

        monkeypatch.setattr(page_image.apercus_image, "apercus", apercu)
        _dlg, page, _ini = self._fenetre(qtbot, tmp_path)
        page._activer("lissage")
        assert not page.fiche.apercu.isHidden() and ("hp4", "lissage") in demandes
        page._activer("nettete")
        assert page.fiche.apercu.isHidden()

    def test_l_avant_apres_dit_d_origine_quand_accio_garde_le_jeu(self, qtbot, tmp_path):
        """Ludo, 2026-12-03 : l'image la moins belle portait le nom d'Accio, qui n'y touche pas."""
        _dlg, page, _ini = self._fenetre(qtbot, tmp_path)
        page._accio["surechantillonnage"], page._jeu["surechantillonnage"] = 1, 1
        assert page._nom_livree("surechantillonnage") == tr("D'origine")
        page._accio["surechantillonnage"] = 1.5
        assert page._nom_livree("surechantillonnage") == "Accio"
        page._accio["inconnu"] = None
        assert page._nom_livree("inconnu") == "Accio"

    def test_la_fiche_et_son_avant_apres_s_elargissent_en_plein_ecran(self, qtbot, tmp_path):
        from src.ui.page_image import _LARGEUR_FICHE, _LARGEUR_FICHE_MAX
        dlg, page, _ini = self._fenetre(qtbot, tmp_path)
        dlg.resize(1250, 800)
        dlg.show()
        qtbot.waitExposed(dlg)
        qtbot.waitUntil(lambda: _LARGEUR_FICHE <= page.fiche.width() < _LARGEUR_FICHE + 20)
        dlg.resize(1920, 1000)
        qtbot.waitUntil(lambda: page.fiche.width() > 450)
        assert page.fiche.width() <= _LARGEUR_FICHE_MAX
        assert page.fiche.apercu.width() == page.fiche.width() - 36

    def test_un_prereglage_montre_son_avant_apres(self, qtbot, tmp_path, monkeypatch):
        from src.core import apercus_image
        from src.ui import page_image
        monkeypatch.setattr(page_image.apercus_image, "apercus", lambda _jeu, ident: (apercus_image.Apercu(
            tmp_path / f"{ident}.jpg", tmp_path / "b.jpg", "D'origine"),))
        _dlg, page, _ini = self._fenetre(qtbot, tmp_path)
        page._apercu("legere")
        image = page.image_prereglage
        assert image._apercus[0].accio.stem == "prereglage_legere" and image._livree == tr("Légère")
        page._apercu("")
        assert image._apercus[0].accio.stem == "prereglage_legere", "il reste pour qu'on en tire le trait"

    def test_la_ligne_dont_parle_la_fiche_est_en_surbrillance(self, qtbot, tmp_path):
        """La règle est sur la ligne elle-même : le « background: transparent » sans sélecteur
        des conteneurs écrasait celle de la page (surbrillance invisible, 2026-11-13)."""
        dlg, page, _ini = self._fenetre(qtbot, tmp_path)
        dlg.resize(1400, 900)
        dlg.show()
        page._activer("lissage")
        ligne = page.ligne("nettete")
        qtbot.wait(10)
        avant = ligne.grab().toImage()
        page._activer("nettete")
        qtbot.wait(10)
        apres = ligne.grab().toImage()
        assert ligne.property("active") is True and page.ligne("lissage").property("active") is False
        # Les PIXELS, pas la propriété : c'est elle qui était juste quand la surbrillance ne se voyait pas.
        p = (8, ligne.height() // 2)
        assert avant.pixelColor(*p) != apres.pixelColor(*p), "la surbrillance ne se voit pas"

    def test_un_clic_sur_le_curseur_n_allume_pas_d_anneau(self, qtbot, tmp_path):
        """f2, f58 : la poignée se cerclait d'un anneau or de 2 px dès un clic ; l'anneau unique
        (`focus_visible`) dit seul le focus clavier."""
        from PyQt6.QtCore import Qt
        dlg, page, ini = self._fenetre(qtbot, tmp_path)
        rc.ecrire(ini, rc.REGLAGES["lissage"], True)   # la netteté passe par le FXAA : éteint, grisée
        page.rafraichir()
        dlg.resize(1400, 900)
        dlg.show()
        dlg.activateWindow()
        qtbot.waitUntil(dlg.isActiveWindow)
        curseur = page.ligne("nettete").controle
        curseur.clearFocus()
        qtbot.wait(10)
        sans = curseur.grab().toImage()
        curseur.setFocus(Qt.FocusReason.MouseFocusReason)
        qtbot.wait(10)
        assert curseur.hasFocus()
        assert curseur.grab().toImage() == sans

    def test_un_geste_interrompu_ecrit_la_valeur_affichee(self, qtbot, tmp_path):
        """f66 : poignée saisie, puis la fenêtre perd la main avant le relâché : le curseur disait
        0,5, l'ini gardait l'ancienne valeur."""
        from PyQt6.QtCore import QEvent, QPointF, Qt
        from PyQt6.QtGui import QFocusEvent, QMouseEvent
        from PyQt6.QtWidgets import QApplication
        dlg, page, ini = self._fenetre(qtbot, tmp_path)
        rc.ecrire(ini, rc.REGLAGES["lissage"], True)
        page.rafraichir()
        dlg.resize(1400, 900)
        dlg.show()
        curseur = page.ligne("nettete").controle
        avant = rc.lire(ini, rc.REGLAGES["nettete"]).valeur
        x = curseur._x(curseur.haut)
        for genre in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove):
            QApplication.sendEvent(curseur, QMouseEvent(
                genre, QPointF(x, 10), QPointF(x, 10), Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
        assert rc.lire(ini, rc.REGLAGES["nettete"]).valeur == avant, "rien n'est écrit pendant le geste"
        QApplication.sendEvent(curseur, QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.ActiveWindowFocusReason))
        assert rc.lire(ini, rc.REGLAGES["nettete"]).valeur == rc.arrondir(rc.REGLAGES["nettete"], curseur.haut) != avant

    def test_la_fiche_ne_recopie_pas_la_note_de_la_ligne(self, qtbot, tmp_path):
        """f95 : « Sans effet tant que « Lissage des contours » est éteint. » sous la ligne grisée,
        et la même phrase dans la fiche, 400 px plus loin."""
        _dlg, page, ini = self._fenetre(qtbot, tmp_path, ["lissage", "nettete"])
        rc.ecrire(ini, rc.REGLAGES["lissage"], False)
        page.rafraichir()
        page.recherche.setText(rc.textes(rc.REGLAGES["nettete"])[0])   # la note ne vit plus que là (reg22)
        ligne = page._trouvables["nettete"][2]
        assert not ligne.note.isHidden()
        page._activer("nettete")
        assert ligne.note.text() and "Sans effet tant que" not in page.fiche.texte.text()

    def test_peu_de_reglages_ni_onglet_seul_ni_recherche(self, qtbot, tmp_path):
        """f63 : HP7, trois réglages, un onglet seul souligné et 220 px de recherche."""
        _dlg, page, _ini = self._fenetre(qtbot, tmp_path, ["lissage", "nettete"])
        assert len(page.categories) == 1
        assert not page.recherche.isVisibleTo(page)
        assert not any(o.isVisibleTo(page) for o in page.onglets.values())

    def test_sans_fiche_seule_la_ligne_sous_la_souris_est_marquee(self, qtbot, tmp_path):
        """f57 : fenêtre étroite, sans fiche : la première ligne s'ouvrait marquée et la dernière
        survolée le restait, comme une ligne choisie."""
        from PyQt6.QtCore import QEvent, QPointF
        from PyQt6.QtGui import QEnterEvent
        dlg, page, _ini = self._fenetre(qtbot, tmp_path)
        dlg.resize(980, 660)
        dlg.show()
        qtbot.waitUntil(lambda: page.width() > 0)
        from src.ui.page_image import _SEUIL_FICHE
        assert page.width() < _SEUIL_FICHE and not page._fiche_ouverte()
        page.montrer(0)
        marquees = lambda: [i for i, ls in page._lignes.items() if any(lg.property("active") for lg in ls)]  # noqa: E731
        assert marquees() == []
        ligne = page.ligne("nettete")
        ligne.enterEvent(QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5)))
        assert marquees() == ["nettete"]
        ligne.leaveEvent(QEvent(QEvent.Type.Leave))
        assert marquees() == []

    def test_le_retour_de_la_fenetre_ne_change_pas_la_fiche(self, qtbot, tmp_path):
        """f123 : Alt+Tab aller-retour rendait le focus au contrôle, et la fiche sautait sur sa ligne
        alors que la souris en lisait une autre."""
        from PyQt6.QtCore import QEvent, Qt
        from PyQt6.QtGui import QFocusEvent
        from PyQt6.QtWidgets import QApplication
        _dlg, page, _ini = self._fenetre(qtbot, tmp_path)
        page._activer("surechantillonnage")
        controle = page.ligne("nettete").controle
        QApplication.sendEvent(controle, QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.ActiveWindowFocusReason))
        assert page._actif == "surechantillonnage"
        QApplication.sendEvent(controle, QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.TabFocusReason))
        assert page._actif == "nettete"

    def test_entree_choisit_un_segment_comme_espace(self, qtbot, tmp_path):
        """f56 : Entrée ne faisait rien sur une carte de préréglage, un segment ou un onglet."""
        from PyQt6.QtCore import Qt
        dlg, page, ini = self._fenetre(qtbot, tmp_path)
        dlg.show()
        segment = page.ligne("surechantillonnage").controle.boutons()[1]
        segment.setFocus()
        qtbot.keyClick(segment, Qt.Key.Key_Return)
        assert rc.lire(ini, rc.REGLAGES["surechantillonnage"]).valeur == 1.5

    def test_le_retour_a_accio_est_le_pictogramme_remettre(self, qtbot, tmp_path):
        """f72 : un « ↺ » que la police du launcher n'a pas, plus fin et tourné à l'envers."""
        from PyQt6.QtWidgets import QPushButton
        _dlg, page, _ini = self._fenetre(qtbot, tmp_path)
        retour = page.ligne("nettete").findChild(QPushButton, "retourAccio")
        assert retour.text() == "" and not retour.icon().isNull()
        assert retour.accessibleName().startswith("Revenir à la valeur Accio")

    def test_sous_une_maison_la_page_ne_garde_pas_l_or(self, qtbot, tmp_path):
        """f4, f5, f54 : le losange Accio de la fiche, « Se voit nettement » et le cercle de la
        pastille cochée restaient or sous un thème rouge, vert ou bleu."""
        from src.ui import theme
        from src.ui.page_image import PageImage, _Segment
        theme.set_theme("gryffondor")
        try:
            html = PageImage._html_valeurs("1", "2", "3")
            assert theme.current().accent in html and "#d6a72c" not in html
            pastille = _Segment("Doré", teinte="d6a72c")
            qtbot.addWidget(pastille)
            pastille.setChecked(True)
            pastille.show()
            qtbot.wait(10)
            bord = pastille.grab().toImage().pixelColor(15, 1)
            assert min(bord.red(), bord.green(), bord.blue()) > 200, bord.name()
        finally:
            theme.set_theme("poudlard")

    def test_les_valeurs_de_la_fiche_vont_a_la_ligne(self, qtbot, tmp_path):
        _dlg, page, _ini = self._fenetre(qtbot, tmp_path)
        assert page.fiche.valeurs.wordWrap(), "« Plein écran sans bordure » était coupé"

    def test_une_categorie_se_batit_a_son_premier_affichage(self, qtbot, tmp_path):
        _dlg, page, _ini = self._fenetre(qtbot, tmp_path)
        assert "occlusion" not in page._lignes
        page.ligne("occlusion")
        assert page.pile.currentIndex() == [c.ident for c in page.categories].index("lumiere")

    def test_deux_a_cinq_choix_sont_des_boutons_et_ecrivent_aussitot(self, qtbot, tmp_path):
        from src.ui.page_image import Boutons
        _dlg, page, ini = self._fenetre(qtbot, tmp_path)
        boutons = page.ligne("surechantillonnage").controle
        assert isinstance(boutons, Boutons)
        boutons.boutons()[1].click()
        assert rc.lire(ini, rc.REGLAGES["surechantillonnage"]).valeur == 1.5

    def test_un_nombre_se_regle_au_curseur_entre_les_crans(self, qtbot, tmp_path):
        """Une valeur du pas entre deux crans nommés s'écrit telle quelle (0,35 n'est pas un cran)."""
        from src.ui.page_image import CurseurGradue
        _dlg, page, ini = self._fenetre(qtbot, tmp_path)
        curseur = page.ligne("nettete").controle
        assert isinstance(curseur, CurseurGradue)
        curseur.choisi.emit(0.35)
        assert b"Sharpness=0.35" in ini.read_bytes()
        assert rc.lire(ini, rc.REGLAGES["nettete"]) == rc.Etat(0.35)

    def test_le_clavier_avance_d_un_pas_et_les_pages_de_cran_en_cran(self, qtbot, tmp_path):
        from PyQt6.QtCore import Qt
        _dlg, page, ini = self._fenetre(qtbot, tmp_path)
        rc.ecrire(ini, rc.REGLAGES["lissage"], True)   # la netteté passe par le FXAA
        rc.ecrire(ini, rc.REGLAGES["nettete"], 0.4)
        page.rafraichir()
        curseur = page.ligne("nettete").controle
        qtbot.keyClick(curseur, Qt.Key.Key_Right)
        assert rc.lire(ini, rc.REGLAGES["nettete"]).valeur == 0.45
        qtbot.keyClick(curseur, Qt.Key.Key_PageUp)
        assert rc.lire(ini, rc.REGLAGES["nettete"]).valeur == 0.6

    def test_la_molette_ne_regle_pas_un_curseur_sans_focus(self, qtbot, tmp_path):
        """Dans une page qui défile, un curseur ne vole pas la molette (maquette, « Développeur »)."""
        from PyQt6.QtCore import QPoint, QPointF, Qt
        from PyQt6.QtGui import QWheelEvent
        _dlg, page, ini = self._fenetre(qtbot, tmp_path)
        curseur = page.ligne("nettete").controle
        avant = ini.read_bytes()
        evt = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, 120),
                          Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                          Qt.ScrollPhase.NoScrollPhase, False)
        curseur.wheelEvent(evt)
        assert ini.read_bytes() == avant and not evt.isAccepted()

    def test_la_fiche_dit_le_jeu_accio_et_l_actuel(self, qtbot, tmp_path):
        _dlg, page, _ini = self._fenetre(qtbot, tmp_path)
        page.ligne("surechantillonnage").survolee.emit("surechantillonnage")
        assert page.fiche.titre.text() == "Résolution de rendu (suréchantillonnage)", "le mot technique, dans la fiche"
        import html
        texte = html.unescape(page.fiche.valeurs.text())
        assert tr("Jeu d'origine") in texte and tr("Accio par défaut") in texte and tr("Actuel") in texte
        assert tr("Carte graphique (GPU)") in page.fiche.notes.text()
        assert tr("Se voit nettement à l’écran.") in page.fiche.texte.text()

    def test_la_fiche_ramene_a_la_valeur_du_jeu(self, qtbot, tmp_path):
        _dlg, page, ini = self._fenetre(qtbot, tmp_path)
        page.regler("halo", True)
        page.ligne("halo").survolee.emit("halo")
        page.fiche.bouton_jeu.click()
        assert rc.lire(ini, rc.REGLAGES["halo"]).valeur is False

    def test_la_valeur_accio_est_celle_de_l_ini_installe(self, qtbot, tmp_path):
        """Après une retouche, Accio reste ce que portait l'ini à l'installation (sa copie d'origine)."""
        _dlg, page, ini = self._fenetre(qtbot, tmp_path)
        livre = rc.lire(ini, rc.REGLAGES["filtrage"]).valeur
        page.regler("filtrage", 2)
        assert rc.valeur_accio(ini, rc.REGLAGES["filtrage"]) == livre

    def test_plus_de_remise_par_categorie(self, qtbot, tmp_path):
        """Refonte B (Ludo, 2026-11-13) : cinq boutons pour la même idée sur un écran (reg23).
        Restent la fiche (un réglage) et le pied de la fenêtre (tout le jeu)."""
        from PyQt6.QtWidgets import QLabel
        dlg, page, _ini = self._fenetre(qtbot, tmp_path)
        for rang in range(len(page.categories)):
            page.montrer(rang)
        assert not any(lb.text().startswith("Remettre «") for lb in dlg.findChildren(QLabel))

    def test_la_recherche_trouve_dans_toutes_les_categories(self, qtbot, tmp_path):
        from src.ui.page_image import _LigneImage
        _dlg, page, _ini = self._fenetre(qtbot, tmp_path)
        page.recherche.setText(tr("ombres de contact"))
        trouves = {li.ident for li in page._resultats.findChildren(_LigneImage)}
        assert "occlusion" in trouves
        page.recherche.setText("")
        assert page.pile.currentIndex() < len(page.categories)

    def test_un_prereglage_ecrit_ses_valeurs_et_se_coche(self, qtbot, tmp_path):
        _dlg, page, ini = self._fenetre(qtbot, tmp_path)
        page.ligne("filtrage")
        page._cartes_prereglage["legere"].click()
        assert rc.lire(ini, rc.REGLAGES["occlusion"]).valeur is False
        assert rc.lire(ini, rc.REGLAGES["filtrage"]).valeur == 4
        assert page._cartes_prereglage["legere"].isChecked()
        page._cartes_prereglage["maximale"].click()
        assert rc.lire(ini, rc.REGLAGES["surechantillonnage"]).valeur == 1.5
        assert page._cartes_prereglage["maximale"].isChecked()

    def test_retoucher_un_reglage_ne_coche_plus_aucun_prereglage(self, qtbot, tmp_path):
        """f45 : plus de carte « Sur mesure » ; hors des préréglages, aucune n'est cochée."""
        _dlg, page, _ini = self._fenetre(qtbot, tmp_path)
        page.ligne("filtrage")
        page._cartes_prereglage["equilibree"].click()
        page.regler("halo", False)
        assert "" not in page._cartes_prereglage
        assert not any(c.isChecked() for c in page._cartes_prereglage.values())
        page.regler("halo", True)
        assert page._cartes_prereglage["equilibree"].isChecked(), "revenir sur ses valeurs la recoche"

    def test_hors_des_prereglages_sur_mesure_le_dit(self, qtbot, tmp_path):
        """reg9 (refonte B) : aucune carte allumée, et « Sur mesure » à côté du titre."""
        _dlg, page, _ini = self._fenetre(qtbot, tmp_path)
        page.ligne("filtrage")
        page._cartes_prereglage["equilibree"].click()
        assert page.sur_mesure.isHidden()
        page.regler("halo", False)
        assert not page.sur_mesure.isHidden() and page.sur_mesure.text() == tr("Sur mesure").upper()
        page.regler("halo", True)
        assert page.sur_mesure.isHidden()

    def test_les_prereglages_tiennent_sur_une_rangee(self, qtbot, tmp_path):
        dlg, page, _ini = self._fenetre(qtbot, tmp_path)
        dlg.ouvrir_onglet("image")
        dlg.resize(1280, 800)
        dlg.show()
        qtbot.waitExposed(dlg)
        page.onglet_prereglages.click()
        qtbot.wait(20)
        hauts = {c.mapTo(page, c.rect().topLeft()).y() for c in page._cartes_prereglage.values()}
        assert len(page._cartes_prereglage) == 3 and len(hauts) == 1

    def test_les_prereglages_ont_leur_page_hors_de_qualite(self, qtbot, tmp_path):
        """Ludo, 2026-11-16 : rangés dans Qualité, ils réglaient aussi Éclairage sans le dire. Leur page
        est en tête de la liste, à part, et nomme les catégories qu'ils touchent."""
        from PyQt6.QtWidgets import QWidget
        dlg, page, _ini = self._fenetre(qtbot, tmp_path)
        dlg.ouvrir_onglet("image")
        dlg.resize(1400, 860)
        dlg.show()
        qtbot.waitExposed(dlg)
        qualite = next(i for i, c in enumerate(page.categories) if c.ident == "qualite")
        page.montrer(qualite)
        assert not any(page.pile.currentWidget().isAncestorOf(c) for c in page._cartes_prereglage.values())
        onglets = page.findChild(QWidget, "ongletsImage").layout()
        assert onglets.itemAt(0).widget() is page.onglet_prereglages
        page.onglet_prereglages.click()
        assert all(page.pile.currentWidget().isAncestorOf(c) for c in page._cartes_prereglage.values())
        assert tr("Qualité") in page.portee_prereglages.text()
        assert tr("Éclairage et ombres") in page.portee_prereglages.text()
        assert not page._fiche_ouverte(), "la fiche décrit un réglage : la page des préréglages n'en a pas"
        page.montrer(qualite)
        assert page._fiche_ouverte()

    def test_survoler_un_prereglage_montre_ce_qu_il_ecrasera(self, qtbot, tmp_path):
        """Avant le clic, chaque réglage qui changera, sa catégorie, et sa valeur d'avant et d'après."""
        from PyQt6.QtCore import QEvent, QPointF
        from PyQt6.QtGui import QEnterEvent
        from PyQt6.QtWidgets import QApplication
        dlg, page, _ini = self._fenetre(qtbot, tmp_path)
        dlg.ouvrir_onglet("image")
        dlg.show()
        qtbot.waitExposed(dlg)
        page.onglet_prereglages.click()
        page.choisir_prereglage("equilibree")
        page.regler("halo", False)
        carte = page._cartes_prereglage["equilibree"]
        assert page.carte_apercu.isHidden()
        QApplication.sendEvent(carte, QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5)))
        assert not page.carte_apercu.isHidden()
        assert [r.ident for r, _a, _b in page.changements("equilibree")] == ["halo"]
        texte = page.apercu.text()
        assert tr(rc.REGLAGES["halo"].libelle) in texte and tr("Éclairage et ombres") in texte
        carte.click()
        assert tr("Rien : ses réglages sont déjà en place.") in page.apercu.text()
        QApplication.sendEvent(carte, QEvent(QEvent.Type.Leave))
        assert page.carte_apercu.isHidden()

    def test_un_prereglage_reussi_efface_l_erreur_d_avant(self, qtbot, tmp_path):
        dlg, page, _ini = self._fenetre(qtbot, tmp_path)
        dlg._montrer_erreur()
        page.choisir_prereglage("maximale")
        assert dlg._erreur.isHidden()
        assert dlg._bouton_reset.isEnabled()

    def test_l_effet_exclu_non_eteint_garde_son_erreur(self, qtbot, tmp_path, monkeypatch):
        dlg, page, ini = self._fenetre(qtbot, tmp_path, self.IDENTS + ["anticrenelage"])
        page.regler("lissage", True)
        page.regler("occlusion", True)
        ecrire = rc.ecrire

        def refus_pour_l_occlusion(chemin, reglage, valeur):
            if reglage.ident == "occlusion":
                raise PermissionError("lecture seule")
            ecrire(chemin, reglage, valeur)
        monkeypatch.setattr(rc, "ecrire", refus_pour_l_occlusion)
        page.regler("anticrenelage", 4)
        assert b"Antialiasing=4" in ini.read_bytes()
        assert not dlg._erreur.isHidden()

    def test_choisir_le_msaa_eteint_les_ombres_de_contact(self, qtbot, tmp_path):
        _dlg, page, ini = self._fenetre(qtbot, tmp_path, self.IDENTS + ["anticrenelage"])
        page.regler("occlusion", True)
        page.regler("anticrenelage", 4)
        assert rc.lire(ini, rc.REGLAGES["occlusion"]).valeur is False
        page.regler("occlusion", True)
        assert rc.lire(ini, rc.REGLAGES["anticrenelage"]).valeur == 0

    def test_les_boutons_n_ont_plus_de_reperes_et_les_lignes_respirent(self, qtbot, tmp_path):
        """Audit UI reg22 : un point argent et un losange or dans les coins de chaque bouton, des
        lignes à 40 px. Mesuré à l'image : aucun pixel de l'accent ni de l'argent dans les coins."""
        from PyQt6.QtGui import QColor
        from tests.pixels import proche
        from src.ui.page_image import ARGENT
        from src.ui.theme import current
        dlg, page, _ini = self._fenetre(qtbot, tmp_path)
        dlg.show()
        ligne = page.ligne("filtrage")
        assert ligne.height() >= 48
        bouton = ligne.controle.boutons()[0]
        image = bouton.grab().toImage()
        teintes = (QColor(current().accent), QColor(ARGENT))
        coins = [image.pixelColor(x, y) for x in range(3, 12) for y in range(3, 12)]
        coins += [image.pixelColor(image.width() - 1 - x, y) for x in range(3, 12) for y in range(3, 12)]
        assert not any(proche(c, teinte, 30) for c in coins for teinte in teintes)

    def test_une_ligne_eteinte_se_replie_et_la_recherche_dit_ce_qui_l_eteint(self, qtbot, tmp_path):
        """Audit UI reg22 : dans sa catégorie, la ligne sans effet disparaît sous son parent ; trouvée
        par la recherche, où on l'a demandée, elle reste, grisée, avec sa phrase."""
        _dlg, page, ini = self._fenetre(qtbot, tmp_path)
        page.regler("lissage", True)
        page.regler("occlusion", True)
        ligne = page.ligne("occlusion")
        assert not ligne.isHidden() and ligne.note.isHidden()
        page.regler("lissage", False)
        assert ligne.isHidden()
        page.recherche.setText(rc.textes(rc.REGLAGES["occlusion"])[0])
        ligne = page._trouvables["occlusion"][2]
        assert not ligne.isEnabled() and not ligne.note.isHidden()
        assert ligne.note.text() == tr("Sans effet tant que « {} » est éteint.").format(
            rc.textes(rc.REGLAGES["lissage"])[0])
        assert rc.lire(ini, rc.REGLAGES["occlusion"]).valeur is True   # rien de réécrit

    def test_un_reglage_qui_depend_d_un_autre_est_en_retrait(self, qtbot, tmp_path):
        _dlg, page, _ini = self._fenetre(qtbot, tmp_path)
        marge = {i: page.ligne(i).layout().contentsMargins().left() for i in ("lissage", "nettete")}
        assert marge["nettete"] > marge["lissage"]

    def test_echec_d_ecriture_remet_la_ligne_et_le_dit(self, qtbot, tmp_path, monkeypatch):
        dlg, page, _ini = self._fenetre(qtbot, tmp_path)
        page.regler("lissage", True)
        page.regler("halo", True)

        def refus(*_a):
            raise PermissionError("lecture seule")
        monkeypatch.setattr(rc, "_ecrire", refus)
        page.regler("halo", False)
        assert page.ligne("halo").controle.isChecked()
        assert not dlg._erreur.isHidden()

    def test_la_couleur_des_points_suit_le_cout(self, qtbot, tmp_path):
        from src.ui.reglages_widgets import _COULEURS_COUT, _Points
        _dlg, page, _ini = self._fenetre(qtbot, tmp_path, self.IDENTS + ["anticrenelage"])
        for ident, niveau in (("anticrenelage", 2), ("surechantillonnage", 3)):
            points = page.ligne(ident).points
            assert isinstance(points, _Points)
            assert (points.niveau, points.couleur) == (niveau, _COULEURS_COUT[niveau])
        assert page.ligne("filtrage").points.niveau == 0, "coût faible : rien sur la ligne"

    @pytest.mark.parametrize("langue", ["fr", "en", "es"])
    def test_a_la_taille_minimale_rien_ne_deborde_a_droite(self, qtbot, tmp_path, qapp, langue):
        """Chaque catégorie de l'onglet Image, et chaque autre page, tient dans sa largeur à la plus
        petite taille de la fenêtre, avec les VRAIES polices et la feuille de l'application."""
        from src.core import i18n
        from src.ui.fonts import load_fonts
        from src.ui.composants import TAILLE_MINIMALE_PAGE
        from src.ui.styles import MAIN_STYLE
        from src.ui.theme import themed
        load_fonts()
        ancienne_langue, ancienne_feuille = i18n.get_language(), qapp.styleSheet()
        try:
            i18n.set_language(langue)
            qapp.setStyleSheet(themed(MAIN_STYLE))
            dossier = tmp_path / "HP4"
            dossier.mkdir()
            (dossier / "d3d9.ini").write_bytes(INI_JEU.encode("ascii"))
            tous = [r.ident for r in rc.REGLAGES.values()
                    if r.onglet in ("image", "affichage", "commandes", "perfs", "jeu", "manette")]
            dlg = _dialogue(qtbot, _jeu(tmp_path, tous), _manager(tmp_path))
            dlg.show()
            dlg.resize(*TAILLE_MINIMALE_PAGE)
            qtbot.waitExposed(dlg)
            page = dlg._page_img
            for rang, _c in enumerate(page.categories):
                page.montrer(rang)
                zone = page.pile.currentWidget()
                qtbot.waitUntil(lambda z=zone: z.viewport().width() > 0)
                assert zone.widget().minimumSizeHint().width() <= zone.viewport().width(), (langue, rang)
            assert page.minimumSizeHint().width() <= page.width()
            # Ni onglet rogné ni recherche hors de la page (« airage et omb », audit UI, 2026-11-13).
            for onglet in page.onglets.values():
                assert onglet.width() >= onglet.fontMetrics().horizontalAdvance(onglet.text()), onglet.text()
            droite = page.recherche.mapTo(page, page.recherche.rect().topRight()).x()
            assert droite <= page.width(), (langue, droite, page.width())
            for rang, rubrique in enumerate(pages(dlg)):
                if rubrique.isAncestorOf(page):
                    continue
                dlg._defile.setCurrentIndex(rang)
                zone = getattr(rubrique, "zone", rubrique)   # une `PageAvecFiche` : sa colonne qui défile
                qtbot.waitUntil(lambda z=zone: z.viewport().width() > 0)
                assert zone.widget().minimumSizeHint().width() <= zone.viewport().width(), rang
        finally:
            qapp.setStyleSheet(ancienne_feuille)
            i18n.set_language(ancienne_langue)


# Les réglages que déclare le catalogue embarqué : tests/test_catalogue_embarque.py.


class TestFenetreRedimensionnable:
    """Retour de Ludo (2026-10-01) : la fenêtre ne s'élargissait ni ne se
    réduisait, et prenait toute la hauteur de l'écran."""

    def _dlg(self, qtbot, tmp_path):
        (tmp_path / "HP4").mkdir()
        (tmp_path / "HP4" / "d3d9.ini").write_bytes(INI_V2.encode("ascii"))
        tous = ["arriere_plan", "limite_fps", "touches_zqsd", "lissage", "anticrenelage",
                "anticrenelage_transparence", "compteur_fps", "panneau_perfs"]
        jeu = GameData.from_dict({
            "id": "hp4", "name": "Harry Potter et la Coupe de Feu", "year": 2005,
            "description": "d", "developer": "d", "executable": "HP4/gof_f.exe",
            "cover_image": "c.jpg", "fix_settings": tous})
        dlg = _dialogue(qtbot, jeu, _manager(tmp_path))
        dlg.show()
        qtbot.waitExposed(dlg)
        return dlg

    def test_un_minimum_pas_une_cage(self, qtbot, tmp_path):
        dlg = self._dlg(qtbot, tmp_path)
        assert dlg.maximumWidth() > dlg.width() and dlg.maximumHeight() > dlg.height()
        assert dlg.minimumWidth() <= dlg.width() and dlg.minimumHeight() <= dlg.height()

    def test_jamais_plus_que_l_ecran(self, qtbot, tmp_path):
        dlg = self._dlg(qtbot, tmp_path)
        dispo = dlg.screen().availableGeometry()
        assert dlg.height() <= max(int(dispo.height() * 0.9), dlg.minimumHeight())
        assert dlg.width() <= max(int(dispo.width() * 0.92), dlg.minimumWidth())


class TestLaLimiteEntraineLePlafondDuJeu:
    """« 144 me bloque quand même à 120 même sans vsync » (Ludo, 2026-10-01) :
    HP4-HP6 livrent `FrameRateCap=120`, plafond tenu DANS le jeu."""

    INI = ("[Accio.Window]\r\nFPSLimit=120\r\n\r\n"
           "[Accio.Game]\r\nFrameRateCap=120\r\n")

    def _ini(self, tmp_path, texte=None):
        ini = tmp_path / "d3d9.ini"
        ini.write_bytes((texte or self.INI).encode("ascii"))
        return ini

    def test_144_releve_le_plafond(self, tmp_path):
        ini = self._ini(tmp_path)
        rc.ecrire(ini, rc.REGLAGES["limite_fps"], 144)
        texte = ini.read_text(encoding="ascii")
        assert "FPSLimit=144" in texte and "FrameRateCap=144" in texte

    def test_une_limite_plus_basse_baisse_le_plafond(self, tmp_path):
        """#28, #29 (2026-11-06) : à 60 sous un plafond de 120 ou 144, HP5 et HP6
        avancent leur horloge d'un demi-pas par image, d'où des saccades."""
        ini = self._ini(tmp_path)
        rc.ecrire(ini, rc.REGLAGES["limite_fps"], 60)
        texte = ini.read_text(encoding="ascii")
        assert "FPSLimit=60" in texte and "FrameRateCap=60" in texte

    def test_144_puis_60_ne_laisse_pas_le_plafond_a_144(self, tmp_path):
        """Le cas exact du second joueur de #28 : il avait essayé 144."""
        ini = self._ini(tmp_path)
        limite = rc.REGLAGES["limite_fps"]
        rc.ecrire(ini, limite, 144)
        rc.ecrire(ini, limite, 60)
        assert "FrameRateCap=60" in ini.read_text(encoding="ascii")

    def test_aucune_rend_au_plafond_sa_valeur_livree(self, tmp_path):
        """La valeur de la copie d'origine (100 ici), pas le repli codé en dur (120)."""
        ini = self._ini(tmp_path, "[Accio.Window]\r\nFPSLimit=100\r\n\r\n[Accio.Game]\r\nFrameRateCap=100\r\n")
        limite = rc.REGLAGES["limite_fps"]
        rc.ecrire(ini, limite, 60)
        rc.ecrire(ini, limite, 0)
        texte = ini.read_text(encoding="ascii")
        assert "FPSLimit=0" in texte and "FrameRateCap=100" in texte

    def test_aucune_sans_copie_d_origine_rend_120(self, tmp_path, monkeypatch):
        ini = self._ini(tmp_path, "[Accio.Window]\r\nFPSLimit=60\r\n\r\n[Accio.Game]\r\nFrameRateCap=60\r\n")
        monkeypatch.setattr(rc, "_garder_origine", lambda _ini: None)
        rc.ecrire(ini, rc.REGLAGES["limite_fps"], 0)
        assert "FrameRateCap=120" in ini.read_text(encoding="ascii")

    def test_une_valeur_infinie_ecrite_a_la_main_n_arrete_pas_le_lancement(self, tmp_path):
        """Revue du 2026-11-07 : `int(float("inf"))` lève OverflowError, pas ValueError."""
        ini = self._ini(tmp_path, "[Accio.Window]\r\nFPSLimit=inf\r\n\r\n[Accio.Game]\r\nFrameRateCap=1e999\r\n")
        assert rc.aligner_plafond(ini) is False

    def test_un_plafond_a_zero_n_est_pas_touche(self, tmp_path):
        """HP3 livre `FrameRateCap=0` : pas de plafond tenu, rien à suivre."""
        ini = self._ini(tmp_path, "[Accio.Window]\r\nFPSLimit=120\r\n\r\n[Accio.Game]\r\nFrameRateCap=0\r\n")
        rc.ecrire(ini, rc.REGLAGES["limite_fps"], 60)
        assert "FrameRateCap=0" in ini.read_text(encoding="ascii")

    def test_sans_plafond_dans_l_ini_rien_n_est_ajoute(self, tmp_path):
        ini = self._ini(tmp_path, "[Accio.Window]\r\nFPSLimit=60\r\n\r\n[Accio.Game]\r\n")
        rc.ecrire(ini, rc.REGLAGES["limite_fps"], 144)
        assert "FrameRateCap" not in ini.read_text(encoding="ascii")

    def test_l_origine_remet_aussi_le_plafond(self, tmp_path):
        ini = self._ini(tmp_path)
        limite = rc.REGLAGES["limite_fps"]
        rc.ecrire(ini, limite, 144)
        rc.remettre_origine(ini, [limite])
        texte = ini.read_text(encoding="ascii")
        assert "FPSLimit=120" in texte and "FrameRateCap=120" in texte


class TestLePlafondEstAligneAuLancement:
    """Les ini écrits quand le plafond ne suivait que vers le haut gardent 60 sous 144 :
    le lancement les rattrape."""

    def _ini(self, tmp_path, limite, plafond):
        ini = tmp_path / "d3d9.ini"
        ini.write_bytes((f"[Accio.Window]\r\nFPSLimit={limite}\r\n\r\n"
                         f"[Accio.Game]\r\nFrameRateCap={plafond}\r\n").encode("ascii"))
        return ini

    def test_60_sous_144_devient_60(self, tmp_path):
        ini = self._ini(tmp_path, 60, 144)
        assert rc.aligner_plafond(ini) is True
        assert ini.read_bytes() == b"[Accio.Window]\r\nFPSLimit=60\r\n\r\n[Accio.Game]\r\nFrameRateCap=60\r\n"

    def test_deja_aligne_le_fichier_n_est_pas_reecrit(self, tmp_path):
        ini = self._ini(tmp_path, 120, 120)
        avant = ini.stat().st_mtime_ns
        assert rc.aligner_plafond(ini) is False
        assert ini.stat().st_mtime_ns == avant

    def test_sans_limite_ou_sans_plafond_rien(self, tmp_path):
        for limite, plafond in ((0, 120), (60, 0)):
            ini = self._ini(tmp_path, limite, plafond)
            assert rc.aligner_plafond(ini) is False
        ini = tmp_path / "d3d9.ini"
        ini.write_bytes(b"[Accio.Window]\r\nFPSLimit=60\r\n\r\n[Accio.Game]\r\n")
        assert rc.aligner_plafond(ini) is False

    def test_le_lancement_appelle_l_alignement(self, tmp_path, monkeypatch):
        """Câblage par le VRAI `launch_game` (même montage que test_manette.TestAuLancement)."""
        from tests.test_game_manager import GAME_DICT, _make_manager
        m = _make_manager(tmp_path)
        exe = tmp_path / "HPTest" / "System" / "Game.exe"
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_bytes(b"")
        ini = exe.parent / "d3d9.ini"
        ini.write_bytes(b"[Accio.Window]\r\nFPSLimit=60\r\n\r\n[Accio.Game]\r\nFrameRateCap=144\r\n")
        monkeypatch.setattr("src.core.game_manager.prerequis_manquants", lambda _r: [])
        for nom in ("unblock_game_dlls", "delete_pre_launch_files",
                    "create_pre_launch_files", "apply_ini_patches"):
            monkeypatch.setattr("src.core.game_manager." + nom, lambda *a: None)
        monkeypatch.setattr("src.core.game_manager.subprocess.Popen", lambda *a, **k: object())
        assert m.launch_game(GAME_DICT["id"]) is not None
        assert "FrameRateCap=60" in ini.read_text(encoding="ascii")


class TestSmaa:
    """Ticket #41 (Ludo, 2026-11-21) : le SMAA lisse plus d'escaliers que le FXAA, il est le réglage du seul
    préréglage Maximale ; le FXAA reste pour les cartes modestes."""

    def test_le_smaa_depend_du_lissage_et_s_eteint_par_defaut(self):
        r = rc.REGLAGES["smaa"]
        assert (r.section, r.cle, r.defaut, r.depend_de) == ("Accio.Graphics", "SMAA", False, "lissage")

    def test_seule_maximale_l_allume(self):
        valeurs = {ident: v["smaa"] for ident, _nom, _texte, v in rc.PREREGLAGES}
        assert valeurs == {"legere": False, "equilibree": False, "maximale": True}


class TestLePlafondDuSurechantillonnageEstLeve:
    """Ticket #41 (2026-11-21) : 2880 lignes ramenaient ×2 à ×1,33 sur un écran 4K. Ludo : pas de
    plafond, au risque du joueur ; le lancement lève la valeur livrée, jamais une valeur posée à la main."""

    def _ini(self, tmp_path, hauteur):
        ini = tmp_path / "d3d9.ini"
        ini.write_bytes(f"[Accio.Graphics]\r\nSSAAFactor=2\r\nSSAAMaxHeight={hauteur}\r\n".encode("ascii"))
        return ini

    def test_la_valeur_livree_passe_a_0(self, tmp_path):
        ini = self._ini(tmp_path, 2880)
        assert rc.lever_plafond_ssaa(ini) is True
        assert ini.read_bytes() == b"[Accio.Graphics]\r\nSSAAFactor=2\r\nSSAAMaxHeight=0\r\n"

    def test_une_hauteur_choisie_ou_deja_0_reste(self, tmp_path):
        for hauteur in (0, 2160, 4320):
            ini = self._ini(tmp_path, hauteur)
            avant = ini.read_bytes()
            assert rc.lever_plafond_ssaa(ini) is False
            assert ini.read_bytes() == avant

    def test_sans_la_cle_rien(self, tmp_path):
        ini = tmp_path / "d3d9.ini"
        ini.write_bytes(b"[Accio.Graphics]\r\nSSAAFactor=2\r\n")
        assert rc.lever_plafond_ssaa(ini) is False

    def test_le_lancement_leve_le_plafond(self, tmp_path, monkeypatch):
        """Câblage par le VRAI `launch_game`, comme l'alignement du plafond d'images."""
        from tests.test_game_manager import GAME_DICT, _make_manager
        m = _make_manager(tmp_path)
        exe = tmp_path / "HPTest" / "System" / "Game.exe"
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_bytes(b"")
        ini = exe.parent / "d3d9.ini"
        ini.write_bytes(b"[Accio.Window]\r\nFPSLimit=60\r\n\r\n[Accio.Graphics]\r\nSSAAMaxHeight=2880\r\n")
        monkeypatch.setattr("src.core.game_manager.prerequis_manquants", lambda _r: [])
        for nom in ("unblock_game_dlls", "delete_pre_launch_files",
                    "create_pre_launch_files", "apply_ini_patches"):
            monkeypatch.setattr("src.core.game_manager." + nom, lambda *a: None)
        monkeypatch.setattr("src.core.game_manager.subprocess.Popen", lambda *a, **k: object())
        assert m.launch_game(GAME_DICT["id"]) is not None
        assert "SSAAMaxHeight=0" in ini.read_text(encoding="ascii")


class TestLesModelesDetaillesSontLivres:
    """Ticket #52 (Ludo, 2026-12-03) : allumés d'office sur HP5 et HP6, sans nouvelle archive, et un joueur
    peut les éteindre pour de bon."""

    REGLAGE = rc.REGLAGES["modeles_detailles"]

    def _ini(self, tmp_path, valeur="0"):
        ini = tmp_path / "d3d9.ini"
        ini.write_bytes(f"[Accio.Window]\r\nFPSLimit=60\r\n[Accio.Graphics]\r\nModelLodBias={valeur}\r\n".encode("ascii"))
        return ini

    def test_allumes_une_fois_puis_le_choix_du_joueur_reste(self, tmp_path):
        ini = self._ini(tmp_path)
        rc.rattraper(ini)
        assert rc.lire(ini, self.REGLAGE).valeur == -8
        assert rc.valeur_accio(ini, self.REGLAGE) == -8
        rc.ecrire(ini, self.REGLAGE, 0)
        rc.rattraper(ini)
        assert rc.lire(ini, self.REGLAGE).valeur == 0

    def test_une_valeur_posee_a_la_main_reste(self, tmp_path):
        ini = self._ini(tmp_path, "-1")
        assert rc.livrer_modeles_detailles(ini) is False
        assert rc.valeur_posee(ini, "Accio.Graphics", "ModelLodBias") == "-1"

    def test_sans_la_cle_ou_sans_fichier_rien(self, tmp_path):
        ini = tmp_path / "d3d9.ini"
        rc.rattraper(ini)
        assert not ini.exists()
        ini.write_bytes(b"[Accio.Graphics]\r\nSSAAFactor=2\r\n")
        assert rc.livrer_modeles_detailles(ini) is False
        assert not rc.chemin_origine(ini).exists()

    def test_eteints_ils_le_restent_apres_une_reinstallation(self, tmp_path):
        from types import SimpleNamespace
        from src.core import reglages_conserves
        jeu = SimpleNamespace(executable="Game.exe")
        ini = self._ini(tmp_path)
        rc.rattraper(ini)
        rc.ecrire(ini, self.REGLAGE, 0)
        gardes = reglages_conserves.mettre_de_cote(jeu, tmp_path)
        rc.chemin_origine(ini).unlink()
        self._ini(tmp_path)          # l'archive d'avant la 1.5.1, extraite de nouveau
        reglages_conserves.reposer(jeu, tmp_path, gardes)
        rc.rattraper(ini)
        assert rc.lire(ini, self.REGLAGE).valeur == 0


def test_l_orbite_pose_et_retire_ses_deux_cles(tmp_path):
    ini = tmp_path / "d3d9.ini"
    ini.write_bytes(b"[Accio.Game]\r\nFOV=0\r\n")
    r = rc.REGLAGES["camera_orbite"]
    for valeur, orbite, retour in ((True, "1", "2"), (False, "0", "0")):
        rc.ecrire(ini, r, valeur)
        assert rc.valeur_posee(ini, "Accio.Game", "CameraOrbit") == orbite
        assert rc.valeur_posee(ini, "Accio.Game", "CameraDistanceReturn") == retour
    rc.remettre_origine(ini, [r])
    assert rc.valeur_posee(ini, "Accio.Game", "CameraDistanceReturn") is None


class TestHp7NeDepassePas60:
    """« Hp7 il faut pas autoriser plus de 60fps car les cinématiques vont
    ultra vite » (Ludo, 2026-10-01)."""

    def test_le_reglage_borne_ne_propose_rien_au_dela_de_60(self):
        reglage = rc.REGLAGES["limite_fps_60"]
        assert reglage.cle == "FPSLimit" and max(reglage.choix) == 60
        assert 0 not in reglage.choix, "« Aucune » laisserait le jeu filer"

    def test_le_catalogue_propose_hp7a_a_60_au_plus(self):
        """De 0.57 à 0.65, `FPSLimit=30` était posé à chaque lancement (Discord, 2026-11-06 : à 60,
        cinématiques accélérées). La DLL 2.6.4 tient les vidéos à leur vitesse (`VideoRealTime`) ; VU par
        Ludo le 2026-12-09, cinématique avec dialogue à 60 : « hp7 60 fps fonctionne bien ». La fiche
        propose la limite bornée à 60, et rien ne la remet à 30 au lancement."""
        from src.core.game_data import load_catalog
        hp7a = next(g for g in load_catalog().games if g.id == "hp7a")
        assert "limite_fps_60" in hp7a.fix_settings and "limite_fps" not in hp7a.fix_settings
        patches = hp7a.pre_launch.ini_patches if hp7a.pre_launch else ()
        assert not any(p.key == "FPSLimit" for p in patches)


class TestRechercheDeLaPageImage:
    """Audit UI v21, v45, v47 (2026-11-14)."""

    def _page(self, qtbot, tmp_path):
        from types import SimpleNamespace
        dossier = tmp_path / "HP4"
        dossier.mkdir()
        (dossier / "d3d9.ini").write_bytes(INI_JEU.encode("ascii"))
        jeu = GameData.from_dict({
            "id": "hp4", "name": "HP4", "year": 2005, "description": "d", "developer": "d",
            "executable": "HP4/gof_f.exe", "cover_image": "c.jpg", "fix_settings": TestPageImage.IDENTS,
            "resolution": {"file": r"%INSTALL_DIR%\d3d9.ini", "section": "Accio.Game",
                           "width": "Width", "height": "Height"}})
        manager = SimpleNamespace(game_language=lambda g: None, langues_disponibles=lambda g: (),
                                  config=SimpleNamespace(install_path=tmp_path, resolution_jeu={},
                                                         save=lambda: None, reprise={}))
        dlg = _dialogue(qtbot, jeu, manager)
        return dlg, dlg._page_img

    def test_les_resultats_se_batissent_une_fois(self, qtbot, tmp_path):
        """Chaque lettre jetait et rebâtissait ~240 contrôles (0,8 s pour « ombres »)."""
        _dlg, page = self._page(qtbot, tmp_path)
        page.recherche.setText("o")
        lignes = {i: li for i, (_n, _a, li) in page._trouvables.items()}
        page.recherche.setText("ombres de contact")
        assert {i: li for i, (_n, _a, li) in page._trouvables.items()} == lignes, "rien n'est rebâti"
        assert lignes["occlusion"].isVisibleTo(page) and not lignes["halo"].isVisibleTo(page)
        assert page._groupe_onglets.checkedButton() is None, "aucun onglet souligné pendant la recherche"
        page.recherche.setText("")
        assert page._trouvables is None and page._groupe_onglets.checkedButton() is not None

    def test_la_resolution_se_trouve_et_mene_a_ecran(self, qtbot, tmp_path):
        from src.ui.page_image import RESOLUTION
        _dlg, page = self._page(qtbot, tmp_path)
        page.recherche.setText(tr("résolution"))
        vers = page._trouvables[RESOLUTION][2]
        assert vers.isVisibleTo(page) and page._actif == RESOLUTION
        vers.click()
        assert page.recherche.text() == "" and page.categories[page._rang].ident == "ecran"

    def test_sans_resultat_la_fiche_se_vide(self, qtbot, tmp_path):
        _dlg, page = self._page(qtbot, tmp_path)
        page.recherche.setText("xyzzy")
        assert page._aucun.isVisibleTo(page) and page.fiche.titre.text() == ""

    def test_tab_va_de_la_recherche_au_premier_reglage(self, qtbot, tmp_path):
        from PyQt6.QtCore import Qt
        """Une catégorie bâtie à son premier affichage finissait au bout de la chaîne du focus."""
        _dlg, page = self._page(qtbot, tmp_path)
        rang = next(i for i, c in enumerate(page.categories) if c.ident == "qualite")
        page.montrer(rang)
        suivant = page.recherche.nextInFocusChain()
        while not (suivant.focusPolicy() & Qt.FocusPolicy.TabFocus):
            suivant = suivant.nextInFocusChain()
        assert page.pile.currentWidget().isAncestorOf(suivant), suivant


class TestPrereglagesSansMotTechnique:
    """reg13 (refonte B, 2026-11-13) : « sans suréchantillonnage » était le seul mot qui distinguait
    Équilibrée de Maximale, et c'est celui que le joueur ne connaît pas."""

    def test_aucune_phrase_de_prereglage_ne_parle_technique(self):
        for _i, nom, texte, _v in rc.PREREGLAGES:
            assert "échantillonnage" not in texte and "×" not in texte, nom


class TestCoinEtCouleurDuCompteur:
    """Le coin du panneau (`Position`, lu par les trois moteurs depuis 2026-09-25) et la couleur de sa ligne
    d'images par seconde (`Color`, correctif 2.6.0), demandés par Ludo le 2026-11-27 : le compteur recouvrait
    l'éclair de vie de HP1 et HP2, en haut à gauche."""

    def test_le_coin_s_ecrit_dans_position(self, ini):
        r = rc.REGLAGES["coin_compteur"]
        assert rc.lire(ini, r) == rc.Etat(1)
        rc.ecrire(ini, r, 4)
        assert "Position=4" in ini.read_text(encoding="ascii").splitlines()
        assert rc.lire(ini, r) == rc.Etat(4)
        assert [rc.libelle_choix(r, v) for v in r.choix] == [
            tr("En haut à gauche"), tr("En haut à droite"), tr("En bas à gauche"), tr("En bas à droite")]

    def test_le_coin_se_montre_sous_toute_dll(self, ini):
        """Toutes les DLL publiées lisent `Position` : aucune version demandée."""
        assert rc.REGLAGES["coin_compteur"].correctif_min == ()
        declares = rc.reglages_du_jeu(["coin_compteur"])
        assert rc.portes_par(ini, declares) == declares

    def test_la_couleur_livree_se_lit_or(self, ini):
        """L'ini livré écrit `Color=D6A72C` en majuscules : c'est l'or, le premier choix."""
        r = rc.REGLAGES["couleur_compteur"]
        assert rc.lire(ini, r) == rc.Etat("d6a72c")   # clé absente : l'or aussi
        rc.poser_valeur(ini, "Accio.Overlay", "Color", "D6A72C")
        assert rc.lire(ini, r) == rc.Etat("d6a72c")
        assert rc.libelle_choix(r, "d6a72c") == tr("Or")

    def test_la_couleur_s_ecrit_dans_color(self, ini):
        r = rc.REGLAGES["couleur_compteur"]
        rc.ecrire(ini, r, "6ec8ff")
        assert "Color=6ec8ff" in ini.read_text(encoding="ascii").splitlines()
        assert rc.lire(ini, r) == rc.Etat("6ec8ff")
        assert rc.libelle_choix(r, "6ec8ff") == tr("Bleu")

    @pytest.mark.parametrize("version, montre", [((2, 6, 0, 0), True), ((2, 5, 0, 0), False), (None, False)])
    def test_la_couleur_suit_la_version_de_la_dll(self, ini, version, montre):
        """`Color` est née en 2.6.0 dans une section ancienne : sous une DLL plus vieille, rien ne la lirait."""
        if version is not None:
            dll_versionnee(ini.with_suffix(".dll"), version)
        declares = rc.reglages_du_jeu(["coin_compteur", "couleur_compteur"])
        attendus = ["coin_compteur", "couleur_compteur"] if montre else ["coin_compteur"]
        assert [r.ident for r in rc.portes_par(ini, declares)] == attendus

    def test_les_jeux_au_panneau_les_declarent(self):
        """Tous sauf Quidditch : sa DLL n'a pas de panneau."""
        catalogue = json.loads(Path("src/data/games.json").read_text(encoding="utf-8"))
        for jeu in (j for j in catalogue["games"] if j["id"] != "qwc"):
            assert {"coin_compteur", "couleur_compteur"} <= set(jeu["fix_settings"]), jeu["id"]
