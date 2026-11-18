"""Tests de MUTATION de src/core : un petit bug à la fois, les tests le voient-ils ?

    # 1. une fois : quel test exécute quelle ligne (pytest-cov, contextes par test)
    python -m pytest -n 4 --dist loadfile --cov=src/core --cov-context=test --cov-report=
    # 2. les mutants d'un ou plusieurs modules, sur 3 processus
    python tests/fuzz/mutants.py --couverture .coverage --travail /tmp/mutants -j 3 game_data downloader

Pourquoi pas mutmut : la 3.8.1 (essayée le 2026-11-18, Python 3.15) refuse tout
paquet nommé `src.` (« Failed trampoline hit. Module name starts with `src.`,
which is invalid »), or tout le projet importe `src.core.…`. cosmic-ray relit le
code avec parso, qui ne suit pas la grammaire 3.15. D'où ce mutateur, dans
l'esprit du `mutants.py` de l'atelier cité par docs/claude/TESTS.md.

Ce qu'il fait :
- chaque mutant change UNE expression, recousue dans le texte d'ORIGINE (le reste
  du fichier, commentaires compris, est intact : des tests lisent le source) ;
- seuls les tests qui EXÉCUTENT la ligne mutée sont relancés (contexte de
  couverture par test) ; une ligne qu'aucun test n'exécute donne un mutant
  « non couvert », compté à part ;
- tué = pytest échoue (ou dépasse le délai) ; survivant = tout passe ;
- jamais muté : les appels de journal (`log.info(…)`), les annotations de type,
  les docstrings, `__all__` — leurs mutants sont équivalents par construction.

Sortie : un JSON par module dans --travail, et un résumé à l'écran.
"""

import argparse
import ast
import concurrent.futures as cf
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
JOURNAL = {"debug", "info", "warning", "error", "exception", "critical", "log"}
ECHANGES_COMPARAISON = {ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.Lt: ast.LtE, ast.LtE: ast.Lt,
                        ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.In: ast.NotIn, ast.NotIn: ast.In,
                        ast.Is: ast.IsNot, ast.IsNot: ast.Is}
ECHANGES_BINAIRES = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.FloorDiv,
                     ast.FloorDiv: ast.Mult, ast.Div: ast.Mult, ast.Mod: ast.FloorDiv,
                     ast.BitOr: ast.BitAnd, ast.BitAnd: ast.BitOr}


@dataclass
class Mutant:
    module: str
    numero: int
    ligne: int
    genre: str
    avant: str
    apres: str
    verdict: str = ""          # tué / survivant / non couvert / délai
    tests: int = 0
    duree: float = 0.0


# ─── Génération ───

def _exclus(arbre: ast.AST) -> set[int]:
    """id() des nœuds à ne jamais muter : journal, annotations, docstrings, __all__."""
    exclus: set[int] = set()

    def tout(n: ast.AST | None) -> None:
        if n is not None:
            exclus.update(id(x) for x in ast.walk(n))

    for n in ast.walk(arbre):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in JOURNAL \
                and isinstance(n.func.value, ast.Name) and n.func.value.id in {"log", "logger", "logging", "_log"}:
            tout(n)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            tout(n.returns)
            for a in [*n.args.args, *n.args.kwonlyargs, *n.args.posonlyargs, n.args.vararg, n.args.kwarg]:
                if a is not None:
                    tout(a.annotation)
        elif isinstance(n, ast.AnnAssign):
            tout(n.annotation)
        elif isinstance(n, ast.Assign) and any(isinstance(c, ast.Name) and c.id == "__all__" for c in n.targets):
            tout(n)
        elif isinstance(n, (ast.TypeAlias,)):
            tout(n)
    return exclus


def _variantes(n: ast.AST) -> list[tuple[str, ast.AST]]:
    """(genre, nœud muté) pour un nœud ; [] s'il n'a rien à muter."""
    import copy
    sortie: list[tuple[str, ast.AST]] = []
    if isinstance(n, ast.Compare):
        for i, op in enumerate(n.ops):
            if type(op) in ECHANGES_COMPARAISON:
                m = copy.deepcopy(n)
                m.ops[i] = ECHANGES_COMPARAISON[type(op)]()
                sortie.append(("comparaison", m))
    elif isinstance(n, ast.BoolOp):
        m = copy.deepcopy(n)
        m.op = ast.Or() if isinstance(n.op, ast.And) else ast.And()
        sortie.append(("et/ou", m))
    elif isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not):
        sortie.append(("sans not", copy.deepcopy(n.operand)))
    elif isinstance(n, ast.BinOp) and type(n.op) in ECHANGES_BINAIRES:
        m = copy.deepcopy(n)
        m.op = ECHANGES_BINAIRES[type(n.op)]()
        sortie.append(("arithmétique", m))
    elif isinstance(n, ast.Constant) and type(n.value) is bool:
        sortie.append(("booléen", ast.Constant(not n.value)))
    elif isinstance(n, ast.Constant) and type(n.value) is int:
        sortie.append(("nombre", ast.Constant(n.value + 1)))
    elif isinstance(n, ast.Return) and n.value is not None and not (
            isinstance(n.value, ast.Constant) and n.value.value is None):
        sortie.append(("return None", ast.Return(ast.Constant(None))))
    elif isinstance(n, ast.Break):
        sortie.append(("break→continue", ast.Continue()))
    elif isinstance(n, ast.Continue):
        sortie.append(("continue→break", ast.Break()))
    return sortie


def _decalages(source: str) -> list[int]:
    """Position (en caractères) du début de chaque ligne."""
    debuts, total = [0], 0
    for ligne in source.splitlines(keepends=True):
        total += len(ligne)
        debuts.append(total)
    return debuts


def _octets_vers_car(ligne: str, col_octets: int) -> int:
    return len(ligne.encode("utf-8")[:col_octets].decode("utf-8", errors="ignore"))


def mutants_du_source(module: str, source: str) -> list[tuple[Mutant, str]]:
    """Tous les mutants d'un module : (description, source muté)."""
    arbre = ast.parse(source)
    exclus = _exclus(arbre)
    docstrings = {id(n.body[0].value) for n in ast.walk(arbre)
                  if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                  and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    lignes = source.splitlines(keepends=True)
    debuts = _decalages(source)
    sortie: list[tuple[Mutant, str]] = []
    for n in ast.walk(arbre):
        if id(n) in exclus or id(n) in docstrings or not hasattr(n, "lineno") or n.end_lineno is None:
            continue
        for genre, muté in _variantes(n):
            debut = debuts[n.lineno - 1] + _octets_vers_car(lignes[n.lineno - 1], n.col_offset)
            fin = debuts[n.end_lineno - 1] + _octets_vers_car(lignes[n.end_lineno - 1], n.end_col_offset)
            avant = source[debut:fin]
            apres = ast.unparse(muté)
            if isinstance(n, ast.expr) and not isinstance(n, ast.Constant):
                apres = f"({apres})"
            nouveau = source[:debut] + apres + source[fin:]
            try:
                ast.parse(nouveau)
            except SyntaxError:
                continue
            m = Mutant(module, len(sortie), n.lineno, genre, " ".join(avant.split())[:120], apres[:120])
            sortie.append((m, nouveau))
    return sortie


# ─── Sélection des tests par la couverture ───

def tests_par_ligne(couverture: Path, fichier: str) -> dict[int, set[str]]:
    """{ligne : {identifiants pytest}} d'après une base pytest-cov `--cov-context=test`."""
    base = sqlite3.connect(couverture)
    ids = [r[0] for r in base.execute("select id from file where path like ?", (f"%/{fichier}",))]
    if not ids:
        return {}
    contextes = dict(base.execute("select id, context from context"))
    resultat: dict[int, set[str]] = {}
    from coverage.numbits import numbits_to_nums
    for ctx, numbits in base.execute(
            "select context_id, numbits from line_bits where file_id = ?", (ids[0],)):
        nom = contextes.get(ctx, "")
        if not nom or "|" not in nom:
            continue
        test = nom.rsplit("|", 1)[0]
        for ligne in numbits_to_nums(numbits):
            resultat.setdefault(ligne, set()).add(test)
    return resultat


# ─── Exécution ───

def _copie(travail: Path, numero: int) -> Path:
    cible = travail / f"copie{numero}"
    if not cible.exists():
        shutil.copytree(RACINE, cible, ignore=shutil.ignore_patterns(
            ".git", "__pycache__", "dist", ".venv*", "mutants", "*.coverage*", "accio_launcher", "appimage", "flatpak-travail"))
    return cible


_IMPORTEURS: dict[str, set[str]] = {}


def importeurs(module: str) -> set[str]:
    """Les fichiers de test qui importent `src.core.<module>` directement."""
    if module not in _IMPORTEURS:
        import re
        motif = re.compile(rf"(src\.core\.{module}\b|from src\.core import[^\n]*\b{module}\b"
                           rf"|from src\.core import \([^)]*\b{module}\b)", re.S)
        _IMPORTEURS[module] = {f"tests/{p.name}" for p in (RACINE / "tests").glob("test_*.py")
                               if motif.search(p.read_text(encoding="utf-8", errors="replace"))}
    return _IMPORTEURS[module]


PLAFOND = 200


def ordre(tests: set[str], module: str) -> list[str]:
    """Du plus proche au plus lointain, au plus PLAFOND : le fichier de test du module,
    puis ceux qui l'importent, puis les autres (`-x` arrête au premier échec). Sans
    plafond, un mutant survivant de `game_data` relançait toute la suite (6 min)."""
    proches = importeurs(module)

    def rang(t: str) -> tuple[int, str]:
        fichier = t.split("::")[0]
        nouveau = "test_mutants_" in fichier or fichier.endswith(("test_fuzz_entrees.py", "test_proprietes.py"))
        return (0 if nouveau or module in fichier else 1 if fichier in proches else 2, t)
    return sorted(tests, key=rang)[:PLAFOND]


def executer(m: Mutant, source: str, tests: set[str], copie: Path, delai: float) -> Mutant:
    if not tests:
        # Une ligne exécutée À L'IMPORT (constante, liste de niveau module) n'a pas de
        # contexte de test dans la couverture : on se rabat sur les fichiers de test qui
        # importent le module (relevé le 2026-11-18 : les noms réservés de `chemins`).
        tests = importeurs(m.module)
    if not tests:
        m.verdict = "non couvert"
        return m
    chemin = copie / "src" / "core" / f"{m.module}.py"
    origine = chemin.read_text(encoding="utf-8")
    chemin.write_text(source, encoding="utf-8")
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", QT_QPA_PLATFORM="offscreen")
    debut = time.monotonic()
    try:
        r = subprocess.run([sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider",
                            "-o", "addopts=", "-p", "no:randomly", *ordre(tests, m.module)],
                           cwd=copie, env=env, capture_output=True, timeout=delai, check=False)
        m.verdict = "survivant" if r.returncode == 0 else "tué"
    except subprocess.TimeoutExpired:
        m.verdict = "délai"
    finally:
        chemin.write_text(origine, encoding="utf-8")
    m.tests, m.duree = min(len(tests), PLAFOND), round(time.monotonic() - debut, 2)
    return m


def temoin(tests: set[str], copie: Path, delai: float) -> set[str]:
    """Les tests qui échouent sur le code intact (lancés ensemble, comme pour un mutant)."""
    if not tests:
        return set()
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", QT_QPA_PLATFORM="offscreen")
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "addopts=",
                        "-rfE", *sorted(tests)], cwd=copie, env=env, capture_output=True,
                       timeout=delai, check=False, text=True, encoding="utf-8", errors="replace")
    casses = set()
    for ligne in r.stdout.splitlines():
        if ligne.startswith(("FAILED ", "ERROR ")):
            casses.add(ligne.split(" ", 1)[1].split(" - ", 1)[0].strip())
    return casses


def relancer(args: argparse.Namespace, copies: list[Path], exclus: set[str]) -> int:
    """L'APRÈS : les survivants et non couverts d'avant, rejoués avec les nouveaux tests."""
    for module in args.modules:
        depart = args.travail / f"{module}{args.lire}.json"
        if not depart.exists() or (args.travail / f"{module}{args.ecrire}.json").exists():
            continue
        avant = json.loads(depart.read_text(encoding="utf-8"))
        source = (RACINE / "src" / "core" / f"{module}.py").read_text(encoding="utf-8")
        sources = {m.numero: s for m, s in mutants_du_source(module, source)}
        couvre = tests_par_ligne(args.couverture, f"src/core/{module}.py")
        for copie in copies:      # les nouveaux fichiers de test, dans chaque copie
            for f in args.apres:
                shutil.copy2(RACINE / f, copie / f)
        a_rejouer = [Mutant(**m) for m in avant
                     if m["verdict"] in (("non couvert",) if args.seulement_non_couverts
                                         else ("survivant", "non couvert"))]
        libres = list(copies)

        def tache(m: Mutant, libres: list[Path] = libres, couvre: dict[int, set[str]] = couvre,
                  sources: dict[int, str] = sources) -> Mutant:
            copie = libres.pop()
            try:
                # Les nouveaux fichiers EN TÊTE : `ordre` garde ses 200 premiers.
                tests = set(args.apres) | ((couvre.get(m.ligne, set())) - exclus)
                return executer(m, sources[m.numero], tests, copie, args.delai)
            finally:
                libres.append(copie)
        with cf.ThreadPoolExecutor(args.j) as pool:
            rejoues = {m.numero: m for m in pool.map(tache, a_rejouer)}
        apres = [rejoues.get(m["numero"], Mutant(**m)) for m in avant]
        (args.travail / f"{module}{args.ecrire}.json").write_text(
            json.dumps([asdict(m) for m in apres], ensure_ascii=False, indent=1), encoding="utf-8")
        tues_avant = sum(m["verdict"] in ("tué", "délai") for m in avant)
        tues_apres = sum(m.verdict in ("tué", "délai") for m in apres)
        print(f"{module:28} avant {tues_avant}/{len(avant)}  après {tues_apres}/{len(apres)}", flush=True)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("modules", nargs="+")
    ap.add_argument("--couverture", type=Path, required=True)
    ap.add_argument("--travail", type=Path, required=True)
    ap.add_argument("-j", type=int, default=3)
    ap.add_argument("--delai", type=float, default=120)
    ap.add_argument("--exclure", type=Path, help="identifiants pytest à écarter, un par ligne")
    ap.add_argument("--temoin", action="store_true", help="passe témoin par module (lent)")
    ap.add_argument("--apres", nargs="*", default=None, metavar="FICHIER_DE_TEST",
                    help="relance les SEULS survivants et non couverts de <module>.json avec, en "
                         "plus, ces fichiers de test ; écrit <module>.apres.json")
    ap.add_argument("--lire", default="", help="suffixe du résultat de départ (<module><suffixe>.json)")
    ap.add_argument("--ecrire", default=".apres", help="suffixe du résultat écrit")
    ap.add_argument("--seulement-non-couverts", action="store_true",
                    help="ne rejouer que les mutants « non couverts » (passe « avant, méthode corrigée »)")
    args = ap.parse_args()
    exclus = set(args.exclure.read_text(encoding="utf-8").split()) if args.exclure else set()
    args.travail.mkdir(parents=True, exist_ok=True)
    copies = [_copie(args.travail, i) for i in range(args.j)]
    libres = list(copies)
    if args.apres is not None:
        return relancer(args, copies, exclus)
    for module in args.modules:
        sortie = args.travail / f"{module}.json"
        if sortie.exists():
            continue
        source = (RACINE / "src" / "core" / f"{module}.py").read_text(encoding="utf-8")
        couvre = tests_par_ligne(args.couverture, f"src/core/{module}.py")
        # Tests déjà en échec sans mutation (passe témoin) : ils feraient passer des
        # mutants pour tués. `--exclure` : la liste relevée une fois sur toute la suite en
        # un seul processus ; `--temoin` : une passe par module (lent).
        casses = set(exclus)
        if args.temoin:
            casses |= temoin(set().union(*couvre.values()) if couvre else set(), copies[0], args.delai * 4)
        if casses:
            couvre = {ligne: tests - casses for ligne, tests in couvre.items()}
        mutants = mutants_du_source(module, source)
        resultats: list[Mutant] = []
        with cf.ThreadPoolExecutor(args.j) as pool:
            def tache(couple: tuple[Mutant, str], couvre: dict[int, set[str]] = couvre) -> Mutant:
                copie = libres.pop()
                try:
                    return executer(couple[0], couple[1], couvre.get(couple[0].ligne, set()), copie, args.delai)
                finally:
                    libres.append(copie)
            resultats = list(pool.map(tache, mutants))
        sortie.write_text(json.dumps([asdict(m) for m in resultats], ensure_ascii=False, indent=1),
                          encoding="utf-8")
        tues = sum(m.verdict in ("tué", "délai") for m in resultats)
        couverts = sum(m.verdict != "non couvert" for m in resultats)
        print(f"{module:28} {tues:4}/{len(resultats):4} tués ({couverts} couverts)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
