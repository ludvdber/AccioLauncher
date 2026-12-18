"""Mettre à jour et réparer un jeu par les paquets (1.6) : `import_maj`, `import_remise`, `GameOperations`, `remise_ui`.

Un petit jeu fabriqué, un faux téléchargeur et une fausse extraction : ni réseau, ni 7-Zip. Aucun de ces chemins ne
doit toucher à une archive complète (`_sans_archive`).
"""

import hashlib
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QMessageBox

from src.core import i18n, import_maj, import_paquets, import_remise, updater
from src.core import import_preparation as ip
from src.core.config import Config
from src.core.game_data import Catalog, GameData
from src.core.game_manager import GameManager, GameState
from src.core.import_copie import FichierCible, ImportAnnule, ImportRefuse
from src.ui import remise_ui
from src.ui.fenetre_message import FenetreMessage
from src.ui.game_operations import GameOperations


def sha(contenu: bytes) -> str:
    return hashlib.sha256(contenu).hexdigest()


DLL_1, DLL_2 = b"correctif un" * 50, b"correctif deux" * 60
INI_1, INI_2 = b"[Image]\nOmbres=1\nHalo=1\n", b"[Image]\nOmbres=1\nHalo=2\nNeuf=1\n"
EXE, CARTE, VIEUX = b"exe du jeu" * 90, b"carte de l'editeur" * 500, b"retire en deux" * 9
V1 = {"Game.exe": EXE, "data/carte.unr": CARTE, "d3d9.dll": DLL_1, "d3d9.ini": INI_1, "vieux.dll": VIEUX}
V2 = {"Game.exe": EXE, "data/carte.unr": CARTE, "d3d9.dll": DLL_2, "d3d9.ini": INI_2}
# L'exe reste dans son ancien paquet ; seul le petit correctif est neuf.
PAQUETS = {"noyau": {"Game.exe": EXE, "d3d9.dll": DLL_1}, "correctif": {"d3d9.dll": DLL_2, "d3d9.ini": INI_2}}
ADRESSE = "https://github.com/x/y/releases/download"


def _table() -> dict:
    return {"schema": 1, "jeu": "hpx", "commun": [], "editions": {}, "archives": {"hpx-v2": {
        "fichiers": [{"chemin": f"HPX/{c}", "taille": len(v), "sha256": sha(v)} for c, v in V2.items()],
        "paquets": [{"nom": nom, "parts": [{"nom": f"{nom}.7z", "url": f"{ADRESSE}/{nom}.7z", "taille": 1000,
                                            "sha256": "a" * 64}],
                     "fichiers": [sha(v) for v in contenu.values()]} for nom, contenu in PAQUETS.items()]}}}


JEU = {"id": "hpx", "name": "Jeu X", "year": 2002, "description": "d", "developer": "d",
       "executable": "HPX/Game.exe", "cover_image": "c.png", "recommended_version": "1.0",
       "versions": [{"version": "1.0", "download_url": "https://x/a.7z", "size_mb": 10}],
       "import": {"version": "2.0", "cible": "hpx-v2", "code": "ambre", "table": "https://raw.githubusercontent.com/x/y/main/hpx.json",
                  "table_sha256": "b" * 64}}


class FauxTelechargeur(QObject):
    progress = pyqtSignal("qlonglong", "qlonglong")
    download_finished = pyqtSignal(str)
    error = pyqtSignal(str, object)
    recus: list[str] = []
    echec = ""
    bloquer = False

    def __init__(self, paquet, destination: Path) -> None:
        super().__init__()
        self.paquet, self.destination, self._annule = paquet, destination, False

    def run(self) -> None:
        type(self).recus.append(self.paquet.nom)
        if type(self).echec:
            self.error.emit(type(self).echec, None)
            return
        while type(self).bloquer and not self._annule:
            time.sleep(0.01)
        if not self._annule:
            self.destination.write_text(self.paquet.nom, encoding="utf-8")
            self.progress.emit(self.paquet.taille, self.paquet.taille)
            self.download_finished.emit(str(self.destination))

    def cancel(self) -> None:
        self._annule = True


def _extraire(archive: Path, dossier: Path, progression, _annule) -> None:
    for chemin, contenu in PAQUETS[archive.read_text(encoding="utf-8")].items():
        (dossier / chemin).parent.mkdir(parents=True, exist_ok=True)
        (dossier / chemin).write_bytes(contenu)
    progression(100)


class _Remise(import_remise.RemiseAuPropre):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, fabrique=FauxTelechargeur, extraire=_extraire, **kwargs)


def _ecrire(racine: Path, fichiers: dict[str, bytes]) -> Path:
    for chemin, contenu in fichiers.items():
        (racine / chemin).parent.mkdir(parents=True, exist_ok=True)
        (racine / chemin).write_bytes(contenu)
    return racine


def _lire(racine: Path) -> dict[str, bytes]:
    return {p.relative_to(racine).as_posix(): p.read_bytes() for p in racine.rglob("*") if p.is_file()}


@pytest.fixture
def jeu(tmp_path, monkeypatch, qtbot):
    """(opérations, gestionnaire, fiche du jeu, dossier du jeu), le jeu installé en version 1.0."""
    FauxTelechargeur.recus, FauxTelechargeur.echec, FauxTelechargeur.bloquer = [], "", False
    game = GameData.from_dict(JEU)
    assert game.import_ is not None
    monkeypatch.setattr("src.core.game_manager.load_catalog", lambda *a, **k: Catalog("1.0", "", (game,)))
    monkeypatch.setattr(ip, "table_du_jeu", lambda g: _table())
    monkeypatch.setattr(import_maj, "DOSSIER_RELEVES", tmp_path / "poses")
    monkeypatch.setattr(import_remise, "RemiseAuPropre", _Remise)

    def _sans_archive(*_a, **_k):
        raise AssertionError("une archive complète a été demandée")
    monkeypatch.setattr(GameOperations, "download", _sans_archive)
    monkeypatch.setattr(GameOperations, "install", _sans_archive)
    racine = _ecrire(tmp_path / "jeux" / "HPX", V1)
    config = Config(install_path=tmp_path / "jeux", cache_path=tmp_path / "cache", installed_versions={"hpx": "1.0"})
    monkeypatch.setattr(Config, "save", lambda self: None)
    manager = GameManager(config)
    operations = GameOperations(manager)
    yield operations, manager, game, racine
    operations.cancel_all()


def _relever(version: str = "1.0") -> None:
    import_maj.garder_le_releve("hpx", version, [FichierCible(c, len(v), sha(v)) for c, v in V1.items()])


def _reussir(qtbot, operations, geste) -> None:
    with qtbot.waitSignal(operations.operation_finished, timeout=8000):
        geste()


def _prevision(qtbot, operations, geste):
    with qtbot.waitSignal(operations.remise_prevue, timeout=8000) as recu:
        geste()
    return recu.args[1]


# ── Mettre à jour ──

def test_la_version_visee_est_celle_des_paquets(jeu):
    _operations, manager, game, _racine = jeu
    assert manager.version_visee(game) == "2.0" and manager.has_update("hpx")
    manager.save_installed_version("hpx", "2.0")
    assert not manager.has_update("hpx")


def test_sans_table_la_version_visee_reste_celle_de_l_archive(jeu, monkeypatch):
    _operations, manager, game, _racine = jeu
    monkeypatch.setattr(ip, "table_du_jeu", lambda g: None)
    assert manager.version_visee(game) == "1.0" and not manager.has_update("hpx")


def test_mettre_a_jour_ne_prend_que_le_paquet_qui_change(jeu, qtbot):
    operations, manager, game, racine = jeu
    _relever()
    _reussir(qtbot, operations, lambda: operations.mettre_a_jour(game))
    assert FauxTelechargeur.recus == ["correctif"]
    pose = _lire(racine)
    assert pose["d3d9.dll"] == DLL_2 and "vieux.dll" not in pose
    assert manager.installed_version("hpx") == "2.0" and manager.get_state("hpx") == GameState.INSTALLED
    assert not operations.is_busy and not racine.with_name("HPX.maj").exists()
    assert import_maj.releve("hpx", "2.0") == {c: sha(v) for c, v in V2.items()}


def test_un_exe_retouche_par_le_joueur_reste(jeu, qtbot):
    operations, _manager, game, racine = jeu
    _relever()
    (racine / "Game.exe").write_bytes(b"exe du joueur")
    _reussir(qtbot, operations, lambda: operations.mettre_a_jour(game))
    assert (racine / "Game.exe").read_bytes() == b"exe du joueur"
    assert FauxTelechargeur.recus == ["correctif"]


def test_les_reglages_du_joueur_suivent_la_mise_a_jour(jeu, qtbot):
    operations, _manager, game, racine = jeu
    _relever()
    (racine / "d3d9.ini").write_bytes(INI_1.replace(b"Ombres=1", b"Ombres=0"))
    (racine / "d3d9.ini.origine").write_bytes(INI_1)
    _reussir(qtbot, operations, lambda: operations.mettre_a_jour(game))
    texte = (racine / "d3d9.ini").read_text(encoding="utf-8")
    assert "Ombres=0" in texte and "Halo=2" in texte and "Neuf=1" in texte


def test_sans_releve_le_dossier_est_compare(jeu, qtbot):
    """Un jeu posé depuis une archive d'avant la 1.6, dont le joueur a remplacé un fichier de l'éditeur."""
    operations, manager, game, racine = jeu
    (racine / "data/carte.unr").write_bytes(b"carte modifiee par un mod")
    _reussir(qtbot, operations, lambda: operations.mettre_a_jour(game))
    pose = _lire(racine)
    assert pose["d3d9.dll"] == DLL_2 and pose["data/carte.unr"] == b"carte modifiee par un mod"
    assert manager.installed_version("hpx") == "2.0"


def test_un_fichier_de_l_editeur_absent_est_dit(jeu, qtbot):
    operations, _manager, game, racine = jeu
    (racine / "data/carte.unr").unlink()
    with qtbot.waitSignal(operations.remise_partielle, timeout=8000) as recu:
        operations.mettre_a_jour(game)
    assert recu.args[1] == 1


def test_un_echec_de_telechargement_ne_touche_a_rien(jeu, qtbot):
    operations, manager, game, racine = jeu
    _relever()
    avant = _lire(racine)
    FauxTelechargeur.echec = "coupé"
    with qtbot.waitSignal(operations.operation_error, timeout=8000):
        operations.mettre_a_jour(game)
    assert _lire(racine) == avant and manager.installed_version("hpx") == "1.0"
    assert manager.is_installed("hpx") and not operations.is_busy


def test_annuler_rend_le_jeu_tel_quel(jeu, qtbot):
    operations, manager, game, racine = jeu
    _relever()
    avant = _lire(racine)
    FauxTelechargeur.bloquer = True
    operations.mettre_a_jour(game)
    qtbot.waitUntil(lambda: FauxTelechargeur.recus == ["correctif"], timeout=8000)
    operations.cancel_download()
    assert _lire(racine) == avant and manager.is_installed("hpx") and not operations.is_busy


def test_la_progression_passe_par_les_phases(jeu, qtbot):
    operations, _manager, game, _racine = jeu
    phases: list[str] = []
    operations.phase_changed.connect(phases.append)
    _reussir(qtbot, operations, lambda: operations.mettre_a_jour(game))
    assert phases[0] == "controle" and "download" in phases and phases[-1] == "install"


# ── Réparer ──

def test_reparer_attend_une_reponse_puis_remet_ce_qui_est_publie(jeu, qtbot):
    operations, manager, game, racine = jeu
    _ecrire(racine, V2)
    manager.save_installed_version("hpx", "2.0")
    (racine / "Game.exe").write_bytes(b"abime")
    vu = _prevision(qtbot, operations, lambda: operations.repair(game))
    assert [f.chemin for f in vu.abimes] == ["Game.exe"] and not vu.remise.introuvables
    assert (racine / "Game.exe").read_bytes() == b"abime" and operations.is_busy
    _reussir(qtbot, operations, operations.poser_la_remise)
    assert (racine / "Game.exe").read_bytes() == EXE and FauxTelechargeur.recus == ["noyau"]


def test_la_copie_du_joueur_fournit_les_fichiers_de_l_editeur(jeu, qtbot, tmp_path):
    operations, _manager, game, racine = jeu
    _ecrire(racine, V2)
    (racine / "data/carte.unr").unlink()
    vu = _prevision(qtbot, operations, lambda: operations.repair(game))
    assert [f.chemin for f in vu.remise.introuvables] == ["data/carte.unr"]
    copie = _ecrire(tmp_path / "copie", {"Maps/carte.unr": CARTE})
    vu = _prevision(qtbot, operations, lambda: operations.remettre_avec_copie(copie))
    assert not vu.remise.introuvables and vu.copie == copie
    _reussir(qtbot, operations, operations.poser_la_remise)
    assert (racine / "data/carte.unr").read_bytes() == CARTE and FauxTelechargeur.recus == []


def test_abandonner_ne_change_rien(jeu, qtbot):
    operations, manager, game, racine = jeu
    (racine / "Game.exe").write_bytes(b"abime")
    _prevision(qtbot, operations, lambda: operations.repair(game))
    operations.abandonner_la_remise()
    assert (racine / "Game.exe").read_bytes() == b"abime"
    assert manager.is_installed("hpx") and not operations.is_busy


def test_un_fichier_regle_par_le_launcher_n_est_pas_abime(jeu, qtbot):
    operations, _manager, game, racine = jeu
    _ecrire(racine, V2)
    (racine / "d3d9.ini").write_bytes(INI_2.replace(b"Ombres=1", b"Ombres=0"))
    vu = _prevision(qtbot, operations, lambda: operations.repair(game))
    assert not vu.abimes and [f.chemin for f in vu.remise.a_poser] == ["d3d9.ini"]
    operations.abandonner_la_remise()


# ── Ce que dit l'interface ──

class _Ops:
    def __init__(self, prevision=None) -> None:
        self.gestes: list[str] = []
        self.prevision = prevision

    def poser_la_remise(self) -> None:
        self.gestes.append("poser")

    def abandonner_la_remise(self) -> None:
        self.gestes.append("abandonner")

    def remettre_avec_copie(self, chemin: Path) -> None:
        self.gestes.append(f"copie {chemin.name}")


def _vu(abimes=(), a_poser=(), introuvables=(), copie=None):
    def f(noms):
        return tuple(FichierCible(n, 1, "a" * 64) for n in noms)
    return SimpleNamespace(abimes=f(abimes), maj=False, copie=copie, remise=SimpleNamespace(
        a_poser=f(a_poser), introuvables=f(introuvables), octets_a_telecharger=3 * 1024 ** 2))


@pytest.mark.parametrize(("vu", "reponse", "attendu", "boutons"), [
    (_vu(), 0, "abandonner", 0),                                              # rien à faire : une simple nouvelle
    (_vu(a_poser=("a.ini",)), 1, "abandonner", 2),
    (_vu(a_poser=("a.ini",)), 0, "poser", 2),
    (_vu(abimes=("a",), a_poser=("a",)), 0, "poser", 2),
    (_vu(abimes=("a",), a_poser=("a",)), -1, "abandonner", 2),                # Échap
    (_vu(abimes=("a", "b"), a_poser=("a",), introuvables=("b",)), 2, "poser", 4),
    (_vu(abimes=("b",), introuvables=("b",)), 2, "abandonner", 3),            # rien à poser : pas de « sans ma copie »
    (_vu(abimes=("b",), introuvables=("b",)), 0, "copie disque", 3),
])
def test_chaque_reponse_poursuit_ou_abandonne(monkeypatch, vu, reponse, attendu, boutons):
    vus: list[tuple] = []

    def _message(_parent, _icone, _titre, _texte, choix=(), *_a, **_k):
        vus.append(tuple(choix))
        return reponse
    monkeypatch.setattr(remise_ui, "message", _message)
    monkeypatch.setattr(remise_ui.QFileDialog, "getExistingDirectory", lambda *a: "C:/disque")
    ops = _Ops()
    remise_ui.bilan(SimpleNamespace(ops=ops), GameData.from_dict(JEU), vu)
    assert ops.gestes == [attendu] and len(vus[0]) == boutons


@pytest.mark.parametrize("langue", ["fr", "en", "es"])
def test_les_quatre_boutons_se_lisent_en_entier(qtbot, langue):
    i18n.set_language(langue)
    try:
        boite = FenetreMessage(None)
        qtbot.addWidget(boite)
        boite.setText("x")
        for nom in ("Dossier ou disque", "Image ou archive", "Sans ma copie", "Annuler"):
            boite.addButton(i18n.tr(nom), QMessageBox.ButtonRole.RejectRole)
        boite.show()
        assert boite.width() <= boite.maximumWidth()
        for b in boite.buttons():
            assert b.width() >= b.fontMetrics().horizontalAdvance(b.text()) + 34, b.text()
            assert b.geometry().right() < boite.width()
    finally:
        i18n.set_language("fr")


# ── Le moteur : tout ou rien ──

def _remise():
    cible = [FichierCible(c, len(v), sha(v)) for c, v in V2.items()]
    constat = import_maj.depuis_le_releve(cible, {c: sha(v) for c, v in V1.items()})
    return import_maj.prevoir(constat, ip.preparer(GameData.from_dict(JEU), _table()).paquets, [])


def _fournir(f: FichierCible, cible: Path) -> None:
    cible.write_bytes(V2[f.chemin])


def test_un_contenu_faux_est_refuse_avant_tout_echange(tmp_path):
    racine = _ecrire(tmp_path / "HPX", V1)
    with pytest.raises(ImportRefuse):
        import_maj.poser_par_dessus(_remise(), racine, lambda f, c: c.write_bytes(b"faux"), lambda: False)
    assert _lire(racine) == V1 and not (tmp_path / "HPX.maj").exists()


def test_une_annulation_pendant_la_pose_ne_laisse_rien(tmp_path):
    racine = _ecrire(tmp_path / "HPX", V1)
    with pytest.raises(ImportAnnule):
        import_maj.poser_par_dessus(_remise(), racine, _fournir, lambda: True)
    assert _lire(racine) == V1 and not (tmp_path / "HPX.maj").exists()


def test_un_fichier_tenu_par_un_programme_fait_tout_revenir(tmp_path, monkeypatch):
    racine = _ecrire(tmp_path / "HPX", V1)
    vrai = Path.replace

    def _replace(self, cible):
        if self == racine / "vieux.dll":
            raise PermissionError("ouvert ailleurs")
        return vrai(self, cible)
    monkeypatch.setattr(Path, "replace", _replace)
    with pytest.raises(PermissionError):
        import_maj.poser_par_dessus(_remise(), racine, _fournir, lambda: False)
    assert _lire(racine) == V1


def test_une_coupure_pendant_l_echange_se_rattrape_au_demarrage(jeu, tmp_path):
    _operations, manager, _game, racine = jeu
    avant = tmp_path / "jeux" / "HPX.maj" / "avant"
    avant.mkdir(parents=True)
    (racine / "Game.exe").replace(avant / "Game.exe")
    assert GameManager(manager.config).is_installed("hpx")
    assert _lire(racine) == V1 and not avant.parent.exists()


@pytest.mark.parametrize("contenu", ["{", "[]", '{"version": "1.0", "fichiers": {"../x": "a"}}',
                                     '{"version": "1.0", "fichiers": {"C:/x": "a"}}',
                                     '{"version": "0.9", "fichiers": {}}'])
def test_un_releve_douteux_est_ignore(tmp_path, monkeypatch, contenu):
    monkeypatch.setattr(import_maj, "DOSSIER_RELEVES", tmp_path)
    (tmp_path / "hpx.json").write_text(contenu, encoding="utf-8")
    assert import_maj.releve("hpx", "1.0") is None


# ── Le compteur ──

def _release(*assets: tuple[str, object]) -> dict:
    return {"assets": [{"browser_download_url": f"{ADRESSE}/t/{n}", "name": n, "download_count": c} for n, c in assets]}


def test_les_paquets_se_comptent_par_jeu_toutes_versions_reunies():
    releases = [_release(("ambre-noyau-1.10.7z", 5), ("ambre-langues-1.7z", 40), ("basalte-complement-1.10.7z", 2)),
                _release(("ambre-correctif-1.12.7z", 3), ("ambre-noyau-1.12.7z", True), ("inconnu-noyau-1.7z", 9))]
    assert updater.compter_les_paquets(releases, {"hp1": "ambre", "hp2": "basalte"}) == {"hp1": 8, "hp2": 2}


def test_les_paquets_comptes_portent_les_noms_de_l_import():
    assert updater._PAQUETS_COMPTES == (import_paquets.NOYAU, import_paquets.COMPLEMENT, import_paquets.CORRECTIF)


def test_le_nombre_fige_remplace_celui_des_archives_sans_s_y_ajouter():
    fige = GameData.from_dict(JEU | {"telechargements_archives": 100})
    assert updater.compteur_par_jeu([fige], {"hpx": 90}, {"hpx": 7}) == {"hpx": 107}
    assert updater.compteur_par_jeu([fige], {"hpx": 120}, {"hpx": 7}) == {"hpx": 127}
    assert updater.compteur_par_jeu([fige], {}, {}) == {"hpx": 100}
    assert updater.compteur_par_jeu([GameData.from_dict(JEU)], {}, {}) == {}


@pytest.mark.parametrize("valeur", [-1, True, "12", None, 1.5])
def test_un_nombre_fige_douteux_vaut_zero(valeur):
    assert GameData.from_dict(JEU | {"telechargements_archives": valeur}).telechargements_archives == 0


def test_le_vrai_catalogue_donne_un_code_a_chaque_jeu():
    chemin = Path(__file__).resolve().parents[1] / "src" / "data" / "games.json"
    jeux = json.loads(chemin.read_text(encoding="utf-8"))["games"]
    # Quidditch n'a encore que son archive : ni paquets, ni table d'import.
    codes = [j["import"]["code"] for j in jeux if j["id"] != "qwc"]
    assert len(set(codes)) == len(jeux) - 1 == 8


# ── Chaque jeu du vrai catalogue (audit des tests du 2026-12-18) ──
# Le jeu fabriqué plus haut a tout à plat, un `d3d9.ini` et aucun fichier de configuration : la forme d'aucun des
# vrais jeux. Ici, la même mise à jour sur la forme de chacun : son exe, sa DLL et l'ini qu'elle lit, le
# sous-dossier de HP7, les configurations que HP1 à HP3 rangent dans Documents.

from src.core import reglages_correctif  # noqa: E402
from src.core.game_data import load_catalog  # noqa: E402

_IMPORTABLES = [g for g in load_catalog().games if g.import_ is not None]


def _forme(game: GameData) -> tuple[dict[str, bytes], dict[str, bytes], str]:
    """(version installée, version publiée, chemin de l'ini du correctif), chemins depuis le dossier des jeux."""
    dossier_exe = Path(game.executable).parent
    dll = next(f for f in game.fichiers_essentiels if Path(f).parent == dossier_exe
               and Path(f).stem.lower() + ".ini" in reglages_correctif.NOMS_INI)
    ini = (dossier_exe / (Path(dll).stem.lower() + ".ini")).as_posix()
    racine = Path(game.executable).parts[0]
    communs = {game.executable: EXE, (dossier_exe / "data" / "carte.dat").as_posix(): CARTE}
    for source, _dest in ((cf.source, cf.destination) for cf in game.post_install.config_files):
        communs[f"{racine}/{source}"] = b"[Engine]\nX=1\n"
    v1 = {**communs, dll: DLL_1, ini: b"[Accio.Window]\nFPSLimit=60\nLog=0\n"}
    v2 = {**communs, dll: DLL_2, ini: b"[Accio.Window]\nFPSLimit=60\nLog=1\nNeuf=1\n"}
    return v1, v2, ini


@pytest.mark.parametrize("game", _IMPORTABLES, ids=[g.id for g in _IMPORTABLES])
def test_chaque_jeu_se_met_a_jour_par_les_paquets(game, tmp_path, monkeypatch, qtbot):
    assert game.import_ is not None
    v1, v2, ini = _forme(game)
    dll = next(c for c in v2 if v2[c] == DLL_2)
    paquets = {"noyau": {c: v for c, v in v1.items() if c != dll and c != ini},
               "correctif": {dll: DLL_2, ini: v2[ini]}}
    racine = Path(game.executable).parts[0]
    pose = Path(racine, game.post_install.sous_dossier)     # où la cible est posée (`racine_du_jeu`)

    def _dans_la_table(c: str) -> str:
        return f"{racine}/{Path(c).relative_to(pose).as_posix()}"

    table = {"schema": 1, "jeu": game.id, "commun": [], "editions": {}, "archives": {game.import_.cible: {
        "fichiers": [{"chemin": _dans_la_table(c), "taille": len(v), "sha256": sha(v)} for c, v in v2.items()],
        "paquets": [{"nom": nom, "parts": [{"nom": f"{nom}.7z", "url": f"{ADRESSE}/{nom}.7z", "taille": 1000,
                                            "sha256": "a" * 64}],
                     "fichiers": [sha(v) for v in contenu.values()]} for nom, contenu in paquets.items()]}}}

    def _extraire_ici(archive: Path, dossier: Path, progression, _annule) -> None:
        for chemin, contenu in paquets[archive.read_text(encoding="utf-8")].items():
            cible = dossier / Path(chemin).relative_to(pose)
            cible.parent.mkdir(parents=True, exist_ok=True)
            cible.write_bytes(contenu)
        progression(100)

    class _RemiseIci(import_remise.RemiseAuPropre):
        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args, fabrique=FauxTelechargeur, extraire=_extraire_ici, **kwargs)

    FauxTelechargeur.recus, FauxTelechargeur.echec, FauxTelechargeur.bloquer = [], "", False
    monkeypatch.setattr("src.core.game_manager.load_catalog", lambda *a, **k: Catalog("1.0", "", (game,)))
    monkeypatch.setattr(ip, "table_du_jeu", lambda g: table)
    monkeypatch.setattr(import_maj, "DOSSIER_RELEVES", tmp_path / "poses")
    monkeypatch.setattr(import_remise, "RemiseAuPropre", _RemiseIci)
    monkeypatch.setattr(GameOperations, "download", lambda *_a, **_k: pytest.fail("archive complète demandée"))
    monkeypatch.setattr(GameOperations, "install", lambda *_a, **_k: pytest.fail("archive complète demandée"))
    monkeypatch.setattr(Config, "save", lambda self: None)
    jeux = _ecrire(tmp_path / "jeux", v1)
    (jeux / ini).write_bytes(v1[ini].replace(b"FPSLimit=60", b"FPSLimit=144"))     # réglé par le joueur
    (jeux / (ini + ".origine")).write_bytes(v1[ini])
    import_maj.garder_le_releve(game.id, "1.0", [FichierCible(Path(c).relative_to(pose).as_posix(), len(v), sha(v))
                                                 for c, v in v1.items()])
    config = Config(install_path=jeux, cache_path=tmp_path / "cache", installed_versions={game.id: "1.0"})
    manager = GameManager(config)
    operations = GameOperations(manager)
    try:
        _reussir(qtbot, operations, lambda: operations.mettre_a_jour(game))
        assert FauxTelechargeur.recus == ["correctif"]
        assert (jeux / dll).read_bytes() == DLL_2
        texte = (jeux / ini).read_text(encoding="utf-8")
        assert "FPSLimit=144" in texte and "Log=1" in texte and "Neuf=1" in texte, texte
        assert (jeux / game.executable).read_bytes() == EXE
        assert manager.installed_version(game.id) == game.import_.version
        assert manager.get_state(game.id) == GameState.INSTALLED
        assert not operations.is_busy
    finally:
        operations.cancel_all()
