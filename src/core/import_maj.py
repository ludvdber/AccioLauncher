"""Mise à jour et réparation d'un jeu INSTALLÉ, par les paquets de l'import.

- **Mettre à jour ne touche que ce qu'Accio change** : la différence entre la version posée (son relevé, gardé par
  `garder_le_releve`) et la dernière, versions sautées comprises. Un fichier retouché par le joueur, que la mise à jour
  ne change pas, reste. Sans relevé (un jeu posé avant l'import), le dossier est comparé fichier par fichier, une fois.
- **Réparer remet tout le dossier à la référence.** Ce que nos paquets ne portent pas (les fichiers de l'éditeur) vient
  de la copie du joueur ; sans elle, la réparation est partielle et le dit.

`poser_par_dessus` bâtit et vérifie les fichiers neufs à côté, puis les échange avec les anciens, gardés jusqu'à la fin :
un échec ou une annulation rend le jeu tel qu'il était. Une coupure de courant pendant l'échange se rattrape au
démarrage suivant (`rattraper`).
"""

import hashlib
import json
import logging
import shutil
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path, PurePosixPath

from src.core import (
    coupe_hp2, json_garde, memoire_4go, reglages_graphiques, sous_titres, texte_hp3, texte_ue1, videos_lancement)
from src.core.chemins import chemin_relatif_sur
from src.core.config import LAUNCHER_DATA_PATH
from src.core.ecriture_atomique import ecrire_octets_atomique
from src.core.game_data import GameData
from src.core.import_copie import (
    MORCEAU,
    Annule,
    FichierCible,
    ImportAnnule,
    ImportRefuse,
    Piece,
    Progression,
    Telecharger,
    empreintes,
)
from src.core.import_paquets import Paquet, choisir, utilisables
from src.core.import_preparation import Preparation

log = logging.getLogger(__name__)

# Le relevé de chaque jeu posé : données du launcher, pas du dossier du jeu.
DOSSIER_RELEVES = LAUNCHER_DATA_PATH / "poses"
SUFFIXE_TRAVAIL = ".maj"
# `avant` n'existe que pendant l'échange : renommé `fini` d'un coup, il ne peut plus revenir.
NEUF, AVANT, ECHANGE_FINI = "neuf", "avant", "fini"


# ── Le relevé de la version posée ──

def garder_le_releve(jeu: str, version: str, cible: Iterable[FichierCible]) -> None:
    """Ce que contient la version posée : la mise à jour suivante saura ce qu'elle change. Un échec ne coûte qu'une
    comparaison complète du dossier la prochaine fois."""
    donnees = {"version": version, "fichiers": {f.chemin: f.sha256 for f in cible}}
    try:
        DOSSIER_RELEVES.mkdir(parents=True, exist_ok=True)
        ecrire_octets_atomique(DOSSIER_RELEVES / f"{jeu}.json", json.dumps(donnees, ensure_ascii=False).encode("utf-8"))
    except OSError:
        log.warning("Relevé de %s non gardé", jeu, exc_info=True)


def releve(jeu: str, version: str | None) -> dict[str, str] | None:
    """{chemin : SHA-256} de la version posée ; None si le relevé manque ou parle d'une autre version."""
    try:
        donnees = json_garde.decoder((DOSSIER_RELEVES / f"{jeu}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    fichiers = donnees.get("fichiers") if isinstance(donnees, dict) else None
    if version is None or not isinstance(fichiers, dict) or donnees.get("version") != version:
        return None
    if not all(isinstance(c, str) and isinstance(s, str) and chemin_relatif_sur(c) for c, s in fichiers.items()):
        return None
    return dict(fichiers)


def oublier_le_releve(jeu: str) -> None:
    """Jeu désinstallé : une copie reprise plus tard ne doit pas passer pour celle que ce relevé décrit."""
    try:
        (DOSSIER_RELEVES / f"{jeu}.json").unlink(missing_ok=True)
    except OSError:
        log.warning("Relevé de %s non effacé", jeu, exc_info=True)


# ── Ce qu'il y a à faire ──

def racine_du_jeu(game: GameData, preparation: Preparation, install_path: Path) -> Path:
    """Le dossier où les chemins de la cible sont posés : HP7 parties 1 et 2 les ont dans `pc` (`post_install`)."""
    dossier = install_path / preparation.dossier_jeu
    return dossier / game.post_install.sous_dossier if game.post_install.sous_dossier else dossier


@dataclass(frozen=True)
class Constat:
    """Les fichiers de la cible qui ne sont pas en place, et ceux qui le sont (des sources possibles)."""

    a_poser: tuple[FichierCible, ...]
    a_retirer: tuple[str, ...]          # posés par la version d'avant, absents de la nouvelle
    en_place: tuple[FichierCible, ...]  # vérifiés à l'octet ; vide quand le relevé a suffi
    # Différents parce que le launcher les règle (`.ini`, polices regravées) : pas abîmés, mais à reposer quand la
    # version change. Une vidéo de lancement passée n'est dans aucune liste.
    adaptes: tuple[FichierCible, ...] = ()

    def avec_les_adaptes(self) -> Constat:
        return replace(self, a_poser=(*self.a_poser, *self.adaptes), adaptes=())


def depuis_le_releve(cible: Iterable[FichierCible], ancien: dict[str, str]) -> Constat:
    """La différence entre deux versions, sans lire un seul fichier du jeu."""
    cible = tuple(cible)
    posee = {c.lower(): s for c, s in ancien.items()}
    garde = {f.chemin.lower() for f in cible}
    return Constat(tuple(f for f in cible if posee.get(f.chemin.lower()) != f.sha256),
                   tuple(sorted(c for c in ancien if c.lower() not in garde)), ())


def _adapte(game: GameData, f: FichierCible, chemin: Path) -> bool:
    if not chemin.is_file() or not chemin.stat().st_size:
        return False
    polices = {p.chemin.lower() for p in texte_ue1.PAQUETS.get(game.id, ())}
    return (chemin.suffix.lower() == ".ini" or chemin.name == reglages_graphiques.NOM
            or f.chemin.lower() in polices or sous_titres.concerne(game.id, chemin)
            or texte_hp3.concerne(game.id, chemin) or coupe_hp2.concerne(game.id, chemin))


def _video_passee(game: GameData, f: FichierCible, chemin: Path) -> bool:
    """Une vidéo de lancement que le joueur a choisi de passer : renommée, pas perdue."""
    declarees = {Path(v).name.lower() for v in game.videos_lancement}
    return chemin.name.lower() in declarees and chemin.with_name(chemin.name + videos_lancement.SUFFIXE).is_file()


def depuis_le_dossier(game: GameData, cible: Iterable[FichierCible], racine: Path, annule: Annule,
                      progression: Callable[[str, int, int], None] | None = None) -> Constat:
    """Chaque fichier du dossier contre la cible. L'exe à qui le launcher a posé le drapeau 4 Go est le bon."""
    a_poser: list[FichierCible] = []
    adaptes: list[FichierCible] = []
    a_lire: list[tuple[FichierCible, Path]] = []
    for f in cible:
        chemin = racine.joinpath(*PurePosixPath(f.chemin).parts)
        try:
            meme_taille = chemin.is_file() and chemin.stat().st_size == f.taille
        except OSError:
            meme_taille = False
        if meme_taille:
            a_lire.append((f, chemin))
        elif not _video_passee(game, f, chemin):
            (adaptes if _adapte(game, f, chemin) else a_poser).append(f)
    total = sum(f.taille for f, _ in a_lire)
    suivre = None if progression is None else lambda fait, courant: progression(Path(courant).name, min(fait, total), total)
    en_place: list[FichierCible] = []
    for (f, chemin), (sha, _) in zip(a_lire, empreintes([c for _, c in a_lire], annule, suivre), strict=True):
        if sha == f.sha256 or _au_drapeau_pres(f, chemin):
            en_place.append(f)
        else:
            (adaptes if _adapte(game, f, chemin) else a_poser).append(f)
    return Constat(tuple(a_poser), (), tuple(en_place), tuple(adaptes))


def _au_drapeau_pres(f: FichierCible, chemin: Path) -> bool:
    if chemin.suffix.lower() != ".exe":
        return False
    variantes = memoire_4go.lire_avant_le_drapeau(chemin, () if f.somme_pe is None else (f.somme_pe,))
    return any(hashlib.sha256(v).hexdigest() == f.sha256 for v in variantes)


@dataclass(frozen=True)
class Remise:
    """Ce que l'opération fera : d'où vient chaque fichier à poser, et ce que personne ne peut fournir."""

    du_joueur: tuple[tuple[FichierCible, Piece], ...]
    des_paquets: tuple[FichierCible, ...]
    introuvables: tuple[FichierCible, ...]
    a_retirer: tuple[str, ...]
    paquets: tuple[Paquet, ...]

    @property
    def a_poser(self) -> tuple[FichierCible, ...]:
        return (*(f for f, _ in self.du_joueur), *self.des_paquets)

    @property
    def octets_a_telecharger(self) -> int:
        return sum(p.taille for p in self.paquets)


def _lire(chemin: Path) -> Iterator[bytes]:
    with chemin.open("rb") as flux:
        while bloc := flux.read(MORCEAU):
            yield bloc


def pieces_en_place(constat: Constat, racine: Path) -> list[Piece]:
    """Les fichiers sains du jeu, sources possibles d'un paquet de différences. Un exe n'en est pas : il porte
    peut-être le drapeau, son contenu n'est alors pas celui de la cible."""
    pieces = []
    for f in constat.en_place:
        chemin = racine.joinpath(*PurePosixPath(f.chemin).parts)
        if chemin.suffix.lower() != ".exe":
            pieces.append(Piece(f.chemin, f.taille, f.sha256, partial(_lire, chemin), chemin))
    return pieces


def prevoir(constat: Constat, paquets: Iterable[Paquet], pieces: Iterable[Piece]) -> Remise:
    """D'où viendra chaque fichier : une pièce à l'octet, sinon un paquet publié, sinon rien."""
    par_sha: dict[str, Piece] = {}
    for p in pieces:
        par_sha.setdefault(p.sha256, p)
    du_joueur = [(f, par_sha[f.sha256]) for f in constat.a_poser if f.sha256 in par_sha]
    reste = [f for f in constat.a_poser if f.sha256 not in par_sha]
    possibles = utilisables(paquets, frozenset(par_sha))
    portes = frozenset().union(*(p.contenu for p in possibles))
    des_paquets = [f for f in reste if f.sha256 in portes]
    return Remise(tuple(du_joueur), tuple(des_paquets), tuple(f for f in reste if f.sha256 not in portes),
                  constat.a_retirer, tuple(choisir(des_paquets, possibles)))


# ── La pose ──

def _travail(racine: Path) -> Path:
    return racine.with_name(racine.name + SUFFIXE_TRAVAIL)


def rattraper(racine: Path) -> bool:
    """Après une coupure pendant l'échange : les anciens fichiers reprennent leur place. Vrai s'il y en avait."""
    travail = _travail(racine)
    avant = travail / AVANT
    if not travail.exists():
        return False
    rendus = 0
    if avant.is_dir():
        for ancien in [p for p in avant.rglob("*") if p.is_file()]:
            cible = racine / ancien.relative_to(avant)
            cible.parent.mkdir(parents=True, exist_ok=True)
            ancien.replace(cible)
            rendus += 1
    shutil.rmtree(travail, ignore_errors=True)
    if rendus:
        log.warning("Mise à jour interrompue dans %s : %d fichier(s) remis en place", racine, rendus)
    return rendus > 0


def poser_par_dessus(remise: Remise, racine: Path, telecharger: Telecharger, annule: Annule,
                     progression: Progression | None = None) -> None:
    """Pose les fichiers de `remise` dans le jeu installé. Tout ou rien : les neufs sont bâtis et vérifiés dans
    `<racine>.maj/neuf`, puis chacun prend la place de l'ancien, rangé dans `<racine>.maj/avant` jusqu'à la fin."""
    rattraper(racine)
    travail = _travail(racine)
    neuf, avant = travail / NEUF, travail / AVANT
    total = sum(f.taille for f in remise.a_poser)
    fait = 0
    try:
        for f, piece in remise.du_joueur:
            cible = _sous(neuf, f.chemin)
            cible.parent.mkdir(parents=True, exist_ok=True)
            with cible.open("wb") as sortie:
                for bloc in piece.lire():
                    if annule():
                        raise ImportAnnule
                    sortie.write(bloc)
                    fait += len(bloc)
                    if progression is not None:
                        progression(fait, total)
        for f in remise.des_paquets:
            if annule():
                raise ImportAnnule
            cible = _sous(neuf, f.chemin)
            cible.parent.mkdir(parents=True, exist_ok=True)
            telecharger(f, cible)
            fait += f.taille
            if progression is not None:
                progression(fait, total)
        attendus = list(remise.a_poser)
        for f, (sha, taille) in zip(attendus, empreintes([_sous(neuf, f.chemin) for f in attendus], annule),
                                    strict=True):
            if sha != f.sha256 or taille != f.taille:
                raise ImportRefuse(f"{f.chemin} : contenu différent de la cible")
    except BaseException:
        shutil.rmtree(travail, ignore_errors=True)
        raise
    _echanger([f.chemin for f in attendus], remise.a_retirer, racine, neuf, avant)
    if avant.exists():
        avant.replace(travail / ECHANGE_FINI)
    shutil.rmtree(travail, ignore_errors=True)


def _sous(dossier: Path, chemin: str) -> Path:
    return dossier.joinpath(*PurePosixPath(chemin).parts)


def _echanger(a_poser: list[str], a_retirer: Iterable[str], racine: Path, neuf: Path, avant: Path) -> None:
    """Des renommages sur le même disque. Au premier refus (un fichier ouvert par le jeu), tout revient."""
    ajoutes: list[Path] = []
    try:
        for chemin in [*a_poser, *a_retirer]:
            cible = _sous(racine, chemin)
            if cible.exists():
                range_ = _sous(avant, chemin)
                range_.parent.mkdir(parents=True, exist_ok=True)
                cible.replace(range_)
            source = _sous(neuf, chemin)
            if source.is_file():
                cible.parent.mkdir(parents=True, exist_ok=True)
                source.replace(cible)
                ajoutes.append(cible)
    except BaseException:
        for cible in ajoutes:
            cible.unlink(missing_ok=True)
        rattraper(racine)
        raise
