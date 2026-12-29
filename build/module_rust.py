"""Construit et installe `accio_lecteurs`, le module Rust du launcher (`rust/`), dans ce Python.

    python build/module_rust.py

`src/core` l'importe : sans lui, le launcher ne démarre pas depuis les sources et les tests échouent.
Ce qu'il contient et ce qu'il a fait gagner : docs/claude/ARCHITECTURE.md, « Le module Rust ».

Il faut Rust (https://rustup.rs), à la version de `rust/rust-toolchain.toml`. maturin construit une roue
abi3 avec `--locked` (les dépendances de `rust/Cargo.lock`, jamais d'autres) dans `build/rust/`, installée
sans réseau. `build.bat`, `build.sh` et la CI l'appellent avant les tests ; seul ce qui a changé se recompile.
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
    """Vrai si cargo est joignable ; sinon, le cherche où rustup le pose et complète le PATH, dont maturin hérite.

    `build.bat` s'arrêtait là le 2026-12-02, Rust pourtant installé, mais hors du PATH."""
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
