"""Import « Apportez votre copie » (1.6) : de la fiche d'un jeu à ce que l'import fera, avant de rien poser.

Le moteur est dans `import_copie` (inventaire, plan, pose vérifiée à l'octet) et `import_paquets` (quoi télécharger) ;
ce module les relie à un jeu du catalogue :

- `table_du_jeu` : la table d'empreintes du jeu (schéma 1 de l'atelier, `notes/IMPORT_1.6.md` § 6), lue dans
  `data/import/<jeu>_empreintes.json`. **Sans table, pas d'import** : la fiche ne propose rien.
- `preparer` : la version cible est celle que la fiche installerait (`current_download`), son identifiant d'archive
  est le nom de sa release (`hp7-v1.3`) ; les chemins de la cible perdent le dossier du jeu (`HP7/…`), posé tel quel
  sous `install_path`.
- `analyser` : reconnaître (le jeu par `commun`, l'édition par `signature`), planifier, choisir les paquets.

**Le programme du jeu est un fichier comme les autres** (Ludo, 2026-12-04, atelier `notes/IMPORT_1.6.md` § 0) : celui
de la copie est repris s'il est, à l'octet, celui de notre archive (drapeau 4 Go retiré pour un dossier Accio,
`import_copie.Inventaire`) ; sinon le complément fournit l'exécutable autorisé. L'exe d'un disque protégé (SafeDisc,
SecuROM), qui ne démarre plus sur Windows 10 et 11, n'est donc jamais posé.

**Toutes les langues** (Ludo, 2026-12-10) : la cible porte toutes les langues de notre archive, les paquets qui les
portent sont pris comme les autres ; aucun choix de langue à l'import.

**Pas de pourcentage** (I8, 2026-11-26) : l'import est refusé quand il manque un fichier qu'aucun paquet ne porte (les
cartes, les musiques : l'essentiel du jeu ne se télécharge pas).
"""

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
    Plan,
    charger_cible,
    planifier,
    reconnaitre,
)
from src.core.import_paquets import ACCIO, Paquet, charger_paquets, choisir, utilisables

# Les raisons d'un refus ; la phrase est dans l'interface.
AUTRE_JEU = "autre_jeu"
INCOMPLET = "incomplet"                      # des fichiers qu'aucun paquet ne porte manquent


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
    cible: tuple[FichierCible, ...]  # chemins RELATIFS au dossier du jeu, programme compris
    paquets: tuple[Paquet, ...]
    table: dict[str, Any]

    def titre_edition(self, edition: str | None) -> str:
        if edition is None:
            return ""
        fiche = self.table.get("editions", {}).get(edition, {})
        return str(fiche.get("titre") or edition) if isinstance(fiche, dict) else edition


def preparer(game: GameData, table: dict[str, Any]) -> Preparation:
    """ImportRefuse si la table ne décrit pas l'archive cible ou si un fichier sort du dossier du jeu."""
    trouve = _version_cible(game)
    if trouve is None:
        raise ImportRefuse(f"{game.id} : pas d'archive publiée à importer")
    version, adresse = trouve
    dossier = dossier_de(game.executable)
    prefixe = dossier.lower() + "/"
    cible: list[FichierCible] = []
    for f in charger_cible(table, version):
        chemin = PurePosixPath(f.chemin).as_posix()
        if not chemin.lower().startswith(prefixe):
            raise ImportRefuse(f"{f.chemin} : hors du dossier {dossier} du jeu")
        cible.append(replace(f, chemin=chemin[len(prefixe):]))
    return Preparation(game.id, version, dossier, tuple(cible), tuple(charger_paquets(table, version, adresse)), table)


@dataclass(frozen=True)
class Analyse:
    edition: str | None
    plan: Plan                        # tout ce que l'import posera, programme compris
    paquets: tuple[Paquet, ...]       # à télécharger ; vide sur un refus ou quand la copie a tout
    refus: str                        # "" : l'import peut se faire ; sinon une des raisons ci-dessus
    illisibles: tuple[str, ...]       # cabinets ou zips de la copie que le lecteur n'a pas su ouvrir
    # Un dossier installé par Accio (gardé ailleurs, autre PC) : ne lui manque que ce que porte le paquet `accio`
    # (correctif, programme, réglages réécrits, polices regravées), IMPORT_1.6 § 11.2.
    depuis_accio: bool = False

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


def analyser(preparation: Preparation, inventaire: Inventaire) -> Analyse:
    jeu, edition = reconnaitre(preparation.table, inventaire)
    plan = planifier(list(preparation.cible), inventaire)
    illisibles = tuple(inventaire.illisibles)
    # Sans disque relevé (HP6), `commun` est vide : la copie doit au moins porter un fichier du jeu.
    if not jeu or not (preparation.table.get("commun") or plan.du_joueur):
        return Analyse(edition, plan, (), AUTRE_JEU, illisibles)
    accio = next((p.contenu for p in preparation.paquets if p.nom == ACCIO), None)
    depuis_accio = (edition is None and accio is not None and bool(plan.du_joueur)
                    and all(f.sha256 in accio for f in plan.a_telecharger))
    paquets = utilisables(preparation.paquets, frozenset(p.sha256 for p in inventaire.pieces))
    portes = frozenset().union(*(p.contenu for p in paquets))
    if any(f.sha256 not in portes for f in plan.a_telecharger):
        return Analyse(edition, plan, (), INCOMPLET, illisibles, depuis_accio)
    return Analyse(edition, plan, tuple(choisir(plan.a_telecharger, paquets)), "", illisibles, depuis_accio)
