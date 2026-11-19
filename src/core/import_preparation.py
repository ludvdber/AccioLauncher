"""Import « Apportez votre copie » (1.6) : de la fiche d'un jeu à ce que l'import fera, avant de rien poser.

Le moteur est dans `import_copie` (inventaire, plan, pose vérifiée à l'octet) et `import_paquets` (quoi télécharger) ;
ce module les relie à un jeu du catalogue :

- `table_du_jeu` : la table d'empreintes du jeu (schéma 1 de l'atelier, `notes/IMPORT_1.6.md` § 6), lue dans
  `data/import/<jeu>_empreintes.json`. **Sans table, pas d'import** : la fiche ne propose rien. OÙ les tables vivront
  chez le joueur (embarquées, ou publiées comme le catalogue) reste à trancher ; seul ce module le sait.
- `preparer` : la version cible est celle que la fiche installerait (`current_download`), son identifiant d'archive
  est le nom de sa release (`hp2-v1.7`) ; les chemins de la cible perdent le dossier du jeu (`HP2/…`), posé tel quel
  sous `install_path`. Les paquets sont ceux de la table, plus l'archive entière en repli.
- `analyser` : reconnaître (le jeu par `commun`, l'édition par `signature`), planifier, choisir les paquets.

**Le seuil de refus** (`SEUIL_REFUS`) n'est PAS tranché par Ludo (atelier, `notes/QUESTIONS_LUDO.md` I8) : 0 par
défaut, c'est-à-dire refuser seulement quand RIEN n'est reconnu, ou quand ce n'est pas ce jeu. Le refus propose le
téléchargement normal.
"""

from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from typing import Any

from src.core import json_garde
from src.core.config import IMPORT_DIR
from src.core.game_data import GameData, dossier_de
from src.core.import_copie import FichierCible, ImportRefuse, Inventaire, Plan, charger_cible, planifier, reconnaitre
from src.core.import_paquets import Paquet, archive_entiere, charger_paquets, choisir

# TODO(Ludo, QUESTIONS_LUDO I8, seuil de refus de l'import) : la part de la cible, en octets, en dessous de laquelle
# l'import est refusé. 0 : refusé seulement quand rien n'est reconnu.
SEUIL_REFUS = 0.0

# Les raisons d'un refus ; la phrase est dans l'interface.
AUTRE_JEU = "autre_jeu"
RIEN_DE_RECONNU = "rien"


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


def _empreintes_du_catalogue(game: GameData, volumes: int) -> tuple[str, ...]:
    """Les SHA-256 que le catalogue donne pour l'archive entière, un par volume ; aucune s'il n'en a pas assez."""
    dl = game.current_download
    if dl is None:
        return ()
    empreintes = tuple(dl.sha256_parts) if volumes > 1 else ((dl.sha256,) if dl.sha256 else ())
    return empreintes if len(empreintes) == volumes else ()


def disponible(game: GameData) -> bool:
    """La fiche propose l'import : une table, qui décrit l'archive que la fiche installerait."""
    table = table_du_jeu(game.id)
    cible = _version_cible(game)
    archives = table.get("archives") if table is not None else None
    return cible is not None and isinstance(archives, dict) and cible[0] in archives


@dataclass(frozen=True)
class Preparation:
    jeu: str
    version: str                     # identifiant de l'archive cible (`hp2-v1.7`)
    dossier_jeu: str                 # le dossier du jeu sous `install_path` (`HP2`)
    cible: tuple[FichierCible, ...]  # chemins RELATIFS au dossier du jeu
    paquets: tuple[Paquet, ...]      # ceux de la table, puis l'archive entière
    table: dict[str, Any]

    def titre_edition(self, edition: str | None) -> str:
        if edition is None:
            return ""
        fiche = self.table.get("editions", {}).get(edition, {})
        return str(fiche.get("titre") or edition) if isinstance(fiche, dict) else edition


def preparer(game: GameData, table: dict[str, Any]) -> Preparation:
    """ImportRefuse si la table ne décrit pas l'archive cible, ou si un fichier de la cible sort du dossier du jeu."""
    trouve = _version_cible(game)
    if trouve is None:
        raise ImportRefuse(f"{game.id} : pas d'archive publiée à importer")
    version, adresse = trouve
    dossier = dossier_de(game.executable)
    brute = charger_cible(table, version)
    prefixe = dossier.lower() + "/"
    cible: list[FichierCible] = []
    for f in brute:
        chemin = PurePosixPath(f.chemin).as_posix()
        if not chemin.lower().startswith(prefixe):
            raise ImportRefuse(f"{f.chemin} : hors du dossier {dossier} du jeu")
        cible.append(replace(f, chemin=chemin[len(prefixe):]))
    parts = table["archives"][version].get("parts", [])
    entiere = archive_entiere(cible, [f"{adresse}/{p['nom']}" for p in parts], sum(int(p["taille"]) for p in parts),
                              _empreintes_du_catalogue(game, len(parts)))
    return Preparation(game.id, version, dossier, tuple(cible),
                       (*charger_paquets(table, version, adresse), entiere), table)


@dataclass(frozen=True)
class Analyse:
    jeu_reconnu: bool
    edition: str | None
    plan: Plan
    paquets: tuple[Paquet, ...]       # à télécharger ; vide sur un refus ou quand le disque a tout
    refus: str                        # "" : l'import peut se faire ; sinon `AUTRE_JEU`, `RIEN_DE_RECONNU`
    illisibles: tuple[str, ...]       # cabinets ou zips du disque que le lecteur n'a pas su ouvrir

    @property
    def octets_du_disque(self) -> int:
        return sum(f.taille for f, _ in self.plan.du_joueur)

    @property
    def octets_a_telecharger(self) -> int:
        """Le poids RÉEL du téléchargement : celui des paquets, pas celui des fichiers qui manquent."""
        return sum(p.taille for p in self.paquets)


def analyser(preparation: Preparation, inventaire: Inventaire) -> Analyse:
    jeu, edition = reconnaitre(preparation.table, inventaire)
    plan = planifier(list(preparation.cible), inventaire)
    refus = AUTRE_JEU if not jeu else RIEN_DE_RECONNU if plan.part_reconnue <= SEUIL_REFUS else ""
    paquets = () if refus else tuple(choisir(plan.a_telecharger, preparation.paquets))
    return Analyse(jeu, edition, plan, paquets, refus, tuple(inventaire.illisibles))
