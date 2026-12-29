"""Import « Apportez votre copie » (1.6) : lecteur d'images, inventaire, plan, pose. Sans réseau ni vrai disque ;
les disques relevés de l'atelier (`E:\\h`, lecture seule) servent seulement au test d'intégration marqué en bas."""

import hashlib
import io
import json
import struct
import zipfile
from pathlib import Path

import pytest

from src.core import disque_iso, reglages_graphiques
from src.core.import_copie import (
    FichierCible,
    ImportAnnule,
    ImportRefuse,
    Inventaire,
    charger_cible,
    lier,
    planifier,
    poser,
    reconnaitre,
)

SECTEUR = 2048


def _enreg(nom: bytes, secteur: int, octets: int, dossier: bool) -> bytes:
    corps = struct.pack("<BBIIII7sBBBHHB", 0, 0, secteur, int.from_bytes(secteur.to_bytes(4, "little"), "big"),
                        octets, int.from_bytes(octets.to_bytes(4, "little"), "big"), bytes(7),
                        2 if dossier else 0, 0, 0, 1, 256, len(nom)) + nom
    corps += b"\0" * (len(corps) % 2)   # longueur paire, comme la norme le veut
    return bytes([len(corps)]) + corps[1:]


def faire_iso(fichiers: dict[str, bytes], joliet: bool = True) -> bytes:
    """Une petite image ISO 9660 à un niveau de dossier (`DOSSIER/NOM` permis), avec ou sans arbre Joliet."""
    dossiers = sorted({c.split("/")[0] for c in fichiers if "/" in c})
    racine_s, sous_s = 20, 21
    premier_fichier = sous_s + len(dossiers)
    places: dict[str, int] = {}
    s = premier_fichier
    for chemin, donnees in fichiers.items():
        places[chemin] = s
        s += max(1, -(-len(donnees) // SECTEUR))

    def nom(n: str) -> bytes:
        return n.encode("utf-16-be") if joliet else (n.upper() + (";1" if "." in n else "")).encode()

    def contenu_dossier(soi: int, parent: int, entrees: list[tuple[str, int, int, bool]]) -> bytes:
        d = _enreg(b"\0", soi, SECTEUR, True) + _enreg(b"\1", parent, SECTEUR, True)
        for n, sect, octets, est_dossier in entrees:
            d += _enreg(nom(n), sect, octets, est_dossier)
        return d.ljust(SECTEUR, b"\0")

    racine = [(d, sous_s + i, SECTEUR, True) for i, d in enumerate(dossiers)]
    racine += [(c, places[c], len(v), False) for c, v in fichiers.items() if "/" not in c]
    image = bytearray(s * SECTEUR)
    image[racine_s * SECTEUR:(racine_s + 1) * SECTEUR] = contenu_dossier(racine_s, racine_s, racine)
    for i, d in enumerate(dossiers):
        enfants = [(c.split("/", 1)[1], places[c], len(v), False) for c, v in fichiers.items() if c.startswith(d + "/")]
        image[(sous_s + i) * SECTEUR:(sous_s + i + 1) * SECTEUR] = contenu_dossier(sous_s + i, racine_s, enfants)
    for chemin, donnees in fichiers.items():
        image[places[chemin] * SECTEUR:places[chemin] * SECTEUR + len(donnees)] = donnees
    descripteur = bytearray(SECTEUR)
    descripteur[0], descripteur[1:6] = (2 if joliet else 1), b"CD001"
    if joliet:
        descripteur[88:91] = b"%/E"
    descripteur[156:190] = _enreg(b"\0", racine_s, SECTEUR, True)[:34]
    image[16 * SECTEUR:17 * SECTEUR] = descripteur
    fin = bytearray(SECTEUR)
    fin[0], fin[1:6] = 255, b"CD001"
    image[17 * SECTEUR:18 * SECTEUR] = fin
    return bytes(image)


def en_bin(iso: bytes) -> bytes:
    """Les secteurs de 2048 octets en secteurs bruts MODE1/2352 (synchro, en-tête, données, code correcteur nul)."""
    sortie = bytearray()
    for i in range(0, len(iso), SECTEUR):
        sortie += disque_iso.SYNC + bytes(3) + b"\x01" + iso[i:i + SECTEUR] + bytes(288)
    return bytes(sortie)


def sha(donnees: bytes) -> str:
    return hashlib.sha256(donnees).hexdigest()


def un_zip(fichiers: dict[str, bytes]) -> bytes:
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as z:
        for n, v in fichiers.items():
            z.writestr(n, v)
    return tampon.getvalue()


JEU = {"System/Game.exe": b"exe du disque" * 50, "Maps/Entry.unr": b"carte" * 5000, "Music/Theme.umx": b"m" * 3000}


class TestImageDisque:
    @pytest.mark.parametrize("joliet", [True, False])
    def test_lit_noms_et_contenus(self, tmp_path, joliet):
        fichiers = {"Readme.txt": b"bonjour", "Data/Big.bin": bytes(range(256)) * 40}
        iso = tmp_path / "jeu.iso"
        iso.write_bytes(faire_iso(fichiers, joliet))
        with disque_iso.ImageDisque(iso) as image:
            lus = {e.chemin.lower(): b"".join(image.lire(e)) for e in image.fichiers()}
        assert lus == {c.lower(): v for c, v in fichiers.items()}

    def test_bin_et_cue_donnent_les_memes_fichiers(self, tmp_path):
        fichiers = {"a.txt": b"x" * 5000, "b.txt": b"y"}
        (tmp_path / "Disque.BIN").write_bytes(en_bin(faire_iso(fichiers)))
        (tmp_path / "disque.cue").write_text('FILE "Disque.BIN" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n',
                                             encoding="latin-1")
        with disque_iso.ImageDisque(tmp_path / "disque.cue") as image:
            assert {e.chemin: b"".join(image.lire(e)) for e in image.fichiers()} == fichiers

    def test_flux_deplacable_comme_un_fichier(self, tmp_path):
        donnees = bytes(range(256)) * 100
        iso = tmp_path / "jeu.iso"
        iso.write_bytes(faire_iso({"f.bin": donnees}))
        with disque_iso.ImageDisque(iso) as image:
            flux = image.ouvrir(image.fichiers()[0])
            flux.seek(3000)
            assert flux.read(10) == donnees[3000:3010]
            flux.seek(-5, io.SEEK_END)
            assert flux.read() == donnees[-5:]

    def test_pas_une_image(self, tmp_path):
        faux = tmp_path / "faux.iso"
        faux.write_bytes(b"rien" * 20000)
        with pytest.raises(disque_iso.ImageIllisible):
            disque_iso.ImageDisque(faux)

    def test_cue_sans_son_bin(self, tmp_path):
        (tmp_path / "x.cue").write_text('FILE "absent.bin" BINARY\nTRACK 01 MODE1/2352\n', encoding="latin-1")
        with pytest.raises(disque_iso.ImageIllisible):
            disque_iso.ImageDisque(tmp_path / "x.cue")


def table_du_jeu(cible: dict[str, bytes], commun: dict[str, bytes] | None = None,
                 signature: dict[str, bytes] | None = None) -> dict:
    return {
        "schema": 1, "jeu": "hpx",
        "commun": [{"chemin": c, "sha256": sha(v)} for c, v in (commun or {}).items()],
        "editions": {"hpx_fr": {"signature": [{"chemin": c, "sha256": sha(v)} for c, v in (signature or {}).items()]}},
        "archives": {"v1": {"fichiers": [{"chemin": f"HPX/{c}", "taille": len(v), "sha256": sha(v)}
                                         for c, v in cible.items()]}},
    }


class TestPlan:
    def test_contenu_identique_vient_du_joueur_le_reste_se_telecharge(self, tmp_path):
        source = tmp_path / "cd"
        for c, v in {**JEU, "System/Game.exe": b"exe protege SafeDisc"}.items():
            (source / c).parent.mkdir(parents=True, exist_ok=True)
            (source / c).write_bytes(v)
        cible = charger_cible(table_du_jeu(JEU), "v1")
        with Inventaire(source) as inv:
            plan = planifier(cible, inv)
        assert {f.chemin for f, _ in plan.du_joueur} == {"HPX/Maps/Entry.unr", "HPX/Music/Theme.umx"}
        assert [f.chemin for f in plan.a_telecharger] == ["HPX/System/Game.exe"]

    def test_le_nom_ne_compte_pas_seul_le_contenu(self, tmp_path):
        """Un fichier rangé ailleurs ou nommé autrement (cabinet, autre pressage) sert quand même s'il est identique."""
        source = tmp_path / "cd"
        source.mkdir()
        (source / "DATA0042.TMP").write_bytes(JEU["Maps/Entry.unr"])
        cible = charger_cible(table_du_jeu(JEU), "v1")
        with Inventaire(source) as inv:
            plan = planifier(cible, inv)
        assert [f.chemin for f, _ in plan.du_joueur] == ["HPX/Maps/Entry.unr"]

    def test_zip_dans_une_image(self, tmp_path):
        iso = tmp_path / "hp3.iso"
        iso.write_bytes(faire_iso({"compressed.zip": un_zip({"Maps/Entry.unr": JEU["Maps/Entry.unr"]})}))
        cible = charger_cible(table_du_jeu(JEU), "v1")
        with Inventaire(iso) as inv:
            plan = planifier(cible, inv)
            assert inv.illisibles == []
        assert [f.chemin for f, _ in plan.du_joueur] == ["HPX/Maps/Entry.unr"]

    def test_zip_abime_signale_sans_bloquer(self, tmp_path):
        source = tmp_path / "cd"
        source.mkdir()
        (source / "casse.zip").write_bytes(b"PK\x03\x04 pas un zip")
        with Inventaire(source) as inv:
            assert len(inv.illisibles) == 1
            assert len(inv.pieces) == 1

    def test_une_image_rangee_dans_un_dossier_est_lue(self, tmp_path):
        """Le dossier de l'image, ou l'image dans un .zip : refusés comme « un autre jeu » jusqu'au 2026-12-16."""
        (tmp_path / "CD1.bin").write_bytes(en_bin(faire_iso({"un.txt": b"un", "a.zip": un_zip({"dedans": b"zip"})})))
        (tmp_path / "Disque 1.cue").write_text('FILE "CD1.bin" BINARY\n  TRACK 01 MODE1/2352\n', encoding="latin-1")
        (tmp_path / "CD2.iso").write_bytes(faire_iso({"deux.txt": b"deux"}))
        (tmp_path / "carte.bin").write_bytes(b"un fichier du jeu")
        (tmp_path / "icone.img").write_bytes(b"un autre fichier du jeu")
        (tmp_path / "abimee.iso").write_bytes(b"rien")
        (tmp_path / "._CD2.iso").write_bytes(b"macOS")
        with Inventaire(tmp_path) as inventaire:
            vus = {p.sha256 for p in inventaire.pieces}
            assert {sha(x) for x in (b"un", b"zip", b"deux", b"un fichier du jeu")} <= vus
            assert [p.origine for p in inventaire.pieces].count("CD1.bin → un.txt") == 1
            assert not any(p.origine in ("CD1.bin", "CD2.iso") for p in inventaire.pieces)
            assert len(inventaire.illisibles) == 1 and "abimee.iso" in inventaire.illisibles[0]

    @pytest.mark.parametrize("donne", [".", "Quidditch.img"])
    def test_une_image_clonecd_est_lue(self, tmp_path, donne):
        """`.img` + `.ccd` + `.sub` : le CD français de Quidditch passait pour « un autre jeu » (2026-12-29)."""
        (tmp_path / "Quidditch.img").write_bytes(en_bin(faire_iso({"un.txt": b"un"})))
        (tmp_path / "Quidditch.ccd").write_text("[CloneCD]\nVersion=3\n", encoding="latin-1")
        (tmp_path / "Quidditch.sub").write_bytes(bytes(96))
        with Inventaire(tmp_path / donne) as inventaire:
            assert sha(b"un") in {p.sha256 for p in inventaire.pieces}
            assert not inventaire.illisibles

    def test_reconnaitre_par_commun_et_signature(self, tmp_path):
        source = tmp_path / "cd"
        source.mkdir()
        (source / "UnrealShare.u").write_bytes(b"commun")
        (source / "AUTORUN.INF").write_bytes(b"propre a l'edition")
        table = table_du_jeu(JEU, commun={"UnrealShare.u": b"commun"}, signature={"AUTORUN.INF": b"propre a l'edition"})
        with Inventaire(source) as inv:
            assert reconnaitre(table, inv) == (True, "hpx_fr")
        (source / "AUTORUN.INF").write_bytes(b"autre")
        with Inventaire(source) as inv:
            assert reconnaitre(table, inv) == (True, None)

    def test_un_dossier_se_releve_en_rust_avec_sa_progression(self, tmp_path):
        """Les empreintes d'un dossier viennent d'`accio_lecteurs.Empreintes` : mêmes SHA-256 que hashlib, et la
        progression nomme les fichiers par leur chemin dans la source."""
        source = tmp_path / "cd"
        gros = bytes(range(256)) * 20_000      # plusieurs blocs de lecture
        for c, v in {**JEU, "Gros/donnees.bin": gros}.items():
            (source / c).parent.mkdir(parents=True, exist_ok=True)
            (source / c).write_bytes(v)
        vus: list[tuple[str, int, int]] = []
        with Inventaire(source, lambda o, f, t: vus.append((o, f, t))) as inv:
            par_origine = {p.origine: p for p in inv.pieces}
            assert par_origine["Gros/donnees.bin"].sha256 == hashlib.sha256(gros).hexdigest()
            assert par_origine["Gros/donnees.bin"].taille == len(gros)
            assert b"".join(par_origine["Maps/Entry.unr"].lire()) == JEU["Maps/Entry.unr"]
        assert all(not o.startswith(str(source)) and 0 <= f <= t for o, f, t in vus)

    def test_un_dossier_annule_s_arrete(self, tmp_path):
        from src.core.import_copie import ImportAnnule
        source = tmp_path / "cd"
        source.mkdir()
        (source / "a.bin").write_bytes(b"a" * 1000)
        with pytest.raises(ImportAnnule):
            Inventaire(source, annule=lambda: True)

    def test_source_inconnue(self, tmp_path):
        autre = tmp_path / "jeu.7z"
        autre.write_bytes(b"x")
        with pytest.raises(ImportRefuse):
            Inventaire(autre)


class TestTable:
    def test_sans_sha_refusee(self):
        table = table_du_jeu(JEU)
        del table["archives"]["v1"]["fichiers"][0]["sha256"]
        with pytest.raises(ImportRefuse):
            charger_cible(table, "v1")

    @pytest.mark.parametrize("chemin", ["../hors.txt", "/abs.txt", "HPX/..\\..\\hors.txt", "HPX/C:/hors.txt"])
    def test_chemin_hors_du_jeu_refuse(self, chemin):
        table = table_du_jeu(JEU)
        table["archives"]["v1"]["fichiers"][0]["chemin"] = chemin
        with pytest.raises(ImportRefuse):
            charger_cible(table, "v1")

    def test_depuis_un_fichier(self, tmp_path):
        p = tmp_path / "hpx_empreintes.json"
        p.write_text(json.dumps(table_du_jeu(JEU)), encoding="utf-8")
        assert len(charger_cible(p, "v1")) == 3

    def test_les_reglages_graphiques_retrouvent_leur_nom(self):
        """HP3 importé sans ce fichier : filigrane à l'écran et qualité d'image perdue (essai du 2026-12-16)."""
        table = table_du_jeu(JEU)
        table["archives"]["v1"]["fichiers"][0]["chemin"] = f"HP3/system/{reglages_graphiques.NOM_DES_TABLES}"
        assert charger_cible(table, "v1")[0].chemin == f"HP3/system/{reglages_graphiques.NOM}"


class TestPoser:
    def _plan(self, tmp_path):
        source = tmp_path / "cd"
        (source / "Maps").mkdir(parents=True)
        (source / "Maps" / "Entry.unr").write_bytes(JEU["Maps/Entry.unr"])
        inv = Inventaire(source)
        return inv, planifier(charger_cible(table_du_jeu(JEU), "v1"), inv)

    def test_pose_complete_et_verifiee(self, tmp_path):
        inv, plan = self._plan(tmp_path)
        demandes: list[str] = []

        def telecharger(f: FichierCible, chemin: Path) -> None:
            demandes.append(f.chemin)
            chemin.write_bytes(JEU[f.chemin.removeprefix("HPX/")])
        with inv:
            poser(plan, tmp_path / "jeu", telecharger)
        assert sorted(demandes) == ["HPX/Music/Theme.umx", "HPX/System/Game.exe"]
        for c, v in JEU.items():
            assert (tmp_path / "jeu" / "HPX" / c).read_bytes() == v
        assert not (tmp_path / "jeu.import").exists()
        assert (tmp_path / "cd" / "Maps" / "Entry.unr").read_bytes() == JEU["Maps/Entry.unr"], "source intacte"

    def test_telechargement_faux_refuse_et_rien_ne_reste(self, tmp_path):
        inv, plan = self._plan(tmp_path)
        with inv, pytest.raises(ImportRefuse):
            poser(plan, tmp_path / "jeu", lambda f, chemin: chemin.write_bytes(b"corrompu"))
        assert not (tmp_path / "jeu").exists() and not (tmp_path / "jeu.import").exists()

    def test_fichier_en_trop_refuse(self, tmp_path):
        inv, plan = self._plan(tmp_path)

        def telecharger(f: FichierCible, chemin: Path) -> None:
            chemin.write_bytes(JEU[f.chemin.removeprefix("HPX/")])
            (chemin.parent / "crack.dll").write_bytes(b"?")
        with inv, pytest.raises(ImportRefuse, match="en trop"):
            poser(plan, tmp_path / "jeu", telecharger)

    @staticmethod
    def _telecharger(f: FichierCible, chemin: Path) -> None:
        chemin.write_bytes(JEU[f.chemin.removeprefix("HPX/")])

    def test_une_extraction_du_launcher_est_liee_pas_recopiee(self, tmp_path):
        source = tmp_path / "copie.extrait" / "Maps" / "Entry.unr"
        source.parent.mkdir(parents=True)
        source.write_bytes(JEU["Maps/Entry.unr"])
        with Inventaire(tmp_path / "copie.extrait", a_nous=True) as inv:
            poser(planifier(charger_cible(table_du_jeu(JEU), "v1"), inv), tmp_path / "jeu", self._telecharger)
        assert (tmp_path / "jeu" / "HPX" / "Maps" / "Entry.unr").samefile(source)

    def test_le_dossier_du_joueur_est_recopie_jamais_lie(self, tmp_path):
        inv, plan = self._plan(tmp_path)
        with inv:
            poser(plan, tmp_path / "jeu", self._telecharger)
        assert not (tmp_path / "jeu" / "HPX" / "Maps" / "Entry.unr").samefile(tmp_path / "cd" / "Maps" / "Entry.unr")

    def test_un_disque_sans_liens_durs_recopie(self, tmp_path, monkeypatch):
        """FAT32, exFAT ou un autre volume : le lien dur est refusé, le fichier est recopié, à l'octet."""
        source = tmp_path / "copie.extrait" / "Maps" / "Entry.unr"
        source.parent.mkdir(parents=True)
        source.write_bytes(JEU["Maps/Entry.unr"])

        def refuse(self: Path, cible: Path) -> None:
            raise OSError(1, "Incorrect function")       # ce que Windows répond sur un volume FAT
        monkeypatch.setattr(Path, "hardlink_to", refuse)
        with Inventaire(tmp_path / "copie.extrait", a_nous=True) as inv:
            poser(planifier(charger_cible(table_du_jeu(JEU), "v1"), inv), tmp_path / "jeu", self._telecharger)
        pose = tmp_path / "jeu" / "HPX" / "Maps" / "Entry.unr"
        assert pose.read_bytes() == JEU["Maps/Entry.unr"] and not pose.samefile(source)

    def test_un_fichier_du_cache_n_est_lie_qu_une_fois(self, tmp_path):
        source = tmp_path / "a"
        source.write_bytes(b"x")
        deja: set[Path] = set()
        assert lier(source, tmp_path / "b", deja)
        assert not lier(source, tmp_path / "c", deja), "deux fichiers du jeu liés changeraient ensemble"
        assert not (tmp_path / "c").exists()

    def test_ne_remplace_jamais_un_jeu_present(self, tmp_path):
        inv, plan = self._plan(tmp_path)
        (tmp_path / "jeu").mkdir()
        with inv, pytest.raises(ImportRefuse):
            poser(plan, tmp_path / "jeu", lambda f, chemin: None)

    def test_annuler_pendant_la_pose_ne_laisse_rien(self, tmp_path):
        inv, plan = self._plan(tmp_path)
        with inv, pytest.raises(ImportAnnule):
            poser(plan, tmp_path / "jeu", self._telecharger, annule=lambda: True)
        assert not (tmp_path / "jeu").exists() and not (tmp_path / "jeu.import").exists()

    def test_un_disque_plein_ne_laisse_rien(self, tmp_path):
        inv, plan = self._plan(tmp_path)

        def plein(f: FichierCible, chemin: Path) -> None:
            raise OSError(28, "No space left on device")
        with inv, pytest.raises(OSError):
            poser(plan, tmp_path / "jeu", plein)
        assert not (tmp_path / "jeu").exists() and not (tmp_path / "jeu.import").exists()


DISQUES = Path(r"E:\h")
TABLES = Path(r"C:\Users\User\Tools\accio_fix_atelier\notes\doc\import")
HP2_ISO = DISQUES / "hp2 iso" / "Harry-Potter-and-the-Chamber-of-Secrets_Win_EN-FR-ES_US-version" / \
    "Harry-Potter-and-the-Chamber-of-Secrets_Win_EN-FR-ES_US-version" / \
    "Harry Potter and the Chamber of Secrets (USA) (En,Fr,Es) (Rerelease).iso"


@pytest.mark.skipif(not (HP2_ISO.is_file() and (TABLES / "hp2_empreintes.json").is_file()),
                    reason="disque de HP2 et table de l'atelier absents (poste de Ludo seulement)")
def test_disque_reel_hp2():
    """VU le 2026-11-19 : cabinets InstallShield lus dans l'image, 597 des 634 fichiers de hp2-v1.6 viennent du disque."""
    table = json.loads((TABLES / "hp2_empreintes.json").read_text(encoding="utf-8"))
    with Inventaire(HP2_ISO) as inv:
        plan = planifier(charger_cible(table, "hp2-v1.6"), inv)
        assert reconnaitre(table, inv) == (True, "hp2_us_2003")
        assert inv.illisibles == []
    assert len(plan.du_joueur) >= 590


def _exe_d_origine(somme: int = 0) -> bytes:
    """Un exe 32 bits minimal sans le drapeau 4 Go, avec la somme de contrôle donnée (0 : celle de HP.exe, hppoa.exe)."""
    d = bytearray(4096)
    d[:2] = b"MZ"
    struct.pack_into("<I", d, 0x3C, 0x80)
    d[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<H", d, 0x84, 0x14C)
    struct.pack_into("<H", d, 0x80 + 22, 0x010F)
    struct.pack_into("<I", d, 0x80 + 24 + 64, somme)
    for i in range(0x200, len(d), 7):
        d[i] = i & 0xFF
    return bytes(d)


class TestDossierInstalleParAccio:
    """Un dossier gardé d'une installation Accio : le launcher a posé le drapeau 4 Go sur l'exe (`memoire_4go`, à
    chaque lancement). L'exe d'avant le drapeau est reconnu, repris et posé à l'octet (atelier IMPORT_1.6 § 11)."""

    @pytest.mark.parametrize("somme", ["zero", "juste", "perimee"])
    def test_l_exe_du_joueur_est_repris_sans_le_drapeau(self, tmp_path, somme):
        from src.core import memoire_4go
        origine = _exe_d_origine()
        if somme == "juste":   # un exe dont l'éditeur avait posé la bonne somme
            origine = _exe_d_origine(memoire_4go.somme_de_controle(origine, 0x80 + 24 + 64))
        elif somme == "perimee":   # hp7.exe de hp7-v1.4 : ni zéro ni la bonne ; la table la donne
            origine = _exe_d_origine(0x0030D5BF)
        jeu = {**JEU, "System/Game.exe": origine}
        source = tmp_path / "sauvegarde" / "HPX"
        for c, v in jeu.items():
            (source / c).parent.mkdir(parents=True, exist_ok=True)
            (source / c).write_bytes(v)
        assert memoire_4go.poser(source / "System" / "Game.exe")
        assert (source / "System" / "Game.exe").read_bytes() != origine
        table = table_du_jeu(jeu)
        if somme == "perimee":
            exe, = (f for f in table["archives"]["v1"]["fichiers"] if f["chemin"].endswith(".exe"))
            exe["somme_pe"] = 0x0030D5BF
        with Inventaire(source) as inv:
            plan = planifier(charger_cible(table, "v1"), inv)
            assert plan.a_telecharger == ()
            poser(plan, tmp_path / "jeu", lambda f, chemin: pytest.fail(f"{f.chemin} téléchargé"))
        assert (tmp_path / "jeu" / "HPX" / "System" / "Game.exe").read_bytes() == origine
        assert memoire_4go.a_le_drapeau(source / "System" / "Game.exe") is True   # la source n'est pas touchée

    def test_un_exe_sans_drapeau_n_ajoute_rien(self, tmp_path):
        source = tmp_path / "HPX"
        source.mkdir()
        (source / "Game.exe").write_bytes(_exe_d_origine())
        with Inventaire(source) as inv:
            assert len(inv.pieces) == 1
