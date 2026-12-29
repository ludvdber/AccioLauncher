"""Vérifie l'icône Windows du launcher ; ne la fabrique pas. `build.bat` l'appelle avant PyInstaller.

`assets/accio_launcher.ico` vient du pack de marque (`accio-launcher-site/_local/brand-pack/`) : sept
tailles dessinées, 16 à 256. La réduire d'un PNG donnait un résultat mou en 16 et 24 px, les tailles
les plus vues (barre des tâches, explorateur)."""

import sys
from pathlib import Path

RACINE = Path(__file__).parent.parent
ICONE = RACINE / "assets" / "accio_launcher.ico"
SOURCE = "accio-launcher-site/_local/brand-pack/accio-launcher.ico"
TAILLES_ATTENDUES = {16, 24, 32, 48, 64, 128, 256}


def main() -> int:
    if not ICONE.exists():
        print(f"ERREUR : {ICONE} est absente.")
        print(f"         Reprendre le fichier depuis {SOURCE}.")
        return 1

    try:
        from PIL import Image
    except ImportError:
        print(f"Icone presente ({ICONE.stat().st_size} octets) — "
              "Pillow absent, contenu non verifie.")
        return 0

    with Image.open(ICONE) as im:
        tailles = {w for w, _ in im.info.get("sizes", [])}
    manquantes = TAILLES_ATTENDUES - tailles
    print(f"Icone : {ICONE.name} ({ICONE.stat().st_size} octets), "
          f"tailles {', '.join(str(t) for t in sorted(tailles))}")
    if manquantes:
        print("ATTENTION : tailles manquantes {} — l'icone sera floue a ces"
              " dimensions.".format(", ".join(str(t) for t in sorted(manquantes))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
