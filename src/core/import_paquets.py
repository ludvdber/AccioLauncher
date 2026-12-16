"""Import « Apportez votre copie » (1.6) : les paquets qui comblent ce que la copie du joueur n'a pas.

`import_copie.planifier` dit quels fichiers de la cible manquent ; ce module choisit QUOI télécharger pour les avoir,
puis les sert à `import_copie.poser` une fois les paquets extraits.

Un paquet est une archive publiée dont on connaît le SHA-256 de chaque fichier : le **complément** (le correctif,
l'exécutable autorisé du jeu et les fichiers qu'aucun disque relevé ne porte, toutes langues comprises), le paquet
**noyau** (ce qui change dans un dossier installé par Accio) et les paquets de différences `.abd`. Jamais le jeu
entier : sans la copie du joueur, nos paquets réunis ne font pas un jeu (cartes, musiques, voix viennent de sa copie).
Les archives étant compactes d'un bloc, on télécharge le moins d'octets possible qui couvre ce qui manque.

Le contenu d'un fichier compte, jamais son nom (même règle que `import_copie`) : un fichier tiré d'un paquet est lié
sous le chemin de la cible (`import_copie.lier` : les paquets extraits sont dans le cache, effacés après l'import), ou
recopié avec son SHA-256 vérifié pendant la copie quand le disque ne permet pas le lien. `poser` revérifie tout.
"""

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.core.import_copie import MORCEAU, FichierCible, ImportRefuse, lier

_HEX = frozenset("0123456789abcdef")
SEPT_Z, ABD = "7z", "abd"
# Le paquet « noyau » : ce qui change dans un dossier installé par Accio (correctif, programme, réglages, polices regravées) :
# un tel dossier réimporté ne télécharge que lui. Le complément porte, lui, ce qu'aucun disque ne porte.
# `correctif-<version>` : le petit paquet d'une mise à jour ; le noyau garde l'ancienne release. Une table peut en citer
# plusieurs (l'exe de la 1.11, la DLL de la 1.12), d'où la version dans le nom : il sert aussi de dossier de travail.
NOYAU, COMPLEMENT, CORRECTIF = "noyau", "complement", "correctif"


def d_accio(nom: str) -> bool:
    """Le paquet porte ce qu'Accio change dans un jeu : le noyau, ou un correctif paru après lui."""
    return nom == NOYAU or nom.split("-", 1)[0] == CORRECTIF


# Les seuls hôtes d'où un paquet se télécharge (releases GitHub) : la table vient d'en ligne.
HOTES_PAQUETS = frozenset({"github.com"})


@dataclass(frozen=True)
class Paquet:
    nom: str                    # « complement », « archive »…
    urls: tuple[str, ...]       # une par volume, dans l'ordre
    taille: int                 # octets à télécharger
    contenu: frozenset[str]     # SHA-256 des fichiers qu'il porte
    sha256_volumes: tuple[str, ...] = ()   # un par volume : le Downloader les vérifie
    # « 7z » : une archive extraite. « abd » : un paquet de différences (`import_abd`) qui refait UN fichier (`contenu`)
    # à partir de fichiers de la copie du joueur, `sources` (leurs SHA-256, dans l'ordre de l'en-tête).
    sorte: str = SEPT_Z
    sources: tuple[str, ...] = ()


def utilisables(paquets: Iterable[Paquet], du_joueur: frozenset[str]) -> list[Paquet]:
    """Les paquets dont la copie du joueur porte toutes les sources : un paquet de différences fait pour un autre
    disque ne servirait à rien."""
    return [p for p in paquets if set(p.sources) <= du_joueur]


def _sha_valide(valeur: object) -> bool:
    return isinstance(valeur, str) and len(valeur) == 64 and set(valeur) <= _HEX


def _adresse_du_volume(part: dict[str, Any], adresse: str) -> str:
    """L'adresse complète d'un volume (`url`, tables des blocs `import`, dépôt de fichiers) ou `adresse/nom`."""
    url = part.get("url")
    if url is None:
        if not adresse.startswith("https://"):
            raise ImportRefuse(f"{part.get('nom')!r} : ni adresse complète ni release HTTPS")
        return f"{adresse}/{part.get('nom', '')}"
    if not isinstance(url, str) or url.removeprefix("https://").split("/", 1)[0] not in HOTES_PAQUETS \
            or not url.startswith("https://") or url.rsplit("/", 1)[-1] != part.get("nom"):
        raise ImportRefuse(f"{part.get('nom')!r} : adresse refusée")
    return url


def charger_paquets(table: dict[str, Any], version: str, adresse: str) -> list[Paquet]:
    """Les paquets que la table décrit pour `archives.<version>.paquets`. Chaque volume a son adresse complète
    (`url`, sur `HOTES_PAQUETS`) ou se sert depuis `adresse` (le dossier de la release, sans « / » final). Une table
    sans paquets en rend zéro."""
    try:
        decrits = table["archives"][version].get("paquets", [])
    except (KeyError, AttributeError) as erreur:
        raise ImportRefuse(f"pas d'archive {version} dans la table") from erreur
    paquets: list[Paquet] = []
    for p in decrits:
        parts = p.get("parts", [])
        noms = [part.get("nom", "") for part in parts]
        if not parts or any(not n or "/" in n or "\\" in n or n.startswith(".") for n in noms):
            raise ImportRefuse(f"paquet {p.get('nom')!r} : volumes mal nommés")
        fichiers = p.get("fichiers", [])
        volumes = [part.get("sha256") for part in parts]
        sources = p.get("sources", [])
        sorte = p.get("sorte", SEPT_Z)
        if not all(_sha_valide(s) for s in [*fichiers, *volumes, *sources]):
            raise ImportRefuse(f"paquet {p.get('nom')!r} : SHA-256 invalide")
        if sorte not in (SEPT_Z, ABD) or (sorte == ABD) != bool(sources):
            raise ImportRefuse(f"paquet {p.get('nom')!r} : sorte {sorte!r} inconnue ou sans ses sources")
        if sorte == ABD and (len(parts) != 1 or len(fichiers) != 1):
            raise ImportRefuse(f"paquet {p.get('nom')!r} : un paquet de différences refait un seul fichier")
        paquets.append(Paquet(
            nom=str(p.get("nom", "")),
            urls=tuple(_adresse_du_volume(part, adresse) for part in parts),
            taille=sum(int(part.get("taille", 0)) for part in parts),
            contenu=frozenset(fichiers),
            sha256_volumes=tuple(str(s) for s in volumes),
            sorte=sorte,
            sources=tuple(sources),
        ))
    return paquets


def choisir(manquants: Iterable[FichierCible], paquets: Iterable[Paquet]) -> list[Paquet]:
    """Les paquets à télécharger pour couvrir `manquants`, au moins d'octets possible.

    Glouton (le paquet qui couvre le plus d'octets manquants par octet téléchargé), comparé au meilleur paquet seul
    qui couvre tout. Refus si rien ne couvre tout."""
    besoin = {f.sha256: f.taille for f in manquants}
    if not besoin:
        return []
    candidats = [p for p in paquets if p.contenu & besoin.keys()]
    reste = dict(besoin)
    glouton: list[Paquet] = []
    while reste:
        utiles = [p for p in candidats if p not in glouton and p.contenu & reste.keys()]
        if not utiles:
            glouton = []
            break
        meilleur = max(utiles, key=lambda p: (sum(reste[s] for s in p.contenu & reste.keys()) / max(p.taille, 1),
                                              -p.taille))
        glouton.append(meilleur)
        for s in meilleur.contenu:
            reste.pop(s, None)
    seuls = [p for p in candidats if besoin.keys() <= p.contenu]
    seul = min(seuls, key=lambda p: p.taille, default=None)
    if seul is not None and (not glouton or seul.taille <= sum(p.taille for p in glouton)):
        return [seul]
    if not glouton:
        raise ImportRefuse(f"{len(reste)} fichier(s) de la cible ne sont dans aucun paquet publié")
    return glouton


def _sha_fichier(chemin: Path) -> str:
    h = hashlib.sha256()
    with chemin.open("rb") as flux:
        while bloc := flux.read(MORCEAU):
            h.update(bloc)
    return h.hexdigest()


class DepuisPaquets:
    """Le `Telecharger` de `poser` une fois les paquets extraits : sert chaque fichier par son contenu.

    Seuls les fichiers extraits dont la TAILLE est celle d'un fichier voulu sont lus pour leur empreinte : un paquet
    entier n'est pas relu pour rien."""

    def __init__(self, dossiers: Iterable[Path], voulus: Iterable[FichierCible]) -> None:
        tailles = {f.taille for f in voulus}
        self._par_sha: dict[str, Path] = {}
        for dossier in dossiers:
            for chemin in sorted(p for p in dossier.rglob("*") if p.is_file() and not p.is_symlink()):
                if chemin.stat().st_size in tailles:
                    self._par_sha.setdefault(_sha_fichier(chemin), chemin)
        self._lies: set[Path] = set()

    def __contains__(self, f: object) -> bool:
        return isinstance(f, FichierCible) and f.sha256 in self._par_sha

    def __call__(self, f: FichierCible, cible: Path) -> None:
        source = self._par_sha.get(f.sha256)
        if source is None:
            raise ImportRefuse(f"{f.chemin} : dans aucun paquet extrait")
        if lier(source, cible, self._lies):
            return
        h = hashlib.sha256()
        with source.open("rb") as entree, cible.open("wb") as sortie:
            while bloc := entree.read(MORCEAU):
                h.update(bloc)
                sortie.write(bloc)
        if h.hexdigest() != f.sha256:
            raise ImportRefuse(f"{f.chemin} : le fichier du paquet a changé pendant la copie")
