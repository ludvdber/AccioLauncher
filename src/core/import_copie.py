"""Import « Apportez votre copie » : ce que le joueur possède déjà de notre jeu, et ce qui reste à télécharger.

La règle (atelier `notes/IMPORT_1.6.md` § 6) : **le jeu importé est, fichier par fichier et à l'octet, celui que nous
avons essayé.** Un fichier du joueur ne sert QUE s'il a le SHA-256 d'un fichier de la cible, programme compris ; sinon
il est ignoré et le nôtre se télécharge. Sa source n'est jamais modifiée.

1. `Inventaire(source)` ouvre ce qu'on lui donne (dossier : CD monté, jeu installé, copie ; `.iso` ; `.bin` + `.cue`)
   et relève le SHA-256 de chaque fichier, y compris ceux des cabinets InstallShield (HP1, HP2) et des zips (HP3 à
   HP5) qu'il contient.
2. `planifier(cible, inventaire)` dit, pour chaque fichier de la cible, s'il vient du joueur ou se télécharge.
3. `poser(plan, destination, telecharger)` bâtit le jeu dans un dossier provisoire à côté de la destination, revérifie
   chaque fichier contre la cible, refuse s'il en manque un ou s'il en reste un en trop, puis seulement le met en place.

Les SHA-256 d'un dossier et des fichiers posés se calculent en Rust sur plusieurs cœurs (`accio_lecteurs.Empreintes`,
sans le GIL : cinq fois plus vite que `hashlib` sur un fil) ; le contenu des images, des cabinets et des zips se lit
encore ici.
"""

import hashlib
import json
import shutil
import time
import zipfile
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path, PurePosixPath
from types import TracebackType
from typing import IO, Any, BinaryIO, Self

import accio_lecteurs

from src.core import cab_installshield, disque_tournant, memoire_4go, reglages_graphiques
from src.core.chemins import chemin_relatif_sur
from src.core.disque_iso import EntreeDisque, ImageDisque, ImageIllisible
from src.core.i18n import tr

MORCEAU = 1 << 20
IMAGES = (".iso", ".bin", ".cue", ".img")   # « .img » : CloneCD, des secteurs bruts comme un « .bin »
ENTETES_CABINET = ("data1.hdr", "data1.cab")

# (octets relevés jusqu'ici, octets à relever) ; appelé souvent, il doit rester bon marché.
Progression = Callable[[int, int], None]


class ImportRefuse(Exception):
    """L'import ne peut pas aller au bout. Le message, technique, part au journal ; le joueur lit la phrase de
    `import_fil.pour_le_joueur`."""


class ImportAnnule(ImportRefuse):
    """Le joueur a annulé : rien à lui dire."""


class RefusDit(ImportRefuse):
    """Un refus dont le message, déjà traduit, est fait pour le joueur : la page le montre tel quel."""


# Ce qu'on lit (chemin dans la source), les octets lus, le total.
Releve = Callable[[str, int, int], None]
Annule = Callable[[], bool]


def _jamais() -> bool:
    return False


@dataclass(frozen=True)
class FichierCible:
    """Un fichier de notre jeu tel que publié : chemin dans l'archive (séparateur `/`), taille, SHA-256.

    `somme_pe` : pour un exe, la somme de contrôle qu'il écrit, quand la table la donne (`memoire_4go.avant_le_drapeau`)."""

    chemin: str
    taille: int
    sha256: str
    somme_pe: int | None = None


@dataclass(frozen=True)
class Piece:
    """Un fichier que le joueur possède : d'où il vient (pour le dire) et comment relire son contenu."""

    origine: str
    taille: int
    sha256: str
    lire: Callable[[], Iterator[bytes]] = field(compare=False, repr=False)
    # Le fichier entier sur le disque (source dossier) : il se lit tel quel, sans recopie.
    chemin: Path | None = field(default=None, compare=False, repr=False)
    # `chemin` est dans une extraction du launcher, effacée après l'import : il peut être lié au jeu posé.
    a_nous: bool = field(default=False, compare=False, repr=False)


def lier(source: Path, cible: Path, deja: set[Path]) -> bool:
    """Lien dur de `source` (un fichier du cache du launcher) vers `cible` : aucun octet écrit. Faux si le disque ne
    le permet pas (FAT, exFAT, autre volume) ou si `source` est déjà lié une fois : deux fichiers du jeu liés entre
    eux changeraient ensemble."""
    if source in deja:
        return False
    try:
        cible.hardlink_to(source)
    except OSError:
        return False
    deja.add(source)
    return True


def charger_cible(table: dict[str, Any] | Path, version: str) -> list[FichierCible]:
    """La liste d'une archive publiée, depuis une table d'empreintes (schéma 1 de l'atelier, `archives.<version>`).

    Chaque fichier doit porter son SHA-256 : sans lui, rien du joueur ne pourrait être reconnu à coup sûr."""
    donnees: dict[str, Any] = (json.loads(table.read_text(encoding="utf-8")) if isinstance(table, Path) else table)
    if donnees.get("schema") != 1:
        raise ImportRefuse(f"table d'empreintes de schéma {donnees.get('schema')!r}, seul le schéma 1 est lu")
    archive = donnees.get("archives", {}).get(version)
    if archive is None:
        raise ImportRefuse(f"aucune archive {version} dans la table")
    cible: list[FichierCible] = []
    for f in archive["fichiers"]:
        sha = f.get("sha256")
        if not sha:
            raise ImportRefuse(f"{f['chemin']} : la table n'a pas son SHA-256")
        chemin = PurePosixPath(f["chemin"])
        if not chemin_relatif_sur(f["chemin"]):
            raise ImportRefuse(f"{f['chemin']} : chemin hors du jeu dans la table")
        if chemin.name == reglages_graphiques.NOM_DES_TABLES:
            chemin = chemin.with_name(reglages_graphiques.NOM)
        somme = f.get("somme_pe")
        cible.append(FichierCible(str(chemin), int(f["taille"]), sha.lower(), None if somme is None else int(somme)))
    return cible


def _sha(morceaux: Iterator[bytes], annule: Annule = _jamais) -> tuple[str, int]:
    h = hashlib.sha256()
    taille = 0
    for m in morceaux:
        if annule():
            raise ImportAnnule
        h.update(m)
        taille += len(m)
    return h.hexdigest(), taille


def empreintes(chemins: list[Path], annule: Annule = _jamais,
               avance: Callable[[int, str], None] | None = None) -> list[tuple[str, int]]:
    """(SHA-256, taille) de chaque fichier, dans l'ordre, calculés en Rust par plusieurs fils, ou un seul sur un
    disque dur (`disque_tournant`). `avance` reçoit les
    octets lus et le dernier fichier commencé ; une annulation arrête les fils au bloc suivant. Un fichier illisible
    lève `OSError`, comme une lecture ici."""
    fils = 1 if chemins and disque_tournant.tournant(chemins[0]) else 0       # 0 : les cœurs de la machine
    travail = accio_lecteurs.Empreintes([str(c) for c in chemins], fils)
    while not travail.fini():
        if annule():
            travail.annuler()
        if avance is not None:
            avance(*travail.avance())
        time.sleep(0.02)
    resultats = travail.resultats()
    if annule():
        raise ImportAnnule
    sortie: list[tuple[str, int]] = []
    for sha, taille, erreur in resultats:
        if erreur:
            raise OSError(erreur)
        sortie.append((sha, taille))
    return sortie


def _relatif(chemin: str, racine: Path) -> str:
    try:
        return Path(chemin).relative_to(racine).as_posix()
    except ValueError:
        return chemin


def _morceaux(ouvrir: Callable[[], IO[bytes]]) -> Iterator[bytes]:
    with ouvrir() as flux:
        while bloc := flux.read(MORCEAU):
            yield bloc


def _variante(chemin: Path, rang: int, sommes: tuple[int, ...] = ()) -> Iterator[bytes]:
    """L'exe d'avant le drapeau, relu quand il sert : gardés en mémoire, ceux d'une copie pèseraient plusieurs jeux."""
    yield memoire_4go.lire_avant_le_drapeau(chemin, sommes)[rang]


def _ouvrir_fichier(chemin: Path) -> IO[bytes]:
    return chemin.open("rb")


def _ouvrir_voisin(image: ImageDisque, voisins: dict[str, EntreeDisque], nom: str) -> BinaryIO | None:
    trouve = voisins.get(nom.lower())
    return image.ouvrir(trouve) if trouve is not None else None


class Inventaire:
    """Les fichiers d'une source, avec leur empreinte. Garde la source ouverte jusqu'à `fermer` (ou la fin du `with`) :
    `poser` relit le contenu des pièces retenues."""

    def __init__(self, source: Path, progression: Releve | None = None, annule: Annule = _jamais,
                 a_nous: bool = False) -> None:
        """`a_nous` : `source` est une extraction du launcher (l'archive du joueur), effacée après l'import ; jamais
        un dossier du joueur, que le jeu posé ne doit pas partager."""
        self.source = source
        self._a_nous = a_nous
        self._annule = annule
        self.pieces: list[Piece] = []
        self.illisibles: list[str] = []   # cabinets ou zips que le lecteur n'a pas su ouvrir : signalés, pas bloquants
        self._pile = ExitStack()
        self._fait = 0
        self._progression = progression
        self._cabinets_vus: set[str] = set()
        self._avec_drapeau: list[tuple[str, Path]] = []   # exes à qui le launcher a posé le drapeau 4 Go
        try:
            if source.is_dir():
                self._dossier(source)
            elif source.suffix.lower() in IMAGES:
                self._image(source)
            else:
                raise RefusDit(tr("{} : ni un dossier, ni une image de disque (.iso, .bin, .cue, .img).").format(source.name))
        except BaseException:
            self._pile.close()
            raise

    def __enter__(self) -> Self:
        return self

    def __exit__(self, t: type[BaseException] | None, e: BaseException | None, tb: TracebackType | None) -> None:
        self.fermer()

    def fermer(self) -> None:
        self._pile.close()

    # --- relevé -------------------------------------------------------------------------------------------------

    def _ajouter(self, origine: str, lire: Callable[[], Iterator[bytes]], total: int) -> None:
        sha, taille = _sha(self._suivi(origine, lire(), total), self._annule)
        self.pieces.append(Piece(origine, taille, sha, lire))

    def _suivi(self, origine: str, morceaux: Iterator[bytes], total: int) -> Iterator[bytes]:
        """La progression avance au fil des octets : un seul fichier d'un DVD en pèse plusieurs milliards. Le contenu
        d'un cabinet ou d'un zip se lit en plus de l'archive elle-même, d'où le plafond."""
        for m in morceaux:
            yield m
            self._fait += len(m)
            if self._progression is not None:
                self._progression(origine, min(self._fait, total), total)

    def _premier_du_cabinet(self, dossier: str) -> bool:
        """`data1.hdr` et `data1.cab` désignent le même jeu de cabinets : il ne se relève qu'une fois."""
        cle = dossier.lower()
        if cle in self._cabinets_vus:
            return False
        self._cabinets_vus.add(cle)
        return True

    def _dossier(self, racine: Path) -> None:
        fichiers = sorted(p for p in racine.rglob("*") if p.is_file())
        total = sum(p.stat().st_size for p in fichiers)
        images = self._images_du_dossier(fichiers)
        fichiers = [p for p in fichiers if p not in images]

        def avance(fait: int, courant: str) -> None:
            if self._progression is not None and courant:
                self._progression(_relatif(courant, racine), min(fait, total), total)

        releve = empreintes(fichiers, self._annule, avance)
        for chemin, (sha, taille) in zip(fichiers, releve, strict=True):
            nom = chemin.relative_to(racine).as_posix()
            ouvrir = partial(_ouvrir_fichier, chemin)
            self.pieces.append(Piece(nom, taille, sha, partial(_morceaux, ouvrir), chemin, self._a_nous))
            self._fait += taille
            if chemin.suffix.lower() == ".exe":
                self._avant_le_drapeau(nom, chemin)
            if chemin.name.lower() in ENTETES_CABINET and self._premier_du_cabinet(str(chemin.parent)):
                self._cabinet(nom, partial(cab_installshield.ouvrir, chemin.parent), total)
            elif chemin.suffix.lower() == ".zip":
                self._zip(nom, ouvrir, total)
        for chemin, image in images.items():
            with self._ou_illisible(chemin.name):
                self._contenu_image(image, total, f"{chemin.relative_to(racine).as_posix()} → ")

    @contextmanager
    def _ou_illisible(self, origine: str) -> Iterator[None]:
        """Un contenant abîmé se signale et le reste de la copie se lit. `zipfile` lève selon le défaut : mot de passe,
        compression inconnue, flux zlib, lzma ou zstd corrompu."""
        try:
            yield
        except ImportRefuse:
            raise
        except Exception as erreur:
            self.illisibles.append(f"{origine} : {erreur}")

    def _images_du_dossier(self, fichiers: list[Path]) -> dict[Path, ImageDisque]:
        """Les images de disque rangées dans un dossier (ou dans l'archive du joueur) : leur contenu compte, pas elles.
        Un `.cue` ouvre son `.bin`, qui n'est alors pas lu deux fois ; sans lui, le `.bin` s'ouvre seul. Un `.bin`
        ou un `.img` qui n'est pas une image est un fichier du jeu comme un autre."""
        images: dict[Path, ImageDisque] = {}
        candidats = [p for p in fichiers if p.suffix.lower() in IMAGES and not p.name.startswith("._")]   # « ._ » : macOS
        for chemin in sorted(candidats, key=lambda p: p.suffix.lower() != ".cue"):
            if chemin in images:
                continue
            try:
                image = self._pile.enter_context(ImageDisque(chemin))
            except (ImageIllisible, OSError) as erreur:
                if chemin.suffix.lower() not in (".bin", ".img"):
                    self.illisibles.append(f"{chemin.name} : {erreur}")
                continue
            images[image.chemin] = image
        return images

    def _avant_le_drapeau(self, nom: str, chemin: Path) -> None:
        """Un exe d'un dossier installé par Accio porte le drapeau 4 Go (`memoire_4go`, posé à chaque lancement) :
        l'exe d'avant le drapeau est une pièce de plus, que `poser` écrit à la place du fichier du joueur."""
        try:
            variantes = memoire_4go.lire_avant_le_drapeau(chemin)
        except OSError:
            return
        if variantes:
            self._avec_drapeau.append((nom, chemin))
        for rang, octets in enumerate(variantes):
            self._piece_sans_le_drapeau(nom, octets, partial(_variante, chemin, rang))

    def _piece_sans_le_drapeau(self, nom: str, octets: bytes, lire: Callable[[], Iterator[bytes]]) -> Piece:
        sha, taille = _sha(iter((octets,)))
        piece = Piece(f"{nom} (sans le drapeau 4 Go)", taille, sha, lire)
        self.pieces.append(piece)
        return piece

    def sans_le_drapeau(self, f: FichierCible) -> Piece | None:
        """L'exe `f` retrouvé parmi ceux à qui le launcher a posé le drapeau, avec la somme que la table donne."""
        if f.somme_pe is None:
            return None
        for nom, chemin in self._avec_drapeau:
            try:
                if chemin.stat().st_size != f.taille:
                    continue
                octets = memoire_4go.lire_avant_le_drapeau(chemin, (f.somme_pe,))[-1:]
            except OSError:
                continue
            if octets and hashlib.sha256(octets[0]).hexdigest() == f.sha256:
                return self._piece_sans_le_drapeau(nom, octets[0], partial(_variante, chemin, -1, (f.somme_pe,)))
        return None

    def _image(self, chemin: Path) -> None:
        try:
            image = self._pile.enter_context(ImageDisque(chemin))
            self._contenu_image(image, sum(entree.taille for entree in image.fichiers()))
        except (ImageIllisible, OSError) as erreur:
            raise RefusDit(tr("{} : l'image du disque ne se lit pas, elle est peut-être abîmée ou incomplète.\n"
                              "Vérifiez-la, ou choisissez une autre copie.").format(chemin.name)) from erreur

    def _contenu_image(self, image: ImageDisque, total: int, prefixe: str = "") -> None:
        entrees = image.fichiers()
        par_dossier: dict[str, dict[str, EntreeDisque]] = {}
        for entree in entrees:
            dossier, _, nom = entree.chemin.rpartition("/")
            par_dossier.setdefault(dossier.lower(), {})[nom.lower()] = entree
        for entree in entrees:
            nom_entier = prefixe + entree.chemin
            self._ajouter(nom_entier, partial(image.lire, entree), total)
            dossier, _, nom = entree.chemin.rpartition("/")
            if nom.lower() in ENTETES_CABINET and self._premier_du_cabinet(prefixe + dossier):
                ouvreur = partial(_ouvrir_voisin, image, par_dossier[dossier.lower()])
                self._cabinet(nom_entier, partial(cab_installshield.ouvrir, ouvreur), total)
            elif nom.lower().endswith(".zip"):
                self._zip(nom_entier, partial(image.ouvrir, entree), total)

    def _cabinet(self, origine: str, ouvrir: Callable[[], accio_lecteurs.Cabinet], total: int) -> None:
        with self._ou_illisible(origine):
            cabinet = ouvrir()
            for index, (chemin, _taille, plein) in enumerate(cabinet.fichiers()):
                if plein:
                    self._ajouter(f"{origine} → {chemin}", partial(cabinet.contenu, index), total)

    def _zip(self, origine: str, ouvrir: Callable[[], IO[bytes]], total: int) -> None:
        with self._ou_illisible(origine):
            archive = self._pile.enter_context(zipfile.ZipFile(self._pile.enter_context(ouvrir())))
            for info in archive.infolist():
                if not info.is_dir():
                    self._ajouter(f"{origine} → {info.filename}",
                                  partial(_morceaux, partial(archive.open, info)), total)


@dataclass(frozen=True)
class Plan:
    """Ce que l'import fera : chaque fichier de la cible vient du joueur (avec sa pièce) ou se télécharge."""

    du_joueur: tuple[tuple[FichierCible, Piece], ...]
    a_telecharger: tuple[FichierCible, ...]

    @property
    def octets_a_telecharger(self) -> int:
        return sum(f.taille for f in self.a_telecharger)


def planifier(cible: list[FichierCible], inventaire: Inventaire) -> Plan:
    par_sha: dict[str, Piece] = {}
    for piece in inventaire.pieces:
        par_sha.setdefault(piece.sha256, piece)
    du_joueur: list[tuple[FichierCible, Piece]] = []
    a_telecharger: list[FichierCible] = []
    for f in cible:
        trouvee = par_sha.get(f.sha256) or inventaire.sans_le_drapeau(f)
        if trouvee is not None and trouvee.taille == f.taille:
            du_joueur.append((f, trouvee))
        else:
            a_telecharger.append(f)
    return Plan(tuple(du_joueur), tuple(a_telecharger))


def reconnaitre(table: dict[str, Any], inventaire: Inventaire) -> tuple[bool, str | None]:
    """(c'est bien ce jeu, édition reconnue ou None) d'après les clés `commun` et `signature` de la table.

    Jamais d'après l'empreinte de l'image entière : deux pressages d'un même disque diffèrent (IMPORT_1.6 § 5)."""
    possedes = {p.sha256 for p in inventaire.pieces}
    jeu = all(f["sha256"] in possedes for f in table.get("commun", []))
    for identifiant, edition in table.get("editions", {}).items():
        signature = edition.get("signature", [])
        if signature and all(f["sha256"] in possedes for f in signature):
            return jeu, str(identifiant)
    return jeu, None


# Pour un fichier à télécharger : l'écrire dans le chemin donné (le dossier parent existe). Le contrôle de l'empreinte
# est fait ensuite par `poser`, l'appelant n'a pas à le refaire.
Telecharger = Callable[[FichierCible, Path], None]


def _destination_de(racine: Path, f: FichierCible) -> Path:
    return racine.joinpath(*PurePosixPath(f.chemin).parts)


def poser(plan: Plan, destination: Path, telecharger: Telecharger,
          progression: Progression | None = None, annule: Annule = _jamais,
          verification: Progression | None = None) -> None:
    """Bâtit le jeu dans `<destination>.import`, le revérifie en entier, puis le met en place sous `destination`.

    Une pièce tirée d'une extraction du launcher y est liée (`lier`) plutôt que recopiée : sur le disque d'un joueur,
    les écritures font l'essentiel de la durée de l'import (IMPORT_1.6 § 13).

    `destination` ne doit pas exister : un import ne remplace jamais un jeu déjà là. En cas d'échec, le dossier
    provisoire est effacé et rien d'autre n'a bougé."""
    if destination.exists():
        raise RefusDit(tr("Le dossier {} existe déjà : un import ne remplace jamais un jeu présent.").format(destination))
    provisoire = destination.with_name(destination.name + ".import")
    if provisoire.exists():
        shutil.rmtree(provisoire)
    total = sum(f.taille for f, _ in plan.du_joueur) + plan.octets_a_telecharger
    fait = 0
    lies: set[Path] = set()
    try:
        for f, piece in plan.du_joueur:
            cible = _destination_de(provisoire, f)
            cible.parent.mkdir(parents=True, exist_ok=True)
            if piece.a_nous and piece.chemin is not None and lier(piece.chemin, cible, lies):
                fait += f.taille
                if progression is not None:
                    progression(fait, total)
                continue
            with cible.open("wb") as sortie:
                for bloc in piece.lire():
                    if annule():
                        raise ImportAnnule
                    sortie.write(bloc)
                    fait += len(bloc)
                    if progression is not None:
                        progression(fait, total)
        for f in plan.a_telecharger:
            if annule():
                raise ImportAnnule
            cible = _destination_de(provisoire, f)
            cible.parent.mkdir(parents=True, exist_ok=True)
            telecharger(f, cible)
            fait += f.taille
            if progression is not None:
                progression(fait, total)
        _verifier(provisoire, [f for f, _ in plan.du_joueur] + list(plan.a_telecharger), annule, verification)
        provisoire.rename(destination)
    except BaseException:
        shutil.rmtree(provisoire, ignore_errors=True)
        raise


def _verifier(racine: Path, attendus: list[FichierCible], annule: Annule, progression: Progression | None) -> None:
    """Chaque fichier de la cible, à l'octet, et rien d'autre."""
    par_chemin = {PurePosixPath(f.chemin).as_posix().lower(): f for f in attendus}
    presents = {p.relative_to(racine).as_posix().lower(): p for p in racine.rglob("*") if p.is_file()}
    en_trop = sorted(set(presents) - set(par_chemin))
    manquants = sorted(set(par_chemin) - set(presents))
    if en_trop or manquants:
        raise ImportRefuse(f"{len(manquants)} fichier(s) manquant(s), {len(en_trop)} en trop "
                           f"({', '.join((manquants + en_trop)[:3])})")
    total = sum(f.taille for f in attendus)
    cles = list(par_chemin)
    suivre = None if progression is None else lambda fait, _courant: progression(min(fait, total), total)
    for cle, (sha, taille) in zip(cles, empreintes([presents[c] for c in cles], annule, suivre), strict=True):
        f = par_chemin[cle]
        if sha != f.sha256 or taille != f.taille:
            raise ImportRefuse(f"{f.chemin} : contenu différent de la cible")
    if progression is not None:
        progression(total, total)
