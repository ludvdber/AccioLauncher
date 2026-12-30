"""Import « Apportez votre copie » : refaire un de nos `.big` à partir de celui du disque du joueur.

Le paquet de différences `.abd` (version 1) décrit UN fichier cible comme une suite d'opérations qui l'écrivent du
premier au dernier octet : « copier tel morceau de telle source » (un fichier de la copie du joueur) ou « prendre la
suite du flux littéral » (ce que son disque n'a pas). Format et contrôles : `notes/doc/import/PAQUET_ABD.md` de
l'atelier, outil qui les fabrique : `abd` du moteur (Rust). Ce module en est le lecteur, aussi strict :

- avant d'écrire un octet : la magie, l'en-tête JSON, chaque opération dans sa source, la somme des opérations égale
  à la taille de la cible, chaque source de la taille et du SHA-256 annoncés ;
- pendant : un flux littéral qui s'épuise est une erreur ;
- après : le flux xz fini pile avec la dernière opération, rien derrière lui, et la sortie du SHA-256 de la cible.

Toute erreur efface la sortie. Mémoire bornée : lecture par tranches de 4 Mio, décompression plafonnée.
"""

import hashlib
import lzma
import struct
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

from src.core import json_garde
from src.core.import_copie import ImportAnnule, ImportRefuse

MAGIE = b"ABD1"
ENTETE_MAX = 1 << 24
TRANCHE = 1 << 22
_HEX = frozenset("0123456789abcdef")


@dataclass(frozen=True)
class Fiche:
    nom: str
    taille: int
    sha256: str


@dataclass(frozen=True)
class Entete:
    sources: tuple[Fiche, ...]
    cible: Fiche
    ops: tuple[tuple[Any, ...], ...]
    debut: int          # position du flux xz dans le paquet


def _entier(v: object, mini: int = 0) -> bool:
    return type(v) is int and v >= mini


def _fiche(d: object) -> Fiche:
    if not (isinstance(d, dict) and isinstance(d.get("nom"), str) and _entier(d.get("taille"))
            and isinstance(d.get("sha256"), str) and len(d["sha256"]) == 64 and set(d["sha256"].lower()) <= _HEX):
        raise ImportRefuse("paquet de différences : fiche de fichier invalide")
    return Fiche(d["nom"], d["taille"], d["sha256"].lower())


def controler(e: object, debut: int) -> Entete:
    """L'en-tête lu, refusé s'il ferait lire hors d'une source ou écrire autre chose que la taille annoncée."""
    if not (isinstance(e, dict) and e.get("version") == 1 and isinstance(e.get("sources"), list)
            and isinstance(e.get("ops"), list)):
        raise ImportRefuse("paquet de différences : en-tête invalide")
    sources = tuple(_fiche(s) for s in e["sources"])
    cible = _fiche(e.get("cible"))
    total = 0
    ops: list[tuple[Any, ...]] = []
    for op in e["ops"]:
        if isinstance(op, list) and len(op) == 2 and op[0] == "l" and _entier(op[1], 1):
            total += op[1]
        elif (isinstance(op, list) and len(op) == 4 and op[0] == "c" and _entier(op[1]) and op[1] < len(sources)
              and _entier(op[2]) and _entier(op[3], 1) and op[2] + op[3] <= sources[op[1]].taille):
            total += op[3]
        else:
            raise ImportRefuse("paquet de différences : opération invalide ou hors de sa source")
        ops.append(tuple(op))
    if total != cible.taille:
        raise ImportRefuse(f"paquet de différences : {total} octets écrits pour une cible de {cible.taille}")
    return Entete(sources, cible, tuple(ops), debut)


def lire_entete(paquet: Path) -> Entete:
    with paquet.open("rb") as f:
        if f.read(4) != MAGIE:
            raise ImportRefuse(f"{paquet.name} : pas un paquet de différences")
        brut = f.read(4)
        longueur = struct.unpack("<I", brut)[0] if len(brut) == 4 else 0
        if not 2 <= longueur <= ENTETE_MAX:
            raise ImportRefuse(f"{paquet.name} : longueur d'en-tête refusée")
        texte = f.read(longueur)
        if len(texte) != longueur:
            raise ImportRefuse(f"{paquet.name} : en-tête tronqué")
        try:
            entete = json_garde.decoder(texte.decode("utf-8"))
        except ValueError as erreur:
            raise ImportRefuse(f"{paquet.name} : en-tête illisible") from erreur
    return controler(entete, 8 + longueur)


def _sha_fichier(chemin: Path, annule: Callable[[], bool]) -> str:
    h = hashlib.sha256()
    with chemin.open("rb") as flux:
        while bloc := flux.read(TRANCHE):
            if annule():
                raise ImportAnnule
            h.update(bloc)
    return h.hexdigest()


class _Litteral:
    """Le flux xz du paquet, servi à la demande, jamais plus de `TRANCHE` octets décompressés d'avance."""

    def __init__(self, paquet: BinaryIO) -> None:
        self._p = paquet
        self._d = lzma.LZMADecompressor(format=lzma.FORMAT_XZ)
        self._tampon = b""

    def _remplir(self) -> None:
        brut = self._p.read(TRANCHE) if self._d.needs_input else b""
        if self._d.needs_input and not brut:
            raise ImportRefuse("paquet de différences : flux littéral trop court")
        try:
            self._tampon = self._d.decompress(brut, TRANCHE)
        except lzma.LZMAError as erreur:
            raise ImportRefuse("paquet de différences : flux littéral corrompu") from erreur

    def lire(self, longueur: int) -> bytes:
        while not self._tampon:
            if self._d.eof:
                raise ImportRefuse("paquet de différences : flux littéral trop court")
            self._remplir()
        morceau, self._tampon = self._tampon[:longueur], self._tampon[longueur:]
        return morceau

    def fini_pile(self) -> bool:
        """Vrai si le flux s'arrête exactement ici : aucun octet décompressé de plus, rien après lui."""
        if self._tampon:
            return False
        try:
            while not self._d.eof:
                brut = self._p.read(TRANCHE) if self._d.needs_input else b""
                if self._d.needs_input and not brut:
                    return False        # flux tronqué
                if self._d.decompress(brut, 1):
                    return False        # octets littéraux en trop
        except lzma.LZMAError:
            return False
        return not self._d.unused_data and not self._p.read(1)


def reconstruire(paquet: Path, sortie: Path, sources: Sequence[Path],
                 progression: Callable[[int, int], None] | None = None,
                 annule: Callable[[], bool] = lambda: False) -> str:
    """Écrit la cible du paquet dans `sortie` à partir de `sources` (dans l'ordre de l'en-tête) ; rend son SHA-256.

    ImportRefuse (sortie effacée) si un contrôle échoue ; ImportAnnule si `annule` répond vrai en chemin."""
    entete = lire_entete(paquet)
    if len(sources) != len(entete.sources):
        raise ImportRefuse(f"{paquet.name} : {len(entete.sources)} source(s) attendue(s), {len(sources)} donnée(s)")
    if any(sortie.resolve() == s.resolve() for s in sources):
        raise ImportRefuse(f"{paquet.name} : la sortie serait une source")
    for chemin, attendu in zip(sources, entete.sources, strict=True):
        if chemin.stat().st_size != attendu.taille or _sha_fichier(chemin, annule) != attendu.sha256:
            raise ImportRefuse(f"{paquet.name} : {chemin.name} n'est pas la source attendue ({attendu.nom})")
    total = entete.cible.taille
    fait = 0
    h = hashlib.sha256()
    sortie.parent.mkdir(parents=True, exist_ok=True)
    try:
        with paquet.open("rb") as p, sortie.open("wb") as f:
            ouverts = [s.open("rb") for s in sources]
            try:
                p.seek(entete.debut)
                litteral = _Litteral(p)
                for op in entete.ops:
                    if annule():
                        raise ImportAnnule
                    if op[0] == "l":
                        reste = op[1]
                        while reste:
                            morceau = litteral.lire(min(reste, TRANCHE))
                            f.write(morceau)
                            h.update(morceau)
                            reste -= len(morceau)
                            fait += len(morceau)
                    else:
                        _, rang, position, reste = op
                        source = ouverts[rang]
                        source.seek(position)
                        while reste:
                            bloc = source.read(min(TRANCHE, reste))
                            if not bloc:
                                raise ImportRefuse(f"{paquet.name} : source plus courte que prévu")
                            f.write(bloc)
                            h.update(bloc)
                            reste -= len(bloc)
                            fait += len(bloc)
                    if progression is not None:
                        progression(fait, total)
                if not litteral.fini_pile():
                    raise ImportRefuse(f"{paquet.name} : flux littéral qui ne finit pas avec les opérations")
            finally:
                for o in ouverts:
                    o.close()
        if sortie.stat().st_size != total or h.hexdigest() != entete.cible.sha256:
            raise ImportRefuse(f"{paquet.name} : le fichier refait n'est pas le nôtre")
    except BaseException:
        sortie.unlink(missing_ok=True)
        raise
    return h.hexdigest()
