"""Construit et installe `accio_lecteurs`, le module Rust du launcher (`rust/`), dans ce Python.

Les lecteurs des formats des jeux (modèles FPM de HP5 et HP6, décodage DXT des textures de HP3 à
HP6 ; pour HP1 à HP3 les tables des paquets, les modèles, les animations, les images à palette et la
pose de la visionneuse) sont en Rust depuis le 2026-11-29 : mêmes valeurs que le Python d'avant,
deux à quinze fois plus vite, et sans tenir le GIL. `src/core` les importe ; sans ce module, le launcher ne démarre pas
depuis les sources et les tests échouent à l'import.

    python build/module_rust.py

Il faut Rust (https://rustup.rs) : `rust/rust-toolchain.toml` fixe la version, que rustup pose
au besoin. maturin construit une roue abi3 (une seule pour Python 3.14 et 3.15) avec
`--locked` : les dépendances sont celles de `rust/Cargo.lock`, jamais d'autres. La roue va dans
`build/rust/`, puis s'installe sans rien prendre sur le réseau. `build.bat`, `build.sh` et la CI
l'appellent avant les tests ; refait à chaque fois, il ne recompile que ce qui a changé.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
PROJET = RACINE / "rust" / "python"
ROUES = RACINE / "build" / "rust"


def _trouver_cargo() -> bool:
    """Vrai si cargo est joignable ; sinon, cherche le dossier où rustup le pose et l'ajoute au PATH.

    rustup installé sans toucher au PATH (ou un PATH réécrit depuis) laisse cargo dans
    `CARGO_HOME/bin`, par défaut `~/.cargo/bin` : build.bat s'arrêtait là le 2026-12-02 alors que
    Rust était bien installé. maturin, lancé ensuite, hérite du PATH complété.
    """
    if shutil.which("cargo") is not None:
        return True
    maison = os.environ.get("CARGO_HOME")
    dossier = (Path(maison) if maison else Path.home() / ".cargo") / "bin"
    if shutil.which("cargo", path=str(dossier)) is None:
        return False
    os.environ["PATH"] = f"{dossier}{os.pathsep}{os.environ.get('PATH', '')}"
    return True


def main() -> int:
    if not _trouver_cargo():
        print("ERREUR : Rust est absent (cargo introuvable). L'installer depuis https://rustup.rs, "
              "puis relancer ce script.", file=sys.stderr)
        return 1
    ROUES.mkdir(parents=True, exist_ok=True)
    for ancienne in ROUES.glob("*.whl"):
        ancienne.unlink()                 # nos propres roues : pip doit prendre la nouvelle
    # Lancé depuis rust/python : rustup y lit rust/rust-toolchain.toml. Relu (S603) : ce Python,
    # des arguments fixes et nos propres dossiers ; rien ne vient de l'extérieur.
    construit = subprocess.run(  # nosec B603  # noqa: S603
        [sys.executable, "-m", "maturin", "build", "--release", "--locked",
         "--interpreter", sys.executable, "--out", str(ROUES)], cwd=PROJET, check=False)
    if construit.returncode != 0:
        print("ERREUR : construction du module Rust échouée.", file=sys.stderr)
        return construit.returncode
    roues = sorted(ROUES.glob("accio_lecteurs-*.whl"))
    if len(roues) != 1:
        print(f"ERREUR : une roue attendue dans {ROUES}, trouvé {len(roues)}.", file=sys.stderr)
        return 1
    # Relu (S603) : ce Python, des arguments fixes et la roue que nous venons de construire.
    return subprocess.run(  # nosec B603  # noqa: S603
        [sys.executable, "-m", "pip", "install", "--force-reinstall", "--no-deps", "--no-index",
         "--quiet", str(roues[0])], check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
