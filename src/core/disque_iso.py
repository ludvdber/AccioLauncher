"""Lecteur d'images de disque ISO 9660 (et Joliet) pour l'import de la copie du joueur.

Lit ce que les joueurs apportent, relevé sur les disques de HP1 à HP7 partie 1 (atelier, `notes/IMPORT_1.6.md`) :
- `.iso` en secteurs de 2048 octets ;
- `.bin` en secteurs bruts de 2352 octets (MODE1, données à +16 ; MODE2 forme 1, données à +24), seul ou désigné
  par son `.cue` ; le `.img` de CloneCD est fait pareil (son `.ccd` et son `.sub` ne servent pas).

Rien n'est écrit : l'image est ouverte en lecture et le joueur la garde intacte. Pas de 7-Zip, pour que l'import
marche aussi sous Linux sans dépendance. Les noms viennent de l'arbre Joliet quand le disque en a un (noms longs, en
UTF-16), sinon de l'arbre ISO 9660 (`NOM.EXT;1` rendu `NOM.EXT`).

Les descripteurs, les dossiers et les secteurs se lisent en Rust (`accio_lecteurs.ImageIso`) ; ici, le `.cue` et
le fichier du disque vu comme un flux.
"""

import io
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import BinaryIO, Self

import accio_lecteurs

SECTEUR = 2048
MORCEAU = 1 << 20
CUE_MAX = 1 << 20   # bien au-dessus de tout vrai `.cue`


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


class ImageDisque:
    """Une image ouverte en lecture. S'utilise avec `with`."""

    def __init__(self, chemin: Path) -> None:
        if chemin.suffix.lower() == ".cue":
            chemin, mode = bin_du_cue(chemin)
            if not mode.endswith("/2352") or mode.startswith("AUDIO"):
                raise ImageIllisible(f"piste {mode} : seules les pistes de données MODE1 et MODE2 sont lues")
        self.chemin = chemin
        try:
            self._image = accio_lecteurs.ImageIso(chemin)
        except ValueError as erreur:
            raise ImageIllisible(f"{chemin.name} : {erreur}") from erreur

    def __enter__(self) -> Self:
        return self

    def __exit__(self, t: type[BaseException] | None, e: BaseException | None, tb: TracebackType | None) -> None:
        self.fermer()

    def fermer(self) -> None:
        self._image.fermer()

    def secteurs(self, premier: int, nombre: int) -> bytes:
        return self._image.secteurs(premier, nombre)

    def fichiers(self) -> list[EntreeDisque]:
        """Tous les fichiers du disque, par chemin sans la casse."""
        try:
            lus = self._image.fichiers()
        except ValueError as erreur:
            raise ImageIllisible(f"{self.chemin.name} : {erreur}") from erreur
        return [EntreeDisque(chemin, sum(o for _, o in etendues), tuple(etendues)) for chemin, etendues in lus]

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
