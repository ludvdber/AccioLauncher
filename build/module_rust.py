"""Pose `accio_lecteurs`, le module Rust qui lit les formats des jeux, dans ce Python.

    python build/module_rust.py

`src/core` l'importe : sans lui, le launcher ne démarre pas depuis les sources et les tests échouent.
Ce qu'il contient et ce qu'il a fait gagner : docs/claude/ARCHITECTURE.md, « Le module Rust ».

Le code est dans le dépôt public accio-lecteurs, dont chaque version publie une roue par système. Celle-ci est
figée par son empreinte : téléchargée une fois dans `build/rust/`, vérifiée à chaque passage, installée sans réseau.

Changer de version : `VERSION` et les deux empreintes, prises dans le `SHA256SUMS` de la release.
"""

import hashlib
import subprocess
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "build"))

from telechargement import telecharger  # noqa: E402

ROUES = RACINE / "build" / "rust"
VERSION = "0.1.0"
URL = f"https://github.com/ludvdber/accio-lecteurs/releases/download/v{VERSION}/"
# Système → (étiquette de la roue, SHA-256).
EMPREINTES = {
    "win32": ("win_amd64", "609fec930f0b857b9fbc225f441fb7d0c508d43c70fb8bf86d12ef7c18aa49b8"),
    "linux": ("manylinux_2_35_x86_64", "e37b1337905e0f038aaf60e75fdf9b3ff00cf01b13ee4771cd4e1dcc91d685d3"),
}


def roue(systeme: str = sys.platform) -> Path:
    """La roue de ce système, téléchargée si elle manque ou ne correspond pas. `OSError` si elle est introuvable,
    `ValueError` si le contenu reçu n'a pas l'empreinte attendue (rien n'est alors écrit)."""
    etiquette, attendue = EMPREINTES[systeme]
    chemin = ROUES / f"accio_lecteurs-{VERSION}-cp312-abi3-{etiquette}.whl"
    if chemin.is_file() and hashlib.sha256(chemin.read_bytes()).hexdigest() == attendue:
        return chemin
    print(f"accio_lecteurs {VERSION} : téléchargement de {URL}{chemin.name}")
    octets = telecharger(URL + chemin.name)
    if hashlib.sha256(octets).hexdigest() != attendue:
        raise ValueError(f"l'empreinte de {chemin.name} ne correspond pas, rien n'est posé")
    ROUES.mkdir(parents=True, exist_ok=True)
    chemin.write_bytes(octets)
    return chemin


def main() -> int:
    if sys.platform not in EMPREINTES:
        print(f"ERREUR : pas de roue accio_lecteurs pour {sys.platform}.", file=sys.stderr)
        return 1
    try:
        chemin = roue()
    except (OSError, ValueError) as exc:
        print(f"ERREUR : accio_lecteurs n'a pas pu être posé : {exc}", file=sys.stderr)
        return 1
    # Relu (S603) : ce Python, des arguments fixes et la roue que nous venons de vérifier.
    return subprocess.run(  # nosec B603  # noqa: S603
        [sys.executable, "-m", "pip", "install", "--force-reinstall", "--no-deps", "--no-index",
         "--quiet", str(chemin)], check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
