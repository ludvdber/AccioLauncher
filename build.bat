@echo off
setlocal

:: En integration continue (GitHub Actions pose CI=true), personne n'est la
:: pour appuyer sur une touche : aucune pause. L'interpreteur y est celui
:: qu'a installe le workflow (ACCIO_PY), que le lanceur `py` ne connait pas
:: forcement. Sur un poste, rien ne change.
set "PAUSE=pause"
if defined CI set "PAUSE=rem"
if defined ACCIO_PY (
    set "PY=%ACCIO_PY%"
    goto :python_choisi
)

:: Python 3.15 seul, comme pyproject (>=3.15) et la CI : l'exe embarque son
:: interpreteur, la version n'a donc aucun effet chez les joueurs.
set PY=py -3.15
%PY% --version >nul 2>&1
if errorlevel 1 (
    echo ERREUR : Python 3.15 introuvable.
    echo Installe-le depuis https://python.org/downloads/
    %PAUSE%
    exit /b 1
)

:python_choisi
echo === Accio Launcher - Build ===
%PY% --version
echo.

:: Windows refuse de remplacer un executable en cours d'execution. Sans ce test,
:: PyInstaller travaille ~40 s puis echoue a la toute derniere etape sur un
:: "PermissionError: [WinError 5] Acces refuse" qui ne nomme pas la cause.
:: Piege reel : le launcher se minimise dans la zone de notification, donc il
:: tourne souvent SANS fenetre visible.
tasklist /FI "IMAGENAME eq AccioLauncher.exe" 2>nul | find /I "AccioLauncher.exe" >nul
if not errorlevel 1 (
    echo ERREUR : AccioLauncher.exe est en cours d'execution.
    echo.
    echo   Windows ne peut pas remplacer un programme qui tourne.
    echo   Fermez le launcher, y compris son icone dans la zone de
    echo   notification en bas a droite, puis relancez ce script.
    echo.
    %PAUSE%
    exit /b 1
)

:: requirements-dev.txt : les dependances, plus les outils de build et de test.
:: En release (ACCIO_PY), le workflow a deja installe tests.txt, verifie par
:: empreinte : reinstaller ici prenait sur PyPI, sans empreinte, tout plancher
:: plus haut que la version figee (ruff 0.17.5 par-dessus 0.17.3, audit Linux
:: du 2026-11-17).
if defined ACCIO_PY goto deps_faites
echo Installation des dependances de build...
%PY% -m pip install -r requirements-dev.txt --quiet
if errorlevel 1 (
    echo ERREUR : Installation des dependances echouee.
    %PAUSE%
    exit /b 1
)
:deps_faites
:: Le module Rust (lecteurs des formats des jeux) : toujours, release comprise. Telecharge une fois,
:: verifie par empreinte ; src/core l'importe, les tests aussi.
echo Module Rust (accio_lecteurs)...
%PY% "build\module_rust.py"
if errorlevel 1 (
    echo ERREUR : Module Rust non pose - voir build\module_rust.py.
    %PAUSE%
    exit /b 1
)
echo.

:: L'icone n'est plus generee : c'est un asset de marque (7 tailles dessinees,
:: 16 a 256). La reconstruire en reduisant un PNG rendait les petites tailles
:: molles - justement celles qu'on voit dans la barre des taches.
echo [1/5] Verification de l'icone...
%PY% "build\create_icon.py"
if errorlevel 1 (
    echo ERREUR : Icone manquante ou illisible.
    %PAUSE%
    exit /b 1
)

:: Un build ne doit pas partir d'un arbre casse : le lint et les tests prennent
:: environ une minute, peu au regard d'un exe publie avec une regression dedans.
echo [2/5] Lint et types...
%PY% -m ruff check .
if errorlevel 1 (
    echo ERREUR : Lint echoue - build interrompu.
    %PAUSE%
    exit /b 1
)
%PY% -m mypy
if errorlevel 1 (
    echo ERREUR : Types de src/core en echec - build interrompu.
    %PAUSE%
    exit /b 1
)
%PY% -m mypy --platform linux
if errorlevel 1 (
    echo ERREUR : Types des branches Linux de src/core en echec - build interrompu.
    %PAUSE%
    exit /b 1
)

:: vgmstream (musique de HP5 et HP6) n'est plus suivi par git : la release
:: officielle r2117 est telechargee et verifiee par empreinte. Avant les tests,
:: qui exigent l'executable.
echo [3/5] Tests...
%PY% "build\vgmstream.py"
if errorlevel 1 (
    echo ERREUR : vgmstream absent ou empreinte fausse - build interrompu.
    %PAUSE%
    exit /b 1
)
%PY% -m pytest -q -n auto --dist loadfile
if errorlevel 1 (
    echo ERREUR : Tests en echec - build interrompu.
    %PAUSE%
    exit /b 1
)

:: La suite de tests tourne en offscreen. Les polices sont embarquees, mais le
:: rendu natif (DPI, lissage) reste propre a la plateforme : ce controle-ci
:: rejoue les memes verifications sur la plateforme native (voir
:: toolsudit_geometrie.py).
echo [4/5] Geometrie avec les vraies polices...
%PY% "tools\audit_geometrie.py"
if errorlevel 1 (
    echo ERREUR : Anomalie de mise en page - build interrompu.
    %PAUSE%
    exit /b 1
)

echo [5/5] Build PyInstaller...
%PY% -m PyInstaller accio_launcher.spec --noconfirm
if errorlevel 1 (
    echo ERREUR : Build PyInstaller echoue.
    %PAUSE%
    exit /b 1
)

echo.
echo === Build termine ! ===
echo Executable : dist\AccioLauncher.exe
echo.
%PAUSE%
