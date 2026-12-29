"""Pose vgmstream (musique de HP5 et HP6) dans `assets/vgmstream/`, vérifié : pour les SOURCES.

L'exe ne l'embarque pas : le launcher le télécharge à la première écoute de HP5 ou HP6. Ce dossier sert à
lancer et tester depuis les sources ; `build.bat` et la CI Windows l'appellent avant les tests.

Les binaires ne sont pas suivis par git (Scorecard en signalait 12) : ils viennent de la release officielle
r2117 (`vgmstream-win64.zip`, licence ISC). L'empreinte du zip PUIS celle de chaque fichier sont vérifiées ;
URL et empreintes : `src/core/vgmstream.py`. Déjà en place et intacts : rien n'est téléchargé."""

import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RACINE), str(RACINE / "build")]

from telechargement import telecharger  # noqa: E402

from src.core.vgmstream import EMPREINTE_ZIP, FICHIERS, URL, VERSION, _empreinte  # noqa: E402

DOSSIER = RACINE / "assets" / "vgmstream"
# Nom posé → empreinte.
POSES = dict(FICHIERS.values())


def _a_poser() -> list[str]:
    return [nom for nom, attendu in POSES.items()
            if not (DOSSIER / nom).is_file() or _empreinte((DOSSIER / nom).read_bytes()) != attendu]


def main() -> int:
    import io
    import zipfile
    manquants = _a_poser()
    if not manquants:
        print(f"vgmstream {VERSION} en place, empreintes vérifiées.")
        return 0
    print(f"vgmstream : {len(manquants)} fichier(s) à poser, téléchargement de {URL}")
    try:
        archive = telecharger(URL)
    except OSError as exc:
        print(f"ERREUR : vgmstream n'a pas pu être téléchargé : {exc}")
        return 1
    if _empreinte(archive) != EMPREINTE_ZIP:
        print("ERREUR : l'empreinte de vgmstream-win64.zip ne correspond pas, rien n'est posé.")
        return 1
    dans_le_zip = {pose: nom for nom, (pose, _e) in FICHIERS.items()}
    with zipfile.ZipFile(io.BytesIO(archive)) as zf:
        contenus = {pose: zf.read(dans_le_zip[pose]) for pose in manquants}
    for pose, donnees in contenus.items():
        if _empreinte(donnees) != POSES[pose]:
            print(f"ERREUR : empreinte de {pose} inattendue dans le zip, rien n'est posé.")
            return 1
    DOSSIER.mkdir(parents=True, exist_ok=True)
    for pose, donnees in contenus.items():
        (DOSSIER / pose).write_bytes(donnees)
    print(f"vgmstream {VERSION} posé ({len(manquants)} fichier(s)), empreintes vérifiées.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
