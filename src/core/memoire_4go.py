"""4 Go d'adresses pour les jeux 32 bits : le drapeau « Large Address Aware ».

Les exécutables de HP1 à HP7 partie 2 sont des programmes 32 bits SANS ce drapeau (atelier,
`notes/CACHE_ET_CONFIG.md`) : Windows les borne à 2 Go d'adresses, quelle que
soit la mémoire du PC. Avec lui, ils reçoivent 4 Go sous Windows 64 bits (et sous
Wine), préalable aux packs HD de HP5 et HP6.

Un bit de l'en-tête PE (`IMAGE_FILE_LARGE_ADDRESS_AWARE`, 0x20 des
caractéristiques COFF) et la somme de contrôle de l'en-tête optionnel,
recalculée comme `CheckSumMappedFile`. Posé juste avant chaque lancement :
une mise à jour ou une réparation qui remet l'exe d'origine le perd, le
lancement suivant le remet. Le launcher ne vérifie que la PRÉSENCE des
fichiers (`fichiers_essentiels`) : l'exe modifié n'y passe pas pour abîmé.

Seulement pour les jeux de `JEUX`, chacun lancé avec le drapeau et vu
démarrer : un exe qui vérifierait sa propre intégrité refuserait de partir.

Le même passage marque l'exe des jeux de `FIXES` « à ne pas déplacer » : quand
Windows force la randomisation des images (Exploit Protection, désactivé par
défaut), il déplace HP.exe, qui meurt en 0xC0000005 pendant son chargement,
avant toute ligne de journal (rapport d'un joueur, reproduit).
"""

import logging
import struct
from pathlib import Path

from src.core.ecriture_atomique import ecrire_octets_atomique

log = logging.getLogger(__name__)

# Jeux lancés avec le drapeau, vus démarrer, adresse 0x90000000 accessible (essais du
# 2026-10-26). PAS hp7b : sa protection refuse l'exe modifié (« Impossible d'activer un
# module de sécurité requis (13000) »).
JEUX: frozenset[str] = frozenset({"hp1", "hp2", "hp3", "hp4", "hp5", "hp6", "hp7a"})

# L'exe a une table de relocation et ne supporte pas d'être déplacé. HP1 seul : les autres
# n'ont pas de table, Windows ne peut pas les déplacer.
FIXES: frozenset[str] = frozenset({"hp1"})

_LAA = 0x0020
_SANS_RELOCATION = 0x0001          # IMAGE_FILE_RELOCS_STRIPPED
_I386 = 0x014C
_TAILLE_MAX = 64 * 1024 * 1024     # les huit exes font moins de 20 Mo


def _entete(donnees: bytes) -> tuple[int, int] | None:
    """(position des caractéristiques COFF, position de la somme de contrôle),
    ou None si ce n'est pas un exécutable 32 bits x86 lisible."""
    if len(donnees) < 0x40 or donnees[:2] != b"MZ":
        return None
    pe = struct.unpack_from("<I", donnees, 0x3C)[0]
    if pe + 24 + 68 > len(donnees) or donnees[pe:pe + 4] != b"PE\0\0":
        return None
    machine = struct.unpack_from("<H", donnees, pe + 4)[0]
    if machine != _I386:
        return None
    return pe + 22, pe + 24 + 64


def _marque_fixe(donnees: bytes, caract: int) -> bool:
    """Le launcher a-t-il marqué cet exe « à ne pas déplacer » ? Un éditeur qui retire la table de
    relocation vide aussi son entrée du répertoire de données : les deux ensemble viennent d'ici."""
    entree = struct.unpack_from("<I", donnees, 0x3C)[0] + 24 + 96 + 5 * 8
    if not caract & _SANS_RELOCATION or entree + 8 > len(donnees):
        return False
    return bool(struct.unpack_from("<I", donnees, entree + 4)[0])


def somme_de_controle(donnees: bytes, position: int) -> int:
    """La somme de l'en-tête optionnel, champ lui-même compté à zéro
    (algorithme de `CheckSumMappedFile`).

    La somme des mots de 16 bits repliée sur elle-même vaut leur somme modulo
    0xFFFF (65 536 ≡ 1), donc le fichier lu comme UN entier, modulo 0xFFFF.
    Le tuple de 9 millions d'entiers d'avant coûtait 240 ms et près de 400 Mo
    pour l'exe de HP8, au clic sur JOUER ; 43 ms ainsi (grand audit du
    2026-11-02, résultat identique sur les exes des jeux)."""
    tampon = bytearray(donnees)
    tampon[position:position + 4] = b"\0\0\0\0"
    total = int.from_bytes(tampon, "little")
    plie = total % 0xFFFF or (0xFFFF if total else 0)
    return (plie + len(donnees)) & 0xFFFFFFFF


def _caracteristiques(exe: Path) -> int | None:
    """Les caractéristiques COFF, ou None si le fichier n'est pas un exe 32 bits lisible."""
    try:
        with open(exe, "rb") as f:
            donnees = f.read(4096)
    except OSError:
        return None
    pos = _entete(donnees)
    if pos is None:
        return None
    return int(struct.unpack_from("<H", donnees, pos[0])[0])


def a_le_drapeau(exe: Path) -> bool | None:
    """Vrai/faux, ou None si le fichier n'est pas un exe 32 bits lisible."""
    caract = _caracteristiques(exe)
    return None if caract is None else bool(caract & _LAA)


def poser(exe: Path, oui: bool = True, fixe: bool = False) -> bool:
    """Pose (ou retire) le drapeau, et la marque « à ne pas déplacer » si `fixe`. Vrai si l'exe l'a désormais dans l'état
    voulu ; faux s'il est illisible, pas 32 bits, ou pas inscriptible. Ne lève
    jamais : sans le drapeau, le jeu tourne comme avant."""
    try:
        if exe.stat().st_size > _TAILLE_MAX:
            return False
        donnees = bytearray(exe.read_bytes())
    except OSError:
        log.warning("4 Go : %s illisible", exe, exc_info=True)
        return False
    pos = _entete(bytes(donnees[:4096]))
    if pos is None:
        return False
    caract = struct.unpack_from("<H", donnees, pos[0])[0]
    voulu = (caract | _LAA | (_SANS_RELOCATION if fixe else 0)) if oui else _d_origine(bytes(donnees), caract)
    if voulu == caract:
        return True
    struct.pack_into("<H", donnees, pos[0], voulu)
    struct.pack_into("<I", donnees, pos[1], somme_de_controle(bytes(donnees), pos[1]))
    try:
        ecrire_octets_atomique(exe, bytes(donnees))
    except OSError:
        log.warning("4 Go : %s non inscriptible", exe, exc_info=True)
        return False
    log.info("4 Go : drapeau %s sur %s%s", "posé" if oui else "retiré", exe.name,
             ", exe marqué à ne pas déplacer" if oui and fixe else "")
    return True


def _d_origine(donnees: bytes, caract: int) -> int:
    """Les caractéristiques sans ce que `poser` y a mis."""
    return caract & ~(_LAA | (_SANS_RELOCATION if _marque_fixe(donnees, caract) else 0))


def avant_le_drapeau(donnees: bytes, sommes: tuple[int, ...] = ()) -> tuple[bytes, ...]:
    """L'exe tel qu'il était avant `poser`, si `donnees` porte le drapeau ; sinon rien.

    `poser` recalcule la somme de contrôle ; celle d'avant n'est pas gardée. Deux candidats, donc : la somme à zéro
    (cas de HP.exe et hppoa.exe, retrouvés à l'octet le 2026-12-10, atelier `notes/IMPORT_1.6.md` § 11) et la somme
    recalculée sans le drapeau (un exe dont l'éditeur avait posé la bonne). `sommes` en ajoute d'autres : celle
    qu'écrivait l'exe de notre archive quand elle n'est ni zéro ni la bonne (hp7.exe de hp7-v1.4 : 0x0030D5BF écrite,
    0x003041CD calculée ; la table d'import la donne, `somme_pe`). L'import d'un dossier installé par Accio reconnaît
    ainsi l'exe du joueur à l'empreinte de notre archive, au lieu de le télécharger."""
    if len(donnees) > _TAILLE_MAX:
        return ()
    pos = _entete(donnees[:4096])
    if pos is None:
        return ()
    caract = struct.unpack_from("<H", donnees, pos[0])[0]
    if not caract & _LAA:
        return ()
    sans = bytearray(donnees)
    struct.pack_into("<H", sans, pos[0], _d_origine(donnees, caract))
    struct.pack_into("<I", sans, pos[1], 0)
    a_zero = bytes(sans)
    variantes = [a_zero]
    for somme in (somme_de_controle(a_zero, pos[1]), *sommes):
        struct.pack_into("<I", sans, pos[1], somme & 0xFFFFFFFF)
        variantes.append(bytes(sans))
    return tuple(variantes)


def lire_avant_le_drapeau(exe: Path, sommes: tuple[int, ...] = ()) -> tuple[bytes, ...]:
    """`avant_le_drapeau` d'un fichier : l'en-tête d'abord, le reste seulement s'il porte le drapeau (un installeur
    de plusieurs gigaoctets est un `.exe` aussi)."""
    if exe.stat().st_size > _TAILLE_MAX or not a_le_drapeau(exe):
        return ()
    return avant_le_drapeau(exe.read_bytes(), sommes)


def appliquer(jeu: str, exe: Path) -> None:
    """Avant un lancement : le drapeau pour les jeux vus avec."""
    # L'en-tête d'abord (4 Ko) : `poser` relit tout l'exe, 18 Mo pour rien à
    # chaque lancement une fois le drapeau en place.
    if jeu not in JEUX:
        return
    fixe = jeu in FIXES
    voulu = _LAA | (_SANS_RELOCATION if fixe else 0)
    caract = _caracteristiques(exe)
    if caract is not None and caract & voulu != voulu:
        poser(exe, fixe=fixe)
