"""Un pack de textures HD pris par le joueur, d'où il veut : un zip ou un dossier (issue #69).

Le correctif sait déjà les montrer (« Textures HD », `TextureReplace`) : dans `accio_remplacements`, à côté de
l'exe, chaque `.dds` dont le nom finit par l'empreinte d'une texture du jeu prend sa place. Ce module ne fait
que poser ces fichiers, et les retirer. Le launcher n'héberge ni ne propose aucun pack.

Seuls sortent de la source les fichiers qui portent ce nom et l'en-tête DDS ; leur dossier est ignoré, donc un
chemin piégé dans un zip ne mène nulle part. Le pack se prépare dans un dossier voisin et prend la place de
l'ancien d'un coup : un échec ou une annulation laisse l'ancien intact.
"""

import logging
import re
import shutil
import zipfile
import zlib
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import IO

from src.core.config import Config
from src.core.extractors import verifier_la_place
from src.core.game_data import GameData

log = logging.getLogger(__name__)

REGLAGE = "textures_hd"
DOSSIER = "accio_remplacements"
_NOM = re.compile(r".*_[0-9a-f]{16}\.dds", re.IGNORECASE)
_BLOC = 1 << 20
_ILLISIBLE = (OSError, zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, NotImplementedError, ValueError)


class SansTexture(Exception):
    """La source se lit, mais ne contient aucune texture que le correctif reconnaisse."""


class SourceIllisible(Exception):
    """Le zip ou le dossier ne se lit pas (abîmé, protégé par un mot de passe, disque absent)."""


@dataclass(frozen=True)
class _Texture:
    nom: str
    taille: int
    ouvrir: Callable[[], IO[bytes]]


def gere(game: GameData) -> bool:
    return REGLAGE in game.fix_settings


def dossier(game: GameData, config: Config) -> Path:
    return (config.install_path / game.executable).parent / DOSSIER


def _a_nous(ou: Path) -> list[Path]:
    try:
        return [f for f in ou.iterdir() if _NOM.fullmatch(f.name)]
    except OSError:
        return []


def compter(ou: Path) -> int:
    """Les textures du pack posé, 0 sans pack."""
    return len(_a_nous(ou))


def _lire(f: Path) -> IO[bytes]:
    return f.open("rb")


def _textures(source: Path, pile: ExitStack, annule: Callable[[], bool]) -> list[_Texture]:
    """Celles de la source, une par nom (la première). `pile` garde le zip ouvert le temps de la copie."""
    trouvees: dict[str, _Texture] = {}
    if source.is_dir():
        for f in source.rglob("*"):
            if annule():
                break
            if _NOM.fullmatch(f.name) and f.is_file():
                trouvees.setdefault(f.name.lower(), _Texture(f.name, f.stat().st_size, partial(_lire, f)))
        return list(trouvees.values())
    z = pile.enter_context(zipfile.ZipFile(source))
    for info in z.infolist():
        nom = info.filename.replace("\\", "/").rsplit("/", 1)[-1]
        if _NOM.fullmatch(nom):
            trouvees.setdefault(nom.lower(), _Texture(nom, info.file_size, partial(z.open, info)))
    return list(trouvees.values())


def installer(source: Path, ou: Path, progres: Callable[[int], None] = lambda _pour_mille: None,
              annule: Callable[[], bool] = lambda: False) -> int:
    """Pose le pack de `source` dans `ou`, à la place de celui qui y est. Rend le nombre de textures, 0 si on
    a annulé. Lève `SansTexture`, `SourceIllisible`, ou `OSError` quand c'est le dossier du jeu qui refuse."""
    neuf = ou.with_name(ou.name + ".nouveau")
    shutil.rmtree(neuf, ignore_errors=True)
    try:
        return _installer(source, ou, neuf, progres, annule)
    finally:
        shutil.rmtree(neuf, ignore_errors=True)


def _installer(source: Path, ou: Path, neuf: Path, progres: Callable[[int], None], annule: Callable[[], bool]) -> int:
    with ExitStack() as pile:
        try:
            textures = _textures(source, pile, annule)
        except _ILLISIBLE as exc:
            raise SourceIllisible(str(exc)) from exc
        total = sum(t.taille for t in textures)
        verifier_la_place(total, ou)
        neuf.mkdir(parents=True)
        fait = 0
        for t in textures:
            for copie in _copier(t, neuf / t.nom):
                fait += copie
                progres(min(1000, fait * 1000 // max(1, total)))
                if annule():
                    return 0
    posees = compter(neuf)
    if annule():
        return 0
    if not posees:
        raise SansTexture(source.name)
    _echanger(neuf, ou)
    log.info("Pack de textures : %d posées dans %s, depuis %s", posees, ou, source.name)
    return posees


def _copier(t: _Texture, cible: Path) -> Iterator[int]:
    """Copie une texture, et rend au fil de l'eau les octets écrits ; un fichier qui n'est pas un DDS est passé."""
    try:
        flux = t.ouvrir()
        bloc = flux.read(_BLOC)
    except _ILLISIBLE as exc:
        raise SourceIllisible(str(exc)) from exc
    with flux:
        if not bloc.startswith(b"DDS "):
            log.warning("Pack de textures : %s n'est pas une texture DDS, passé", t.nom)
            return
        with cible.open("wb") as sortie:
            while bloc:
                sortie.write(bloc)
                yield len(bloc)
                try:
                    bloc = flux.read(_BLOC)
                except _ILLISIBLE as exc:
                    raise SourceIllisible(str(exc)) from exc


def _echanger(neuf: Path, ou: Path) -> None:
    ancien = ou.with_name(ou.name + ".ancien")
    shutil.rmtree(ancien, ignore_errors=True)
    if ou.exists():
        ou.rename(ancien)
    try:
        neuf.rename(ou)
    except OSError:
        if ancien.exists():
            ancien.rename(ou)
        raise
    shutil.rmtree(ancien, ignore_errors=True)


def retirer(ou: Path) -> None:
    """Enlève les textures du pack, et son dossier s'il ne contient rien d'autre. `OSError` si un fichier est pris."""
    for f in _a_nous(ou):
        f.unlink()
    if ou.is_dir() and not any(ou.iterdir()):
        ou.rmdir()
