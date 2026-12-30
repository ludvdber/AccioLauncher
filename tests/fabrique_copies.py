"""Images de disque, zips et cabinets fabriqués pour les tests d'import et leurs amorces de fuzz.

Sans pytest : la CI du fuzz (`tests/fuzz/amorces.py`) ne l'installe pas."""

import hashlib
import io
import struct
import zipfile
import zlib
from pathlib import Path


SECTEUR = 2048
SYNC = b"\x00" + b"\xff" * 10 + b"\x00"   # en tête d'un secteur brut


def enreg(nom: bytes, secteur: int, octets: int, dossier: bool) -> bytes:
    corps = struct.pack("<BBIIII7sBBBHHB", 0, 0, secteur, int.from_bytes(secteur.to_bytes(4, "little"), "big"),
                        octets, int.from_bytes(octets.to_bytes(4, "little"), "big"), bytes(7),
                        2 if dossier else 0, 0, 0, 1, 256, len(nom)) + nom
    corps += b"\0" * (len(corps) % 2)   # longueur paire, comme la norme le veut
    return bytes([len(corps)]) + corps[1:]


def faire_iso(fichiers: dict[str, bytes], joliet: bool = True) -> bytes:
    """Une petite image ISO 9660 à un niveau de dossier (`DOSSIER/NOM` permis), avec ou sans arbre Joliet."""
    dossiers = sorted({c.split("/")[0] for c in fichiers if "/" in c})
    racine_s, sous_s = 20, 21
    premier_fichier = sous_s + len(dossiers)
    places: dict[str, int] = {}
    s = premier_fichier
    for chemin, donnees in fichiers.items():
        places[chemin] = s
        s += max(1, -(-len(donnees) // SECTEUR))

    def nom(n: str) -> bytes:
        return n.encode("utf-16-be") if joliet else (n.upper() + (";1" if "." in n else "")).encode()

    def contenu_dossier(soi: int, parent: int, entrees: list[tuple[str, int, int, bool]]) -> bytes:
        d = enreg(b"\0", soi, SECTEUR, True) + enreg(b"\1", parent, SECTEUR, True)
        for n, sect, octets, est_dossier in entrees:
            d += enreg(nom(n), sect, octets, est_dossier)
        return d.ljust(SECTEUR, b"\0")

    racine = [(d, sous_s + i, SECTEUR, True) for i, d in enumerate(dossiers)]
    racine += [(c, places[c], len(v), False) for c, v in fichiers.items() if "/" not in c]
    image = bytearray(s * SECTEUR)
    image[racine_s * SECTEUR:(racine_s + 1) * SECTEUR] = contenu_dossier(racine_s, racine_s, racine)
    for i, d in enumerate(dossiers):
        enfants = [(c.split("/", 1)[1], places[c], len(v), False) for c, v in fichiers.items() if c.startswith(d + "/")]
        image[(sous_s + i) * SECTEUR:(sous_s + i + 1) * SECTEUR] = contenu_dossier(sous_s + i, racine_s, enfants)
    for chemin, donnees in fichiers.items():
        image[places[chemin] * SECTEUR:places[chemin] * SECTEUR + len(donnees)] = donnees
    descripteur = bytearray(SECTEUR)
    descripteur[0], descripteur[1:6] = (2 if joliet else 1), b"CD001"
    if joliet:
        descripteur[88:91] = b"%/E"
    descripteur[156:190] = enreg(b"\0", racine_s, SECTEUR, True)[:34]
    image[16 * SECTEUR:17 * SECTEUR] = descripteur
    fin = bytearray(SECTEUR)
    fin[0], fin[1:6] = 255, b"CD001"
    image[17 * SECTEUR:18 * SECTEUR] = fin
    return bytes(image)


def en_bin(iso: bytes) -> bytes:
    """Les secteurs de 2048 octets en secteurs bruts MODE1/2352 (synchro, en-tête, données, code correcteur nul)."""
    sortie = bytearray()
    for i in range(0, len(iso), SECTEUR):
        sortie += SYNC + bytes(3) + b"\x01" + iso[i:i + SECTEUR] + bytes(288)
    return bytes(sortie)


def sha(donnees: bytes) -> str:
    return hashlib.sha256(donnees).hexdigest()


def un_zip(fichiers: dict[str, bytes]) -> bytes:
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as z:
        for n, v in fichiers.items():
            z.writestr(n, v)
    return tampon.getvalue()


# --- Un cabinet InstallShield 6 fabriqué ---------------------------------------------------------------------------

SIGNATURE_CABINET, TAILLE_FICHIER = 0x28635349, 0x57
DRAPEAU_COMPRESSE, LIEN_PRECEDENT = 4, 1
DESC, TABLE = 20, 0x300
MAILLON = 0x280        # après les deux fois 71 listes chaînées du descripteur


def deflate(donnees: bytes) -> bytes:
    c = zlib.compressobj(9, zlib.DEFLATED, -zlib.MAX_WBITS)
    return c.compress(donnees) + c.flush()


def bloc(donnees: bytes) -> bytes:
    return struct.pack("<H", len(donnees)) + donnees


def cabinet(dossier: Path, fichiers: list[dict], groupe: bytes = b"") -> Path:
    """`data1.hdr` et `data1.cab`. Un fichier : nom, stocke, taille, et au besoin drapeaux, lien (index)."""
    dossier.mkdir(parents=True, exist_ok=True)
    volume = bytearray(struct.pack("<I", SIGNATURE_CABINET).ljust(DESC + 64, b"\0"))
    noms, entrees = bytearray(b"\0" * 8), b""
    debut_noms = 4 + len(fichiers) * TAILLE_FICHIER      # une entrée de dossiers, puis les fichiers
    dossier_vide = debut_noms
    for f in fichiers:
        nom_pos = debut_noms + len(noms)
        noms += f["nom"].encode("cp1252") + b"\0"
        position = len(volume)
        volume += f["stocke"]
        e = bytearray(TAILLE_FICHIER)
        struct.pack_into("<H3Q16s", e, 0, f.get("drapeaux", DRAPEAU_COMPRESSE), f["taille"], len(f["stocke"]),
                         position, bytes(16))
        struct.pack_into("<IH", e, 0x3A, nom_pos, 0)
        struct.pack_into("<IIBH", e, 0x4C, f.get("lien", 0), 0, LIEN_PRECEDENT if "lien" in f else 0, 1)
        entrees += bytes(e)
    desc = bytearray(TABLE)
    struct.pack_into("<9I", desc, 0x0C, TABLE, 0, 0, 0, 1, 0, 0, len(fichiers), 4)
    if groupe:
        struct.pack_into("<I", desc, 0x3E, MAILLON)
        desc[MAILLON:MAILLON + len(groupe)] = groupe
    tete = struct.pack("<5I", SIGNATURE_CABINET, 0x01006000, 0, DESC, len(desc))
    (dossier / "data1.hdr").write_bytes(tete + desc + struct.pack("<I", dossier_vide) + entrees + noms)
    (dossier / "data1.cab").write_bytes(volume)
    return dossier


BON = {"nom": "Core.u", "stocke": bloc(deflate(b"noyau" * 100)), "taille": 500}
