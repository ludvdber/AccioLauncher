"""Lecteur des cabinets InstallShield 6 et suivants (`data1.hdr`, `data1.cab`, `data2.cab`…), en Python pur.

But : sortir les fichiers d'un jeu de son CD SANS lancer l'installeur (import de la copie du joueur). Écrit pour
HP1 et HP2 (InstallShield 6.x, 2001-2002). Chaque fichier porte son MD5 dans l'en-tête : `extraire` le vérifie,
donc une extraction qui rend la main est juste à l'octet.

Usage : `Cabinet(dossier_setup)` (ou `Cabinet(ouvreur)` : nom de fichier → flux binaire, pour lire les cabinets
dans une image de disque sans les copier) puis `.fichiers` et `.extraire(fichier, destination)`.

Format (relevé sur les cabinets de HP1 et HP2, disposition connue par le projet libre unshield, licence MIT) :
- en-tête commun de 20 octets : signature `ISc(`, version, infos de volume, position et taille du descripteur ;
- descripteur du cabinet (dans `data1.hdr`) : table des dossiers, table des fichiers (87 octets par fichier),
  listes chaînées des groupes de fichiers ;
- données (dans `dataN.cab`) : fichier brut, ou suite de blocs « longueur u16 + flux deflate brut ».
"""

import hashlib
import struct
import zlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

SIGNATURE = 0x28635349
TAILLE_COMMUN = 20
TAILLE_FICHIER = 0x57
NB_LISTES_GROUPES = 71

DRAPEAU_SCINDE = 1
DRAPEAU_BROUILLE = 2
DRAPEAU_COMPRESSE = 4
DRAPEAU_INVALIDE = 8
LIEN_PRECEDENT = 1

# Bien au-dessus des vrais cabinets : au-delà, l'en-tête est abîmé ou fabriqué.
ENTETE_MAX = 1 << 24
MAILLONS_MAX = 2_000
NOM_MAX = 1_024


# Un nom de fichier du jeu de cabinets (`data1.hdr`, `data2.cab`…) → son flux ouvert en lecture, ou None s'il manque.
# La casse du nom ne compte pas : les disques l'écrivent comme ils veulent.
Ouvreur = Callable[[str], BinaryIO | None]


class CabinetIllisible(Exception):
    """Le cabinet n'est pas d'un format que ce lecteur sait lire."""


@dataclass(frozen=True)
class Fichier:
    index: int
    nom: str
    dossier: str
    groupe: str
    taille: int
    taille_compressee: int
    position: int
    md5: bytes
    drapeaux: int
    volume: int
    lien_precedent: int
    drapeaux_lien: int

    @property
    def chemin(self) -> str:
        return f"{self.dossier}/{self.nom}" if self.dossier else self.nom

    @property
    def valide(self) -> bool:
        return not self.drapeaux & DRAPEAU_INVALIDE and bool(self.nom) and self.position != 0


@dataclass(frozen=True)
class _Volume:
    nom: str
    premier: int
    dernier: int
    premier_pos: int
    premier_compresse: int
    dernier_pos: int
    dernier_compresse: int


def _chaine(donnees: bytes, position: int) -> str:
    fin = donnees.index(b"\0", position, position + NOM_MAX)
    return donnees[position:fin].decode("cp1252")


def _maillons(donnees: bytes, desc: int, listes: int) -> Iterator[int]:
    """Le descripteur de chaque maillon des listes chaînées rangées en `listes`."""
    vus = 0
    for maillon in struct.unpack_from(f"<{NB_LISTES_GROUPES}I", donnees, listes):
        while maillon:
            vus += 1
            if vus > MAILLONS_MAX:
                raise CabinetIllisible("une liste de l'en-tête ne finit pas")
            _nom, descripteur, maillon = struct.unpack_from("<3I", donnees, desc + maillon)
            yield descripteur


def ouvreur_de_dossier(dossier: Path) -> Ouvreur:
    noms = {enfant.name.lower(): enfant for enfant in dossier.iterdir() if enfant.is_file()}

    def ouvrir(nom: str) -> BinaryIO | None:
        chemin = noms.get(nom.lower())
        return chemin.open("rb") if chemin is not None else None
    return ouvrir


class Cabinet:
    """Un jeu de cabinets `data1.hdr` + `dataN.cab` posés dans le même dossier."""

    def __init__(self, dossier: Path | Ouvreur, base: str = "data") -> None:
        self.ouvrir = ouvreur_de_dossier(dossier) if isinstance(dossier, Path) else dossier
        self.base = base
        nom_entete = f"{base}1.hdr"
        flux = self.ouvrir(nom_entete)
        if flux is None:
            nom_entete = f"{base}1.cab"
            flux = self.ouvrir(nom_entete)
        if flux is None:
            raise CabinetIllisible(f"ni {base}1.hdr ni {base}1.cab")
        with flux:
            donnees = flux.read(ENTETE_MAX)
        signature, version, _infos, desc, _taille = struct.unpack_from("<5I", donnees, 0)
        if signature != SIGNATURE:
            raise CabinetIllisible(f"{nom_entete} : signature {signature:#x}")
        self.version = self._majeure(version)
        if self.version < 6:
            raise CabinetIllisible(f"InstallShield {self.version} : seul le format 6 et suivants est lu")
        table, _, _taille1, _taille2, nb_dossiers, _, _, nb_fichiers, table2 = struct.unpack_from(
            "<9I", donnees, desc + 0x0C
        )
        base_table = desc + table
        dossiers = [
            _chaine(donnees, base_table + pos).replace("\\", "/")
            for pos in struct.unpack_from(f"<{nb_dossiers}I", donnees, base_table)
        ]
        groupes = self._groupes(donnees, desc)
        self.origines = self._origines(donnees, desc)
        self.fichiers: list[Fichier] = []
        for i in range(nb_fichiers):
            p = base_table + table2 + i * TAILLE_FICHIER
            drapeaux, taille, compresse, position, md5 = struct.unpack_from("<H3Q16s", donnees, p)
            nom_pos, i_dossier = struct.unpack_from("<IH", donnees, p + 0x3A)
            precedent, _suivant, drapeaux_lien, volume = struct.unpack_from("<IIBH", donnees, p + 0x4C)
            self.fichiers.append(
                Fichier(
                    index=i,
                    nom=_chaine(donnees, base_table + nom_pos) if nom_pos else "",
                    dossier=dossiers[i_dossier] if i_dossier < nb_dossiers else "",
                    groupe=next((nom for nom, a, b in groupes if a <= i <= b), ""),
                    taille=taille,
                    taille_compressee=compresse,
                    position=position,
                    md5=md5,
                    drapeaux=drapeaux,
                    volume=volume,
                    lien_precedent=precedent,
                    drapeaux_lien=drapeaux_lien,
                )
            )
        self._volumes: dict[int, _Volume] = {}

    @staticmethod
    def _majeure(version: int) -> int:
        haut = version >> 24
        if haut == 1:
            return (version >> 12) & 0xF
        if haut in (2, 4):
            return (version & 0xFFFF) // 100
        return 0

    @staticmethod
    def _groupes(donnees: bytes, desc: int) -> list[tuple[str, int, int]]:
        """(nom, premier fichier, dernier fichier) de chaque groupe de fichiers."""
        groupes: list[tuple[str, int, int]] = []
        for descripteur in _maillons(donnees, desc, desc + 0x3E):
            (nom_pos,) = struct.unpack_from("<I", donnees, desc + descripteur)
            premier, dernier = struct.unpack_from("<2I", donnees, desc + descripteur + 4 + 0x12)
            groupes.append((_chaine(donnees, desc + nom_pos), premier, dernier))
        return groupes

    @staticmethod
    def _origines(donnees: bytes, desc: int) -> dict[str, str]:
        """Groupe → dossier d'origine dans l'arbre du jeu (`..\\Maps` devient `Maps`), lu dans les composants.

        Relevé sur HP1 et HP2 : le composant `<Data>\\Component_2` porte à +0x1C le dossier d'où l'éditeur a pris les
        fichiers du groupe `Component_2`, relatif au dossier `System` du jeu.
        """
        origines: dict[str, str] = {}
        for descripteur in _maillons(donnees, desc, desc + 0x3E + 4 * NB_LISTES_GROUPES):
            nom_pos, origine_pos = struct.unpack_from("<I24xI", donnees, desc + descripteur)
            if nom_pos and origine_pos:
                nom = _chaine(donnees, desc + nom_pos).rsplit("\\", 1)[-1]
                origine = _chaine(donnees, desc + origine_pos).replace("\\", "/")
                origines[nom] = origine.removeprefix("../").strip("/")
        return origines

    def _volume(self, numero: int) -> _Volume:
        if numero not in self._volumes:
            nom = f"{self.base}{numero}.cab"
            flux = self.ouvrir(nom)
            if flux is None:
                raise CabinetIllisible(f"{nom} manque")
            with flux:
                brut = flux.read(TAILLE_COMMUN + 64)
            if struct.unpack_from("<I", brut, 0)[0] != SIGNATURE:
                raise CabinetIllisible(f"{nom} : mauvaise signature")
            c = struct.unpack_from("<16I", brut, TAILLE_COMMUN)
            self._volumes[numero] = _Volume(
                nom=nom,
                premier=c[2],
                dernier=c[3],
                premier_pos=c[4] | c[5] << 32,
                premier_compresse=c[8] | c[9] << 32,
                dernier_pos=c[10] | c[11] << 32,
                dernier_compresse=c[14] | c[15] << 32,
            )
        return self._volumes[numero]

    def _flux_brut(self, fichier: Fichier) -> Iterator[bytes]:
        """Les octets stockés du fichier, à la suite, même scindés sur plusieurs volumes."""
        reste = fichier.taille_compressee
        numero = fichier.volume
        while reste > 0:
            volume = self._volume(numero)
            position, dispo = fichier.position, reste
            if fichier.drapeaux & DRAPEAU_SCINDE:
                if fichier.index == volume.dernier and volume.dernier_pos != 0x7FFFFFFF:
                    position, dispo = volume.dernier_pos, volume.dernier_compresse
                elif fichier.index == volume.premier:
                    position, dispo = volume.premier_pos, volume.premier_compresse
            dispo = min(dispo, reste)
            if dispo <= 0:
                raise CabinetIllisible(f"{fichier.chemin} : volume {numero} sans donnée pour ce fichier")
            ouvert = self.ouvrir(volume.nom)
            if ouvert is None:
                raise CabinetIllisible(f"{volume.nom} a disparu")
            with ouvert as flux:
                flux.seek(position)
                a_lire = dispo
                while a_lire > 0:
                    bloc = flux.read(min(a_lire, 1 << 20))
                    if not bloc:
                        raise CabinetIllisible(f"{fichier.chemin} : {volume.nom} tronqué")
                    a_lire -= len(bloc)
                    yield bloc
            reste -= dispo
            numero += 1

    def contenu(self, fichier: Fichier) -> Iterator[bytes]:
        """Le contenu décompressé, par morceaux ; jamais plus que la taille que l'en-tête annonce."""
        vus = {fichier.index}
        while fichier.drapeaux_lien & LIEN_PRECEDENT:
            if fichier.lien_precedent in vus or fichier.lien_precedent >= len(self.fichiers):
                raise CabinetIllisible(f"{fichier.chemin} : lien sans fichier")
            fichier = self.fichiers[fichier.lien_precedent]
            vus.add(fichier.index)
        reste = fichier.taille
        for morceau in self._decompresse(fichier):
            reste -= len(morceau)
            if reste < 0:
                raise CabinetIllisible(f"{fichier.chemin} : plus long que l'en-tête ne le dit")
            yield morceau

    def _decompresse(self, fichier: Fichier) -> Iterator[bytes]:
        if fichier.drapeaux & DRAPEAU_BROUILLE:
            raise CabinetIllisible(f"{fichier.chemin} : fichier brouillé, non géré")
        if not fichier.drapeaux & DRAPEAU_COMPRESSE:
            yield from self._flux_brut(fichier)
            return
        tampon = bytearray()
        for bloc in self._flux_brut(fichier):
            tampon += bloc
            while len(tampon) >= 2:
                longueur = tampon[0] | tampon[1] << 8
                if len(tampon) < 2 + longueur:
                    break
                try:
                    yield zlib.decompressobj(-zlib.MAX_WBITS).decompress(bytes(tampon[2 : 2 + longueur]))
                except zlib.error as erreur:
                    raise CabinetIllisible(f"{fichier.chemin} : bloc abîmé") from erreur
                del tampon[: 2 + longueur]
        if tampon:
            raise CabinetIllisible(f"{fichier.chemin} : {len(tampon)} octets en trop en fin de flux")

    def extraire(self, fichier: Fichier, destination: Path) -> None:
        """Écrit le fichier et vérifie taille et MD5 contre l'en-tête du cabinet."""
        destination.parent.mkdir(parents=True, exist_ok=True)
        md5 = hashlib.md5(usedforsecurity=False)
        taille = 0
        with destination.open("wb") as sortie:
            for morceau in self.contenu(fichier):
                sortie.write(morceau)
                md5.update(morceau)
                taille += len(morceau)
        if taille != fichier.taille or (any(fichier.md5) and md5.digest() != fichier.md5):
            destination.unlink()
            raise CabinetIllisible(f"{fichier.chemin} : taille ou MD5 différent de l'en-tête du cabinet")
