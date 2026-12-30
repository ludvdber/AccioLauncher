"""Les documents du dépôt : liens, chemins, commandes, version de Python et nombre de jeux.

Rien ici ne lit une tournure de phrase : seuls des faits que le dépôt connaît (`tools/verifier_docs.py`).
"""

import json
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

from tools import verifier_docs

RACINE = Path(__file__).resolve().parent.parent


def _git_lit_le_depot() -> bool:
    git = shutil.which("git")
    return git is not None and subprocess.run([git, "ls-files", "-z"], cwd=RACINE, capture_output=True).returncode == 0


# La fabrication d'une release n'a pas Git (PATH réduit de l'exe) ou il y refuse le dépôt (conteneur de l'AppImage).
# Les documents sont vérifiés avant, par le workflow « tests ».
avec_git = pytest.mark.skipif(not _git_lit_le_depot(), reason="Git ne lit pas ce dépôt ici")


def _depot(dossier: Path, **fichiers: str) -> Path:
    for nom, texte in fichiers.items():
        (dossier / f"{nom}.md").write_text(texte, encoding="utf-8")
    (dossier / "outils").mkdir()
    (dossier / "outils" / "a.py").write_text("", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=dossier, check=True)
    subprocess.run(["git", "add", "."], cwd=dossier, check=True, capture_output=True)
    return dossier


@avec_git
def test_les_documents_du_depot_sont_justes():
    assert verifier_docs.erreurs(RACINE) == []


@avec_git
def test_les_erreurs_sont_vues(tmp_path):
    depot = _depot(tmp_path, README="# Un Titre\n[a](absent.md) [b](#rien) `outils/b.py`\npython outils/c.py\n")
    faux = verifier_docs.erreurs(depot)
    assert len(faux) == 4
    assert all(f.startswith("README.md:") for f in faux)


@avec_git
def test_ce_qui_est_juste_passe(tmp_path):
    texte = ("# Un Titre : l'été\n[a](NOTES.md) [b](#un-titre--lété) [c](https://exemple.org) [d](../../issues)\n"
             "`outils/a.py` `autre/chose.txt`\n")
    # Hors des documents d'usage, un chemin cité peut raconter un fichier disparu.
    assert verifier_docs.erreurs(_depot(tmp_path, README=texte, NOTES="`outils/vieux.py`\n")) == []


def test_version_de_python_du_readme():
    voulue = tomllib.loads((RACINE / "pyproject.toml").read_text(encoding="utf-8"))["project"]["requires-python"]
    citees = set(re.findall(r"Python (3\.\d+)", (RACINE / "README.md").read_text(encoding="utf-8")))
    assert citees == {voulue.removeprefix(">=")}


def test_nombre_de_jeux_du_readme():
    jeux = json.loads((RACINE / "src/data/games.json").read_text(encoding="utf-8"))["games"]
    mots = {8: "huit", 9: "neuf", 10: "dix", 11: "onze", 12: "douze"}
    # « Les huit jeux de la saga » reste juste : seul le nombre total suit le catalogue.
    assert f"carrousel des {mots[len(jeux)]} jeux" in (RACINE / "README.md").read_text(encoding="utf-8")
