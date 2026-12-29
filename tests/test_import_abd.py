"""Import 1.6 : le paquet de différences `.abd` (`import_abd`) et sa place dans l'import (`import_paquets`, `import_fil`).

Les contrôles sont ceux de `notes/doc/import/PAQUET_ABD.md` de l'atelier : un paquet juste refait la cible à l'octet ;
tout paquet faux est refusé et la sortie effacée.
"""

import json
import lzma
import struct
from pathlib import Path

import pytest

from src.core import import_preparation as ip
from src.core.import_abd import lire_entete, reconstruire
from src.core.import_copie import ImportAnnule, ImportRefuse
from src.core.import_fil import ImportCopie
from src.core.import_paquets import ABD, Paquet, charger_paquets, utilisables
from tests.test_import_copie import sha
from tests.test_import_fil import (
    ADRESSE,
    DISQUE,
    JEU,
    TAG,
    FauxTelechargeur,
    _analyser,
    _extraire,
    _image,
    _jeu,
    _table,
)

SOURCE = bytes(range(256)) * 20                       # le .big du disque du joueur
NEUF = b"ce que le disque n'a pas" * 10
CIBLE = SOURCE[:1000] + NEUF + SOURCE[1000:]          # notre .big
OPS = [["c", 0, 0, 1000], ["l", len(NEUF)], ["c", 0, 1000, len(SOURCE) - 1000]]


def faire_abd(sources: list[bytes] | None = None, cible: bytes = CIBLE, ops: list | None = None,
              litteral: bytes = NEUF, apres: bytes = b"", **change: object) -> bytes:
    sources = [SOURCE] if sources is None else sources
    entete = {"version": 1,
              "sources": [{"nom": f"s{i}.big", "taille": len(s), "sha256": sha(s)} for i, s in enumerate(sources)],
              "cible": {"nom": "data.big", "taille": len(cible), "sha256": sha(cible)},
              "ops": OPS if ops is None else ops} | change
    texte = json.dumps(entete).encode()
    return b"ABD1" + struct.pack("<I", len(texte)) + texte + lzma.compress(litteral, format=lzma.FORMAT_XZ) + apres


def _poser(tmp_path: Path, paquet: bytes, source: bytes = SOURCE) -> tuple[Path, Path, Path]:
    abd, src, sortie = tmp_path / "p.abd", tmp_path / "source.big", tmp_path / "sortie" / "data.big"
    abd.write_bytes(paquet)
    src.write_bytes(source)
    return abd, src, sortie


class TestLecteur:
    def test_un_paquet_juste_refait_la_cible_a_l_octet(self, tmp_path):
        abd, src, sortie = _poser(tmp_path, faire_abd())
        vus: list[tuple[int, int]] = []
        assert reconstruire(abd, sortie, [src], lambda f, t: vus.append((f, t))) == sha(CIBLE)
        assert sortie.read_bytes() == CIBLE
        assert vus[-1] == (len(CIBLE), len(CIBLE))

    def test_un_flux_litteral_plus_long_que_la_tranche(self, tmp_path, monkeypatch):
        from src.core import import_abd
        monkeypatch.setattr(import_abd, "TRANCHE", 7)
        abd, src, sortie = _poser(tmp_path, faire_abd())
        reconstruire(abd, sortie, [src])
        assert sortie.read_bytes() == CIBLE

    @pytest.mark.parametrize(("paquet", "motif"), [
        (b"PK\x03\x04" + b"\0" * 40, "pas un paquet"),
        (b"ABD1" + struct.pack("<I", 1) + b"{", "longueur"),
        (faire_abd(ops=[["c", 0, 0, 1000], ["l", len(NEUF)], ["c", 0, 1001, len(SOURCE) - 1000]]), "hors de sa source"),
        (faire_abd(ops=[["c", 0, -1, 1000], ["l", len(NEUF)], ["c", 0, 1000, len(SOURCE) - 1000]]), "hors de sa source"),
        (faire_abd(ops=[["c", 1, 0, 1000], ["l", len(NEUF)], ["c", 0, 1000, len(SOURCE) - 1000]]), "hors de sa source"),
        (faire_abd(ops=[["c", 0, 0, 1000], ["l", len(NEUF)], ["c", 0, 1000, len(SOURCE) - 1001]]), "octets écrits"),
        (faire_abd(ops=[["c", 0, 0, True], ["l", len(NEUF)]]), "invalide"),
        (faire_abd(version=2), "en-tête invalide"),
    ])
    def test_un_en_tete_faux_est_refuse_avant_tout(self, tmp_path, paquet, motif):
        abd, src, sortie = _poser(tmp_path, paquet)
        with pytest.raises(ImportRefuse, match=motif):
            reconstruire(abd, sortie, [src])
        assert not sortie.exists()

    def test_une_autre_source_est_refusee_sans_rien_ecrire(self, tmp_path):
        abd, src, sortie = _poser(tmp_path, faire_abd(), source=SOURCE[::-1])
        with pytest.raises(ImportRefuse, match="pas la source attendue"):
            reconstruire(abd, sortie, [src])
        assert not sortie.exists()

    @pytest.mark.parametrize(("paquet", "motif"), [
        (faire_abd(litteral=NEUF[:-1]), "trop court"),
        (faire_abd(litteral=NEUF + b"!"), "ne finit pas"),
        (faire_abd(apres=b"\0"), "ne finit pas"),
        (faire_abd()[:-12], "ne finit pas|trop court|corrompu"),
        (faire_abd(litteral=NEUF.upper()), "pas le nôtre"),
    ])
    def test_un_flux_faux_efface_la_sortie(self, tmp_path, paquet, motif):
        abd, src, sortie = _poser(tmp_path, paquet)
        with pytest.raises(ImportRefuse, match=motif):
            reconstruire(abd, sortie, [src])
        assert not sortie.exists()

    def test_la_sortie_n_est_jamais_une_source(self, tmp_path):
        abd, src, _ = _poser(tmp_path, faire_abd())
        with pytest.raises(ImportRefuse, match="serait une source"):
            reconstruire(abd, src, [src])
        assert src.read_bytes() == SOURCE

    def test_annuler_efface_la_sortie(self, tmp_path):
        abd, src, sortie = _poser(tmp_path, faire_abd())
        appels = iter([False, False, True])
        with pytest.raises(ImportAnnule):
            reconstruire(abd, sortie, [src], annule=lambda: next(appels, True))
        assert not sortie.exists()

    def test_l_en_tete_se_lit_seul(self, tmp_path):
        abd, _, _ = _poser(tmp_path, faire_abd())
        entete = lire_entete(abd)
        assert entete.cible.sha256 == sha(CIBLE) and [s.sha256 for s in entete.sources] == [sha(SOURCE)]


def _decrit(paquet: bytes, sources: list[bytes] | None = None, nom: str = "data-big") -> dict:
    return {"nom": nom, "sorte": ABD, "parts": [{"nom": f"{nom}.abd", "url": f"{ADRESSE}/{nom}.abd", "taille": len(paquet), "sha256": sha(paquet)}],
            "fichiers": [sha(CIBLE)], "sources": [sha(s) for s in (sources or [SOURCE])]}


class TestPaquets:
    def test_la_table_decrit_un_paquet_de_differences(self):
        paquet = faire_abd()
        table = {"archives": {TAG: {"paquets": [_decrit(paquet)]}}}
        p, = charger_paquets(table, TAG)
        assert (p.sorte, p.sources, p.contenu) == (ABD, (sha(SOURCE),), frozenset({sha(CIBLE)}))

    @pytest.mark.parametrize("change", [
        {"sorte": "zip"},
        {"sources": []},
        {"sources": ["z" * 64]},
        {"fichiers": [sha(CIBLE), sha(SOURCE)]},
    ])
    def test_un_paquet_de_differences_mal_decrit_est_refuse(self, change):
        table = {"archives": {TAG: {"paquets": [_decrit(faire_abd()) | change]}}}
        with pytest.raises(ImportRefuse):
            charger_paquets(table, TAG)

    def test_seuls_comptent_ceux_dont_la_copie_porte_les_sources(self):
        a = Paquet("a", ("u",), 1, frozenset(), sorte=ABD, sources=("1" * 64,))
        b = Paquet("b", ("u",), 1, frozenset())
        assert utilisables([a, b], frozenset()) == [b]
        assert utilisables([a, b], frozenset({"1" * 64})) == [a, b]


BIG_DU_DISQUE, NOTRE_BIG = SOURCE, CIBLE


def _table_big() -> dict:
    table = _table({**JEU, "Data/data.big": NOTRE_BIG})
    table["archives"][TAG]["paquets"].append(_decrit(faire_abd()))
    return table


def _fil(tmp_path: Path, disque: dict[str, bytes]) -> ImportCopie:
    prep = ip.preparer(_jeu(), _table_big())
    return ImportCopie(prep, _image(tmp_path, disque), tmp_path / "jeux", tmp_path / "cache" / "import" / "hpx",
                       fabrique=FauxTelechargeur, extraire=_extraire)


@pytest.fixture(autouse=True)
def _faux_reseau():
    FauxTelechargeur.recus, FauxTelechargeur.echec, FauxTelechargeur.bloquer = [], "", False
    FauxTelechargeur.octets = {"data-big": faire_abd()}


class TestFil:
    def test_le_big_du_disque_est_refait_en_le_notre(self, qtbot, tmp_path):
        fil = _fil(tmp_path, {**DISQUE, "Data/data.big": BIG_DU_DISQUE})
        analyse = _analyser(qtbot, fil)
        assert analyse.refus == "" and {p.nom for p in analyse.paquets} == {"complement", "data-big"}
        with qtbot.waitSignal(fil.import_finished, timeout=10_000):
            fil.importer()
        fil.wait(5000)
        assert (tmp_path / "jeux/HPX/Data/data.big").read_bytes() == NOTRE_BIG
        assert not (tmp_path / "cache/import/hpx").exists()

    def test_sans_la_source_le_paquet_ne_sert_pas(self, qtbot, tmp_path):
        fil = _fil(tmp_path, {**DISQUE, "Data/data.big": BIG_DU_DISQUE[::-1]})
        assert _analyser(qtbot, fil).refus == ip.INCOMPLET
        fil.fermer()

    def test_un_paquet_faux_ne_pose_rien(self, qtbot, tmp_path):
        FauxTelechargeur.octets = {"data-big": faire_abd(litteral=NEUF.upper())}
        fil = _fil(tmp_path, {**DISQUE, "Data/data.big": BIG_DU_DISQUE})
        _analyser(qtbot, fil)
        with qtbot.waitSignal(fil.error, timeout=10_000):
            fil.importer()
        fil.wait(5000)
        fil.fermer()
        assert not (tmp_path / "jeux/HPX").exists()
