"""Import 1.6 « Apportez votre copie » : de la fiche à la pose (`import_preparation`, `import_fil`, `import_copie_ui`).

Images de disque FABRIQUÉES (`test_import_copie.faire_iso`), un faux téléchargeur et une fausse extraction : aucun
réseau, aucun 7-Zip. Le moteur lui-même (inventaire, plan, pose) est testé dans `test_import_copie.py`.
"""

import functools
import time
from pathlib import Path

import pytest
from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QPushButton

from src.core import import_preparation as ip
from src.core.game_data import GameData
from src.core.import_copie import ImportRefuse
from src.core.import_fil import ImportCopie
from tests.test_import_copie import en_bin, faire_iso, sha

# Le jeu : l'exe du disque est protégé (il diffère du nôtre), le reste est identique.
NOTRE_EXE = b"notre exe sans protection" * 40
JEU = {"System/Game.exe": NOTRE_EXE, "Maps/Entry.unr": b"carte" * 5000, "Music/Theme.umx": b"m" * 3000,
       "System/Core.u": b"noyau" * 800}
DISQUE = {**JEU, "System/Game.exe": b"exe protege" * 40, "Setup.exe": b"installeur" * 10}
SIGNATURE = {"System/Core.u": JEU["System/Core.u"]}
TAG = "hpx-v1.7"
ADRESSE = f"https://exemple.org/releases/download/{TAG}"
TAILLE_COMPLEMENT, TAILLE_ARCHIVE = 1_000, 90_000
SHA_COMPLEMENT, SHA_ARCHIVE = "c" * 64, "a" * 64      # un SHA-256 par volume publié


def _jeu(url: str | None = f"{ADRESSE}/hpx.7z", sha256: str | None = None) -> GameData:
    version = {"version": "1.7"} | ({"download_url": url} if url else {}) | ({"sha256": sha256} if sha256 else {})
    return GameData.from_dict({
        "id": "hpx", "name": "Harry Potter X", "year": 2002, "description": "d", "developer": "d",
        "executable": "HPX/System/Game.exe", "cover_image": "c.jpg", "recommended_version": "1.7",
        "versions": [version]})


def _table(cible: dict[str, bytes] = JEU, prefixe: str = "HPX/") -> dict:
    return {
        "schema": 1, "jeu": "hpx",
        "commun": [{"chemin": "Maps/Entry.unr", "sha256": sha(JEU["Maps/Entry.unr"])}],
        "editions": {"hpx_fr": {"titre": "Édition française",
                                "signature": [{"chemin": c, "sha256": sha(v)} for c, v in SIGNATURE.items()]}},
        "archives": {TAG: {
            "parts": [{"nom": "hpx.7z", "taille": TAILLE_ARCHIVE, "sha256": SHA_ARCHIVE}],
            "fichiers": [{"chemin": f"{prefixe}{c}", "taille": len(v), "sha256": sha(v)} for c, v in cible.items()],
            "paquets": [{"nom": "complement", "parts": [{"nom": "complement.7z", "taille": TAILLE_COMPLEMENT,
                                                     "sha256": SHA_COMPLEMENT}],
                         "fichiers": [sha(NOTRE_EXE)]}],
        }},
    }


# Ce que porte chaque paquet publié, pour la fausse extraction.
CONTENU = {"complement": {"bin/Game.exe": NOTRE_EXE}, "archive": {f"HPX/{c}": v for c, v in JEU.items()}}


class FauxTelechargeur(QObject):
    progress = pyqtSignal("qlonglong", "qlonglong")
    download_finished = pyqtSignal(str)
    error = pyqtSignal(str, object)

    recus: list[str] = []
    echec = ""
    bloquer = False

    def __init__(self, paquet, destination: Path) -> None:
        super().__init__()
        self.paquet, self.destination = paquet, destination
        self._annule = False

    def run(self) -> None:
        type(self).recus.append(self.paquet.nom)
        if type(self).echec:
            self.error.emit(type(self).echec, None)
            return
        while type(self).bloquer and not self._annule:
            time.sleep(0.01)
        if self._annule:
            return
        self.destination.write_bytes(self.paquet.nom.encode())
        self.progress.emit(self.paquet.taille, self.paquet.taille)
        self.download_finished.emit(str(self.destination))

    def cancel(self) -> None:
        self._annule = True


def _extraire(archive: Path, dossier: Path, progression, _annule) -> None:
    for chemin, contenu in CONTENU[archive.read_text(encoding="utf-8")].items():
        (dossier / chemin).parent.mkdir(parents=True, exist_ok=True)
        (dossier / chemin).write_bytes(contenu)
    progression(100)


@pytest.fixture(autouse=True)
def _faux_reseau():
    FauxTelechargeur.recus, FauxTelechargeur.echec, FauxTelechargeur.bloquer = [], "", False


def _fil(tmp_path: Path, source: Path, table: dict | None = None) -> ImportCopie:
    prep = ip.preparer(_jeu(), table or _table())
    return ImportCopie(prep, source, tmp_path / "jeux", tmp_path / "cache" / "import" / "hpx",
                       fabrique=FauxTelechargeur, extraire=_extraire)


def _image(tmp_path: Path, fichiers: dict[str, bytes] = DISQUE, nom: str = "disque.iso") -> Path:
    chemin = tmp_path / nom
    iso = faire_iso(fichiers)
    chemin.write_bytes(en_bin(iso) if nom.endswith(".bin") else iso)
    return chemin


def _analyser(qtbot, fil: ImportCopie) -> ip.Analyse:
    with qtbot.waitSignal(fil.analyse_finished, timeout=10_000) as sig:
        fil.start()
    fil.wait(5000)
    return sig.args[0]


class TestPreparation:
    def test_la_cible_perd_le_dossier_du_jeu(self):
        prep = ip.preparer(_jeu(), _table())
        assert prep.version == TAG and prep.dossier_jeu == "HPX"
        assert {f.chemin for f in prep.cible} == set(JEU)
        assert [p.nom for p in prep.paquets] == ["complement", "archive"]
        assert prep.paquets[-1].urls == (f"{ADRESSE}/hpx.7z",) and prep.paquets[-1].taille == TAILLE_ARCHIVE
        assert prep.titre_edition("hpx_fr") == "Édition française" and prep.titre_edition(None) == ""

    def test_un_fichier_hors_du_dossier_du_jeu_est_refuse(self):
        with pytest.raises(ImportRefuse, match="hors du dossier"):
            ip.preparer(_jeu(), _table(prefixe="AUTRE/"))

    def test_disponible_seulement_avec_une_table_qui_decrit_l_archive(self, tmp_path, monkeypatch):
        import json
        monkeypatch.setattr(ip, "IMPORT_DIR", tmp_path)
        assert not ip.disponible(_jeu()), "sans table, la fiche ne propose rien"
        (tmp_path / "hpx_empreintes.json").write_text(json.dumps(_table()), encoding="utf-8")
        assert ip.disponible(_jeu())
        assert not ip.disponible(_jeu(f"{ADRESSE.replace(TAG, 'hpx-v1.8')}/hpx.7z")), "une autre archive cible"
        assert not ip.disponible(_jeu(None)), "rien à installer"

    def test_seuil_de_refus_par_defaut(self):
        """Ludo n'a pas tranché (QUESTIONS_LUDO I8, seuil de refus de l'import) : 0, refus quand rien n'est repris."""
        assert ip.SEUIL_REFUS == 0.0


class TestEmpreintesDesVolumes:
    """Le Downloader de chaque paquet est plafonné à sa taille et vérifie chaque volume : un volume corrompu ou
    démesuré s'arrête au téléchargement, pas à la pose."""

    @pytest.fixture
    def recus(self, monkeypatch):
        from src.core import import_fil
        appels: list[dict] = []
        monkeypatch.setattr(import_fil, "Downloader", lambda url, dest, **kw: appels.append({"url": url, **kw}))
        return appels

    def test_le_complement_porte_sa_taille_et_son_empreinte(self, recus, tmp_path):
        from src.core.import_fil import _telechargeur
        complement = ip.preparer(_jeu(), _table()).paquets[0]
        _telechargeur(complement, tmp_path / "c.7z")
        assert recus == [{"url": f"{ADRESSE}/complement.7z", "expected_size_mb": 1,
                          "expected_sha256": SHA_COMPLEMENT}]

    def test_plusieurs_volumes_une_empreinte_chacun(self, recus, tmp_path):
        from src.core.import_fil import _telechargeur
        from src.core.import_paquets import Paquet
        paquet = Paquet("archive", ("https://x/a.7z.001", "https://x/a.7z.002"), 3 * 1024 * 1024 + 1, frozenset(),
                        ("1" * 64, "2" * 64))
        _telechargeur(paquet, tmp_path / "a.7z")
        assert recus == [{"url": None, "parts": ["https://x/a.7z.001", "https://x/a.7z.002"],
                          "expected_size_mb": 4, "expected_sha256_parts": ["1" * 64, "2" * 64]}]

    def test_l_archive_entiere_prend_l_empreinte_du_catalogue(self, recus, tmp_path):
        from src.core.import_fil import _telechargeur
        assert ip.preparer(_jeu(sha256="e" * 64), _table()).paquets[-1].sha256_volumes == ("e" * 64,)
        sans = ip.preparer(_jeu(), _table()).paquets[-1]
        assert sans.sha256_volumes == (), "sans empreinte au catalogue, aucune"
        _telechargeur(sans, tmp_path / "hpx.7z")
        assert recus[0]["expected_sha256"] is None and recus[0]["expected_size_mb"] == 1

    def test_une_table_sans_empreinte_de_volume_est_refusee(self):
        table = _table()
        del table["archives"][TAG]["paquets"][0]["parts"][0]["sha256"]
        with pytest.raises(ImportRefuse, match="SHA-256"):
            ip.preparer(_jeu(), table)


class TestFil:
    def test_iso_de_bout_en_bout(self, qtbot, tmp_path):
        fil = _fil(tmp_path, _image(tmp_path))
        analyse = _analyser(qtbot, fil)
        assert analyse.jeu_reconnu and analyse.edition == "hpx_fr" and not analyse.refus
        assert [p.nom for p in analyse.paquets] == ["complement"], "le complément suffit, pas l'archive entière"
        assert analyse.octets_a_telecharger == TAILLE_COMPLEMENT
        assert analyse.octets_du_disque == sum(len(v) for c, v in JEU.items() if c != "System/Game.exe")
        with qtbot.waitSignal(fil.import_finished, timeout=10_000) as fin:
            fil.importer()
        fil.wait(5000)
        dest = tmp_path / "jeux" / "HPX"
        assert fin.args == [str(dest)]
        assert {p.relative_to(dest).as_posix(): p.read_bytes() for p in dest.rglob("*") if p.is_file()} == JEU
        assert FauxTelechargeur.recus == ["complement"]
        assert not (tmp_path / "cache" / "import" / "hpx").exists(), "le cache de l'import est vidé"

    def test_bin_et_rien_a_telecharger(self, qtbot, tmp_path):
        fil = _fil(tmp_path, _image(tmp_path, JEU, "disque.bin"))
        analyse = _analyser(qtbot, fil)
        assert analyse.paquets == () and analyse.octets_a_telecharger == 0
        with qtbot.waitSignal(fil.import_finished, timeout=10_000):
            fil.importer()
        fil.wait(5000)
        assert FauxTelechargeur.recus == [], "aucun téléchargement"
        assert (tmp_path / "jeux" / "HPX" / "System" / "Game.exe").read_bytes() == NOTRE_EXE

    def test_un_autre_jeu_est_refuse(self, qtbot, tmp_path):
        fil = _fil(tmp_path, _image(tmp_path, {"Autre.exe": b"x" * 100}))
        analyse = _analyser(qtbot, fil)
        assert analyse.refus == ip.AUTRE_JEU and analyse.paquets == ()
        fil.importer()
        assert not fil.isRunning(), "un refus ne s'importe pas"
        fil.fermer()

    def test_rien_de_reconnu_est_refuse(self, qtbot, tmp_path):
        """Le jeu est reconnu (`commun` n'exige rien), mais aucun fichier de la cible n'est sur le disque."""
        table = _table()
        table["commun"] = []
        fil = _fil(tmp_path, _image(tmp_path, {"Autre.exe": b"x" * 100}), table)
        analyse = _analyser(qtbot, fil)
        assert analyse.jeu_reconnu and analyse.edition is None and analyse.refus == ip.RIEN_DE_RECONNU
        fil.fermer()

    def test_un_echec_de_telechargement_ne_pose_rien(self, qtbot, tmp_path):
        fil = _fil(tmp_path, _image(tmp_path))
        _analyser(qtbot, fil)
        FauxTelechargeur.echec = "Le serveur ne répond pas"
        with qtbot.waitSignal(fil.error, timeout=10_000) as err:
            fil.importer()
        fil.wait(5000)
        assert err.args == ["Le serveur ne répond pas"]
        assert not (tmp_path / "jeux" / "HPX").exists()
        assert not list((tmp_path / "jeux").glob("*.import"))

    def test_annuler_pendant_le_telechargement(self, qtbot, tmp_path):
        fil = _fil(tmp_path, _image(tmp_path))
        _analyser(qtbot, fil)
        FauxTelechargeur.bloquer = True
        erreurs: list[str] = []
        fil.error.connect(erreurs.append)
        fil.importer()
        qtbot.waitUntil(lambda: FauxTelechargeur.recus == ["complement"], timeout=5000)
        fil.cancel()
        assert fil.wait(3000), "l'annulation traverse le téléchargeur"
        fil.fermer()
        assert erreurs == [] and not (tmp_path / "jeux" / "HPX").exists()

    def test_une_destination_existante_est_refusee(self, qtbot, tmp_path):
        (tmp_path / "jeux" / "HPX").mkdir(parents=True)
        (tmp_path / "jeux" / "HPX" / "partie.sav").write_bytes(b"du joueur")
        fil = _fil(tmp_path, _image(tmp_path))
        _analyser(qtbot, fil)
        with qtbot.waitSignal(fil.error, timeout=10_000) as err:
            fil.importer()
        fil.wait(5000)
        assert "existe déjà" in err.args[0]
        assert (tmp_path / "jeux" / "HPX" / "partie.sav").read_bytes() == b"du joueur"
        assert FauxTelechargeur.recus == [], "refusé AVANT tout téléchargement"


class TestDialogue:
    @pytest.fixture
    def dialogue(self, qtbot, tmp_path, monkeypatch):
        from src.ui import import_copie_ui as ui
        monkeypatch.setattr(ui, "ImportCopie", functools.partial(ImportCopie, fabrique=FauxTelechargeur,
                                                                 extraire=_extraire))
        monkeypatch.setattr(ui, "cache_pour", lambda _install: tmp_path / "cache")

        def _make(table: dict | None = None) -> ui.ImportCopieDialog:
            dlg = ui.ImportCopieDialog(_jeu(), ip.preparer(_jeu(), table or _table()), tmp_path / "jeux")
            qtbot.addWidget(dlg)
            return dlg
        return _make

    @staticmethod
    def _lire(qtbot, dlg, source: Path) -> ip.Analyse:
        dlg.analyser_source(source)
        qtbot.waitUntil(lambda: dlg.analyse is not None, timeout=10_000)
        return dlg.analyse

    def test_edition_poids_et_importer(self, qtbot, tmp_path, dialogue):
        from src.ui import import_copie_ui as ui
        dlg = dialogue()
        assert not dlg.bouton_importer.isEnabled(), "rien à importer avant d'avoir montré le disque"
        self._lire(qtbot, dlg, _image(tmp_path))
        texte = dlg.resultat.text()
        assert "Édition reconnue : Édition française" in texte
        assert "Depuis votre disque : 3 fichiers" in texte
        assert "À télécharger : " in texte
        assert dlg.bouton_importer.isEnabled() and dlg.bouton_telecharger.isHidden() and dlg.refus.isHidden()
        with qtbot.waitSignal(dlg.accepted, timeout=10_000):
            dlg.bouton_importer.click()
        assert dlg.issue == ui.IMPORTE
        assert (tmp_path / "jeux" / "HPX" / "System" / "Game.exe").read_bytes() == NOTRE_EXE

    def test_edition_inconnue(self, qtbot, tmp_path, dialogue):
        disque = {c: v for c, v in DISQUE.items() if c not in SIGNATURE}
        dlg = dialogue()
        self._lire(qtbot, dlg, _image(tmp_path, disque))
        assert "Édition inconnue" in dlg.resultat.text()
        assert dlg.bouton_importer.isEnabled()

    def test_un_refus_propose_le_telechargement_normal(self, qtbot, tmp_path, dialogue):
        from src.ui import import_copie_ui as ui
        dlg = dialogue()
        self._lire(qtbot, dlg, _image(tmp_path, {"Autre.exe": b"x" * 100}))
        assert not dlg.refus.isHidden() and "n'est pas celui de ce jeu" in dlg.refus.text()
        assert not dlg.bouton_importer.isEnabled() and not dlg.bouton_telecharger.isHidden()
        dlg.bouton_telecharger.click()
        assert dlg.issue == ui.TELECHARGER

    def test_un_echec_le_dit_et_ne_pose_rien(self, qtbot, tmp_path, dialogue):
        dlg = dialogue()
        self._lire(qtbot, dlg, _image(tmp_path))
        FauxTelechargeur.echec = "Le serveur ne répond pas"
        dlg.bouton_importer.click()
        qtbot.waitUntil(lambda: "rien n'a été posé" in dlg.etat.text(), timeout=10_000)
        assert "Le serveur ne répond pas" in dlg.etat.text()
        assert dlg.bouton_dossier.isEnabled() and not dlg.bouton_importer.isEnabled()
        assert not (tmp_path / "jeux" / "HPX").exists()

    def test_fermer_pendant_l_import_annule(self, qtbot, tmp_path, dialogue):
        from src.ui import import_copie_ui as ui
        dlg = dialogue()
        self._lire(qtbot, dlg, _image(tmp_path))
        FauxTelechargeur.bloquer = True
        dlg.bouton_importer.click()
        qtbot.waitUntil(lambda: FauxTelechargeur.recus == ["complement"], timeout=5000)
        dlg.reject()
        assert dlg.issue == "" and not ui.zombie_de("hpx")
        assert not (tmp_path / "jeux" / "HPX").exists()

    def test_s_ouvre_en_moins_d_une_demi_seconde(self, qtbot, tmp_path, dialogue):
        debut = time.perf_counter()
        dlg = dialogue()
        dlg.show()
        qtbot.waitExposed(dlg)
        assert time.perf_counter() - debut < 0.5


class TestFiche:
    """Le lien « J'ai déjà le jeu » sur la fiche d'un jeu non installé : seulement avec une table pour son archive."""

    @staticmethod
    def _liens(win, jeu) -> list:
        from src.core.game_manager import GameState
        win.manager._states[jeu.id] = GameState.NOT_INSTALLED
        win._detail.set_game(jeu)
        win._detail._action_panel.refresh()
        layout = win._detail._action_panel._action_layout      # les widgets d'avant attendent leur deleteLater
        widgets = [layout.itemAt(i).widget() for i in range(layout.count())]
        return [w for w in widgets if isinstance(w, QPushButton) and w.objectName() == "lienImportCopie"]

    def test_absent_sans_table(self, make_window, tmp_path, monkeypatch):
        monkeypatch.setattr(ip, "IMPORT_DIR", tmp_path / "vide")
        win = make_window()
        jeu = next(e.game for e in win.manager.get_games() if e.game.is_downloadable)
        assert self._liens(win, jeu) == []

    def test_present_avec_une_table_et_ouvre_le_dialogue(self, make_window, tmp_path, monkeypatch):
        import json
        win = make_window()
        jeu = next(e.game for e in win.manager.get_games() if e.game.is_downloadable)
        tag = ip._version_cible(jeu)[0]
        table = _table()
        table["archives"] = {tag: table["archives"][TAG]}
        monkeypatch.setattr(ip, "IMPORT_DIR", tmp_path)
        (tmp_path / f"{jeu.id}_empreintes.json").write_text(json.dumps(table), encoding="utf-8")
        ouverts: list = []
        from src.ui import import_copie_ui as ui
        monkeypatch.setattr(ui, "ouvrir", ouverts.append)
        liens = self._liens(win, jeu)
        assert len(liens) == 1
        liens[0].click()
        assert ouverts == [win._detail]
