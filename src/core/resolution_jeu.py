"""La taille de l'image de HP1, HP2 et HP4 à HP6 : la plus grande que l'écran permet, ou celle
choisie. Et le plein écran de HP3 à la taille de l'écran entier (`appliquer_plein_ecran`).

HP4 à HP6 (2026-11-13) : la taille va dans l'ini de leur correctif, choisie parmi les
modes de l'écran (`modes_ecran` : HP5 et HP6 s'arrêtent au démarrage sur une taille
que la carte n'affiche pas), et le rang de résolution du menu de HP5 et HP6 est remis
à 0 dans le registre (`Resolution.registre`). Leur correctif suréchantillonne ENSUITE
cette taille (`SSAAFactor`) : la taille choisie ici est celle de l'écran, le
suréchantillonnage n'y change rien.

Règles (mesures et récit : ARCHITECTURE_CORE.md) :

- les clés viennent du CATALOGUE (`resolution`, `[WinDrv.WindowsClient]
  WindowedViewportX/Y` chez HP1 et HP2), pas d'ici ;
- **écrite à CHAQUE lancement**, comme les `ini_patches` : Alt+Entrée et le
  menu vidéo du jeu changent ces clés ;
- **jamais le plein écran** (`StartupFullscreen` n'est pas touché) ;
- par défaut, l'écran entier quand le correctif remplit l'écran (`FillScreen`,
  `place_pour`), sinon la zone de travail moins le cadre de la fenêtre
  (`AdjustWindowRectExForDpi`) ;
- **jamais plus grand que la place disponible** : on replie, sans effacer le
  choix, qui revaudra sur le grand écran ;
- HP4 à HP7 (2026-11-25) : l'écran est celui que le joueur a choisi pour le jeu (`[Accio.Window] Monitor`
  du correctif, réglage « Écran du jeu », `ecran_du_jeu`), l'écran principal sinon ou s'il est débranché,
  comme le fait le correctif : un jeu envoyé sur l'écran 4K y prend la 4K et ses modes.
"""

import ctypes
import logging
import re
import sys
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path, PureWindowsPath
from typing import TYPE_CHECKING

from src.core import game_registry as registre
from src.core import reglages_correctif
from src.core.config import Config
from src.core.catalogue_blocs import ChoixRegistre, IniPatch, Resolution
from src.core.game_data import GameData
from src.core.lecture_ini import lire_lignes
from src.core.pre_launch import ecrire_cle_ini, resolve_safe_path
from src.core.reglages_table import REGLAGES

if TYPE_CHECKING:
    from PyQt6.QtGui import QScreen

log = logging.getLogger(__name__)

# Les tailles proposées en plus de « celle de l'écran », de la plus grande à la
# plus petite. Seules celles qui tiennent dans l'écran sont montrées.
COURANTES: tuple[tuple[int, int], ...] = (
    (3840, 2160), (3440, 1440), (2560, 1600), (2560, 1440), (2560, 1080),
    (1920, 1200), (1920, 1080), (1680, 1050), (1600, 900), (1440, 900),
    (1366, 768), (1280, 720),
)
# En deçà, les menus de HP2 (GUIScale réglé par le catalogue) ne tiennent plus.
_MINIMUM = (1024, 600)
_FORMAT = re.compile(r"^(\d{3,5})x(\d{3,5})$")


def lire(choix: str) -> tuple[int, int] | None:
    """« 2560x1440 » → (2560, 1440) ; None si ce n'est pas une taille plausible."""
    m = _FORMAT.match(choix.strip()) if isinstance(choix, str) else None
    if m is None:
        return None
    taille = int(m.group(1)), int(m.group(2))
    if taille[0] < _MINIMUM[0] or taille[1] < _MINIMUM[1] or max(taille) > 16384:
        return None
    return taille


def ecrire(taille: tuple[int, int]) -> str:
    return f"{taille[0]}x{taille[1]}"


def tient(taille: tuple[int, int], place: tuple[int, int] | None) -> bool:
    return place is None or (taille[0] <= place[0] and taille[1] <= place[1])


def voulue(choix: str, place: tuple[int, int] | None,
           modes: Iterable[tuple[int, int]] | None = None) -> tuple[int, int] | None:
    """La taille à écrire : le choix s'il tient dans la place (et, `modes` donnés, si
    l'écran sait l'afficher), sinon la place.

    None : ni choix valable, ni place connue — on ne touche à rien plutôt que
    d'écrire une taille inventée.
    """
    taille = lire(choix)
    if taille is not None and tient(taille, place) and (modes is None or taille in set(modes)):
        return taille
    return place


def proposees(place: tuple[int, int] | None,
              modes: Iterable[tuple[int, int]] | None = None) -> list[tuple[int, int]]:
    """Les tailles qui tiennent dans la place, sans la place elle-même, de la plus grande à la plus petite.

    `modes` : les seules tailles que le jeu accepte (HP4-HP6 : les modes de l'écran,
    `modes_ecran`) ; sans eux, les tailles courantes.
    """
    candidates = COURANTES if modes is None else sorted(set(modes), reverse=True)
    return [t for t in candidates if t != place and tient(t, place)
            and t[0] >= _MINIMUM[0] and t[1] >= _MINIMUM[1]]


@lru_cache(maxsize=8)
def modes_ecran(numero: int = 0) -> list[tuple[int, int]] | None:
    """Les tailles d'image que l'écran `\\\\.\\DISPLAY<numero>` sait afficher (0 : l'écran principal), en
    couleurs 32 bits ; un écran inconnu donne l'écran principal.

    Demandées une fois : l'énumération prend 42 ms, à chaque ouverture des réglages de HP4 à
    HP6 (2026-11-16). Un écran branché ou retiré les fait relire (`oublier_les_modes`).

    HP5 et HP6 cherchent leur taille de départ parmi les modes de la carte et
    s'ARRÊTENT au démarrage s'ils ne la trouvent pas (« Couldn't find base display
    mode », lu dans hp6.exe le 2026-11-13) : seules celles-ci se proposent. None
    hors de Windows (sous Wine, la liste est celle de Wine, lue par le jeu).
    """
    if sys.platform != "win32":
        return None
    try:
        mode = _devmode()
        tailles: set[tuple[int, int]] = set()
        i = 0
        nom = _nom_ecran(numero)
        while ctypes.windll.user32.EnumDisplaySettingsW(nom, i, ctypes.byref(mode)):
            if mode.dmBitsPerPel == 32:
                tailles.add((int(mode.dmPelsWidth), int(mode.dmPelsHeight)))
            i += 1
    except (AttributeError, OSError):
        return None
    if not tailles and numero:
        return modes_ecran(0)          # écran débranché : le correctif prend l'écran de Windows
    return sorted(tailles, reverse=True) or None


def _devmode() -> ctypes.Structure:
    """Un DEVMODEW vide, prêt pour EnumDisplaySettingsW (Windows seulement)."""
    from ctypes import wintypes

    class _DevMode(ctypes.Structure):
        # DEVMODEW jusqu'à dmDisplayFrequency : assez pour la position, la taille et la profondeur.
        _fields_ = [("dmDeviceName", wintypes.WCHAR * 32), ("dmSpecVersion", wintypes.WORD),
                    ("dmDriverVersion", wintypes.WORD), ("dmSize", wintypes.WORD),
                    ("dmDriverExtra", wintypes.WORD), ("dmFields", wintypes.DWORD),
                    ("dmPosition", wintypes.LONG * 2), ("dmDisplayOrientation", wintypes.DWORD),
                    ("dmDisplayFixedOutput", wintypes.DWORD), ("dmColor", ctypes.c_short),
                    ("dmDuplex", ctypes.c_short), ("dmYResolution", ctypes.c_short),
                    ("dmTTOption", ctypes.c_short), ("dmCollate", ctypes.c_short),
                    ("dmFormName", wintypes.WCHAR * 32), ("dmLogPixels", wintypes.WORD),
                    ("dmBitsPerPel", wintypes.DWORD), ("dmPelsWidth", wintypes.DWORD),
                    ("dmPelsHeight", wintypes.DWORD), ("dmDisplayFlags", wintypes.DWORD),
                    ("dmDisplayFrequency", wintypes.DWORD)]

    mode = _DevMode()
    mode.dmSize = ctypes.sizeof(_DevMode)
    return mode


def _origine_ecran(numero: int) -> tuple[int, int] | None:
    """Le coin haut gauche de `\\\\.\\DISPLAY<numero>` sur le bureau, en pixels réels, tel que Windows l'affiche
    (ENUM_CURRENT_SETTINGS) ; None hors Windows, pour l'écran principal ou un écran absent."""
    if sys.platform != "win32" or numero <= 0:
        return None
    try:
        mode = _devmode()
        if not ctypes.windll.user32.EnumDisplaySettingsW(_nom_ecran(numero), -1, ctypes.byref(mode)):
            return None
    except (AttributeError, OSError):
        return None
    return int(mode.dmPosition[0]), int(mode.dmPosition[1])


def _nom_ecran(numero: int) -> str | None:
    """Le nom Windows de l'écran choisi (`\\\\.\\DISPLAY2`), None pour l'écran principal."""
    return f"\\\\.\\DISPLAY{numero}" if numero > 0 else None


def _ecran_qt(numero: int) -> QScreen | None:
    """Le QScreen de l'écran choisi, l'écran principal sinon ; None sans application Qt.

    Retrouvé par la position que Windows donne à `\\\\.\\DISPLAY<numero>` : Qt garde le coin haut gauche de
    chaque écran en pixels réels. Le nom ne suffit pas : Qt 6.11 nomme l'écran par son modèle (« PHL
    276E8V »), pas « \\\\.\\DISPLAY2 » (séance du 2026-11-27 : l'écran 4K rendait la place de l'écran 1440p).
    """
    try:
        from PyQt6.QtGui import QGuiApplication
    except ImportError:
        return None
    if QGuiApplication.instance() is None:
        return None
    if numero > 0:
        ecrans = QGuiApplication.screens()
        if (origine := _origine_ecran(numero)) is not None:
            for ecran in ecrans:
                coin = ecran.geometry().topLeft()
                if (coin.x(), coin.y()) == origine:
                    return ecran
        fin = f"DISPLAY{numero}"
        for ecran in ecrans:
            if ecran.name().upper().endswith(fin):
                return ecran
    return QGuiApplication.primaryScreen()


# La taille du jeu tel que livré, sans nous : 640 × 480 partout sauf Quidditch (pas de `screen.cli`).
_TAILLES_LIVREES = {"qwc": (800, 600)}


def taille_livree(game: GameData) -> tuple[int, int]:
    return _TAILLES_LIVREES.get(game.id, (640, 480))


_INI_TAILLE = (reglages_correctif.NOM_INI, reglages_correctif.INI_QUIDDITCH)
# [Accio.Window] Monitor du correctif (2026-11-24) : 0 = l'écran de Windows.
_MONITOR = re.compile(r"^\s*Monitor\s*=\s*(\d+)", re.IGNORECASE | re.MULTILINE)


def ecran_du_jeu(game: GameData, config: Config) -> int:
    """Le numéro de l'écran choisi pour ce jeu (réglage « Écran du jeu »), 0 sans choix ou sans correctif."""
    if game.resolution is None or not du_correctif(game.resolution):
        return 0
    ini = _ini(game, config)
    try:
        texte = "\n".join(lire_lignes(ini)[0])   # lu une fois (règle 140)
    except OSError:
        return 0
    m = _MONITOR.search(texte)
    if m is None or not reglages_correctif.dll_connait(ini, REGLAGES["ecran_jeu"]):
        return 0                          # une DLL plus ancienne ignore Monitor : le jeu reste sur l'écran de Windows
    return min(int(m.group(1)), 16)


def oublier_les_modes() -> None:
    """Les écrans ont changé : la prochaine demande relit les modes."""
    modes_ecran.cache_clear()


def du_correctif(spec: Resolution) -> bool:
    """La taille va-t-elle dans l'ini du correctif (`[Accio.Game]`) : HP4 à HP6 (`d3d9.ini`), Quidditch (`d3d8.ini`) ?"""
    return PureWindowsPath(spec.file).name.lower() in _INI_TAILLE


def _ini(game: GameData, config: Config) -> Path:
    """L'ini du correctif qui porte la taille, à côté de l'exécutable."""
    nom = PureWindowsPath(game.resolution.file).name if game.resolution else reglages_correctif.NOM_INI
    return config.install_path / Path(game.executable).parent / nom


# WS_OVERLAPPEDWINDOW : le cadre que le moteur donne à sa fenêtre.
_STYLE_FENETRE = 0x00CF0000


def cadre(dpi: int) -> tuple[int, int]:
    """(largeur, hauteur) qu'ajoute le cadre d'une fenêtre, à cette mise à l'échelle.

    Demandé à Windows ; ailleurs (Wine n'est pas appelé d'ici), le cadre de
    Windows 11 mesuré à 96 ppp (16 × 39), mis à l'échelle.
    """
    if sys.platform == "win32":
        try:
            from ctypes import wintypes
            r = wintypes.RECT(0, 0, 1000, 1000)
            if ctypes.windll.user32.AdjustWindowRectExForDpi(
                    ctypes.byref(r), _STYLE_FENETRE, False, 0, dpi):
                return r.right - r.left - 1000, r.bottom - r.top - 1000
        except (AttributeError, OSError):
            pass
    return round(16 * dpi / 96), round(39 * dpi / 96)


def dans_le_cadre(travail: tuple[int, int], dpi: int) -> tuple[int, int] | None:
    """La plus grande image dont la fenêtre, cadre compris, tient dans `travail`."""
    marge = cadre(dpi)
    taille = travail[0] - marge[0], travail[1] - marge[1]
    return taille if taille[0] >= _MINIMUM[0] and taille[1] >= _MINIMUM[1] else None


_REMPLIT = re.compile(r"^\s*FillScreen\s*=\s*(\d+)", re.IGNORECASE | re.MULTILINE)


def remplit_l_ecran(game: GameData, config: Config) -> bool:
    """Le correctif du jeu ôte-t-il le cadre d'une image à la taille de l'écran ?

    Le `winmm.dll` du correctif (HP1, HP2 ; `FillScreen=1` par défaut) retire
    le cadre de la fenêtre quand l'image couvre l'écran, et la pose sur
    l'écran entier, barre des tâches cachée (VU sur HP1 le 2026-10-07). Avec
    lui, la taille par défaut est celle de l'ÉCRAN ; sans lui (archive
    d'avant), celle qui tient avec le cadre. Lu dans le dossier du jeu, et
    non déclaré au catalogue : c'est l'archive installée qui décide.
    """
    if sys.platform != "win32":
        return False                      # sous Wine, la fenêtre est celle de Wine
    dossier = config.install_path / Path(game.executable).parent
    if not (dossier / "winmm.dll").is_file():
        return False
    try:
        texte = "\n".join(lire_lignes(dossier / "winmm.ini")[0])   # lu une fois (règle 140)
    except OSError:
        return True                       # sans ini, la DLL prend ses défauts
    m = _REMPLIT.search(texte)
    return m is None or int(m.group(1)) != 0


def ecran_entier(numero: int = 0) -> tuple[int, int] | None:
    """La taille de l'écran entier (`numero` : DISPLAY<numero>, 0 : le principal), en pixels réels ; None
    sans affichage."""
    ecran = _ecran_qt(numero)
    if ecran is None:
        return None
    g, ratio = ecran.geometry(), ecran.devicePixelRatio()
    taille = round(g.width() * ratio), round(g.height() * ratio)
    return taille if taille[0] > 0 and taille[1] > 0 else None


def place_pour(game: GameData, config: Config) -> tuple[int, int] | None:
    """La plus grande image pour CE jeu : l'écran entier si son correctif le remplit."""
    if game.resolution is not None and du_correctif(game.resolution):
        numero = ecran_du_jeu(game, config)
        return ecran_entier(numero) if sans_bordure(game, config) else place_disponible(numero)
    return ecran_entier() if remplit_l_ecran(game, config) else place_disponible()


# WindowStyle du correctif de HP4 à HP6 : 1 = sans bordure sur tout l'écran (livré), 4 = sans
# bordure à la taille de l'image ; 2 et 3 = une fenêtre à cadre.
_STYLE = re.compile(r"^\s*WindowStyle\s*=\s*(\d+)", re.IGNORECASE | re.MULTILINE)


def sans_bordure(game: GameData, config: Config) -> bool:
    """Le correctif de ce jeu ouvre-t-il une fenêtre SANS cadre (la place est alors l'écran entier) ?"""
    ini = _ini(game, config)
    try:
        texte = "\n".join(lire_lignes(ini)[0])   # lu une fois (règle 140)
    except OSError:
        return True                       # sans ini, le correctif prend son défaut : 1
    m = _STYLE.search(texte)
    return m is None or int(m.group(1)) in (1, 4)


def modes_pour(game: GameData, config: Config) -> list[tuple[int, int]] | None:
    """Les seules tailles que ce jeu accepte : les modes de SON écran pour HP4 à HP6, sinon toutes."""
    if game.resolution is not None and du_correctif(game.resolution):
        return modes_ecran(ecran_du_jeu(game, config))
    return None


def place_disponible(numero: int = 0) -> tuple[int, int] | None:
    """La plus grande image qui tient à l'écran (`numero` : DISPLAY<numero>, 0 : le principal), en PIXELS RÉELS.

    Zone de travail (sans la barre des tâches) moins le cadre de la fenêtre.
    Pixels réels et non logiques : le jeu est lancé avec la couche DPI (règle
    104), il voit donc l'écran tel qu'il est. À 150 %, Qt annonce 1707×960 pour
    un écran 2560×1440. None sans affichage.
    """
    ecran = _ecran_qt(numero)
    if ecran is None:
        return None
    g, ratio = ecran.availableGeometry(), ecran.devicePixelRatio()
    travail = round(g.width() * ratio), round(g.height() * ratio)
    if travail[0] <= 0 or travail[1] <= 0:
        return None
    return dans_le_cadre(travail, round(96 * ratio))


def appliquer_plein_ecran(game: GameData, config: Config,
                          ecran: tuple[int, int] | None) -> tuple[int, int] | None:
    """HP3 : la taille de l'écran entier dans les clés du plein écran (`fullscreen_size`).

    Le moteur se rabat sur 800×600 après un plantage de `SetRes` et l'écrit dans
    son ini ; le catalogue y remet donc 1920×1080 à chaque lancement (patchs
    d'ini). Sur un écran plus grand, l'image restait en 1920×1080 (Ludo,
    2026-11-04, écran 2560×1440). Écrite APRÈS les patchs : la taille de
    l'écran l'emporte, le 1920×1080 ne reste qu'écran inconnu. Rend la taille
    écrite, ou None.
    """
    spec = game.plein_ecran
    if spec is None or ecran is None:
        return None
    ok = all(ecrire_cle_ini(IniPatch(file=spec.file, section=spec.section, key=cle,
                                     value=str(valeur)), game, config)
             for cle, valeur in ((spec.width, ecran[0]), (spec.height, ecran[1])))
    return ecran if ok else None


def taille_pour(choix: str, place: tuple[int, int] | None,
                modes: Iterable[tuple[int, int]] | None) -> tuple[int, int] | None:
    """La taille à écrire pour un jeu qui n'accepte que `modes` (None : tout) : le choix, sinon la
    place, sinon le plus grand mode qui tient dans la place (une fenêtre à cadre n'a pas la
    taille d'un mode)."""
    taille = voulue(choix, place, modes)
    if modes is None or taille is None:
        return taille
    connus = set(modes)
    if taille in connus:
        return taille
    return next((t for t in sorted(connus, reverse=True) if tient(t, place)), None)


def appliquer(game: GameData, config: Config, place: tuple[int, int] | None,
              confirmer: registre.Confirmer | None = None) -> tuple[int, int] | None:
    """Écrit la taille voulue dans l'ini du jeu ; rend celle écrite, ou None.

    HP4 à HP6 (2026-11-13, Ludo : « HP6 était flou, je n'étais pas en 1440p ») : la
    taille va dans `[Accio.Game] Width/Height` du correctif, choisie parmi les modes
    de l'écran ; HP5 et HP6 ont aussi leur rang de résolution remis à 0 dans le
    registre (`Resolution.registre`), sans quoi le choix de leur menu l'emporte.
    """
    spec = game.resolution
    if spec is None:
        return None
    correctif = du_correctif(spec)
    taille = taille_pour(config.resolution_jeu.get(game.id, ""), place,
                         modes_ecran(ecran_du_jeu(game, config)) if correctif else None)
    if taille is None:
        log.info("Résolution de %s non réglée : écran inconnu", game.id)
        return None
    if correctif:
        ok = _ecrire_correctif(game, config, spec, taille)
        if ok and spec.registre is not None:
            _remettre_rang(spec.registre, confirmer)
        return taille if ok else None
    ok = all(ecrire_cle_ini(IniPatch(file=spec.file, section=spec.section, key=cle,
                                     value=str(valeur)), game, config)
             for cle, valeur in ((spec.width, taille[0]), (spec.height, taille[1])))
    return taille if ok else None


def _ecrire_correctif(game: GameData, config: Config, spec: Resolution, taille: tuple[int, int]) -> bool:
    """La taille dans l'ini du correctif, en place (ses commentaires, ses CRLF et le dossier des
    captures en UTF-8 restent tels quels) ; seulement si elle change."""
    ini = resolve_safe_path(spec.file, game, config)
    if ini is None or not ini.is_file():
        return False
    try:
        for cle, valeur in ((spec.width, taille[0]), (spec.height, taille[1])):
            reglages_correctif.poser_valeur(ini, spec.section, cle, str(valeur))
    except (OSError, ValueError):
        log.warning("Résolution de %s non écrite dans %s", game.id, ini, exc_info=True)
        return False
    return True


def _remettre_rang(choix: ChoixRegistre, confirmer: registre.Confirmer | None) -> None:
    """Le rang de résolution du menu du jeu remis à celui de la taille du correctif.

    Le registre n'est écrit que si le rang diffère, et en prévenant (règle 69) ;
    un refus laisse le jeu à la taille de son menu, rien de plus.
    """
    if not registre.disponible():
        return
    actuel = registre.lire_valeurs(choix.root, choix.key, [choix.value], choix.view).get(choix.value)
    if actuel is None or actuel == choix.valeur:
        return    # jamais choisi dans le menu : le jeu prend déjà la taille du correctif
    if not registre.ecrire_valeurs(choix.root, choix.key, {choix.value: choix.valeur}, choix.view,
                                   confirmer=confirmer):
        log.info("Rang de résolution laissé à %s (%s)", actuel, choix.key)
