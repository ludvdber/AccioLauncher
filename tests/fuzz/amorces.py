"""Les amorces (corpus de départ) des cibles de tests/fuzz/.

    python tests/fuzz/amorces.py corpus      # crée corpus/<cible>/…

Des entrées VALIDES, pour que les mutations atteignent le cœur des lecteurs au
lieu de s'arrêter au premier octet d'en-tête : les sauvegardes fabriquées par les
tests du Folio (leurs fabriques sont appelées, pas recopiées), un vrai fichier de
langue, une vraie forme de réponse GitHub, des INI comme les écrivent les jeux,
et des noms d'archive piégés.
"""

import io
import json
import sys
import tempfile
import zipfile
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RACINE))


def _sauvegardes() -> dict[str, bytes]:
    amorces: dict[str, bytes] = {}
    essais = {
        "hp1": lambda m: m._paquet_harry({"Health": 70, "Beans": 813}, {1: True, 2: False}),
        "hp2": lambda m: m.sauvegarde(dragees=3, cartes=(7,)),
        "hp3": lambda m: m._partie(),
        "hp4": lambda m: m._hpgof(),
        "hp6": lambda m: m._hphbp0(),
        "hp7": lambda m: m.auto_sav({"PlayerLevel": 3.0, "Completed_ns01": 1.0}),
    }
    modules = {"hp1": "tests.test_folio", "hp2": "tests.test_folio_hp2", "hp3": "tests.test_folio_hp3",
               "hp4": "tests.test_folio_hp4", "hp6": "tests.test_folio_hp5_hp6",
               "hp7": "tests.test_folio_hp7"}
    import importlib
    for jeu, fabrique in essais.items():
        try:
            amorces[jeu] = fabrique(importlib.import_module(modules[jeu]))
        except Exception as exc:     # une fabrique de test qui a changé : l'amorce manque, pas plus
            print(f"amorce {jeu} sautée : {type(exc).__name__} {exc}")
    # HP5 : la forme relevée dans test_folio_hp5_hp6 (fiches de 0x400 octets).
    d = bytearray(b"HPOOTP\0\0" + bytes(0x484 + 3 * 0x400))
    d[0x484 + 0x108:0x484 + 0x10C] = (250).to_bytes(4, "little")
    amorces["hp5"] = bytes(d)
    amorces["morts"] = (b"2026-11-08T14:03:09\tmort\tLev_Tut1\tbaseHarry\n"
                        b"2026-11-08T14:05:00\tchute_balai\tLev_Quid\t\n"
                        b"pas une ligne\n")
    return amorces


def _paquets() -> dict[str, bytes]:
    from src.core import partage_sauvegardes as ps
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("Save1.usa", b"\xc1\x83\x2a\x9e" + bytes(400))
        z.writestr("GameSaveInfo1", b"LEV2_HOGFRONT")
        z.writestr(ps.MANIFESTE, json.dumps({"jeu": "hp1", "sauvegarde": "Save1.usa",
                                             "emplacement": "Save1.usa"}))
    stocke = io.BytesIO()
    with zipfile.ZipFile(stocke, "w", zipfile.ZIP_STORED) as z:
        z.writestr("Slot1/Save0.usa", b"\0" * 64)
        z.writestr("..\\..\\evil.usa", b"x")
    return {"zip": tampon.getvalue(), "zip_stocke": stocke.getvalue(), "brut": b"\xc1\x83\x2a\x9e" + bytes(64)}


def _langues() -> dict[str, bytes]:
    amorces = {p.stem: p.read_bytes() for p in (RACINE / "src" / "data" / "i18n").glob("*.json")}
    amorces["gabarits"] = json.dumps({"_meta": {"name": "X", "decimal": ","},
                                      "strings": {"{} jeux": "{x} games", "a": "{0}"}}).encode()
    return amorces


def _maj() -> dict[str, bytes]:
    reponse = [{
        "tag_name": "v1.3.5", "body": "## Nouveautés\n- **gras** <b>html</b>\n" + "ligne\n" * 20,
        "assets": [
            {"name": "AccioLauncher.exe", "browser_download_url": "https://github.com/x/AccioLauncher.exe",
             "digest": "sha256:" + "ab" * 32, "size": 70_000_000, "download_count": 12},
            {"name": "AccioLauncher-x86_64.AppImage",
             "browser_download_url": "https://github.com/x/AccioLauncher-x86_64.AppImage",
             "digest": "sha256:" + "cd" * 32, "size": 62_000_000},
            {"name": "AccioLauncher-aarch64.AppImage", "browser_download_url": "http://x/a.AppImage"},
        ]}]
    # cible fuzz_maj : 2 octets de longueur (FuzzedDataProvider), deux versions, puis le JSON.
    entete = bytes([5]) + b"1.3.5" + bytes([6]) + b"v1.3.4"
    return {"github": entete + json.dumps(reponse).encode()}


def _inis() -> dict[str, bytes]:
    hp = ("[URL]\r\nProtocol=unreal\r\n[FirstRun]\r\nFirstRun=0\r\nReconfig=1\r\n"
          "[Engine.Engine]\r\nGameRenderDevice=D3D11Drv.D3D11RenderDevice\r\n"
          "[Core.System]\r\nPaths=..\\System\\*.u\r\nPaths=..\\Maps\\*.unr\r\n"
          "[WinDrv.WindowsClient]\r\nStartupFullscreen=False\r\nFullscreenViewportX=1920\r\n")
    d3d9 = ("[MAIN]\nFPSLimit = 60 // max fps\n;Windowed=1\n[Accio.Overlay]\nDrawUnderWine=0\n"
            "[Accio.Game]\nDeathCounter=1\n[MAIN]\nFPSLimit=30\n")
    # cible fuzz_ini : longueurs (FuzzedDataProvider) puis section, clé, valeur, contenu.
    def amorce(section: str, cle: str, valeur: str, contenu: bytes) -> bytes:
        return (bytes([len(section)]) + section.encode() + bytes([len(cle)]) + cle.encode()
                + bytes([len(valeur)]) + valeur.encode() + contenu)
    return {
        "hp_ini": amorce("FirstRun", "Reconfig", "0", hp.encode("cp1252")),
        "d3d9": amorce("MAIN", "FPSLimit", "144", d3d9.encode()),
        "bom_utf8": amorce("FirstRun", "Reconfig", "0", b"\xef\xbb\xbf" + hp.encode()),
        "utf16": amorce("FirstRun", "Reconfig", "0", "\ufeff".encode("utf-16-le") + hp.encode("utf-16-le")),
        "accents": amorce("Engine.Engine", "Nom", "Frédéric", "[Engine.Engine]\r\nNom=Frédéric\r\n".encode("cp1252")),
        "cr_seuls": amorce("A", "B", "C", b"[A]\rB=1\r[A]\rB=2\r"),
        "ligne_geante": amorce("A", "B", "C", b"[A]\r\nB=" + b"x" * 100_000 + b"\r\n"),
    }


def _archives() -> dict[str, bytes]:
    """Pour fuzz_archive.py : un nom d'entrée par amorce (UTF-8 brut)."""
    noms = ["../evil.dll", "/etc/passwd", "C:\\Windows\\System32\\x.dll", "\\\\?\\C:\\x", "\\\\serveur\\p\\x",
            "HP1/../../x", "HP1/CON", "HP1/con.txt", "HP1/NUL.ini", "HP1/COM1", "HP1/LPT9.dat", "HP1/aux",
            "HP1/x. ", "HP1/x.", "HP1/a:b", "HP1/x\0y", "HP1/" + "a" * 300, "HP1/\u202egnp.exe",
            "HP1/．．/x", "HP1/%2e%2e/x", "HP1\\..\\..\\x", "HP1/sous/../../x"]
    return {f"nom_{i:02d}": n.encode("utf-8") for i, n in enumerate(noms)}


def _copies() -> dict[str, bytes]:
    from tests.test_import_copie import en_bin, faire_iso, un_zip
    from tests.test_sources_abimees import BON, cabinet
    with tempfile.TemporaryDirectory() as d:
        entete = (cabinet(Path(d), [BON, {"nom": "Copie.u", "stocke": b"", "taille": 500, "lien": 0}])
                  / "data1.hdr").read_bytes()
    fichiers = {"System/Core.u": b"noyau" * 50, "lisez.txt": b"x"}
    return {"iso": faire_iso(fichiers), "iso_9660": faire_iso(fichiers, joliet=False), "bin": en_bin(faire_iso(fichiers)),
            "zip": un_zip(fichiers), "cabinet": entete}


def main(dossier: Path) -> None:
    for cible, amorces in (("sauvegardes", _sauvegardes()), ("paquet", _paquets()), ("langue", _langues()),
                           ("maj", _maj()), ("ini", _inis()), ("archive", _archives()),
                           ("copie", _copies())):
        sortie = dossier / cible
        sortie.mkdir(parents=True, exist_ok=True)
        for nom, octets in amorces.items():
            (sortie / nom).write_bytes(octets)
        print(f"{cible} : {len(amorces)} amorces")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "corpus"))
