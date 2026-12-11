"""Import « Apportez votre copie » (1.6) : de la fiche d'un jeu à ce que l'import fera, avant de rien poser.

Le moteur est dans `import_copie` (inventaire, plan, pose vérifiée à l'octet) et `import_paquets` (quoi télécharger) ;
ce module les relie à un jeu du catalogue :

- `table_du_jeu` : la table d'empreintes du jeu (schéma 1 de l'atelier, `notes/IMPORT_1.6.md` § 6), lue dans
  `data/import/<jeu>_empreintes.json`. **Sans table, pas d'import** : la fiche ne propose rien.
- `preparer` : la version cible est celle que la fiche installerait (`current_download`), son identifiant d'archive
  est le nom de sa release (`hp7-v1.3`) ; les chemins de la cible perdent le dossier du jeu (`HP7/…`), posé tel quel
  sous `install_path`.
- `analyser` : reconnaître (le jeu par `commun`, l'édition par `signature`), trouver le programme, planifier ;
  `avec_langues` refait le choix des paquets quand le joueur coche une langue.

**Le programme du jeu vient du joueur** (Ludo, 2026-12-03) : l'exe de sa copie, posé tel quel, que la table le
connaisse ou non. Aucun paquet ne le porte, `preparer` le refuse. Un exe protégé connu (SafeDisc, SecuROM) ne démarre
pas sur Windows 10 et 11 : l'import le dit au lieu de poser un jeu mort.

**Pas de pourcentage** (I8, 2026-11-26) : l'import est refusé quand il manque un fichier qu'aucun paquet ne porte (les
cartes, les musiques : l'essentiel du jeu ne se télécharge pas).
"""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from typing import Any

from src.core import json_garde
from src.core.config import IMPORT_DIR
from src.core.game_data import GameData, dossier_de
from src.core.import_copie import (
    FichierCible,
    ImportRefuse,
    Inventaire,
    Piece,
    Plan,
    charger_cible,
    planifier,
    reconnaitre,
)
from src.core.import_paquets import Paquet, charger_paquets, choisir

# Les raisons d'un refus ; la phrase est dans l'interface.
AUTRE_JEU = "autre_jeu"
PROGRAMME_PROTEGE = "programme_protege"      # l'exe du disque, qui ne démarre plus sur Windows 10 et 11
INCOMPLET = "incomplet"                      # l'exe, ou des fichiers qu'aucun paquet ne porte, manquent


def chemin_table(game_id: str) -> Path:
    return IMPORT_DIR / f"{game_id}_empreintes.json"


def table_du_jeu(game_id: str) -> dict[str, Any] | None:
    """La table d'empreintes du jeu, lue une fois tant qu'elle ne change pas (`json_garde`) ; None sans table."""
    chemin = chemin_table(game_id)
    if not chemin.is_file():
        return None
    try:
        donnees = json_garde.lire(chemin)
    except (OSError, ValueError):
        return None
    return donnees if isinstance(donnees, dict) else None


def _version_cible(game: GameData) -> tuple[str, str] | None:
    """(identifiant de l'archive = nom de la release, adresse de la release) de ce que la fiche installerait."""
    dl = game.current_download
    if dl is None:
        return None
    url = dl.download_url or (dl.download_parts[0] if dl.download_parts else "")
    adresse = url.rsplit("/", 1)[0]
    if not url.startswith("https://") or "/" not in adresse:
        return None
    return adresse.rsplit("/", 1)[1], adresse


def disponible(game: GameData) -> bool:
    """La fiche propose l'import : une table, qui décrit l'archive que la fiche installerait."""
    table = table_du_jeu(game.id)
    cible = _version_cible(game)
    archives = table.get("archives") if table is not None else None
    return cible is not None and isinstance(archives, dict) and cible[0] in archives


@dataclass(frozen=True)
class Preparation:
    jeu: str
    version: str                     # identifiant de l'archive cible (`hp7-v1.3`)
    dossier_jeu: str                 # le dossier du jeu sous `install_path` (`HP7`)
    programme: str                   # le chemin de l'exe, relatif au dossier du jeu
    cible: tuple[FichierCible, ...]  # chemins RELATIFS au dossier du jeu, sans le programme
    paquets: tuple[Paquet, ...]
    officiels: frozenset[str]        # les SHA-256 des exe de disques qui démarrent, pris d'abord
    proteges: frozenset[str]         # ceux des disques protégés
    table: dict[str, Any]

    def titre_edition(self, edition: str | None) -> str:
        if edition is None:
            return ""
        fiche = self.table.get("editions", {}).get(edition, {})
        return str(fiche.get("titre") or edition) if isinstance(fiche, dict) else edition


def preparer(game: GameData, table: dict[str, Any]) -> Preparation:
    """ImportRefuse si la table ne décrit pas l'archive cible, si un fichier sort du dossier du jeu, si le programme
    n'y est pas une fois et une seule, ou si un paquet porte un programme."""
    trouve = _version_cible(game)
    if trouve is None:
        raise ImportRefuse(f"{game.id} : pas d'archive publiée à importer")
    version, adresse = trouve
    dossier = dossier_de(game.executable)
    prefixe = dossier.lower() + "/"
    nom_exe = PurePosixPath(game.executable.replace("\\", "/")).name.lower()
    cible: list[FichierCible] = []
    programmes: list[FichierCible] = []
    for f in charger_cible(table, version):
        chemin = PurePosixPath(f.chemin).as_posix()
        if not chemin.lower().startswith(prefixe):
            raise ImportRefuse(f"{f.chemin} : hors du dossier {dossier} du jeu")
        relatif = replace(f, chemin=chemin[len(prefixe):])
        (programmes if PurePosixPath(chemin).name.lower() == nom_exe else cible).append(relatif)
    if len(programmes) != 1:
        raise ImportRefuse(f"{game.id} : {len(programmes)} fichier(s) {nom_exe} dans la table")
    connus = table.get("programmes", {})
    officiels = frozenset(str(s) for s in connus.get("officiels", []))
    proteges = frozenset(str(s) for s in connus.get("proteges", []))
    paquets = tuple(charger_paquets(table, version, adresse))
    for p in paquets:
        if p.contenu & (officiels | proteges | {programmes[0].sha256}):
            raise ImportRefuse(f"paquet {p.nom!r} : il porte le programme du jeu, qui vient du joueur")
    return Preparation(game.id, version, dossier, programmes[0].chemin, tuple(cible), paquets, officiels, proteges,
                       table)


@dataclass(frozen=True)
class Langue:
    """Une langue que les paquets proposent : déjà entière chez le joueur, ou à télécharger si elle est cochée."""

    code: str
    taille: int
    du_joueur: bool


@dataclass(frozen=True)
class Analyse:
    edition: str | None
    plan: Plan                        # tout ce que l'import posera, programme compris
    paquets: tuple[Paquet, ...]       # à télécharger ; vide sur un refus ou quand la copie a tout
    refus: str                        # "" : l'import peut se faire ; sinon une des raisons ci-dessus
    illisibles: tuple[str, ...]       # cabinets ou zips de la copie que le lecteur n'a pas su ouvrir
    langues: tuple[Langue, ...] = ()
    complet: Plan | None = None       # le plan toutes langues comprises, d'où `avec_langues` repart

    @property
    def octets_du_joueur(self) -> int:
        return sum(f.taille for f, _ in self.plan.du_joueur)

    @property
    def octets_a_telecharger(self) -> int:
        """Le poids RÉEL du téléchargement : celui des paquets, pas celui des fichiers qui manquent."""
        return sum(p.taille for p in self.paquets)

    @property
    def octets_du_jeu(self) -> int:
        return self.octets_du_joueur + self.plan.octets_a_telecharger


def _programme(preparation: Preparation, inventaire: Inventaire) -> tuple[Piece | None, str]:
    """(l'exe du joueur, "") ou (None, la raison du refus)."""
    par_sha = {p.sha256: p for p in inventaire.pieces}
    for sha in preparation.officiels:
        if sha in par_sha:
            return par_sha[sha], ""
    if preparation.proteges & par_sha.keys():
        return None, PROGRAMME_PROTEGE
    nom = PurePosixPath(preparation.programme).name.lower()
    for p in inventaire.pieces:
        if p.origine.replace("\\", "/").rsplit("/", 1)[-1].rsplit("→", 1)[-1].strip().lower() == nom:
            return p, ""
    return None, INCOMPLET


def analyser(preparation: Preparation, inventaire: Inventaire) -> Analyse:
    jeu, edition = reconnaitre(preparation.table, inventaire)
    plan = planifier(list(preparation.cible), inventaire)
    illisibles = tuple(inventaire.illisibles)
    if not jeu:
        return Analyse(edition, plan, (), AUTRE_JEU, illisibles)
    piece, refus = _programme(preparation, inventaire)
    if piece is None:
        return Analyse(edition, plan, (), refus, illisibles)
    portes = frozenset().union(*(p.contenu for p in preparation.paquets))
    if any(f.sha256 not in portes for f in plan.a_telecharger):
        return Analyse(edition, plan, (), INCOMPLET, illisibles)
    exe = FichierCible(preparation.programme, piece.taille, piece.sha256)
    complet = Plan(((exe, piece), *plan.du_joueur), plan.a_telecharger)
    manquants = {f.sha256 for f in plan.a_telecharger}
    langues = tuple(Langue(p.langue, p.taille, not p.contenu & manquants) for p in preparation.paquets if p.langue)
    return avec_langues(preparation, Analyse(edition, complet, (), "", illisibles, langues, complet), ())


def avec_langues(preparation: Preparation, analyse: Analyse, codes: Iterable[str]) -> Analyse:
    """La même analyse, avec ces langues à télécharger en plus de celles de la copie. Une langue ni chez le joueur ni
    cochée n'entre pas dans le jeu : ses fichiers sortent du plan."""
    if analyse.refus or analyse.complet is None:
        return analyse
    voulus = frozenset(codes)
    retenus = [p for p in preparation.paquets if not p.langue or p.langue in voulus]
    portes = frozenset().union(*(p.contenu for p in retenus))
    plan = Plan(analyse.complet.du_joueur, tuple(f for f in analyse.complet.a_telecharger if f.sha256 in portes))
    return replace(analyse, plan=plan, paquets=tuple(choisir(plan.a_telecharger, retenus)))
