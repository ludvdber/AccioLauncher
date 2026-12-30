"""Import 1.6 « Apportez votre copie » : de la fiche à la pose (`import_preparation`, `import_fil`, `import_copie_ui`).

Images de disque FABRIQUÉES (`test_import_copie.faire_iso`), un faux téléchargeur et une fausse extraction : aucun
réseau, aucun 7-Zip. Le moteur lui-même (inventaire, plan, pose) est testé dans `test_import_copie.py`.
"""

import functools
import json
import sys
import time
from pathlib import Path

import pytest
from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QLabel, QPushButton

from src.core import import_fil
from src.core import import_preparation as ip
from src.core.game_data import GameData
from src.core.import_copie import ImportRefuse
from src.core.import_fil import ImportCopie
from tests.test_import_copie import en_bin, faire_iso, sha

# Le jeu : l'exe du disque n'est pas le nôtre (protégé ou d'un autre build) ; le complément porte l'exécutable autorisé
# et le correctif (atelier IMPORT_1.6 § 0).
EXE_DU_DISQUE = b"exe protege du disque" * 40
NOTRE_EXE = b"exe de notre archive" * 40
CORRECTIF = b"correctif" * 100
VOIX = b"voix allemandes" * 60
JEU = {"System/Game.exe": NOTRE_EXE, "Maps/Entry.unr": b"carte" * 5000, "Music/Theme.umx": b"m" * 3000,
       "System/Core.u": b"noyau" * 800, "System/dinput8.dll": CORRECTIF}
DISQUE = {**{c: v for c, v in JEU.items() if v is not CORRECTIF}, "System/Game.exe": EXE_DU_DISQUE,
          "Setup.exe": b"installeur" * 10}
SIGNATURE = {"System/Core.u": JEU["System/Core.u"]}
TAG = "hpx-v1.7"
ADRESSE = f"https://github.com/o/ressources/releases/download/{TAG}"
TAILLE_COMPLEMENT = 1_000
SHA_COMPLEMENT, SHA_LANGUE = "c" * 64, "d" * 64      # un SHA-256 par volume publié


def _jeu(cible: str = TAG, table: bytes = b"") -> GameData:
    return GameData.from_dict({
        "id": "hpx", "name": "Harry Potter X", "year": 2002, "description": "d", "developer": "d",
        "executable": "HPX/System/Game.exe", "cover_image": "c.jpg", "recommended_version": "1.7",
        "versions": [{"version": "1.7"}],
        "import": {"version": "1.7", "cible": cible, "code": "grenat", "table_sha256": sha(table),
                   "table": "https://raw.githubusercontent.com/o/catalogue/main/tables/hpx-1.7.json"}})


def _volume(nom: str, taille: int, sha256: str) -> dict:
    return {"nom": nom, "url": f"{ADRESSE}/{nom}", "taille": taille, "sha256": sha256}


def _table(cible: dict[str, bytes] = JEU, prefixe: str = "HPX/") -> dict:
    return {
        "schema": 1, "jeu": "hpx",
        "commun": [{"chemin": "Maps/Entry.unr", "sha256": sha(JEU["Maps/Entry.unr"])}],
        "editions": {"hpx_fr": {"titre": "Édition française",
                                "signature": [{"chemin": c, "sha256": sha(v)} for c, v in SIGNATURE.items()]}},
        "archives": {TAG: {
            "fichiers": [{"chemin": f"{prefixe}{c}", "taille": len(v), "sha256": sha(v)} for c, v in cible.items()],
            "paquets": [{"nom": "complement", "parts": [_volume("complement.7z", TAILLE_COMPLEMENT, SHA_COMPLEMENT)],
                         "fichiers": [sha(CORRECTIF), sha(NOTRE_EXE)]}],
        }},
    }


def _avec_langue() -> dict:
    """La même table, avec l'allemand dans un paquet à part : le disque ne l'a pas."""
    table = _table({**JEU, "Sounds/voix.de": VOIX})
    table["archives"][TAG]["paquets"].append(
        {"nom": "langue-de", "parts": [_volume("de.7z", 500, SHA_LANGUE)], "fichiers": [sha(VOIX)]})
    return table


TAILLE_ACCIO = 100


def _avec_accio(commun: bool = True) -> dict:
    """La même table, avec le petit paquet de ce qui change dans un dossier installé par Accio (IMPORT_1.6 § 11.2)."""
    table = _table()
    table["archives"][TAG]["paquets"].append(
        {"nom": "noyau", "parts": [_volume("hpx_noyau.7z", TAILLE_ACCIO, "e" * 64)],
         "fichiers": [sha(CORRECTIF), sha(NOTRE_EXE)]})
    # Comme dans les vraies tables : la signature d'une édition est un fichier du disque, pas du jeu installé.
    table["editions"]["hpx_fr"]["signature"] = [{"chemin": "Setup.exe", "sha256": sha(DISQUE["Setup.exe"])}]
    if not commun:
        table["commun"], table["editions"] = [], {}
    return table


def _dossier(tmp_path: Path, fichiers: dict[str, bytes]) -> Path:
    racine = tmp_path / "ancien_disque" / "HPX"
    for chemin, contenu in fichiers.items():
        (racine / chemin).parent.mkdir(parents=True, exist_ok=True)
        (racine / chemin).write_bytes(contenu)
    return racine


# Ce que porte chaque paquet publié, pour la fausse extraction.
CONTENU = {"complement": {"bin/dinput8.dll": CORRECTIF, "bin/Game.exe": NOTRE_EXE}, "langue-de": {"voix.de": VOIX},
           "noyau": {"dinput8.dll": CORRECTIF, "Game.exe": NOTRE_EXE}}


class FauxTelechargeur(QObject):
    progress = pyqtSignal("qlonglong", "qlonglong")
    download_finished = pyqtSignal(str)
    error = pyqtSignal(str, object)

    recus: list[str] = []
    echec = ""
    bloquer = False
    octets: dict[str, bytes] = {}     # le contenu servi pour un paquet (un .abd) ; sinon son nom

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
        self.destination.write_bytes(type(self).octets.get(self.paquet.nom, self.paquet.nom.encode()))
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
    FauxTelechargeur.octets = {}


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
    def test_la_cible_perd_le_dossier_du_jeu_et_garde_le_programme(self):
        prep = ip.preparer(_jeu(), _table())
        assert prep.version == TAG and prep.dossier_jeu == "HPX"
        assert {f.chemin for f in prep.cible} == set(JEU)

    def test_l_edition_se_lit_sans_rien_a_traduire(self):
        """Le titre de la table mêle le nom de la boîte et un qualificatif français, resté tel quel dans les
        bilans anglais et espagnol (audit du 2026-12-12) : le nom officiel, puis l'année et les langues."""
        table = _table()
        table["editions"]["hpx_en"] = {
            "titre": "Harry Potter and the Prisoner of Azkaban, CD européen anglais, danois, norvégien (2004)",
            "langues": ["en", "da", "no"], "signature": []}
        table["editions"]["hpx_dvd"] = {"titre": "HPX, DVD européen (Scandinavie, 2005)", "langues": ["fi"]}
        prep = ip.preparer(_jeu(), table)
        assert prep.edition_affichee("hpx_en") == ("Harry Potter and the Prisoner of Azkaban",
                                                  "2004 · English · Dansk · Norsk")
        assert prep.edition_affichee("hpx_dvd") == ("HPX", "2005 · Suomi")
        assert prep.edition_affichee("hpx_fr") == ("Édition française", "")

    def test_un_fichier_hors_du_dossier_du_jeu_est_refuse(self):
        with pytest.raises(ImportRefuse, match="hors du dossier"):
            ip.preparer(_jeu(), _table(prefixe="AUTRE/"))

    def test_disponible_seulement_avec_une_table_qui_decrit_la_cible(self, tmp_path, monkeypatch):
        monkeypatch.setattr(ip, "IMPORT_DIR", tmp_path)
        table = json.dumps(_table()).encode()
        assert not ip.disponible(_jeu(table=table))
        (tmp_path / "hpx_empreintes.json").write_bytes(table)
        assert ip.disponible(_jeu(table=table))
        assert not ip.disponible(_jeu()), "une autre table que celle du catalogue"
        assert not ip.disponible(_jeu("hpx-v1.8", table))


class TestPourLeJoueur:
    """Un échec se dit par sa cause et son remède, jamais par le texte brut de Windows ou de 7-Zip."""

    def test_disque_plein(self, tmp_path):
        from src.core.import_fil import pour_le_joueur
        plein = OSError(28, "No space left on device")
        assert pour_le_joueur(plein, tmp_path / "jeux").startswith("Le disque est plein.")

    def test_archive_abimee(self, tmp_path):
        from src.core.extractors import ExtractionEchouee
        from src.core.import_fil import pour_le_joueur
        abimee = ExtractionEchouee("7z.exe a échoué (code 2)", "ERROR: Unexpected end of archive")
        assert pour_le_joueur(abimee, tmp_path).startswith("Cette archive est abîmée ou incomplète.")

    @pytest.mark.skipif(sys.platform != "win32", reason="codes de Windows")
    def test_antivirus_lu_par_le_module_rust(self, tmp_path):
        """Relevé sur HP7 partie 2 le 2026-12-29 : le code n'est que dans le texte."""
        from src.core.import_fil import pour_le_joueur
        bloque = OSError("E:\\x\\paul.dll : le fichier contient un virus. (os error 225)")
        assert pour_le_joueur(bloque, tmp_path).startswith("Votre antivirus a bloqué un fichier du jeu.")

    def test_un_refus_technique_reste_au_journal(self, tmp_path):
        from src.core.import_fil import pour_le_joueur
        texte = pour_le_joueur(ImportRefuse("paquet de différences : en-tête invalide"), tmp_path)
        assert "en-tête" not in texte and "Discord" in texte

    def test_un_refus_dit_passe_tel_quel(self, tmp_path):
        from src.core.import_copie import RefusDit
        from src.core.import_fil import pour_le_joueur
        assert pour_le_joueur(RefusDit("Phrase pour le joueur."), tmp_path) == "Phrase pour le joueur."


def test_le_telechargement_porte_sa_taille_et_son_empreinte(monkeypatch, tmp_path):
    from src.core import import_fil
    recus: list = []
    monkeypatch.setattr(import_fil, "Downloader", lambda *a, **k: recus.append((a, k)))
    import_fil.telechargeur(ip.preparer(_jeu(), _table()).paquets[0], tmp_path / "c.7z")
    (args, options), = recus
    assert args[0] == f"{ADRESSE}/complement.7z"
    assert options == {"expected_size_mb": 1, "expected_sha256": SHA_COMPLEMENT}


def test_une_etape_qui_recommence_ramene_la_barre(tmp_path):
    """Nouvel essai ou seconde copie lue : la barre restait figée jusqu'à dépasser l'ancien compte."""
    fil, vus = _fil(tmp_path, tmp_path), []
    fil.progress.connect(lambda _etape, fait, _total: vus.append(fait))
    pas, total = import_fil._PAS, 100 * import_fil._PAS
    for fait in (0, 50 * pas, 50 * pas + 1, 1, 2, 2 * pas):
        fil._avance(import_fil.POSE, fait, total)
    assert vus == [0, 50 * pas, 1, 2 * pas]


class TestFil:
    def test_l_exe_du_disque_est_remplace_par_l_executable_autorise(self, qtbot, tmp_path):
        fil = _fil(tmp_path, _image(tmp_path))
        analyse = _analyser(qtbot, fil)
        assert (analyse.refus, analyse.edition, analyse.octets_a_telecharger) == ("", "hpx_fr", TAILLE_COMPLEMENT)
        with qtbot.waitSignal(fil.import_finished, timeout=10_000):
            fil.importer()
        fil.wait(5000)
        pose = tmp_path / "jeux" / "HPX"
        assert (pose / "System/Game.exe").read_bytes() == NOTRE_EXE
        assert (pose / "System/dinput8.dll").read_bytes() == CORRECTIF
        assert FauxTelechargeur.recus == ["complement"] and not (tmp_path / "cache/import/hpx").exists()

    def test_l_exe_du_joueur_est_repris_quand_c_est_le_notre(self, qtbot, tmp_path):
        fil = _fil(tmp_path, _image(tmp_path, {**DISQUE, "System/Game.exe": NOTRE_EXE}, "disque.bin"))
        analyse = _analyser(qtbot, fil)
        assert analyse.refus == "" and "System/Game.exe" in {f.chemin for f, _ in analyse.plan.du_joueur}
        with qtbot.waitSignal(fil.import_finished, timeout=10_000):
            fil.importer()
        fil.wait(5000)
        assert (tmp_path / "jeux/HPX/System/Game.exe").read_bytes() == NOTRE_EXE

    def test_sans_exe_le_complement_le_fournit(self, qtbot, tmp_path):
        disque = {c: v for c, v in DISQUE.items() if c != "System/Game.exe"}
        fil = _fil(tmp_path, _image(tmp_path, disque, "disque.bin"))
        assert _analyser(qtbot, fil).refus == ""
        with qtbot.waitSignal(fil.import_finished, timeout=10_000):
            fil.importer()
        fil.wait(5000)
        assert (tmp_path / "jeux/HPX/System/Game.exe").read_bytes() == NOTRE_EXE

    @pytest.mark.parametrize(("change", "attendu"), [
        ({"Music/Theme.umx": None}, ip.INCOMPLET),
        ({"Maps/Entry.unr": None}, ip.AUTRE_JEU),
    ])
    def test_les_refus(self, qtbot, tmp_path, change, attendu):
        disque = {c: v for c, v in {**DISQUE, **change}.items() if v is not None}
        fil = _fil(tmp_path, _image(tmp_path, disque, "disque.bin"))
        analyse = _analyser(qtbot, fil)
        assert analyse.refus == attendu and analyse.paquets == ()
        fil.importer()
        assert not fil.isRunning(), "un refus ne s'importe pas"
        fil.fermer()

    def test_un_correctif_neuf_s_ajoute_au_noyau_d_avant(self, qtbot, tmp_path):
        """Une mise à jour ne publie que le correctif : la table cite l'ancien noyau, qui garde l'exe, et le neuf."""
        table = _avec_accio()
        paquets = table["archives"][TAG]["paquets"]
        for p in paquets:
            p["fichiers"] = [sha(NOTRE_EXE), sha(b"correctif d'avant")]
        paquets.append({"nom": "correctif-1.1", "parts": [_volume("c.7z", 10, "f" * 64)],
                        "fichiers": [sha(CORRECTIF)]})
        ancien = _dossier(tmp_path, {**JEU, "System/dinput8.dll": b"correctif d'avant"})
        fil = _fil(tmp_path, ancien, table)
        analyse = _analyser(qtbot, fil)
        assert (analyse.refus, [p.nom for p in analyse.paquets], analyse.depuis_accio) == ("", ["correctif-1.1"], True)
        fil.fermer()
        fil = _fil(tmp_path, _image(tmp_path), table)
        analyse = _analyser(qtbot, fil)
        assert analyse.refus == "" and {p.nom for p in analyse.paquets} == {"noyau", "correctif-1.1"}
        fil.fermer()

    def test_toutes_les_langues_entrent(self, qtbot, tmp_path):
        """Ludo, 2026-12-10 : toutes les langues pour tous les jeux ; une langue que la copie n'a pas se télécharge."""
        fil = _fil(tmp_path, _image(tmp_path), _avec_langue())
        assert _analyser(qtbot, fil).refus == ""
        with qtbot.waitSignal(fil.import_finished, timeout=10_000):
            fil.importer()
        fil.wait(5000)
        assert sorted(FauxTelechargeur.recus) == ["complement", "langue-de"]
        assert (tmp_path / "jeux/HPX/Sounds/voix.de").read_bytes() == VOIX

    def test_un_dossier_accio_ne_telecharge_que_le_paquet_noyau(self, qtbot, tmp_path):
        """Un dossier installé par Accio, gardé ailleurs : son correctif a vieilli, le reste est à l'octet."""
        ancien = _dossier(tmp_path, {**JEU, "System/dinput8.dll": b"vieux correctif", "System/Game.log": b"journal"})
        fil = _fil(tmp_path, ancien, _avec_accio())
        analyse = _analyser(qtbot, fil)
        assert (analyse.refus, analyse.edition, analyse.depuis_accio) == ("", None, True)
        assert analyse.octets_a_telecharger == TAILLE_ACCIO
        with qtbot.waitSignal(fil.import_finished, timeout=10_000):
            fil.importer()
        fil.wait(5000)
        assert FauxTelechargeur.recus == ["noyau"]
        assert (tmp_path / "jeux/HPX/System/dinput8.dll").read_bytes() == CORRECTIF
        assert not (tmp_path / "jeux/HPX/System/Game.log").exists()

    def test_un_disque_reconnu_n_est_pas_un_dossier_accio(self, qtbot, tmp_path):
        analyse = _analyser(qtbot, _fil(tmp_path, _image(tmp_path), _avec_accio()))
        assert (analyse.edition, analyse.depuis_accio) == ("hpx_fr", False)

    def test_une_copie_d_accio_sans_ses_langues_est_reconnue(self, qtbot, tmp_path):
        """La copie anglaise d'Accio (Ludo, 2026-12-12) : il ne lui manque que les autres langues, ce n'est pas une
        édition inconnue."""
        table, langue = _avec_accio(), _avec_langue()
        table["archives"][TAG]["fichiers"] = langue["archives"][TAG]["fichiers"]
        table["archives"][TAG]["paquets"].append(langue["archives"][TAG]["paquets"][-1])
        fil = _fil(tmp_path, _dossier(tmp_path, JEU), table)
        analyse = _analyser(qtbot, fil)
        assert (analyse.refus, analyse.edition, analyse.depuis_accio, analyse.sans_ses_langues) == ("", None, True, True)
        assert [p.nom for p in analyse.paquets] == ["langue-de"]
        fil.fermer()

    def test_un_disque_inconnu_n_est_pas_une_copie_d_accio(self, qtbot, tmp_path):
        """Un disque d'une édition non relevée a besoin du complément (ce qu'aucun disque ne porte)."""
        rustine = b"ce qu'aucun disque ne porte" * 20
        table = _avec_accio()
        table["editions"] = {}
        table["archives"][TAG]["fichiers"].append(
            {"chemin": "HPX/System/Rustine.u", "taille": len(rustine), "sha256": sha(rustine)})
        table["archives"][TAG]["paquets"][0]["fichiers"].append(sha(rustine))
        analyse = _analyser(qtbot, _fil(tmp_path, _image(tmp_path), table))
        assert (analyse.refus, analyse.edition, analyse.depuis_accio, analyse.sans_ses_langues) == ("", None, False, False)
        accio = _analyser(qtbot, _fil(tmp_path, _dossier(tmp_path, {**JEU, "System/Rustine.u": rustine}), table))
        assert accio.depuis_accio and not accio.sans_ses_langues

    def test_la_copie_d_un_autre_jeu_est_reconnue_sans_etre_relue(self, qtbot, tmp_path):
        """Une copie de HPX apportée à un autre jeu : refusée, puis reconnue par la table de HPX."""
        etrangere = _table()
        etrangere["commun"] = [{"chemin": "Maps/Ailleurs.unr", "sha256": sha(b"une autre carte")}]
        fil = _fil(tmp_path, _image(tmp_path), etrangere)
        assert _analyser(qtbot, fil).refus == ip.AUTRE_JEU
        sans_commun = {"archives": {TAG: _table()["archives"][TAG]}}
        vide = {"archives": {"x": {"fichiers": [{"chemin": "a", "taille": 0, "sha256": sha(b"")}]}}}
        assert fil.jeu_porte({"hpy": etrangere, "hpx": _table()}) == "hpx"
        assert fil.jeu_porte({"hpz": vide, "hp6": sans_commun}) == "hp6", "sans `commun` : la moitié de l'archive"
        assert fil.jeu_porte({"hpy": etrangere, "hpz": vide}) is None, "un fichier vide ne reconnaît rien"
        fil.fermer()

    def test_sans_disque_releve_il_faut_au_moins_un_fichier_du_jeu(self, qtbot, tmp_path):
        """HP6 : aucune édition, `commun` vide ; un dossier étranger n'est pas reconnu pour autant."""
        etranger = _dossier(tmp_path, {"autre.txt": b"rien a voir"})
        assert _analyser(qtbot, _fil(tmp_path, etranger, _avec_accio(commun=False))).refus == ip.AUTRE_JEU
        ancien = _dossier(tmp_path, JEU)
        analyse = _analyser(qtbot, _fil(tmp_path, ancien, _avec_accio(commun=False)))
        assert (analyse.refus, analyse.paquets) == ("", ())

    def test_un_echec_ne_pose_rien_et_se_reessaie_sans_relire_la_copie(self, qtbot, tmp_path):
        fil = _fil(tmp_path, _image(tmp_path))
        _analyser(qtbot, fil)
        FauxTelechargeur.echec = "Le serveur ne répond pas"
        with qtbot.waitSignal(fil.error, timeout=10_000) as sig:
            fil.importer()
        fil.wait(5000)
        assert sig.args[0].startswith("Le téléchargement a échoué.") and not (tmp_path / "jeux" / "HPX").exists()
        FauxTelechargeur.echec = ""
        with qtbot.waitSignal(fil.import_finished, timeout=10_000):
            fil.importer()
        fil.wait(5000)

    def test_annuler_pendant_la_lecture_s_arrete_tout_de_suite(self, tmp_path):
        from src.core.import_copie import ImportAnnule, Inventaire
        lus: list[int] = []
        with pytest.raises(ImportAnnule):
            Inventaire(_image(tmp_path), lambda _o, fait, _t: lus.append(fait), lambda: bool(lus))
        assert len(lus) == 1

    def test_annuler_pendant_le_telechargement(self, qtbot, tmp_path):
        fil = _fil(tmp_path, _image(tmp_path))
        _analyser(qtbot, fil)
        FauxTelechargeur.bloquer = True
        fil.importer()
        qtbot.waitUntil(lambda: FauxTelechargeur.recus == ["complement"], timeout=5000)
        fil.cancel()
        assert fil.wait(5000) and not (tmp_path / "jeux" / "HPX").exists()
        fil.fermer()

    def test_une_archive_du_joueur_s_extrait_puis_se_lit_comme_un_dossier(self, qtbot, tmp_path):
        """Ludo, 2026-12-11 : une archive du jeu s'importe, même en plusieurs parties ; l'extraction s'efface."""
        archive = tmp_path / "hpx.7z.002"
        (tmp_path / "hpx.7z.001").write_text("copie", encoding="utf-8")
        archive.write_bytes(b"suite")
        CONTENU["copie"] = {f"HPX/{c}": v for c, v in DISQUE.items()}
        try:
            fil = _fil(tmp_path, archive)
            lus: list[str] = []
            fil.lecture.connect(lus.append)
            analyse = _analyser(qtbot, fil)
            assert (analyse.refus, analyse.edition) == ("", "hpx_fr") and lus[0] == "hpx.7z.001"
            with qtbot.waitSignal(fil.import_finished, timeout=10_000):
                fil.importer()
            fil.wait(5000)
        finally:
            del CONTENU["copie"]
        assert (tmp_path / "jeux/HPX/Maps/Entry.unr").read_bytes() == JEU["Maps/Entry.unr"]
        assert not (tmp_path / "cache/import/hpx").exists()

    def test_une_archive_sans_son_premier_volume_est_refusee(self, qtbot, tmp_path):
        (tmp_path / "hpx.7z.002").write_bytes(b"suite")
        fil = _fil(tmp_path, tmp_path / "hpx.7z.002")
        with qtbot.waitSignal(fil.error, timeout=10_000) as sig:
            fil.start()
        fil.wait(5000)
        assert "hpx.7z.001" in sig.args[0]

    def test_archive_de(self, tmp_path):
        from src.core.import_fil import archive_de
        for nom in ("a.7z", "b.ZIP", "c.7z.001"):
            (tmp_path / nom).write_bytes(b"x")
        assert archive_de(tmp_path / "a.7z") == tmp_path / "a.7z"
        assert archive_de(tmp_path / "b.ZIP") == tmp_path / "b.ZIP"
        assert archive_de(tmp_path / "c.7z.003") == tmp_path / "c.7z.001"
        assert archive_de(tmp_path / "disque.iso") is None and archive_de(tmp_path) is None

    def test_archive_dans_un_dossier_qui_la_range(self, tmp_path):
        """Le sélecteur de dossiers ne montre pas les fichiers : le dossier de l'archive se choisit quand même."""
        from src.core.import_fil import archive_dans
        (tmp_path / "lisez.txt").write_bytes(b"x")
        assert archive_dans(tmp_path, "HP7") is None
        for nom in ("hp7.7z.001", "hp7.7z.002"):
            (tmp_path / nom).write_bytes(b"x")
        assert archive_dans(tmp_path, "HP7") == tmp_path / "hp7.7z.001"
        (tmp_path / "hp8.7z").write_bytes(b"x")
        assert archive_dans(tmp_path, "HP7") == tmp_path / "hp7.7z.001"
        assert archive_dans(tmp_path, "HP1") is None, "plusieurs archives, aucune à ce nom"
        assert archive_dans(tmp_path / "absent", "HP7") is None

    @pytest.mark.parametrize("autre", ["Setup.exe", "disque.iso", "System/"])
    def test_un_jeu_ou_un_disque_se_lit_tel_quel(self, tmp_path, autre):
        from src.core.import_fil import archive_dans
        (tmp_path / "compressed.zip").write_bytes(b"x")      # le CD de HP3 en porte
        if autre.endswith("/"):
            (tmp_path / autre).mkdir()
        else:
            (tmp_path / autre).write_bytes(b"x")
        assert archive_dans(tmp_path, "HP3") is None

    def test_un_echec_de_7zip_se_dit(self, qtbot, tmp_path):
        """7-Zip lève une RuntimeError (archive abîmée) : elle s'affiche au lieu de tuer le fil en silence."""
        (tmp_path / "abime.7z").write_bytes(b"pas une archive")
        prep = ip.preparer(_jeu(), _table())

        def casse(*_a) -> None:
            raise RuntimeError("7z.exe a échoué (code 2)")
        fil = ImportCopie(prep, tmp_path / "abime.7z", tmp_path / "jeux", tmp_path / "cache", fabrique=FauxTelechargeur,
                          extraire=casse)
        with qtbot.waitSignal(fil.error, timeout=10_000) as sig:
            fil.start()
        fil.wait(5000)
        assert sig.args[0].startswith("L'import a échoué.") and not (tmp_path / "cache" / "copie.extrait").exists()

    @pytest.mark.skipif(sys.platform != "win32", reason="quarantaine de Defender")
    @pytest.mark.parametrize("ancien", [False, True])
    def test_un_fichier_retire_en_silence_par_l_antivirus_se_dit(self, qtbot, tmp_path, monkeypatch, ancien):
        """La détection d'un essai d'avant, sur un fichier que la copie porte, n'accuse personne."""
        archive = tmp_path / "hpx.7z"
        archive.write_text("copie", encoding="utf-8")
        monkeypatch.setitem(CONTENU, "copie", {f"HPX/{c}": v for c, v in DISQUE.items()})
        fil = _fil(tmp_path, archive)
        manque = next(f.chemin for f in fil.preparation.cible if f.chemin not in DISQUE)
        monkeypatch.setattr(import_fil, "quarantaine", lambda _d: ["HPX\\" + ("autre.dll" if ancien else manque)])
        if ancien:
            assert _analyser(qtbot, fil).refus == "" and not fil.antivirus
        else:
            with qtbot.waitSignal(fil.error, timeout=10_000) as sig:
                fil.start()
            fil.wait(5000)
            assert fil.antivirus and sig.args[0].startswith("Votre antivirus")
        fil.fermer()

    def test_une_destination_existante_est_refusee(self, qtbot, tmp_path):
        (tmp_path / "jeux" / "HPX").mkdir(parents=True)
        fil = _fil(tmp_path, _image(tmp_path))
        _analyser(qtbot, fil)
        with qtbot.waitSignal(fil.error, timeout=10_000) as sig:
            fil.importer()
        fil.wait(5000)
        assert "existe déjà" in sig.args[0] and FauxTelechargeur.recus == []
        fil.fermer()


class TestPage:
    @pytest.fixture
    def page(self, qtbot, tmp_path, monkeypatch):
        from src.ui import import_copie_ui as ui
        from src.ui import page_import
        monkeypatch.setattr(ui, "ImportCopie", functools.partial(ImportCopie, fabrique=FauxTelechargeur,
                                                                 extraire=_extraire))
        monkeypatch.setattr(ui, "cache_pour", lambda _install: tmp_path / "cache")
        monkeypatch.setattr("src.core.lecteurs.disques", list)

        def _make(table: dict | None = None, manager=None):
            session = ui.SessionImport(_jeu(), ip.preparer(_jeu(), table or _table()), tmp_path / "jeux", manager)
            p = page_import.ImportPage(session)
            qtbot.addWidget(p)
            return p
        yield _make
        for fil in list(page_import._CHERCHEURS):
            fil.wait(5000)

    @staticmethod
    def _lire(qtbot, page, source: Path) -> None:
        page._source = source
        page._verifier()
        qtbot.waitUntil(lambda: page.session.analyse is not None, timeout=10_000)

    @staticmethod
    def _textes(page) -> str:
        return "\n".join(w.text() for w in page.findChildren(QLabel) if not w.isHidden())

    def test_de_la_copie_au_jeu_importe(self, qtbot, tmp_path, page):
        p = page()
        assert not p.principal.isEnabled(), "rien à vérifier avant d'avoir montré sa copie"
        self._lire(qtbot, p, _image(tmp_path))
        assert "Édition française" in self._textes(p) and "3 fichiers" in self._textes(p)
        assert p.principal.isEnabled()
        with qtbot.waitSignal(p.session.importe, timeout=10_000):
            p.principal.click()
        assert p.session.etat == "fini" and "5 fichiers vérifiés" in self._textes(p)
        with qtbot.waitSignal(p.jouer):
            p.principal.click()

    def test_un_refus_se_rapporte_en_un_clic(self, qtbot, tmp_path, page, monkeypatch):
        """Le rapport nomme ce qui manque, ce que la copie porte sous ce nom, et chaque fichier lu."""
        from PyQt6.QtGui import QGuiApplication
        monkeypatch.setattr("src.ui.about_page.dossier_du_rapport", lambda: tmp_path)
        p = page()
        self._lire(qtbot, p, _image(tmp_path, {**DISQUE, "Music/Theme.umx": b"autre musique"}, "copie.iso"))
        assert p.session.analyse.refus
        liens = [b for b in p.findChildren(QPushButton) if b.property("role") == "rapportImport"]
        liens[0].click()
        texte = (tmp_path / "Accio Launcher - hpx - import.txt").read_text(encoding="utf-8")
        assert "Music/Theme.umx : attendu 3000 octets" in texte and sha(b"autre musique") in texte
        assert sha(DISQUE["System/Core.u"]) in texte and "fichier .iso, copie.iso" in texte
        assert str(Path.home()) not in texte
        assert QGuiApplication.clipboard().mimeData().urls(), "Ctrl+V joint le fichier"

    def test_rien_a_rapporter_sur_une_copie_reconnue(self, qtbot, tmp_path, page):
        p = page()
        self._lire(qtbot, p, _image(tmp_path))
        assert not [b for b in p.findChildren(QPushButton) if b.property("role") == "rapportImport" and b.isVisibleTo(p)]

    def test_un_echec_porte_sa_cause_technique(self, qtbot, tmp_path, page):
        from src.ui import rapport_import
        p = page()
        p._source = tmp_path / "absente.iso"
        p._verifier()
        qtbot.waitUntil(lambda: bool(p.session.erreur), timeout=10_000)
        assert "Détail : " in rapport_import.texte(p.session) and p.session.detail

    def test_choisir_une_source_n_ouvre_aucune_fenetre(self, page, monkeypatch):
        """Au clavier, les flèches cochent les tuiles : chacune ouvrait le sélecteur de fichiers (Ludo, 2026-12-13)."""
        from PyQt6.QtWidgets import QFileDialog
        from src.ui import page_import
        ouvertes: list = []
        for nom in ("getOpenFileName", "getExistingDirectory"):
            monkeypatch.setattr(QFileDialog, nom, staticmethod(lambda *a, **k: ouvertes.append(a) or ("", "")))
        p = page()
        for cle in (page_import.IMAGE, page_import.ARCHIVE, page_import.DOSSIER):
            p.sources[cle].click()
            assert p.sources[cle].isChecked() and p._source is None and not p.principal.isEnabled()
        assert ouvertes == []

    def test_fini_propose_la_langue_et_les_reglages(self, qtbot, page):
        """Le disque ne décide pas de la langue : l'écran « Fini » la propose (Ludo, 2026-12-13). Un choix refusé
        (invite UAC dite non) ne reste pas coché."""
        from types import SimpleNamespace as NS
        p = page()
        faux = NS(code="fr", accepte=True,
                  langues_disponibles=lambda _g: [NS(code="fr", label="Français"), NS(code="es", label="Español")])
        faux.game_language = lambda _g: faux.code
        p.session._manager = faux
        p.game = NS(langues=object(), name="Harry Potter X")
        p.langue.connect(lambda code: setattr(faux, "code", code) if faux.accepte else None)
        p.session.etat = "fini"
        p._montrer()
        assert p._radios["fr"].isChecked() and "langue du jeu" in self._textes(p).lower()
        p._radios["es"].click()
        assert faux.code == "es" and p._radios["es"].isChecked()
        faux.accepte = False
        p._radios["fr"].click()
        assert faux.code == "es" and p._radios["es"].isChecked() and not p._radios["fr"].isChecked()
        with qtbot.waitSignal(p.reglages):
            next(b for b in p.findChildren(QPushButton) if "réglages du jeu" in b.text()).click()

    def test_le_telechargement_dit_ou_il_en_est_puis_la_decompression(self, page, monkeypatch):
        from src.ui import page_import
        p = page()
        p.session.etat = "import"
        p._montrer()
        p._detail_dl = QLabel()
        monkeypatch.setattr(page_import.time, "monotonic", lambda: 102.0)
        p._mesure = (100.0, 0, 0.0)
        p._avance(page_import.TELECHARGEMENT, 10 * 2**20, 40 * 2**20)
        assert "sur" in p._detail_dl.text() and "/s" in p._detail_dl.text()
        p._avance(page_import.EXTRACTION, 99, 100)
        assert p._detail_dl.text() == "Décompression des fichiers reçus : 99 %"

    def test_un_refus_dit_pourquoi_et_propose_une_autre_copie(self, qtbot, tmp_path, page):
        p = page()
        self._lire(qtbot, p, _image(tmp_path, {c: v for c, v in DISQUE.items() if c != "Maps/Entry.unr"}))
        assert "n'est pas celle de ce jeu" in self._textes(p)
        p.principal.click()
        assert p.session.etat == "apporter"

    def test_sans_archive_un_refus_renvoie_au_discord(self, qtbot, tmp_path, page, monkeypatch):
        from src.ui import page_import
        ouverts: list = []
        monkeypatch.setattr(page_import, "open_url", ouverts.append)
        p = page()
        self._lire(qtbot, p, _image(tmp_path, {c: v for c, v in DISQUE.items() if c != "Maps/Entry.unr"}))
        next(b for b in p.findChildren(QPushButton) if b.text() == "Demander sur le Discord").click()
        assert ouverts == [page_import.DISCORD_URL]

    def test_chaque_ecran_porte_le_discord(self, qtbot, tmp_path, page):
        def discord(p) -> list:
            return [b for b in p.findChildren(QPushButton) if b.property("role") == "discordImport" and b.isVisibleTo(p)]
        p = page()
        assert len(discord(p)) == 1 and discord(p)[0].objectName() == "lien", "le lien garde le style des liens"
        self._lire(qtbot, p, _image(tmp_path))
        assert len(discord(p)) == 1, "un seul lien, sous l'écran du moment"

    @pytest.mark.parametrize("installe", [False, True])
    def test_la_copie_d_un_autre_jeu_propose_son_import(self, qtbot, tmp_path, page, monkeypatch, installe):
        """HP4 apporté à HP3 (Ludo, 2026-12-12) : la page le reconnaît et propose de l'importer, ou d'aller à sa
        fiche s'il est déjà installé."""
        from types import SimpleNamespace
        autre = SimpleNamespace(id="hpy", name="Harry Potter Y")
        tables = {"hpy": _table()}
        monkeypatch.setattr(ip, "table_du_jeu", lambda g: tables.get(g.id))
        monkeypatch.setattr(ip, "disponible", lambda g: True)
        manager = SimpleNamespace(get_games=lambda: [SimpleNamespace(game=_jeu()), SimpleNamespace(game=autre)],
                                  is_installed=lambda i: installe)
        etrangere = _table()
        etrangere["commun"] = [{"chemin": "Maps/Ailleurs.unr", "sha256": sha(b"une autre carte")}]
        p = page(etrangere, manager=manager)
        source = _image(tmp_path)
        self._lire(qtbot, p, source)
        assert "Cette copie est celle de Harry Potter Y" in self._textes(p)
        assert p.principal.text() == ("Voir sa fiche" if installe else "Importer ce jeu")
        with qtbot.waitSignal(p.vers_autre_jeu) as sig:
            p.principal.click()
        assert sig.args == [autre, None if installe else source, not installe]

    def test_le_bouton_principal_suit_la_maison_choisie_apres_le_demarrage(self, page):
        """En Serdaigle, « Importer le jeu » restait doré (audit du 2026-12-12) : la feuille était calculée au
        premier import du module, avant le choix du thème."""
        from src.ui import theme
        theme.set_theme("serdaigle")
        try:
            feuille = page().styleSheet()
        finally:
            theme.set_theme("poudlard")
        bouton = feuille[feuille.index("QPushButton#partirCourse {"):]
        bouton = bouton[:bouton.index("}")]
        assert "#4a7fd4" in bouton and "#d6a72c" not in bouton

    def test_une_edition_inconnue_invite_a_partager_sa_langue(self, qtbot, tmp_path, page, monkeypatch):
        from src.ui import page_import
        ouverts: list = []
        monkeypatch.setattr(page_import, "open_url", ouverts.append)
        table = _table()
        table["editions"] = {}
        p = page(table)
        self._lire(qtbot, p, _image(tmp_path))
        assert "pas encore dans notre liste" in self._textes(p) and "une langue que nous n'avons pas" in self._textes(p)
        next(b for b in p.findChildren(QPushButton) if b.text() == "Partager ma version sur le Discord").click()
        assert ouverts == [page_import.DISCORD_URL]

    def test_un_echec_garde_la_verification(self, qtbot, tmp_path, page):
        p = page()
        self._lire(qtbot, p, _image(tmp_path))
        FauxTelechargeur.echec = "Le serveur ne répond pas"
        p.principal.click()
        qtbot.waitUntil(lambda: bool(p.session.erreur), timeout=10_000)
        assert "Le téléchargement a échoué" in self._textes(p) and p.principal.text() == "Réessayer"
        FauxTelechargeur.echec = ""
        with qtbot.waitSignal(p.session.importe, timeout=10_000):
            p.principal.click()

    def test_l_import_survit_a_la_page_et_revenir_l_annule(self, qtbot, tmp_path, page):
        from src.ui import import_copie_ui as ui
        p = page()
        self._lire(qtbot, p, _image(tmp_path))
        FauxTelechargeur.bloquer = True
        p.principal.click()
        qtbot.waitUntil(lambda: FauxTelechargeur.recus == ["complement"], timeout=5000)
        p.reject()
        assert p.session.en_import
        p.session.revenir()
        assert not ui.zombie_de("hpx") and not (tmp_path / "jeux" / "HPX").exists()

    def test_s_ouvre_en_moins_d_une_demi_seconde(self, qtbot, page):
        debut = time.perf_counter()
        p = page()
        p.show()
        qtbot.waitExposed(p)
        assert time.perf_counter() - debut < 0.5


def _nom(w) -> str:
    """Un bouton de la fiche : son rôle (les liens gardent le nom d'objet que vise la feuille), sinon son nom."""
    return w.property("role") or w.objectName()


class TestFiche:
    """Le bouton « Importer mon jeu » sur la fiche d'un jeu non installé."""

    @staticmethod
    def _poser_table(monkeypatch, tmp_path, jeu, table: dict) -> None:
        """La table du jeu là où le launcher la lit : en cache sous l'empreinte de son bloc `import` (le catalogue
        embarqué en a un pour chaque jeu), jamais dans le vrai dossier du launcher."""
        monkeypatch.setattr(ip, "IMPORT_DIR", tmp_path / "embarquees")
        monkeypatch.setattr(ip, "DOSSIER_TABLES", tmp_path / "tables")
        chemin = ip.chemin_en_cache(jeu.import_.table_sha256)
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text(json.dumps(table), encoding="utf-8")

    @staticmethod
    def _liens(win, jeu) -> list:
        from src.core.game_manager import GameState
        win.manager._states[jeu.id] = GameState.NOT_INSTALLED
        win._detail.set_game(jeu)
        win._detail._action_panel.refresh()
        return [w for w in TestFiche._widgets(win) if _nom(w) == "btnImport"]

    @staticmethod
    def _widgets(win) -> list:
        """Les boutons des deux rangées du panneau (les widgets d'avant attendent leur deleteLater)."""
        panneau = win._detail._action_panel
        widgets = []
        for layout in (panneau._action_layout, panneau._update_row_layout):
            widgets += [layout.itemAt(i).widget() for i in range(layout.count())]
        return [w for w in widgets if isinstance(w, QPushButton)]

    def test_grise_tant_que_la_table_n_est_pas_la(self, make_window, tmp_path, monkeypatch):
        monkeypatch.setattr(ip, "IMPORT_DIR", tmp_path / "vide")
        monkeypatch.setattr(ip, "DOSSIER_TABLES", tmp_path / "vide")
        win = make_window()
        jeu = next(e.game for e in win.manager.get_games() if e.game.importable)
        (importer,) = self._liens(win, jeu)
        assert not importer.isEnabled() and "connexion" in importer.toolTip()

    def test_present_avec_une_table_et_ouvre_la_page(self, make_window, tmp_path, monkeypatch):
        win = make_window()
        jeu = next(e.game for e in win.manager.get_games() if e.game.importable)
        tag = jeu.import_.cible
        table = _table()
        table["archives"] = {tag: table["archives"][TAG]}
        self._poser_table(monkeypatch, tmp_path, jeu, table)
        ouverts: list = []
        from src.ui import import_copie_ui as ui
        monkeypatch.setattr(ui, "ouvrir", ouverts.append)
        liens = self._liens(win, jeu)
        assert [_nom(w) for w in liens] == ["btnImport"], "un jeu à bloc `import` s'importe d'abord"
        liens[0].click()
        assert ouverts == [win._detail]

    def test_importer_porte_le_discord(self, make_window, tmp_path, monkeypatch):
        win = make_window()
        jeu = next(e.game for e in win.manager.get_games() if e.game.importable)
        table = _table()
        table["archives"] = {jeu.import_.cible: table["archives"][TAG]}
        self._poser_table(monkeypatch, tmp_path, jeu, table)
        ouverts: list = []
        from src.ui import action_panel
        monkeypatch.setattr(action_panel, "open_url", ouverts.append)
        self._liens(win, jeu)
        noms = {_nom(w): w for w in self._widgets(win)}
        assert set(noms) == {"btnImport", "discordImport"}
        noms["discordImport"].click()
        assert ouverts == [action_panel.DISCORD_URL]

    def test_un_dossier_deja_la_mene_a_la_reparation(self, make_window, tmp_path, monkeypatch):
        """Un antivirus a retiré le programme : le jeu passe pour absent, l'import refuserait ce dossier."""
        from src.core.game_manager import GameState
        from src.ui import import_copie_ui as ui
        from src.ui import remise_ui
        win = make_window()
        jeu = next(e.game for e in win.manager.get_games() if e.game.importable)
        dossier = jeu.executable.replace(chr(92), "/").split("/")[0]
        table = _table({Path(jeu.executable).name: NOTRE_EXE}, prefixe=f"{dossier}/")
        table["archives"] = {jeu.import_.cible: table["archives"][TAG]}
        self._poser_table(monkeypatch, tmp_path, jeu, table)
        (win.manager.config.install_path / dossier).mkdir(parents=True)
        win.manager._states[jeu.id] = GameState.NOT_INSTALLED
        win._detail.set_game(jeu)
        repares: list = []
        monkeypatch.setattr(remise_ui, "message", lambda *a, **k: 0)
        monkeypatch.setattr(win._detail.ops, "repair", repares.append)
        ui.ouvrir(win._detail)
        assert repares == [jeu] and win._detail.session_import is None

    def test_la_fiche_ouvre_la_page_et_marque_le_jeu_installe(self, make_window, qtbot, tmp_path, monkeypatch):
        from src.core.game_manager import GameState
        from src.ui import import_copie_ui as ui
        from src.ui.page_import import ImportPage
        win = make_window()
        jeu = next(e.game for e in win.manager.get_games() if e.game.importable)
        tag = jeu.import_.cible
        table = _table({Path(jeu.executable).name: NOTRE_EXE, "carte": JEU["Maps/Entry.unr"]},
                       prefixe=f"{jeu.executable.replace(chr(92), '/').split('/')[0]}/")
        table["archives"] = {tag: table["archives"][TAG]}
        self._poser_table(monkeypatch, tmp_path, jeu, table)
        win.manager._states[jeu.id] = GameState.NOT_INSTALLED
        win._detail.set_game(jeu)
        ui.ouvrir(win._detail)
        page = win._pages.page
        assert isinstance(page, ImportPage) and not win._detail.ops.is_busy
        session = page.session
        session._passer(ui.IMPORT)
        assert win._detail.ops.is_busy and win._detail.ops.active_game.id == jeu.id
        win._pages.fermer()
        assert win._detail.session_import is session, "un import en cours survit à sa page"
        session._importe("")
        assert win._detail.session_import is None and not win._detail.ops.is_busy
        assert win.manager.get_state(jeu.id) == GameState.INSTALLED

    def test_un_echec_page_fermee_se_dit_et_se_retrouve(self, make_window, tmp_path, monkeypatch):
        """Le joueur parcourt le launcher pendant l'import : un échec ne disait rien, et rouvrir la page en commençait
        un autre sans rien relâcher."""
        from src.core.game_manager import GameState
        from src.ui import import_copie_ui as ui
        win = make_window()
        jeux = [e.game for e in win.manager.get_games() if e.game.importable][:2]
        tables = tmp_path / "tables"
        for jeu in jeux:
            dossier = jeu.executable.replace(chr(92), "/").split("/")[0]
            table = _table({Path(jeu.executable).name: NOTRE_EXE}, prefixe=f"{dossier}/")
            table["archives"] = {jeu.import_.cible: table["archives"][TAG]}
            self._poser_table(monkeypatch, tables, jeu, table)
            win.manager._states[jeu.id] = GameState.NOT_INSTALLED
        dits: list = []
        win._detail.notify.connect(dits.append)
        win._detail.set_game(jeux[0])
        ui.ouvrir(win._detail)
        session = win._detail.session_import
        session._passer(ui.IMPORT)
        session._echec("Vu sur la page.")
        assert dits == [], "la page ouverte le montre déjà"
        session._passer(ui.IMPORT)
        win._pages.fermer()
        session._echec("Le disque est plein.\nLibérez de la place.")
        assert len(dits) == 1 and jeux[0].name in dits[0] and "Le disque est plein. Libérez" in dits[0]
        assert not win._detail.ops.is_busy
        ui.ouvrir(win._detail)
        assert win._pages.page.session is session, "la page rouverte montre l'échec, prêt à réessayer"
        session._passer(ui.IMPORT)
        win._pages.fermer()
        session._echec("Encore.")
        relaches: list = []
        monkeypatch.setattr(session, "revenir", lambda: relaches.append(session))
        win._detail.set_game(jeux[1])
        ui.ouvrir(win._detail)
        assert win._detail.session_import is not session and relaches == [session]

    def test_fermer_le_launcher_relache_la_copie(self, qtbot, tmp_path):
        """Fermé sur le bilan d'une archive, le launcher laissait dans son cache le jeu extrait pour la lire."""
        from src.ui import import_copie_ui as ui
        session = ui.SessionImport.__new__(ui.SessionImport)
        fil = ImportCopie(None, tmp_path / "jeu.7z", tmp_path, tmp_path / "travail")
        extrait = tmp_path / "travail" / import_fil.EXTRAIT
        extrait.mkdir(parents=True)
        session._fil = fil
        session.fermer_le_launcher()
        assert not extrait.exists()
