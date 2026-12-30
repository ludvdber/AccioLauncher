"""Ce que promettent les LECTEURS d'entrées non fiables, écrit comme des assertions.

Complète `fuzz/invariants.py` (catalogue, registre, archives) pour les entrées
qu'il ne couvrait pas : les INI des jeux, les sauvegardes lues par le Folio,
le compteur de morts, les paquets de sauvegarde partagés, la réponse de mise à
jour de GitHub, les fichiers de langue du joueur.

Règle commune : une entrée tordue est REFUSÉE (None, valeur vide, constante de
refus documentée) ; elle ne fait jamais lever une exception que l'appelant ne
rattrape pas. Chaque fonction lève `AssertionError` (ou laisse passer
l'exception) quand ce contrat est rompu.

Aucune dépendance à Atheris : les cibles `tests/fuzz/fuzz_*.py` l'appellent avec
des millions d'entrées, `tests/test_fuzz_entrees.py` avec les entrées minimales
gardées (audit du 2026-11-18, docs/claude/AUDIT_MUTATIONS_FUZZ_2026-11.md).
"""

import json
import re
import tempfile
from functools import cache
from pathlib import Path

from src.core import (compteur_morts, folio, folio_hp2, folio_hp3, folio_hp4, folio_hp5,
                      folio_hp6, folio_hp7, i18n, lecture_ini, nouveautes, partage_sauvegardes,
                      pre_launch, reglages_conserves, reglages_correctif, updater, version_utils)
from src.core.config import Config
from src.core.game_data import GameData, IniPatch, _parse_catalog
from src.core.import_copie import ImportRefuse, Inventaire

RACINE = Path(__file__).resolve().parents[2]

# Caractères que `str.splitlines` prend pour des fins de ligne. Le moteur des
# jeux, lui, ne coupe que sur \r et \n.
FINS_DE_LIGNE = "\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029"

# La forme des clés d'INI que porte le catalogue (« Reconfig », « GameRenderDevice »).
_CLE_PLAUSIBLE = re.compile(r"[A-Za-z0-9_.]+")


@cache
def jeux() -> tuple[GameData, ...]:
    brut = json.loads((RACINE / "src" / "data" / "games.json").read_text(encoding="utf-8"))
    return tuple(_parse_catalog(brut).games)


@cache
def _dossier() -> Path:
    return Path(tempfile.mkdtemp(prefix="accio_fuzz_"))


# ─── Sauvegardes du Folio et compteur de morts ───

LECTEURS_SAUVEGARDE = (folio.lire_harry_hp1, folio.lire_bloc_hp1, folio_hp2.lire, folio_hp3.lire,
                       folio_hp4.lire, folio_hp5.lire, folio_hp6.lire, folio_hp7.lire)


def sauvegarde(contenu: bytes) -> None:
    """Une sauvegarde abîmée ou étrangère : le Folio n'affiche rien, il ne plante pas."""
    for lire in LECTEURS_SAUVEGARDE:
        lire(contenu)


def compteur(texte: str) -> None:
    """`accio_morts.tsv` : une ligne mal formée ne compte pas ; les comptes restent cohérents."""
    r = compteur_morts.analyser(texte)
    assert min(r.morts, r.chutes_balai, r.fins_une_vie) >= 0
    assert sum(n for _c, n in r.par_carte) <= r.morts
    assert all(n > 0 and c for c, n in r.par_carte)


# ─── Paquet de sauvegarde partagé (fichier reçu d'un autre joueur) ───

def paquet(contenu: bytes) -> None:
    """`partage_sauvegardes.lire` rend un Paquet ou une raison de refus, jamais une exception :
    son appelant (`copies_dialog._importer`) ne rattrape rien."""
    dossier = _dossier()
    for nom in ("partage.zip", "Save1.usa", "HPHBP0"):
        source = dossier / nom
        source.write_bytes(contenu)
        for jeu in jeux():
            if jeu.sauvegardes is None:
                continue
            resultat = partage_sauvegardes.lire(source, jeu.sauvegardes)
            assert isinstance(resultat, (partage_sauvegardes.Paquet, str)), resultat


# ─── Copie d'un jeu apportée à l'import (image de disque, cabinet, zip) ───

def copie(contenu: bytes) -> None:
    """Dans un dossier, un contenant illisible se signale et le reste se lit ; une image donnée seule est lue ou
    refusée par `ImportRefuse`. Rien d'autre ne sort de l'inventaire."""
    dossier = _dossier() / "copie"
    dossier.mkdir(exist_ok=True)
    (dossier / "temoin.txt").write_bytes(b"temoin")
    for nom in ("disque.iso", "data1.hdr", "data1.cab", "sons.zip"):
        (dossier / nom).write_bytes(contenu)
    with Inventaire(dossier) as inventaire:
        assert any(p.origine == "temoin.txt" for p in inventaire.pieces)
    try:
        Inventaire(dossier / "disque.iso").fermer()
    except ImportRefuse:
        pass


# ─── Fichiers de langue déposés par le joueur ───

def pack_de_langue(contenu: bytes) -> None:
    """`_Launcher/i18n/<code>.json` : illisible ou aberrant → ignoré, jamais un plantage au démarrage."""
    chemin = _dossier() / "xx.json"
    chemin.write_bytes(contenu)
    chaines, meta = i18n._read_pack(chemin)
    assert all(isinstance(k, str) and isinstance(v, str) for k, v in chaines.items())
    assert isinstance(meta, dict)


# ─── Réponse de GitHub pour la mise à jour ───

def reponse_github(brut: object) -> None:
    """Ce que l'API rend est lu par des fonctions qui ne doivent proposer qu'un asset
    de LA plateforme, avec une empreinte au bon format, et ne jamais lever."""
    releases = brut if isinstance(brut, list) else [brut]
    releases = [r for r in releases if isinstance(r, dict)]
    empreintes = updater.extract_asset_digests(releases)
    for nom, empreinte in empreintes.items():
        assert isinstance(nom, str)
        assert len(empreinte) == 64 and all(c in "0123456789abcdef" for c in empreinte), empreinte
    for jeu, n in updater.compter_les_paquets(releases, {"hp1": "ambre"}).items():
        assert jeu == "hp1" and n >= 0
    for r in releases:
        assets = r.get("assets")
        if not isinstance(assets, list):
            continue
        for plateforme, suffixe in (("win32", ".exe"), ("linux", ".AppImage")):
            choisi = updater.asset_de_la_plateforme(assets, plateforme)
            if choisi is not None:
                nom = choisi.get("name") if isinstance(choisi, dict) else None
                assert isinstance(nom, str) and nom.endswith(suffixe), (plateforme, choisi)


def nouveautes_en_ligne(brut: object) -> None:
    """Le `nouveautes.json` d'une version proposée : illisible → None ; lisible → une une qui a toujours un titre."""
    versions_lues = [brut] if isinstance(brut, dict) else brut
    texte = json.dumps({"versions": versions_lues})
    for entree in versions_lues if isinstance(versions_lues, list) else []:
        version = entree.get("version") if isinstance(entree, dict) else None
        contenu = nouveautes.lire(texte, version, "fr") if isinstance(version, str) else None
        if contenu is not None:
            une = nouveautes.la_une(contenu)
            assert une.titre and len(une.breves) <= 4


def versions(a: str, b: str) -> None:
    """Comparaison de versions : >0, <0 ou 0 (docstring), antisymétrique, jamais d'exception."""
    ab, ba = version_utils.compare_versions(a, b), version_utils.compare_versions(b, a)
    assert (ab > 0) == (ba < 0) and (ab == 0) == (ba == 0), (a, b, ab, ba)
    assert version_utils.compare_versions(a, a) == 0
    assert isinstance(version_utils.update_disponible(a, b), bool)


# ─── INI des jeux ───

def lignes_aller_retour(contenu: bytes) -> None:
    """`lecture_ini` puis réécriture sans changement : le fichier revient à l'octet."""
    chemin = _dossier() / "aller_retour.ini"
    chemin.write_bytes(contenu)
    lecture_ini.oublier(chemin)
    lignes, fin = lecture_ini.lire_lignes(chemin)
    assert fin.join(lignes).encode("utf-8", errors="surrogateescape") == contenu


def patch_ini(contenu: bytes, section: str, cle: str, valeur: str) -> None:
    """Le patch d'INI du lancement (`pre_launch.ecrire_cle_ini`) : ne lève jamais ; ce qu'il
    dit avoir écrit se relit (`lire_cle_ini`) ; réécrire la même valeur ne change rien."""
    if not section or "]" in section or any(c in FINS_DE_LIGNE for c in section) or not _CLE_PLAUSIBLE.fullmatch(cle):
        return   # le catalogue déclare des clés comme « Reconfig » (voir B6 : il ne le vérifie pas)
    jeu = jeux()[0]
    config = Config()
    config.install_path = _dossier()
    ini = config.install_path / "HP1" / "System" / "Fuzz.ini"
    ini.parent.mkdir(parents=True, exist_ok=True)
    ini.write_bytes(contenu)
    patch = IniPatch(file=str(ini), section=section, key=cle, value=valeur)
    if not pre_launch.ecrire_cle_ini(patch, jeu, config):
        return
    relu = pre_launch.lire_cle_ini(patch, jeu, config)
    assert relu == valeur.strip(), (relu, valeur)
    avant = ini.read_bytes()
    assert pre_launch.ecrire_cle_ini(patch, jeu, config)
    assert ini.read_bytes() == avant, "réécrire la même valeur a changé le fichier"


def reglage_correctif(texte: str, section: str, cle: str, valeur: str) -> None:
    """`reglages_correctif` en mémoire : ce que `_poser` a posé, `_valeur` le relit."""
    if not section.strip() or not cle.strip() or any(c in FINS_DE_LIGNE + "]" for c in section):
        return
    if any(c in FINS_DE_LIGNE + "=;/" for c in cle) or cle != cle.strip() or cle.startswith("["):
        return
    if any(c in FINS_DE_LIGNE + ";/" for c in valeur):
        return
    lignes = texte.split("\n")
    if not reglages_correctif._poser(lignes, section, cle, valeur):
        return
    assert reglages_correctif._valeur(lignes, section, cle) == valeur.strip(), (lignes, section, cle, valeur)


def fusion(neuf: str, ancien: str, livre: str) -> None:
    """`reglages_conserves.fusionner` : la mise en page du neuf est gardée ligne pour ligne,
    et fusionner un fichier avec lui-même ne change rien quand ses clés sont uniques."""
    texte, changees = reglages_conserves.fusionner(neuf, ancien, livre)
    fin = "\r\n" if "\r\n" in neuf else "\n"
    assert len(texte.split(fin)) == len(neuf.split(fin))
    assert 0 <= changees <= len(neuf.split(fin))
    cles = list(reglages_conserves.valeurs(neuf).keys())
    if _cles_uniques(neuf):
        assert reglages_conserves.fusionner(neuf, neuf) == (neuf, 0), cles


def _cles_uniques(texte: str) -> bool:
    vues: set[tuple[str, str]] = set()
    section = ""
    for ligne in texte.splitlines():
        m = reglages_conserves._SECTION.match(ligne)
        if m:
            section = m.group(1).strip().lower()
            continue
        m = reglages_conserves._CLE.match(ligne)
        if m:
            cle = (section, m.group(1).lower())
            if cle in vues:
                return False
            vues.add(cle)
    return True
