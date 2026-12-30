#!/bin/sh
# Build Linux : icône -> lint -> tests -> géométrie -> PyInstaller -> AppImage.
#
# Le pendant de build.bat, avec la même règle : on s'ARRÊTE au premier échec.
# Une AppImage publiée avec une régression coûte plus cher que deux minutes
# d'attente. Sortie : dist/AccioLauncher-x86_64.AppImage.
#
# Sur un poste (Bazzite compris), lancé hors d'un environnement virtuel, il
# s'en crée un (.venv-build) : le Python d'un système atomique ne se modifie
# pas, et pip y refuserait d'installer quoi que ce soit. En intégration
# continue, ACCIO_PY désigne l'interpréteur installé par le workflow.
set -eu
cd "$(dirname "$0")"

echec() {
    echo "ERREUR : $1" >&2
    exit 1
}

# Python 3.15 seul, comme pyproject (>=3.15) : l'AppImage embarque son interpréteur.
if [ -n "${ACCIO_PY:-}" ]; then
    PY="$ACCIO_PY"
else
    PY=""
    for candidat in python3.15 python3; do
        if command -v "$candidat" >/dev/null 2>&1 \
            && "$candidat" -c 'import sys; sys.exit(sys.version_info < (3, 15))' 2>/dev/null; then
            PY="$candidat"
            break
        fi
    done
    [ -n "$PY" ] || echec "Python 3.15 introuvable (uv python install 3.15)."
    if ! "$PY" -c 'import sys; sys.exit(sys.prefix == sys.base_prefix)'; then
        # Un vieux .venv-build (3.14) donnait une AppImage en 3.14 sans erreur.
        if [ -x .venv-build/bin/python ] \
            && ! .venv-build/bin/python -c 'import sys; sys.exit(sys.version_info < (3, 15))' 2>/dev/null; then
            echo "Environnement de build d'une autre version de Python : recréé."
            rm -rf .venv-build
        fi
        if [ ! -x .venv-build/bin/python ]; then
            echo "Création de l'environnement de build (.venv-build)..."
            "$PY" -m venv .venv-build || echec "création de .venv-build impossible."
        fi
        PY="$(pwd)/.venv-build/bin/python"
    fi
fi
# Quel que soit le chemin (ACCIO_PY, venv actif ou .venv-build) : 3.15 exigé.
"$PY" -c 'import sys; sys.exit(sys.version_info < (3, 15))' 2>/dev/null \
    || echec "$PY n'est pas Python 3.15."

echo "=== Accio Launcher - Build Linux ==="
"$PY" --version
echo

# En release (ACCIO_PY), le workflow a déjà installé tests.txt, vérifié par
# empreinte : réinstaller ici prenait sur PyPI, sans empreinte, tout plancher
# plus haut que la version figée (ruff 0.17.5 par-dessus 0.17.3, audit Linux du
# 2026-11-17, docs/linux/AUDIT_LINUX_CLOUD_2026-11.md, C1).
if [ -z "${ACCIO_PY:-}" ]; then
    echo "Installation des dépendances de build..."
    "$PY" -m pip install -r requirements-dev.txt --quiet || echec "installation des dépendances échouée."
fi
# Le module Rust (lecteurs des formats des jeux) : toujours, release comprise. Téléchargé une fois,
# vérifié par empreinte ; src/core l'importe, les tests aussi.
echo "Module Rust (accio_lecteurs)..."
"$PY" build/module_rust.py || echec "module Rust non posé (voir build/module_rust.py)."
echo

# L'icône n'est pas générée : c'est un asset dessiné (7 tailles), vérifié ici.
# L'AppImage en extrait chaque taille telle quelle.
echo "[1/6] Vérification de l'icône..."
"$PY" build/create_icon.py || echec "icône manquante ou illisible."

echo "[2/6] Lint et types..."
"$PY" -m ruff check . || echec "lint échoué - build interrompu."
"$PY" -m mypy || echec "types de src/core en échec - build interrompu."
"$PY" -m mypy --platform linux || echec "types des branches Linux de src/core en échec - build interrompu."

echo "[3/6] Tests..."
"$PY" -m pytest -q -n auto --dist loadfile || echec "tests en échec - build interrompu."

# Mêmes contrôles de mise en page que la suite, mais sur la plateforme native
# (rendu, DPI : voir tools/audit_geometrie.py). Il faut donc un affichage ; sans session graphique (intégration continue), Xvfb en
# tient lieu.
echo "[4/6] Géométrie avec les vraies polices..."
if [ -n "${DISPLAY:-}" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; then
    "$PY" tools/audit_geometrie.py || echec "anomalie de mise en page - build interrompu."
elif command -v xvfb-run >/dev/null 2>&1; then
    xvfb-run -a -s "-screen 0 1920x1080x24" "$PY" tools/audit_geometrie.py \
        || echec "anomalie de mise en page - build interrompu."
elif command -v Xvfb >/dev/null 2>&1; then
    # Xvfb sans son script d'appel : on le lance soi-même sur un numéro libre.
    n=99
    while [ -e "/tmp/.X11-unix/X$n" ] || [ -e "/tmp/.X$n-lock" ]; do n=$((n + 1)); done
    Xvfb ":$n" -screen 0 1920x1080x24 -nolisten tcp >/dev/null 2>&1 &
    xvfb_pid=$!
    trap 'kill "$xvfb_pid" 2>/dev/null' EXIT
    sleep 1
    DISPLAY=":$n" "$PY" tools/audit_geometrie.py \
        || echec "anomalie de mise en page - build interrompu."
elif sock=$(ls /tmp/.X11-unix/X* 2>/dev/null | head -n 1) && [ -n "$sock" ]; then
    # Bazzite n'a pas Xvfb (2026-10-20) ; le Xwayland de gamescope suffit, et
    # l'audit ne montre rien (WA_DontShowOnScreen).
    echo "      pas de Xvfb : audit sur l'affichage :${sock##*/X}"
    DISPLAY=":${sock##*/X}" "$PY" tools/audit_geometrie.py \
        || echec "anomalie de mise en page - build interrompu."
else
    echec "ni session graphique ni Xvfb : installer Xvfb (paquet xvfb) pour l'audit de géométrie."
fi

echo "[5/6] Build PyInstaller..."
"$PY" -m PyInstaller accio_launcher.spec --noconfirm || echec "build PyInstaller échoué."

echo "[6/6] AppImage..."
"$PY" build/linux/appimage.py || echec "construction de l'AppImage échouée."

echo
echo "=== Build terminé ! ==="
echo "AppImage : dist/AccioLauncher-x86_64.AppImage"
