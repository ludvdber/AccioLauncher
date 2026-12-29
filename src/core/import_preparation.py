"""Import « Apportez votre copie » (1.6) : de la fiche d'un jeu à ce que l'import fera, avant de rien poser.

Le moteur est dans `import_copie` (inventaire, plan, pose vérifiée à l'octet) et `import_paquets` (quoi télécharger) ;
ce module les relie à un jeu du catalogue :

- `table_du_jeu` : la table d'empreintes du jeu (schéma 1 de l'atelier, `notes/IMPORT_1.6.md` § 6) que le bloc `import`
  du catalogue épingle : celle du cache, ou l'embarquée (`data/import/<jeu>_empreintes.json`) si c'est la même à
  l'octet. **Sans table, pas d'import.**
- `preparer` : la version cible est celle du bloc `import` (`hp7-v1.3`) ; les chemins de la cible perdent le dossier du
  jeu (`HP7/…`), posé tel quel sous `install_path`.
- `analyser` : reconnaître (le jeu par `commun`, l'édition par `signature`), planifier, choisir les paquets.
- `jeu_porte` : sur un refus « autre jeu », le jeu de la série que la copie porte (la page propose de l'y importer).

**Le programme du jeu est un fichier comme les autres** (Ludo, 2026-12-04, atelier `notes/IMPORT_1.6.md` § 0) : celui
de la copie est repris s'il est, à l'octet, celui de notre archive (drapeau 4 Go retiré pour un dossier Accio,
`import_copie.Inventaire`) ; sinon le complément fournit l'exécutable autorisé. L'exe d'un disque protégé (SafeDisc,
SecuROM), qui ne démarre plus sur Windows 10 et 11, n'est donc jamais posé.

**Toutes les langues** (Ludo, 2026-12-10) : la cible porte toutes les langues de notre archive, les paquets qui les
portent sont pris comme les autres ; aucun choix de langue à l'import.

**Pas de pourcentage** (I8, 2026-11-26) : l'import est refusé quand il manque un fichier qu'aucun paquet ne porte (les
cartes, les musiques : l'essentiel du jeu ne se télécharge pas).
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from typing import Any

import hashlib
import re

from src.core import json_garde
from src.core.config import IMPORT_DIR, LAUNCHER_DATA_PATH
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
from src.core.import_paquets import COMPLEMENT, Paquet, charger_paquets, choisir, d_accio, utilisables
from src.core.reglages_table import LANGUES_MENU
from src.core.version_utils import update_disponible

# Les raisons d'un refus ; la phrase est dans l'interface.
AUTRE_JEU = "autre_jeu"
INCOMPLET = "incomplet"                      # des fichiers qu'aucun paquet ne porte manquent
# Les tables des blocs `import` téléchargées, une par SHA-256 : données du launcher, pas du cache des jeux.
DOSSIER_TABLES = LAUNCHER_DATA_PATH / "tables"


def chemin_embarque(game_id: str) -> Path:
    return IMPORT_DIR / f"{game_id}_empreintes.json"


def chemin_en_cache(sha256: str) -> Path:
    """La table d'un bloc `import`, gardée sous son SHA-256 (`tables_en_ligne` l'y écrit après contrôle)."""
    return DOSSIER_TABLES / f"{sha256}.json"


def _sha_de(chemin: Path) -> str:
    return hashlib.sha256(chemin.read_bytes()).hexdigest()


def chemin_table(game: GameData) -> Path | None:
    """Où lire la table du jeu : celle du cache, ou l'embarquée si elle est À L'OCTET celle que le catalogue épingle ;
    sinon (pas encore téléchargée, ou jeu sans bloc `import`) None."""
    if game.import_ is None:
        return None
    cache = chemin_en_cache(game.import_.table_sha256)
    if cache.is_file():
        return cache
    embarquee = chemin_embarque(game.id)
    try:
        if embarquee.is_file() and _sha_de(embarquee) == game.import_.table_sha256:
            return embarquee
    except OSError:
        pass
    return None


def table_du_jeu(game: GameData) -> dict[str, Any] | None:
    """La table d'empreintes du jeu, lue une fois tant qu'elle ne change pas (`json_garde`) ; None sans table."""
    chemin = chemin_table(game)
    if chemin is None or not chemin.is_file():
        return None
    try:
        donnees = json_garde.lire(chemin)
    except (OSError, ValueError):
        return None
    return donnees if isinstance(donnees, dict) else None


def disponible(game: GameData) -> bool:
    """Le jeu s'importe, se met à jour et se répare : la table de son bloc `import` est là, et décrit sa cible."""
    table = table_du_jeu(game)
    archives = table.get("archives") if table is not None else None
    return game.import_ is not None and isinstance(archives, dict) and game.import_.cible in archives


def mise_a_jour_proposee(game: GameData, posee: str | None) -> bool:
    """Une version plus récente que `posee` est publiée, et ses fichiers sont lisibles : on ne propose pas une mise à
    jour qui échouerait faute de table."""
    return update_disponible(posee, game.version_importee) and disponible(game)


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

    def edition_affichee(self, edition: str) -> tuple[str, str]:
        """(nom officiel, « 2004 · English · Dansk · Norsk ») : rien à traduire, quelle que soit la langue du launcher.

        Le titre de la table (« Harry Potter and the Prisoner of Azkaban, CD européen anglais, danois, norvégien
        (2004) ») mêle le nom de la boîte et un qualificatif en français : seul le nom est repris, l'année et les
        langues (chacune dans sa langue) disent le reste."""
        titre = self.titre_edition(edition)
        fiche = self.table.get("editions", {}).get(edition, {})
        codes = fiche.get("langues", []) if isinstance(fiche, dict) else []
        annee = re.search(r"\((?:[^)]*\D)?(\d{4})\)\s*$", titre)
        noms = dict(LANGUES_MENU)
        detail = ([annee.group(1)] if annee else []) + [noms.get(c, c) for c in codes if isinstance(c, str)]
        return titre.split(", ", 1)[0], " · ".join(detail)


def preparer(game: GameData, table: dict[str, Any]) -> Preparation:
    """ImportRefuse si la table ne décrit pas l'archive cible ou si un fichier sort du dossier du jeu."""
    if game.import_ is None:
        raise ImportRefuse(f"{game.id} : pas encore importable")
    version = game.import_.cible
    dossier = dossier_de(game.executable)
    prefixe = dossier.lower() + "/"
    cible: list[FichierCible] = []
    for f in charger_cible(table, version):
        chemin = PurePosixPath(f.chemin).as_posix()
        if not chemin.lower().startswith(prefixe):
            raise ImportRefuse(f"{f.chemin} : hors du dossier {dossier} du jeu")
        cible.append(replace(f, chemin=chemin[len(prefixe):]))
    return Preparation(game.id, version, dossier, tuple(cible), tuple(charger_paquets(table, version)), table)


@dataclass(frozen=True)
class Analyse:
    edition: str | None
    plan: Plan                        # tout ce que l'import posera, programme compris
    paquets: tuple[Paquet, ...]       # à télécharger ; vide sur un refus ou quand la copie a tout
    refus: str                        # "" : l'import peut se faire ; sinon une des raisons ci-dessus
    illisibles: tuple[str, ...]       # cabinets ou zips de la copie que le lecteur n'a pas su ouvrir
    # Une copie d'Accio (dossier installé gardé ailleurs, archive publiée, même sans ses autres langues) : aucune
    # édition de disque, et rien ne lui manque que le complément devrait porter (IMPORT_1.6 § 11.2 et § 15).
    depuis_accio: bool = False
    # Pour une copie d'Accio : il lui manque des langues, pas seulement le correctif à jour.
    sans_ses_langues: bool = False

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
    paquets = utilisables(preparation.paquets, frozenset(p.sha256 for p in inventaire.pieces))
    # Une copie d'Accio n'a besoin que du noyau (correctif à jour) et des paquets de langues ; un disque, même d'une
    # édition inconnue, a toujours besoin du complément (ce qu'aucun disque ne porte). Mesuré sur HP3 : la copie
    # anglaise d'Accio ne manque que de 45 fichiers de langues, un disque de 7 fichiers que seul le complément porte.
    noyau = frozenset().union(*(p.contenu for p in preparation.paquets if d_accio(p.nom))) or None
    hors_complement = frozenset().union(*(p.contenu for p in paquets if p.nom != COMPLEMENT))
    depuis_accio = (edition is None and noyau is not None and bool(plan.du_joueur)
                    and all(f.sha256 in hors_complement for f in plan.a_telecharger))
    sans_ses_langues = (depuis_accio and noyau is not None
                        and any(f.sha256 not in noyau for f in plan.a_telecharger))
    portes = frozenset().union(*(p.contenu for p in paquets))
    if any(f.sha256 not in portes for f in plan.a_telecharger):
        return Analyse(edition, plan, (), INCOMPLET, illisibles, depuis_accio, sans_ses_langues)
    return Analyse(edition, plan, tuple(choisir(plan.a_telecharger, paquets)), "", illisibles, depuis_accio,
                   sans_ses_langues)


def jeu_porte(tables: Mapping[str, dict[str, Any]], inventaire: Inventaire) -> str | None:
    """Le jeu de la série que porte une copie refusée pour un autre (une copie de HP4 apportée à HP3), d'après les
    tables des AUTRES jeux ; None si aucun. Par `commun` quand la table en a ; sinon (aucun disque relevé : HP6,
    HP7 partie 2) par la moitié au moins des fichiers non vides d'une de ses archives."""
    possedes = frozenset(p.sha256 for p in inventaire.pieces)
    for jeu, table in tables.items():
        commun = table.get("commun") or []
        if commun:
            if all(f.get("sha256") in possedes for f in commun):
                return jeu
            continue
        for archive in (table.get("archives") or {}).values():
            pleins = [f.get("sha256") for f in archive.get("fichiers", []) if f.get("taille")]
            if pleins and 2 * sum(s in possedes for s in pleins) >= len(pleins):
                return jeu
    return None
