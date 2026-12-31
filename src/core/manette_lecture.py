"""Lire la manette pour naviguer dans le launcher.

La manette PRODUIT les touches du clavier (`src/ui/manette_nav.py`). Ce module
ne fait que lire et ne touche à aucun widget : la logique se teste sans manette
ni Qt.

- Windows : WinMM (`joyGetPosEx`), qui voit TOUTES les manettes, PlayStation
  comprises, là où XInput ne voit que les Xbox. Le tout premier appel coûte
  15-17 ms (d'où `prechauffer`) ; mesures : ARCHITECTURE_CORE.md. Il n'est
  interrogé que si Windows liste un périphérique de jeu (`peripheriques_de_jeu`) :
  sans manette, le launcher le sondait pour rien, et s'y est arrêté (#132).
- Linux : `/dev/input/js*`, lu sans attendre. Les numéros de boutons y suivent
  l'ordre des codes evdev (sud, est, nord, ouest, L1, R1…) pour `xpad` comme
  pour `hid-playstation` : croix et A valent 0 tous les deux. Les axes se
  retrouvent par leur code (`JSIOCGAXMAP`), pas par leur rang. Un périphérique
  refusé (droits) : abstention muette.

Numéros WinMM VUS sur une DS4 (054C:09CC) : carré 1, croix 2, rond 3,
triangle 4, L1 5, R1 6 ; croix directionnelle sur le POV ; stick droit vertical
sur R. Une manette Xbox (disposition documentée de Windows, PAS VUE) : A 1, B 2,
LB 5, RB 6. Toute autre manette suit la disposition Xbox.
"""

import ctypes
import logging
import os
import struct
import sys
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

# Les actions, dans les mots du launcher. Les directions répètent quand on les
# tient (comme une touche du clavier) ; les autres ne partent qu'à l'appui.
VALIDER = "valider"
RETOUR = "retour"
HAUT, BAS, GAUCHE, DROITE = "haut", "bas", "gauche", "droite"
PRECEDENT, SUIVANT = "precedent", "suivant"
DIRECTIONS = frozenset({HAUT, BAS, GAUCHE, DROITE})

SONY = 0x054C

# Stick : une direction s'allume au-delà de 60 % de la course et ne s'éteint
# qu'en deçà de 40 % — sans cet écart, un stick tenu près du seuil
# clignoterait et ferait défiler les jeux tout seul.
SEUIL_ALLUME = 0.60
SEUIL_ETEINT = 0.40
# En diagonale, l'autre axe doit dépasser la direction allumée d'autant pour la
# remplacer (même raison : pas de bascule au bruit).
MARGE_AXE = 0.15
# Stick droit : rien sous 25 % (un stick au repos n'est jamais à zéro : la DS4
# de Ludo reposait à 31 743 sur 65 535, soit -3 %).
ZONE_MORTE_DEFILEMENT = 0.25


@dataclass(frozen=True)
class Etat:
    """Ce que la manette dit À L'INSTANT, dans les mots du launcher."""
    appuis: frozenset[str] = frozenset()
    stick_x: float = 0.0          # stick gauche, -1 (gauche) … 1 (droite)
    stick_y: float = 0.0          # stick gauche, -1 (haut) … 1 (bas)
    defilement: float = 0.0       # stick droit vertical, -1 (haut) … 1 (bas)


def fusionner(etats: list[Etat]) -> Etat:
    """Plusieurs manettes branchées : chacune peut naviguer."""
    if not etats:
        return Etat()
    if len(etats) == 1:
        return etats[0]

    def plus_fort(valeurs: Iterable[float]) -> float:
        return max(valeurs, key=abs)
    return Etat(
        appuis=frozenset().union(*(e.appuis for e in etats)),
        stick_x=plus_fort(e.stick_x for e in etats),
        stick_y=plus_fort(e.stick_y for e in etats),
        defilement=plus_fort(e.defilement for e in etats),
    )


def directions_du_stick(x: float, y: float, avant: frozenset[str]) -> frozenset[str]:
    """La direction que montre le stick gauche, une seule à la fois.

    L'axe le plus poussé l'emporte : en diagonale, le launcher ne saurait pas
    quoi faire de deux flèches à la fois. `avant` donne l'hystérésis, sur le
    seuil ET sur le choix de l'axe : la direction allumée tient tant que
    l'autre axe ne la dépasse pas de `MARGE_AXE`, sinon un stick tenu pile en
    diagonale alternait droite et bas au bruit près, un appui à chaque bascule.
    """
    tenue = next(iter(avant & DIRECTIONS), None)
    if tenue is not None:
        sur_x = tenue in (GAUCHE, DROITE)
        propre, autre = (x, y) if sur_x else (y, x)
        bon_sens = propre > 0 if tenue in (DROITE, BAS) else propre < 0
        if bon_sens and abs(propre) >= SEUIL_ETEINT and abs(autre) < abs(propre) + MARGE_AXE:
            return frozenset({tenue})
    axe_x = abs(x) >= abs(y)
    valeur = x if axe_x else y
    direction = (DROITE if valeur > 0 else GAUCHE) if axe_x else (BAS if valeur > 0 else HAUT)
    seuil = SEUIL_ETEINT if direction in avant else SEUIL_ALLUME
    return frozenset({direction}) if abs(valeur) >= seuil else frozenset()


def defilement_utile(valeur: float) -> float:
    """Le stick droit, zone morte retirée, rendu entre -1 et 1."""
    if abs(valeur) < ZONE_MORTE_DEFILEMENT:
        return 0.0
    signe = 1.0 if valeur > 0 else -1.0
    return signe * (abs(valeur) - ZONE_MORTE_DEFILEMENT) / (1.0 - ZONE_MORTE_DEFILEMENT)


@dataclass
class Repetition:
    """Transforme des états successifs en actions, comme un clavier.

    Une action part à l'APPUI (jamais au relâchement) ; une direction tenue
    repart après `DELAI`, puis toutes les `CADENCE` secondes. `reprendre`
    oublie ce qui est déjà enfoncé : au retour d'un jeu, le bouton qu'on tenait
    encore ne doit pas agir dans le launcher.
    """
    DELAI = 0.40
    CADENCE = 0.11
    _tenus: frozenset[str] = frozenset()
    _stick: frozenset[str] = frozenset()
    _prochaine: dict[str, float] = field(default_factory=dict)

    def reprendre(self, etat: Etat) -> None:
        self._stick = directions_du_stick(etat.stick_x, etat.stick_y, frozenset())
        # Noté comme déjà tenu : pas de front, et sans échéance, pas de répétition.
        self._tenus = etat.appuis | self._stick
        self._prochaine = {}

    def actions(self, etat: Etat, maintenant: float) -> list[str]:
        self._stick = directions_du_stick(etat.stick_x, etat.stick_y, self._stick)
        tenus = etat.appuis | self._stick
        faites: list[str] = []
        for action in sorted(tenus):
            if action not in self._tenus:
                faites.append(action)
                if action in DIRECTIONS:
                    self._prochaine[action] = maintenant + self.DELAI
            elif action in DIRECTIONS and maintenant >= self._prochaine.get(action, maintenant + 1):
                faites.append(action)
                self._prochaine[action] = maintenant + self.CADENCE
        for action in self._tenus - tenus:
            self._prochaine.pop(action, None)
        self._tenus = tenus
        return faites


# ──────────────────── Windows : WinMM ────────────────────

JOY_RETURNALL = 0xFF
JOYERR_NOERROR = 0
POV_CENTRE = 0xFFFF


class _JOYINFOEX(ctypes.Structure):
    _fields_ = [(nom, ctypes.c_uint32) for nom in (
        "dwSize", "dwFlags", "dwXpos", "dwYpos", "dwZpos", "dwRpos", "dwUpos", "dwVpos",
        "dwButtons", "dwButtonNumber", "dwPOV", "dwReserved1", "dwReserved2")]


class _JOYCAPSW(ctypes.Structure):
    _fields_ = [
        ("wMid", ctypes.c_uint16), ("wPid", ctypes.c_uint16),
        ("szPname", ctypes.c_wchar * 32),
        ("wXmin", ctypes.c_uint32), ("wXmax", ctypes.c_uint32),
        ("wYmin", ctypes.c_uint32), ("wYmax", ctypes.c_uint32),
        ("wZmin", ctypes.c_uint32), ("wZmax", ctypes.c_uint32),
        ("wNumButtons", ctypes.c_uint32),
        ("wPeriodMin", ctypes.c_uint32), ("wPeriodMax", ctypes.c_uint32),
        ("wRmin", ctypes.c_uint32), ("wRmax", ctypes.c_uint32),
        ("wUmin", ctypes.c_uint32), ("wUmax", ctypes.c_uint32),
        ("wVmin", ctypes.c_uint32), ("wVmax", ctypes.c_uint32),
        ("wCaps", ctypes.c_uint32), ("wMaxAxes", ctypes.c_uint32),
        ("wNumAxes", ctypes.c_uint32), ("wMaxButtons", ctypes.c_uint32),
        ("szRegKey", ctypes.c_wchar * 32), ("szOEMVxD", ctypes.c_wchar * 260),
    ]


@dataclass(frozen=True)
class Disposition:
    """Quels bits de `dwButtons` portent quelle action."""
    valider: int
    retour: int
    precedent: int = 4      # L1 / LB
    suivant: int = 5        # R1 / RB


PLAYSTATION = Disposition(valider=1, retour=2)    # croix 2, rond 3 (bits 1, 2)
XBOX = Disposition(valider=0, retour=1)           # A 1, B 2


def _normaliser(valeur: int, mini: int, maxi: int) -> float:
    if maxi <= mini:
        return 0.0
    return max(-1.0, min(1.0, (valeur - mini) * 2.0 / (maxi - mini) - 1.0))


def directions_du_pov(pov: int) -> frozenset[str]:
    """La croix directionnelle, en centièmes de degré depuis le haut (0xFFFF : rien).

    Une diagonale compte pour la direction la plus proche (un pouce posé de
    travers ne doit pas changer de jeu ET de bouton) ; 45° pile vont au sens
    des aiguilles d'une montre.
    """
    if pov == POV_CENTRE or pov >= 36000:
        return frozenset()
    return frozenset({(HAUT, DROITE, BAS, GAUCHE)[((pov + 4500) // 9000) % 4]})


def etat_winmm(info: _JOYINFOEX, caps: _JOYCAPSW, disposition: Disposition) -> Etat:
    """Un relevé WinMM rendu dans les mots du launcher. Pur : testable sans manette."""
    boutons = info.dwButtons
    appuis = set(directions_du_pov(info.dwPOV))
    for action, bit in ((VALIDER, disposition.valider), (RETOUR, disposition.retour),
                        (PRECEDENT, disposition.precedent), (SUIVANT, disposition.suivant)):
        if boutons & (1 << bit):
            appuis.add(action)
    return Etat(
        appuis=frozenset(appuis),
        stick_x=_normaliser(info.dwXpos, caps.wXmin, caps.wXmax),
        stick_y=_normaliser(info.dwYpos, caps.wYmin, caps.wYmax),
        defilement=_normaliser(info.dwRpos, caps.wRmin, caps.wRmax),
    )


# (page, usage) HID d'un périphérique de jeu : manette, joystick, multi-axes ; et les pages « simulation »
# (volant, manche d'avion) et « jeu » en entier. Large exprès : un de trop revient à sonder WinMM comme avant.
_USAGES_DE_JEU = frozenset({(1, 4), (1, 5), (1, 8)})
_PAGES_DE_JEU = frozenset({2, 5})
_RIM_TYPEHID, _RIDI_DEVICEINFO = 2, 0x2000000B


class _RAWINPUTDEVICELIST(ctypes.Structure):
    _fields_ = [("hDevice", ctypes.c_void_p), ("dwType", ctypes.c_uint32)]


class _RID_DEVICE_INFO(ctypes.Structure):
    # Seule la branche HID de l'union est lue ; `reste` lui donne la taille de la plus grande (clavier).
    _fields_ = [("cbSize", ctypes.c_uint32), ("dwType", ctypes.c_uint32),
                ("vendeur", ctypes.c_uint32), ("produit", ctypes.c_uint32), ("version", ctypes.c_uint32),
                ("page", ctypes.c_uint16), ("usage", ctypes.c_uint16), ("reste", ctypes.c_uint32 * 2)]


def est_de_jeu(page: int, usage: int) -> bool:
    return page in _PAGES_DE_JEU or (page, usage) in _USAGES_DE_JEU


def peripheriques_de_jeu() -> frozenset[str] | None:
    """Les manettes que Windows liste (« 054C:09CC »), sans les ouvrir ; None s'il ne répond pas."""
    if sys.platform != "win32":
        return None
    u32 = ctypes.WinDLL("user32")
    u32.GetRawInputDeviceList.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32), ctypes.c_uint32]
    u32.GetRawInputDeviceList.restype = ctypes.c_uint32
    u32.GetRawInputDeviceInfoW.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p,
                                           ctypes.POINTER(ctypes.c_uint32)]
    u32.GetRawInputDeviceInfoW.restype = ctypes.c_uint32
    echec, taille = 0xFFFFFFFF, ctypes.sizeof(_RAWINPUTDEVICELIST)
    combien = ctypes.c_uint32()
    if u32.GetRawInputDeviceList(None, ctypes.byref(combien), taille) == echec:
        return None
    # De la marge : un périphérique branché entre les deux appels ferait refuser le second.
    combien.value += 16
    liste = (_RAWINPUTDEVICELIST * combien.value)()
    lus = u32.GetRawInputDeviceList(liste, ctypes.byref(combien), taille)
    if lus == echec:
        return None
    trouves = set()
    for element in liste[:lus]:
        if element.dwType != _RIM_TYPEHID:
            continue
        info = _RID_DEVICE_INFO(ctypes.sizeof(_RID_DEVICE_INFO))
        place = ctypes.c_uint32(ctypes.sizeof(info))
        if u32.GetRawInputDeviceInfoW(element.hDevice, _RIDI_DEVICEINFO, ctypes.byref(info),
                                      ctypes.byref(place)) in (0, echec):
            continue                 # débranché entre-temps
        if est_de_jeu(info.page, info.usage):
            trouves.add(f"{info.vendeur:04X}:{info.produit:04X}")
    return frozenset(trouves)


def manette_branchee(dossier: Path = Path("/dev/input")) -> bool:
    """Une manette est-elle là, maintenant ? Sans l'ouvrir ni la lire."""
    if sys.platform == "win32":
        return bool(peripheriques_de_jeu())
    return any(dossier.glob("js*"))


class LecteurWindows:
    """Les manettes WinMM. Les emplacements sont re-sondés chaque seconde
    (une manette branchée en cours de route) ; entre-temps, seuls les
    emplacements occupés sont lus."""
    EMPLACEMENTS = 16
    RESONDE = 1.0
    # Déclarés ici : sous `mypy --platform linux`, le corps de `__init__` est
    # inatteignable et ne typerait plus rien.
    _winmm: ctypes.CDLL
    _manettes: dict[int, tuple[_JOYCAPSW, Disposition]]
    _sonde_a: float
    _verrou: threading.Lock
    _vus: frozenset[str] | None

    def __init__(self) -> None:
        if sys.platform != "win32":     # aussi pour mypy --platform linux
            raise OSError("Windows seulement")
        self._winmm = ctypes.WinDLL("winmm")
        self._manettes = {}
        self._vus = None
        self._sonde_a = -1.0
        self._verrou = threading.Lock()

    def _lire_un(self, ident: int) -> _JOYINFOEX | None:
        info = _JOYINFOEX(ctypes.sizeof(_JOYINFOEX), JOY_RETURNALL)
        if self._winmm.joyGetPosEx(ident, ctypes.byref(info)) != JOYERR_NOERROR:
            return None
        return info

    def _sonder(self) -> None:
        vus = peripheriques_de_jeu()
        if vus is not None and vus != self._vus:
            log.info("Manettes listées par Windows : %s", ", ".join(sorted(vus)) or "aucune")
        self._vus = vus
        if vus is not None and not vus:
            self._manettes = {}
            return
        trouvees: dict[int, tuple[_JOYCAPSW, Disposition]] = {}
        for ident in range(self.EMPLACEMENTS):
            if self._lire_un(ident) is None:
                continue
            connue = self._manettes.get(ident)
            if connue is not None:
                trouvees[ident] = connue
                continue
            caps = _JOYCAPSW()
            if self._winmm.joyGetDevCapsW(ident, ctypes.byref(caps), ctypes.sizeof(caps)):
                continue
            disposition = PLAYSTATION if caps.wMid == SONY else XBOX
            log.info("Manette %d : %04X:%04X, %d boutons, navigation %s", ident, caps.wMid,
                     caps.wPid, caps.wNumButtons,
                     "PlayStation" if disposition is PLAYSTATION else "Xbox")
            trouvees[ident] = (caps, disposition)
        self._manettes = trouvees

    def prechauffer(self) -> None:
        """Le premier appel de WinMM coûte 17 ms : à payer hors du fil de l'interface."""
        with self._verrou:
            self._sonder()

    def nombre(self) -> int:
        return len(self._manettes)

    def lire(self, maintenant: float) -> Etat:
        with self._verrou:
            if maintenant - self._sonde_a >= self.RESONDE:
                self._sonde_a = maintenant
                self._sonder()
            etats = []
            for ident, (caps, disposition) in list(self._manettes.items()):
                info = self._lire_un(ident)
                if info is None:
                    del self._manettes[ident]   # débranchée : le prochain sondage la reverra
                    continue
                etats.append(etat_winmm(info, caps, disposition))
            return fusionner(etats)


# ──────────────────── Linux : /dev/input/js* ────────────────────

JS_EVENT_BUTTON = 0x01
JS_EVENT_AXIS = 0x02
JS_EVENT_INIT = 0x80
_EVENEMENT = struct.Struct("<IhBB")        # temps, valeur, type, numéro
JSIOCGAXMAP = 0x80406A32                   # _IOR('j', 0x32, __u8[ABS_CNT = 0x40])
ABS_X, ABS_Y, ABS_RY = 0x00, 0x01, 0x04
ABS_HAT0X, ABS_HAT0Y = 0x10, 0x11
# Boutons dans l'ordre evdev : BTN_SOUTH, BTN_EAST, BTN_NORTH, BTN_WEST, BTN_TL, BTN_TR.
_BOUTONS_JS = {0: VALIDER, 1: RETOUR, 4: PRECEDENT, 5: SUIVANT}


@dataclass
class ManetteJs:
    """Une manette `/dev/input/jsN` : ce qu'on en sait, mis à jour à chaque événement."""
    axes: dict[int, int]                 # rang de l'axe → code ABS_*
    boutons: dict[int, bool] = field(default_factory=dict)
    valeurs: dict[int, int] = field(default_factory=dict)     # code ABS_* → valeur

    def appliquer(self, donnees: bytes) -> None:
        """Des événements bruts, tels que `read` les rend. Pur : testable sans manette."""
        utile = len(donnees) - len(donnees) % _EVENEMENT.size
        for _temps, valeur, type_, numero in _EVENEMENT.iter_unpack(donnees[:utile]):
            type_ &= ~JS_EVENT_INIT
            if type_ == JS_EVENT_BUTTON:
                self.boutons[numero] = bool(valeur)
            elif type_ == JS_EVENT_AXIS and numero in self.axes:
                self.valeurs[self.axes[numero]] = valeur

    def etat(self) -> Etat:
        appuis = {action for numero, action in _BOUTONS_JS.items() if self.boutons.get(numero)}
        hat_x, hat_y = self.valeurs.get(ABS_HAT0X, 0), self.valeurs.get(ABS_HAT0Y, 0)
        if hat_x:                       # une diagonale : l'horizontale l'emporte
            appuis.add(DROITE if hat_x > 0 else GAUCHE)
        elif hat_y:
            appuis.add(BAS if hat_y > 0 else HAUT)
        return Etat(
            appuis=frozenset(appuis),
            stick_x=self.valeurs.get(ABS_X, 0) / 32767,
            stick_y=self.valeurs.get(ABS_Y, 0) / 32767,
            defilement=self.valeurs.get(ABS_RY, 0) / 32767,
        )


class LecteurLinux:
    RESONDE = 1.0

    def __init__(self, dossier: Path = Path("/dev/input")) -> None:
        self._dossier = dossier
        self._ouvertes: dict[str, tuple[int, ManetteJs]] = {}
        self._refusees: set[str] = set()
        self._sonde_a = -1.0
        self._verrou = threading.Lock()

    def _ouvrir(self, chemin: Path) -> None:
        try:
            # O_BINARY : sans effet sous Linux, mais la suite lit aussi un faux js sous Windows.
            fd = os.open(chemin, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
        except OSError:
            self._refusees.add(str(chemin))     # droits : on n'insiste pas
            return
        axes: dict[int, int] = {}
        try:
            import fcntl
            carte = bytearray(0x40)
            fcntl.ioctl(fd, JSIOCGAXMAP, carte)  # type: ignore[attr-defined, unused-ignore]  # Linux seul
            axes = {rang: code for rang, code in enumerate(carte)}
        except (OSError, ImportError):
            axes = {0: ABS_X, 1: ABS_Y}         # sans la carte, le stick gauche suffit
        log.info("Manette %s ouverte pour la navigation", chemin.name)
        self._ouvertes[str(chemin)] = (fd, ManetteJs(axes=axes))

    def _sonder(self) -> None:
        try:
            presents = {str(p) for p in self._dossier.glob("js*")}
        except OSError:
            presents = set()
        for chemin in list(self._ouvertes):
            if chemin not in presents:
                os.close(self._ouvertes.pop(chemin)[0])
        self._refusees &= presents
        for chemin in sorted(presents - set(self._ouvertes) - self._refusees):
            self._ouvrir(Path(chemin))

    def prechauffer(self) -> None:
        with self._verrou:
            self._sonder()

    def nombre(self) -> int:
        return len(self._ouvertes)

    def lire(self, maintenant: float) -> Etat:
        with self._verrou:
            if maintenant - self._sonde_a >= self.RESONDE:
                self._sonde_a = maintenant
                self._sonder()
            etats = []
            for chemin, (fd, manette) in list(self._ouvertes.items()):
                try:
                    while donnees := os.read(fd, _EVENEMENT.size * 64):
                        manette.appliquer(donnees)
                except BlockingIOError:
                    pass
                except OSError:                 # débranchée entre deux sondages
                    os.close(fd)
                    del self._ouvertes[chemin]
                    continue
                etats.append(manette.etat())
            return fusionner(etats)


class LecteurMuet:
    """Ni WinMM ni /dev/input : aucune manette, jamais d'erreur."""
    def prechauffer(self) -> None:
        pass

    def nombre(self) -> int:
        return 0

    def lire(self, maintenant: float) -> Etat:
        return Etat()


def lecteur() -> LecteurWindows | LecteurLinux | LecteurMuet:
    """Le lecteur de la plateforme. Ne lève jamais."""
    try:
        if sys.platform == "win32":
            return LecteurWindows()
        if sys.platform.startswith("linux"):
            return LecteurLinux()
    except OSError as exc:
        log.info("Navigation à la manette indisponible : %s", exc)
    return LecteurMuet()
