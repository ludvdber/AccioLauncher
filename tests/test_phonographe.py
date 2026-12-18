"""Le phonographe (`src/core/phonographe.py`) : pistes d'un jeu, flux sorti d'un paquet UE1."""

from src.core import phonographe
from src.core.phonographe import Piste, fichier_lisible, flux_umx, pistes, titre


def _compact(v: int) -> bytes:
    """Index compact UE1, pour fabriquer un paquet (valeurs positives)."""
    octets = bytearray([v & 0x3F])
    v >>= 6
    if v:
        octets[0] |= 0x40
    while v:
        octets.append((v & 0x7F) | (0x80 if v >> 7 else 0))
        v >>= 7
    return bytes(octets)


def _paquet(flux: bytes, fmt: str = "mp2", proprietes_vides: bool = True,
            index_format: bytes | None = None) -> bytes:
    """Un .umx minimal, même disposition que ceux de HP1 (version 75)."""
    noms = ["None", fmt, "Music", "Piste"]
    table = b"".join(_compact(len(n) + 1) + n.encode() + b"\0" + b"\0" * 4 for n in noms)
    objet = (_compact(0 if proprietes_vides else 3) + (index_format or _compact(1)) + b"\0" * 4
             + _compact(len(flux)) + flux)
    debut_noms = 64
    debut_objet = debut_noms + len(table)
    debut_exports = debut_objet + len(objet)
    export = (_compact(2) + _compact(0) + b"\0" * 4 + _compact(3) + b"\0" * 4
              + _compact(len(objet)) + _compact(debut_objet))
    entete = bytearray(64)
    entete[0:4] = (0x9E2A83C1).to_bytes(4, "little")
    entete[4:6] = (75).to_bytes(2, "little")
    entete[12:16] = len(noms).to_bytes(4, "little")
    entete[16:20] = debut_noms.to_bytes(4, "little")
    entete[20:24] = (1).to_bytes(4, "little")
    entete[24:28] = debut_exports.to_bytes(4, "little")
    return bytes(entete) + table + objet + export


class TestFluxUmx:
    def test_le_flux_et_son_format_sortent_intacts(self):
        flux = bytes(range(256)) * 600          # plus long qu'un index compact d'un octet
        assert flux_umx(_paquet(flux)) == ("mp2", flux)

    def test_un_fichier_qui_n_est_pas_un_paquet(self):
        assert flux_umx(b"OggS" + b"\0" * 100) is None

    def test_un_paquet_tronque_ne_leve_pas(self):
        assert flux_umx(_paquet(b"x" * 5000)[:200]) is None

    def test_un_objet_avec_proprietes_est_saute(self):
        assert flux_umx(_paquet(b"abc", proprietes_vides=False)) is None

    def test_un_index_negatif_ne_relit_pas_la_fin_des_noms(self):
        """Audit du 2026-11-16 : l'index compact est signé ; -1 (0x81) donnait
        le DERNIER nom du paquet pour format."""
        assert flux_umx(_paquet(b"abc", index_format=b"\x81")) is None


class TestPistes:
    def test_hp2_lit_ses_ogg_quelle_que_soit_la_casse_du_dossier(self, tmp_path):
        (tmp_path / "music").mkdir()
        (tmp_path / "music" / "Adv4Greenhouse_Music_edit.ogg").write_bytes(b"OggS")
        (tmp_path / "music" / "notes.txt").write_text("x")
        trouvees = pistes("hp2", tmp_path)
        assert [p.titre for p in trouvees] == ["Adv4Greenhouse"]
        assert not trouvees[0].empaquetee

    def test_un_jeu_sans_source_ou_pas_installe(self, tmp_path):
        assert pistes("hp6", tmp_path) == []
        assert pistes("hp1", None) == []
        assert pistes("hp1", tmp_path) == []

class TestTitre:
    def test_les_suffixes_de_travail_partent(self):
        assert titre("Common_Room") == "Common Room"
        assert titre("Fluffy_Flute_2_v4") == "Fluffy Flute 2 v4"
        assert titre("Cue29_withloop") == "Cue29"

    def test_un_nom_fait_seulement_d_un_suffixe_reste(self):
        assert titre("edit") == "edit"


class TestFichierLisible:
    def test_hp1_extrait_une_fois_puis_resert(self, tmp_path):
        source = tmp_path / "HP1" / "Music" / "Common_Room.umx"
        source.parent.mkdir(parents=True)
        source.write_bytes(_paquet(b"\xff\xf5" + b"m" * 3000))
        piste = pistes("hp1", tmp_path / "HP1")[0]
        assert piste.empaquetee
        cache = tmp_path / "cache"
        sortie = fichier_lisible(piste, cache)
        assert sortie == cache / "phonographe" / "hp1" / "Common_Room.mp2"
        assert sortie.read_bytes() == b"\xff\xf5" + b"m" * 3000
        source.unlink()                          # la copie extraite suffit ensuite
        assert fichier_lisible(piste, cache) == sortie
        assert not list((cache / "phonographe" / "hp1").glob("*.accio-tmp"))

    def test_un_format_que_le_lecteur_ne_sait_pas_ouvrir(self, tmp_path):
        source = tmp_path / "x.umx"
        source.write_bytes(_paquet(b"IMPM" * 10, fmt="it"))
        assert fichier_lisible(Piste("hp1", "x", source, True), tmp_path / "cache") is None

    def test_un_ogg_se_lit_tel_quel(self, tmp_path):
        source = tmp_path / "a.ogg"
        source.write_bytes(b"OggS")
        assert fichier_lisible(Piste("hp2", "a", source, False), tmp_path) == source


class TestConversionHp5Hp6:
    """HP5 et HP6 : le flux sort de `music.big` puis passe en WAV ; les WAV
    sont plafonnés, l'écouté en dernier n'est jamais retiré."""

    def test_extrait_converti_et_marque_ecoute(self, tmp_path, monkeypatch):
        from src.core import vgmstream
        archive = tmp_path / "music.big"
        archive.write_bytes(b"\0" * 64 + b"SCHl" + b"\x55" * 60)

        def convertir(src, cible):
            cible.write_bytes(b"RIFF" + src.read_bytes())
            return cible
        monkeypatch.setattr(vgmstream, "convertir", convertir)
        piste = Piste("hp5", "hog-1", archive, True, "hog_music_stream-1", 64, 64)
        wav = fichier_lisible(piste, tmp_path / "cache")
        assert wav is not None and wav.suffix == ".wav" and wav.read_bytes()[:8] == b"RIFFSCHl"

    def test_sans_vgmstream_rien_ne_s_affiche_pour_hp5(self, tmp_path, monkeypatch):
        from src.core import vgmstream
        monkeypatch.setattr(vgmstream, "disponible", lambda: False)
        (tmp_path / "music.big").write_bytes(b"BIGF")
        assert pistes("hp5", tmp_path) == []

    def test_conversion_ratee(self, tmp_path, monkeypatch):
        from src.core import vgmstream
        archive = tmp_path / "music.big"
        archive.write_bytes(b"\0" * 128)
        monkeypatch.setattr(vgmstream, "convertir", lambda src, cible: None)
        assert fichier_lisible(Piste("hp6", "x", archive, True, "x-1", 0, 128), tmp_path / "c") is None

    def test_elaguer_retire_les_plus_anciens_au_dela_du_plafond(self, tmp_path, monkeypatch):
        import os
        monkeypatch.setattr(phonographe, "_PLAFOND_WAV", 250)
        fichiers = []
        for i in range(5):
            f = tmp_path / f"{i}.wav"
            f.write_bytes(b"\0" * 100)
            os.utime(f, (1_000_000 + i, 1_000_000 + i))
            fichiers.append(f)
        phonographe._elaguer(tmp_path, fichiers[0])
        restants = sorted(p.name for p in tmp_path.glob("*.wav"))
        assert restants == ["0.wav", "3.wav", "4.wav"], "les deux plus récents, plus celui qu'on écoute"


class TestExporter:
    def test_meme_nom_autre_contenu_jamais_ecrase(self, tmp_path):
        source = tmp_path / "a.ogg"
        source.write_bytes(b"version longue")
        dossier = tmp_path / "Musique"
        dossier.mkdir()
        (dossier / "Titre.ogg").write_bytes(b"autre")
        cible = phonographe.exporter(source, "Titre", dossier)
        assert cible == dossier / "Titre (2).ogg" and cible.read_bytes() == b"version longue"
        assert (dossier / "Titre.ogg").read_bytes() == b"autre"
        assert phonographe.exporter(source, "Titre", dossier) == cible, "déjà là : pas de doublon"

    def test_source_disparue(self, tmp_path):
        assert phonographe.exporter(tmp_path / "absente.ogg", "Titre", tmp_path / "M") is None
        assert not list((tmp_path / "M").glob("*.accio-tmp")) if (tmp_path / "M").exists() else True


class TestQuidditch:
    """Quidditch : des `.mus` à nu dans `Audio/Music/`, un flux SCHl dès le premier octet (2026-12-18)."""

    @staticmethod
    def _bloc(etiquette: bytes, donnees: bytes) -> bytes:
        return etiquette + (8 + len(donnees)).to_bytes(4, "little") + donnees

    def _flux(self, octets: int) -> bytes:
        return (self._bloc(b"SCHl", b"PT\0\0") + self._bloc(b"SCDl", b"\x55" * octets) + self._bloc(b"SCEl", b""))

    def test_les_morceaux_longs_seulement_et_leurs_cles(self, tmp_path):
        dossier = tmp_path / "Audio" / "Music"
        dossier.mkdir(parents=True)
        long = phonographe.SEUIL_MORCEAU
        (dossier / "QWCINT.mus").write_bytes(self._flux(long) + self._flux(64) + self._flux(long))
        (dossier / "chal.mus").write_bytes(self._flux(long))
        (dossier / "Intl.ccd").write_bytes(b"FKNL")
        trouvees = pistes("qwc", tmp_path)
        assert [p.cle for p in trouvees] == ["chal-1", "qwcint-1", "qwcint-2"]
        assert all(p.empaquetee and p.taille > long for p in trouvees)
        assert trouvees[0].debut == 0

    def test_lu_sans_vgmstream(self, tmp_path, monkeypatch):
        dossier = tmp_path / "jeu" / "audio" / "music"
        dossier.mkdir(parents=True)
        (dossier / "qwcfe.mus").write_bytes(self._flux(phonographe.SEUIL_MORCEAU))
        monkeypatch.setattr(phonographe.vgmstream, "disponible", lambda: False)
        piste = pistes("qwc", tmp_path / "jeu")[0]
        lu = fichier_lisible(piste, tmp_path / "cache")
        assert lu is not None and lu.suffix == ".asf" and lu.read_bytes()[:4] == b"SCHl"

    def test_sans_dossier_de_musique(self, tmp_path):
        assert pistes("qwc", tmp_path) == []
