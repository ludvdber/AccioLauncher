"""`NotificationBar` (le ruban doré) et `UpdateDispatcher` (les `UpdateChecker` et le téléchargement de la mise à jour),
sortis de `main_window.py` le 2026-08-20."""

import pytest

pytest.importorskip("pytestqt")

from PyQt6.QtCore import QObject, pyqtSignal  # noqa: E402

from src.core.config import Config  # noqa: E402
from src.core.game_manager import GameManager  # noqa: E402
from src.ui.notification_bar import NotificationBar  # noqa: E402
from src.ui.update_dispatcher import UpdateDispatcher  # noqa: E402


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.setattr("src.core.config.CONFIG_FILE_PATH", tmp_path / "config.json")
    cfg = Config(install_path=tmp_path / "games", cache_path=tmp_path / "cache",
                 langue="fr", autoplay_videos=False)
    cfg.save()
    return GameManager(cfg)


class TestReferenceFaible:
    """`GameManager` n'est pas référençable faiblement, donc pas connectable.

    PyQt garde une référence FAIBLE vers le receveur ; `GameManager` déclare `__slots__` sans `__weakref__`, et la
    connexion lève `SystemError`, à la connexion seulement. Le dispatcher passe donc par ses propres slots : ne pas
    « simplifier » ce détour."""

    def test_le_manager_n_est_pas_referencable_faiblement(self, manager):
        import weakref
        with pytest.raises(TypeError):
            weakref.ref(manager)

    def test_les_compteurs_servent_le_manager_ET_la_fenetre(self, qtbot, manager):
        dispatcher = UpdateDispatcher(manager)
        with qtbot.waitSignal(dispatcher.download_counts, timeout=1000):
            dispatcher._on_download_counts({"hp1": 42})
        assert manager.download_count("hp1") == 42


class TestDispatcher:
    def test_sans_asset_pas_d_installation_automatique(self, qtbot, manager):
        dispatcher = UpdateDispatcher(manager)
        dispatcher.remember("9.9.9", "https://exemple/release", "", "")
        assert not dispatcher.can_install_itself

    def test_une_mise_a_jour_sans_empreinte_renvoie_a_la_page(self, qtbot, manager, monkeypatch, caplog):
        """ACT-008 : pas d'empreinte publiée → aucun téléchargement, page de release, raison au journal."""
        import src.ui.update_dispatcher as mod
        monkeypatch.setattr(mod, "can_self_update", lambda: True)
        ouvertes = []
        monkeypatch.setattr(mod, "open_url", ouvertes.append)
        dispatcher = UpdateDispatcher(manager)
        dispatcher.remember("9.9.9", "https://exemple/release", "https://exemple/a.exe", "")
        assert not dispatcher.can_install_itself
        with caplog.at_level("WARNING"):
            dispatcher.download()
        assert ouvertes == ["https://exemple/release"]
        assert dispatcher._download is None
        assert "pas publié d'empreinte" in caplog.text

    def test_avec_empreinte_l_installation_automatique_reste_permise(self, qtbot, manager, monkeypatch):
        import src.ui.update_dispatcher as mod
        monkeypatch.setattr(mod, "can_self_update", lambda: True)
        dispatcher = UpdateDispatcher(manager)
        dispatcher.remember("9.9.9", "https://exemple/release", "https://exemple/a.exe", "ab" * 32)
        assert dispatcher.can_install_itself

    def test_la_re_tentative_s_arme_hors_ligne_et_s_arrete_en_ligne(self, qtbot, manager):
        dispatcher = UpdateDispatcher(manager)
        dispatcher.schedule_retry(False)
        assert dispatcher._offline_retry.isActive()
        dispatcher.schedule_retry(True)
        assert not dispatcher._offline_retry.isActive()

    def test_shutdown_sans_rien_en_cours_ne_leve_pas(self, qtbot, manager):
        dispatcher = UpdateDispatcher(manager)
        dispatcher.shutdown()
        dispatcher.shutdown()      # idempotent : appelé aussi par closeEvent

    def test_un_checker_force_est_suivi_puis_oublie(self, qtbot, manager, monkeypatch):
        from src.core.updater import UpdateChecker
        monkeypatch.setattr(UpdateChecker, "start", lambda self: None)
        dispatcher = UpdateDispatcher(manager)
        checker = dispatcher.forced_checker()
        assert checker in dispatcher._extra_checkers
        dispatcher._forget(checker)
        assert checker not in dispatcher._extra_checkers

    def test_le_checker_force_part_de_la_version_courante(self, qtbot, manager, monkeypatch):
        """Forcé : il recharge la même version, mais compare à la VRAIE version.

        Il partait de « 0 » et acceptait donc un catalogue plus ancien (0.42 → 0.41).
        """
        from src.core.updater import UpdateChecker
        monkeypatch.setattr(UpdateChecker, "start", lambda self: None)
        dispatcher = UpdateDispatcher(manager)
        checker = dispatcher.forced_checker()
        assert checker._current_version == manager.catalog.catalog_version
        assert checker._force is True
        assert dispatcher._new_checker(forced=False)._force is False


class TestLAdresseDuCatalogueNeSeRelitPas:
    """Audit du 2026-10-29 : le checker suivait le `catalog_url` du catalogue
    lui-même, et l'API des empreintes en était déduite. Un catalogue compromis
    une seule fois aurait gardé tous les launchers sur son adresse."""

    def test_le_checker_vise_la_constante(self, qtbot, manager, monkeypatch):
        import dataclasses

        from src.core import liens
        from src.core.updater import UpdateChecker
        monkeypatch.setattr(UpdateChecker, "start", lambda self: None)
        manager.reload_catalog(dataclasses.replace(
            manager.catalog, catalog_url="https://raw.githubusercontent.com/pirate/depot/main/games.json"))
        dispatcher = UpdateDispatcher(manager)
        assert dispatcher._new_checker(forced=False)._catalog_url == liens.CATALOGUE_URL
        assert dispatcher.forced_checker()._catalog_url == liens.CATALOGUE_URL

class _FauxTelechargement(QObject):
    """Un téléchargeur de mise à jour qui ne part jamais sur le réseau."""
    progress = pyqtSignal(object, object)
    download_finished = pyqtSignal(str)
    error = pyqtSignal(str, object)
    crees: list = []

    def __init__(self, **kwargs):
        super().__init__()
        self.kwargs = kwargs
        _FauxTelechargement.crees.append(self)

    def start(self):
        pass

    def wait(self, _ms=0):
        return True


class TestCheminsDErreurDeLaMiseAJour:
    """M-15 / ACT-020 : ce que le launcher fait quand SA mise à jour tourne mal.

    Partout, la page de release est le repli : la personne doit pouvoir finir
    à la main ce que le launcher n'a pas pu faire seul."""

    @pytest.fixture
    def dispatcher(self, qtbot, manager, monkeypatch):
        import src.ui.update_dispatcher as mod
        monkeypatch.setattr(mod, "can_self_update", lambda: True)
        monkeypatch.setattr(mod, "Downloader", _FauxTelechargement)
        self.ouvertes = []
        monkeypatch.setattr(mod, "open_url", self.ouvertes.append)
        _FauxTelechargement.crees = []
        d = UpdateDispatcher(manager)
        d.remember("9.9.9", "https://exemple/release", "https://exemple/a.exe", "ab" * 32)
        self.messages, self.occupe, self.pret = [], [], []
        d.launcher_message.connect(self.messages.append)
        d.launcher_busy.connect(self.occupe.append)
        d.launcher_ready.connect(lambda: self.pret.append(True))
        return d

    def test_un_echec_de_telechargement_renvoie_a_la_page(self, dispatcher):
        from src.core.echecs import Echec
        dispatcher.download()
        assert self.occupe == [True]
        _FauxTelechargement.crees[0].error.emit("coupé", Echec("connexion"))
        assert self.occupe == [True, False]
        assert self.messages[-1] == ("Le téléchargement a échoué : la page de téléchargement "
                                     "s'ouvre pour l'installer à la main.")
        assert self.ouvertes == ["https://exemple/release"]
        assert dispatcher._download is None

    def test_un_remplacement_impossible_renvoie_a_la_page(self, dispatcher, monkeypatch):
        import src.ui.update_dispatcher as mod
        monkeypatch.setattr(mod, "apply_update_and_restart", lambda _p: False)
        dispatcher.download()
        _FauxTelechargement.crees[0].download_finished.emit("C:/x/maj.exe")
        assert self.pret == [], "rien ne doit annoncer un redémarrage"
        assert self.ouvertes == ["https://exemple/release"]

    def test_le_telechargement_est_plafonne(self, dispatcher):
        """Audit du 2026-11-16 : sans plafond, un asset démesuré remplissait le
        disque avant que l'empreinte, vérifiée à la fin, ne le refuse."""
        dispatcher.download()
        assert _FauxTelechargement.crees[0].kwargs.get("expected_size_mb", 0) > 0

    def test_un_remplacement_reussi_annonce_le_redemarrage(self, dispatcher, monkeypatch):
        import src.ui.update_dispatcher as mod
        monkeypatch.setattr(mod, "apply_update_and_restart", lambda _p: True)
        dispatcher.download()
        _FauxTelechargement.crees[0].download_finished.emit("C:/x/maj.exe")
        assert self.pret == [True]
        assert self.messages[-1] == "Redémarrage…"
        assert self.ouvertes == []

    def test_un_second_clic_ne_relance_pas_de_telechargement(self, dispatcher):
        dispatcher.download()
        dispatcher.download()
        assert len(_FauxTelechargement.crees) == 1

    def test_la_progression_dit_vitesse_et_volume(self, dispatcher):
        dispatcher.download()
        dl = _FauxTelechargement.crees[0]
        dl.progress.emit(0, 0)                  # taille inconnue : rien à dire
        assert self.messages == ["Téléchargement de la mise à jour…"]
        dl.progress.emit(4 * 1024 * 1024, 4 * 1024 * 1024)
        assert self.messages[-1].startswith("Téléchargement de la mise à jour… ")
        assert len(self.messages[-1]) > len("Téléchargement de la mise à jour… ")

    def test_sans_page_de_release_rien_ne_s_ouvre(self, dispatcher):
        from src.core.echecs import Echec
        dispatcher.url = ""
        dispatcher.download()
        _FauxTelechargement.crees[0].error.emit("coupé", Echec())
        assert self.ouvertes == []


class TestBandeau:
    def test_cache_a_la_construction(self, qtbot):
        barre = NotificationBar()
        qtbot.addWidget(barre)
        assert not barre.isVisible()

    def test_annoncer_montre_et_nomme_la_version(self, qtbot):
        barre = NotificationBar()
        qtbot.addWidget(barre)
        barre.show()
        barre.announce("9.9.9", auto=True)
        assert "9.9.9" in barre.message()
        assert barre.isVisible()

    def test_le_libelle_du_bouton_dit_ce_qui_va_arriver(self, qtbot):
        """« Mettre à jour » installe ; « Télécharger » ouvre le navigateur."""
        barre = NotificationBar()
        qtbot.addWidget(barre)
        barre.announce("9.9.9", auto=True)
        auto = barre._btn.text()
        barre.announce("9.9.9", auto=False)
        assert auto != barre._btn.text()

    def test_la_croix_previent_et_se_cache(self, qtbot):
        barre = NotificationBar()
        qtbot.addWidget(barre)
        barre.show()
        barre.announce("9.9.9", auto=False)
        with qtbot.waitSignal(barre.dismissed, timeout=1000):
            barre._on_close()
        assert not barre.isVisible()

    def test_occupe_grise_le_bouton(self, qtbot):
        barre = NotificationBar()
        qtbot.addWidget(barre)
        barre.announce("9.9.9", auto=True)
        barre.set_busy(True)
        assert not barre._btn.isEnabled()
        barre.set_busy(False)
        assert barre._btn.isEnabled()


class TestFenetreAllegee:
    """La fenêtre ne doit pas récupérer en douce ce qu'on vient d'en sortir."""

    def test_plus_de_construction_de_bandeau_ni_de_checker(self):
        import inspect

        import src.ui.main_window as mw
        source = inspect.getsource(mw)
        for interdit in ("_build_notif_bar", "_launcher_dl", "_shutdown_checker",
                         "SpeedTracker",
                         # Extraits le 2026-08-28.
                         "_edges_at", "_update_resize_cursor",
                         "DiscordPresence", "ProcessMonitor"):
            assert interdit not in source, (
                f"« {interdit} » est reparti dans main_window.py")

    def test_la_fenetre_reste_sous_le_seuil(self):
        """Plafond de lignes : il ne dit pas que la fenêtre est BIEN découpée, il rend sa croissance délibérée.

        Le relever en disant pourquoi ici, le redescendre dès que le fichier maigrit (978 → 741 lignes le 2026-09-30).
        La vraie garde est le test voisin : ce qu'on a sorti de la fenêtre n'y revient pas."""
        from pathlib import Path
        lignes = len(Path("src/ui/main_window.py").read_text(
            encoding="utf-8").splitlines())
        assert lignes <= 770, f"main_window.py a regrossi : {lignes} lignes"


class _FauxChecker(QObject):
    """Mêmes signaux que `UpdateChecker`, aucun réseau."""
    catalog_updated = pyqtSignal(object)
    launcher_update = pyqtSignal(str, str, str, str, str)
    update_counts = pyqtSignal(int)
    tables_recues = pyqtSignal()
    download_counts = pyqtSignal(object)
    asset_digests = pyqtSignal(object)
    asset_sizes = pyqtSignal(object)
    network_status = pyqtSignal(bool)
    finished = pyqtSignal()

    def __init__(self, en_cours=False, s_arrete=True):
        super().__init__()
        self.demarre = False
        self._en_cours = en_cours
        self._s_arrete = s_arrete
        self.interrompu = False

    def start(self):
        self.demarre = True

    def isRunning(self):
        return self._en_cours

    def requestInterruption(self):
        self.interrompu = True

    def wait(self, _ms):
        return self._s_arrete


class TestDemarrage:
    """`start()` câble sept signaux : aucun test ne l'appelait (le réseau est
    coupé par ailleurs). Un signal oublié, c'est une information qui n'arrive jamais."""

    def test_chaque_signal_arrive(self, qtbot, manager, monkeypatch):
        dispatcher = UpdateDispatcher(manager)
        faux = _FauxChecker()
        monkeypatch.setattr(dispatcher, "_new_checker", lambda forced: faux)
        recus = {}
        dispatcher.network_status.connect(lambda ok: recus.setdefault("reseau", ok))
        dispatcher.update_counts.connect(lambda n: recus.setdefault("maj", n))
        dispatcher.launcher_update.connect(lambda *a: recus.setdefault("launcher", a[0]))
        dispatcher.catalog_updated.connect(lambda c: recus.setdefault("catalogue", c))
        dispatcher.start()
        assert faux.demarre
        faux.network_status.emit(False)
        faux.update_counts.emit(3)
        faux.launcher_update.emit("1.3.0", "u", "a", "s", "n")
        faux.catalog_updated.emit("cat")
        faux.download_counts.emit({"hp1": 5})
        assert recus == {"reseau": False, "maj": 3, "launcher": "1.3.0", "catalogue": "cat"}
        assert manager.download_count("hp1") == 5

    def test_relancer_arrete_l_ancien(self, qtbot, manager, monkeypatch):
        dispatcher = UpdateDispatcher(manager)
        ancien = _FauxChecker(en_cours=True)
        monkeypatch.setattr(dispatcher, "_new_checker", lambda forced: ancien)
        dispatcher.start()
        monkeypatch.setattr(dispatcher, "_new_checker", lambda forced: _FauxChecker())
        dispatcher.start()
        assert ancien.interrompu

    def test_l_ancien_checker_fini_est_debranche_et_detruit(self, qtbot, manager, monkeypatch):
        """Audit du 2026-10-29 : hors ligne, la relance toutes les 45 s laissait
        chaque ancien checker enfant du dispatcher et branché (25 après 20
        relances)."""
        from PyQt6.QtCore import QCoreApplication, QEvent
        dispatcher = UpdateDispatcher(manager)
        ancien = _FauxChecker()
        ancien.setParent(dispatcher)
        monkeypatch.setattr(dispatcher, "_new_checker", lambda forced: ancien)
        dispatcher.start()
        monkeypatch.setattr(dispatcher, "_new_checker", lambda forced: _FauxChecker())
        dispatcher.start()
        recus = []
        dispatcher.network_status.connect(recus.append)
        ancien.network_status.emit(False)
        assert recus == [], "l'ancien checker parle encore"
        detruit = []
        ancien.destroyed.connect(lambda: detruit.append(True))
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        assert detruit

    def test_un_checker_force_fini_est_detruit(self, qtbot, manager, monkeypatch):
        from PyQt6.QtCore import QCoreApplication, QEvent

        from src.core.updater import UpdateChecker
        monkeypatch.setattr(UpdateChecker, "start", lambda self: None)
        dispatcher = UpdateDispatcher(manager)
        checker = dispatcher.forced_checker()
        detruit = []
        checker.destroyed.connect(lambda: detruit.append(True))
        dispatcher._forget(checker)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        assert detruit

    def test_un_checker_sourd_survit_a_la_fenetre(self, qtbot, manager):
        """Bloqué sur une requête : déparenté et gardé, récolté à sa vraie fin."""
        from src.ui import update_dispatcher as mod
        sourd = _FauxChecker(en_cours=True, s_arrete=False)
        UpdateDispatcher.shutdown_checker(sourd)
        assert sourd in mod._orphaned_checkers and sourd.parent() is None
        sourd.finished.emit()
        assert sourd not in mod._orphaned_checkers
