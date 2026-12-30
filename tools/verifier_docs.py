"""Vérifie les documents Markdown d'un dépôt : liens internes, chemins et commandes cités.

    python tools/verifier_docs.py [dossier du dépôt [dossier d'un dépôt voisin]…]

Trois contrôles, choisis pour ne jamais casser sur une simple phrase changée :

- un lien relatif mène à un fichier suivi par git, et son ancre à un titre qui existe ;
- dans les documents d'usage (`USAGE`), un chemin entre accents graves qui part d'un dossier du dépôt existe ;
- dans ces mêmes documents, le script d'une commande `python dossier/x.py` existe.

Un document peut citer les outils d'un dépôt voisin (le catalogue ceux du launcher) : on donne alors son dossier.
Les liens du web ne sont pas essayés (une panne du site d'en face n'est pas une erreur d'ici). Bibliothèque
standard seulement : la CI du catalogue et celle d'`accio-lecteurs` lancent ce fichier sur leur propre dépôt.
Sortie : une ligne par erreur, code 1 s'il y en a.
"""

import re
import shutil
import subprocess
import sys
from functools import cache
from pathlib import Path
from urllib.parse import unquote

USAGE = ("README", "AGENTS", "CONTRIBUTING", "SECURITY", "docs/AVANT_RELEASE", "docs/DEVELOPPEMENT", "docs/TRANSLATORS")

_LIEN = re.compile(r"\]\(<?([^)<>\s]+)>?(?:\s+\"[^\"]*\")?\)|(?:src|href)=\"([^\"]+)\"")
_CITATION = re.compile(r"`((?:\.?[\w-]+/)+[\w.-]*)`")
_COMMANDE = re.compile(r"\b(?:python|py -3\.\d+)\s+((?:[\w-]+/)+[\w-]+\.py)\b")
_BLOC = re.compile(r"^(```|~~~).*?^\1", re.S | re.M)


def _git(racine: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    git = shutil.which("git")
    if git is None:
        raise FileNotFoundError("git est introuvable")
    return subprocess.run([git, *args], cwd=racine, capture_output=True, check=False)  # nosec B603  # noqa: S603


@cache
def suivis(racine: Path) -> frozenset[str]:
    reponse = _git(racine, "ls-files", "-z")
    reponse.check_returncode()
    return frozenset(n for n in reponse.stdout.decode("utf-8").split("\0") if n)


def presents(racine: Path) -> set[str]:
    """Les fichiers suivis et leurs dossiers."""
    noms = set(suivis(racine))
    return noms | {p.as_posix() for n in noms for p in Path(n).parents}


def ancres(texte: str) -> set[str]:
    """Les ancres que GitHub donne aux titres, et celles posées à la main."""
    trouvees: set[str] = set(re.findall(r"(?:id|name)=\"([^\"]+)\"", texte))
    vues: dict[str, int] = {}
    for titre in re.findall(r"^#{1,6}\s+(.+?)\s*#*$", _BLOC.sub("", texte), re.M):
        nu = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", titre)
        ancre = re.sub(r"[^\w\- ]", "", re.sub(r"[`*]|<[^>]+>", "", nu).lower()).replace(" ", "-")
        fois = vues.get(ancre, 0)
        vues[ancre] = fois + 1
        trouvees.add(f"{ancre}-{fois}" if fois else ancre)
    return trouvees


def _ignore(racine: Path, chemin: str) -> bool:
    """Un fichier fabriqué (`dist/`, `build/rust/`) : absent d'un clone, mais prévu par `.gitignore`."""
    return _git(racine, "check-ignore", chemin, f"{chemin}/x").returncode == 0


def erreurs(racine: Path, voisins: tuple[Path, ...] = ()) -> list[str]:
    racine = racine.resolve()
    connus = presents(racine)
    cites = connus.union(*(presents(v.resolve()) for v in voisins))
    dossiers = {n.split("/", 1)[0] for n in suivis(racine) if "/" in n}
    faux: list[str] = []
    for nom in sorted(n for n in suivis(racine) if n.lower().endswith(".md")):
        texte = (racine / nom).read_text(encoding="utf-8")

        def signaler(position: int, message: str, nom: str = nom, texte: str = texte) -> None:
            faux.append(f"{nom}:{texte.count(chr(10), 0, position) + 1}: {message}")

        for m in _LIEN.finditer(texte):
            cible = unquote(m[1] or m[2])
            if re.match(r"[a-z][a-z0-9+.-]*:|//", cible, re.I):
                continue
            chemin, _, ancre = cible.partition("#")
            fichier = (racine / nom).parent / chemin if chemin else racine / nom
            try:
                relatif = fichier.resolve().relative_to(racine).as_posix()
            except ValueError:
                continue  # `../../issues` : une page du site GitHub, pas un fichier
            if relatif not in connus:
                signaler(m.start(), f"lien vers un fichier absent : {cible}")
            elif ancre and relatif.endswith(".md") and ancre not in ancres((racine / relatif).read_text(encoding="utf-8")):
                signaler(m.start(), f"lien vers un titre absent : {cible}")
        if not nom.startswith(USAGE):
            continue
        for m in _CITATION.finditer(texte):
            cite = m[1].removeprefix("./").rstrip("/")
            if cite.split("/", 1)[0] in dossiers and cite not in cites and not _ignore(racine, cite):
                signaler(m.start(), f"chemin absent : {m[1]}")
        for m in _COMMANDE.finditer(texte):
            if m[1] not in cites:
                signaler(m.start(), f"commande vers un script absent : {m[1]}")
    return faux


def main(args: list[str]) -> int:
    racine, *voisins = [Path(a) for a in args] or [Path.cwd()]
    faux = erreurs(racine, tuple(voisins))
    for ligne in faux:
        print(ligne)
    print(f"{len(faux)} erreur(s) dans les documents")
    return 1 if faux else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
