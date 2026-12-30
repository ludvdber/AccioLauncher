"""Lecteur d'images de disque ISO 9660 (et Joliet), en Python pur, pour l'import de la copie du joueur.

Lit ce que les joueurs apportent, relevé sur les disques de HP1 à HP7 partie 1 (atelier, `notes/IMPORT_1.6.md`) :
- `.iso` en secteurs de 2048 octets ;
- `.bin` en secteurs bruts de 2352 octets (MODE1, données à +16 ; MODE2 forme 1, données à +24), seul ou désigné
  par son `.cue` ; le `.img` de CloneCD est fait pareil (son `.ccd` et son `.sub` ne servent pas).

Rien n'est écrit : l'image est ouverte en lecture et le joueur la garde intacte. Pas de 7-Zip, pour que l'import
marche aussi sous Linux sans dépendance. Les noms viennent de l'arbre Joliet quand le disque en a un (noms longs, en
UTF-16), sinon de l'arbre ISO 9660 (`NOM.EXT;1` rendu `NOM.EXT`).
"""

import io
import re
import struct
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import BinaryIO, Self

SECTEUR = 2048
SECTEUR_BRUT = 2352
SYNC = b"\x00" + b"\xff" * 10 + b"\x00"
PREMIER_DESCRIPTEUR = 16
JOLIET = (b"%/@", b"%/C", b"%/E")
DOSSIER = 0x02
SUITE = 0x80   # le fichier continue dans l'enregistrement suivant (fichiers de plus de 4 Gio)
MORCEAU = 1 << 20
# Bien au-dessus de tout vrai disque ; au-delà, l'image est abîmée ou fabriquée, et la lire viderait la mémoire.
CUE_MAX = 1 << 20
DOSSIER_MAX = 1 << 24
ENTREES_MAX = 200_000
CHEMIN_MAX = 1024


class ImageIllisible(Exception):
    """Ce fichier n'est pas une image de disque que ce lecteur sait lire."""


@dataclass(frozen=True)
class EntreeDisque:
    """Un fichier du disque : son chemin (séparateur `/`), sa taille et où ses données sont rangées."""

    chemin: str
    taille: int
    etendues: tuple[tuple[int, int], ...]   # (premier secteur, octets)


def bin_du_cue(cue: Path) -> tuple[Path, str]:
    """Le `.bin` qu'un `.cue` désigne et le mode de sa première piste (`MODE1/2352`…)."""
    with cue.open("rb") as flux:
        texte = flux.read(CUE_MAX).decode("latin-1")
    fichier = re.search(r'^\s*FILE\s+"([^"]+)"', texte, re.MULTILINE | re.IGNORECASE)
    piste = re.search(r"^\s*TRACK\s+\d+\s+(\S+)", texte, re.MULTILINE | re.IGNORECASE)
    if fichier is None or piste is None:
        raise ImageIllisible(f"{cue.name} : ni FILE ni TRACK")
    nom = fichier.group(1).replace("\\", "/").rsplit("/", 1)[-1]
    bin_ = next((p for p in cue.parent.iterdir() if p.name.lower() == nom.lower()), None)
    if bin_ is None:
        raise ImageIllisible(f"{cue.name} désigne {nom}, absent à côté de lui")
    return bin_, piste.group(1).upper()


def _nom_iso(brut: bytes) -> str:
    nom = brut.decode("latin-1").split(";", 1)[0]
    return nom.rstrip(".") if "." in nom else nom


def _nom_joliet(brut: bytes) -> str:
    return brut.decode("utf-16-be", errors="replace").split(";", 1)[0]


class ImageDisque:
    """Une image ouverte en lecture. S'utilise avec `with`."""

    def __init__(self, chemin: Path) -> None:
        if chemin.suffix.lower() == ".cue":
            chemin, mode = bin_du_cue(chemin)
            if not mode.endswith("/2352") or mode.startswith("AUDIO"):
                raise ImageIllisible(f"piste {mode} : seules les pistes de données MODE1 et MODE2 sont lues")
        self.chemin = chemin
        self._flux: BinaryIO = chemin.open("rb")
        try:
            self._pas, self._debut = self._geometrie()
            self._racine, self._decoder = self._descripteurs()
        except BaseException:
            self._flux.close()
            raise

    def __enter__(self) -> Self:
        return self

    def __exit__(self, t: type[BaseException] | None, e: BaseException | None, tb: TracebackType | None) -> None:
        self.fermer()

    def fermer(self) -> None:
        self._flux.close()

    def _geometrie(self) -> tuple[int, int]:
        """(pas entre deux secteurs, décalage des données dans un secteur)."""
        self._flux.seek(0)
        tete = self._flux.read(16)
        if tete[:12] == SYNC:
            return SECTEUR_BRUT, 24 if tete[15:16] == b"\x02" else 16
        return SECTEUR, 0

    def secteurs(self, premier: int, nombre: int) -> bytes:
        if self._pas == SECTEUR:
            self._flux.seek(premier * SECTEUR)
            return self._flux.read(nombre * SECTEUR)
        morceaux = []
        for n in range(premier, premier + nombre):
            self._flux.seek(n * SECTEUR_BRUT + self._debut)
            morceaux.append(self._flux.read(SECTEUR))
        return b"".join(morceaux)

    def _descripteurs(self) -> tuple[bytes, bool]:
        """L'enregistrement de la racine (Joliet d'abord) et s'il faut lire les noms en UTF-16."""
        primaire: bytes | None = None
        for n in range(PREMIER_DESCRIPTEUR, PREMIER_DESCRIPTEUR + 32):
            d = self.secteurs(n, 1)
            if len(d) < SECTEUR or d[1:6] != b"CD001":
                break
            if d[0] == 2 and d[88:91] in JOLIET:
                return d[156:190], True
            if d[0] == 1 and primaire is None:
                primaire = d[156:190]
            if d[0] == 255:
                break
        if primaire is None:
            raise ImageIllisible(f"{self.chemin.name} : aucun descripteur de volume ISO 9660")
        return primaire, False

    def _enregistrements(self, premier: int, longueur: int) -> Iterator[tuple[str, int, int, int]]:
        """(nom, premier secteur, octets, drapeaux) de chaque entrée d'un dossier, sans `.` ni `..`."""
        if longueur > DOSSIER_MAX:
            raise ImageIllisible(f"{self.chemin.name} : un dossier de {longueur} octets")
        donnees = self.secteurs(premier, -(-longueur // SECTEUR))[:longueur]
        pos = 0
        while pos < len(donnees):
            taille = donnees[pos]
            if taille == 0:   # un enregistrement ne déborde jamais d'un secteur : la suite est au secteur suivant
                pos = (pos // SECTEUR + 1) * SECTEUR
                continue
            if taille < 34 or pos + 33 > len(donnees) or 33 + donnees[pos + 32] > taille:
                raise ImageIllisible(f"{self.chemin.name} : un dossier abîmé")
            secteur, octets = struct.unpack_from("<I4xI", donnees, pos + 2)
            drapeaux, long_nom = donnees[pos + 25], donnees[pos + 32]
            brut = donnees[pos + 33 : pos + 33 + long_nom]
            pos += taille
            if brut in (b"\x00", b"\x01"):
                continue
            yield (_nom_joliet(brut) if self._decoder else _nom_iso(brut)), secteur, octets, drapeaux

    def fichiers(self) -> list[EntreeDisque]:
        """Tous les fichiers du disque, dossiers parcourus en profondeur."""
        secteur, octets = struct.unpack_from("<I4xI", self._racine, 2)
        trouves: list[EntreeDisque] = []
        a_voir: list[tuple[str, int, int]] = [("", secteur, octets)]
        nombre = 0
        vus: set[int] = set()
        while a_voir:
            prefixe, secteur, octets = a_voir.pop()
            if secteur in vus:   # une boucle dans un disque abîmé ne doit pas tourner sans fin
                continue
            vus.add(secteur)
            suite: tuple[str, list[tuple[int, int]]] | None = None
            for nom, s, o, drapeaux in self._enregistrements(secteur, octets):
                chemin = f"{prefixe}{nom}"
                nombre += 1
                if nombre > ENTREES_MAX or len(chemin) > CHEMIN_MAX:
                    raise ImageIllisible(f"{self.chemin.name} : trop de fichiers ou de dossiers")
                if drapeaux & DOSSIER:
                    a_voir.append((f"{chemin}/", s, o))
                    continue
                if suite is not None and suite[0] == chemin:
                    suite[1].append((s, o))
                else:
                    if suite is not None:
                        trouves.append(self._entree(*suite))
                    suite = (chemin, [(s, o)])
                if not drapeaux & SUITE:
                    trouves.append(self._entree(*suite))
                    suite = None
            if suite is not None:
                trouves.append(self._entree(*suite))
        return sorted(trouves, key=lambda e: e.chemin.lower())

    @staticmethod
    def _entree(chemin: str, etendues: list[tuple[int, int]]) -> EntreeDisque:
        return EntreeDisque(chemin, sum(o for _, o in etendues), tuple(etendues))

    def ouvrir(self, entree: EntreeDisque) -> BinaryIO:
        """Le fichier comme un flux où l'on peut se déplacer (`zipfile`, cabinets) ; il partage l'image ouverte."""
        return io.BufferedReader(_FluxEntree(self, entree), buffer_size=MORCEAU)

    def lire(self, entree: EntreeDisque) -> Iterator[bytes]:
        """Le contenu du fichier, par morceaux d'au plus 1 Mio."""
        par_morceau = MORCEAU // SECTEUR
        for premier, octets in entree.etendues:
            reste, n = octets, premier
            while reste > 0:
                nombre = min(par_morceau, -(-reste // SECTEUR))
                bloc = self.secteurs(n, nombre)[: min(reste, nombre * SECTEUR)]
                if not bloc:
                    raise ImageIllisible(f"{entree.chemin} : image tronquée")
                yield bloc
                reste -= len(bloc)
                n += nombre


class _FluxEntree(io.RawIOBase):
    """Un fichier du disque vu comme un flux : chaque lecture va chercher les secteurs voulus dans l'image."""

    def __init__(self, image: ImageDisque, entree: EntreeDisque) -> None:
        super().__init__()
        self._image = image
        self._etendues = entree.etendues
        self._taille = entree.taille
        self._pos = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, decalage: int, depart: int = io.SEEK_SET) -> int:
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self._pos, io.SEEK_END: self._taille}[depart]
        self._pos = max(0, base + decalage)
        return self._pos

    def readinto(self, tampon: bytearray | memoryview) -> int:  # type: ignore[override]
        voulu = min(len(tampon), self._taille - self._pos)
        if voulu <= 0:
            return 0
        debut = 0
        for premier, octets in self._etendues:
            if self._pos < debut + octets:
                dedans = self._pos - debut
                voulu = min(voulu, octets - dedans)
                secteur, saut = divmod(dedans, SECTEUR)
                bloc = self._image.secteurs(premier + secteur, -(-(saut + voulu) // SECTEUR))[saut : saut + voulu]
                tampon[: len(bloc)] = bloc
                self._pos += len(bloc)
                return len(bloc)
            debut += octets
        return 0
