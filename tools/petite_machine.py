"""La petite machine sous Linux : 2 processeurs à 1 GHz, 1 Go de mémoire, disque dur lent.

    python tools/petite_machine.py etalon                       # la fréquence réelle de ce processeur
    python tools/petite_machine.py preparer DOSSIER [non]       # un dossier personnel fabriqué, neuf jeux posés
    python tools/petite_machine.py mesurer RESULTAT -- COMMANDE # la commande, et la mémoire de son cgroup

Le workflow `petite-machine.yml` borne la mémoire, le processeur et le disque avec `systemd-run` (cgroup v2) et
lance `tools/banc_rapidite.py` dedans.

**Un quota n'est pas un processeur à 1 GHz.** L'étalon chronomètre une chaîne de multiplications où chacune
attend la précédente : 3 cycles l'une sur les x86-64 courants. Il donne la fréquence, donc la part de temps qui
vaut 1 GHz. Reste ce que chaque cycle fait : un vieux processeur en fait à peu près moitié moins (hypothèse, pas
une mesure), d'où deux bornes, l'une avec le quota calculé, l'autre avec sa moitié.

Le quota laisse aussi passer les premières millisecondes à pleine vitesse : le launcher, qui chronomètre un calcul
très court pour couper seul les effets animés, y voit un processeur rapide. `preparer DOSSIER non` pose le choix
qu'un vrai processeur lent obtiendrait.
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

DEPOT = Path(__file__).resolve().parent.parent
_TOURS = 300_000_000
_CYCLES_PAR_TOUR = 3
_ETALON_C = """
#include <stdio.h>
#include <time.h>
int main(void) {
    struct timespec a, b;
    unsigned long x = 3, n = %dUL;
    clock_gettime(CLOCK_MONOTONIC, &a);
    __asm__ volatile("1: imulq %%1, %%1\\n\\tdecq %%0\\n\\tjnz 1b" : "+r"(n), "+r"(x) : : "cc");
    clock_gettime(CLOCK_MONOTONIC, &b);
    printf("%%.9f\\n", (b.tv_sec - a.tv_sec) + (b.tv_nsec - a.tv_nsec) / 1e9);
    return 0;
}
"""


def frequence_ghz(secondes: float, tours: int = _TOURS) -> float:
    return tours * _CYCLES_PAR_TOUR / secondes / 1e9


def etalon() -> float:
    """La fréquence de ce processeur en GHz : le plus rapide de cinq passages."""
    with tempfile.TemporaryDirectory() as dossier:
        source, binaire = Path(dossier) / "etalon.c", Path(dossier) / "etalon"
        source.write_text(_ETALON_C % _TOURS, encoding="utf-8")
        # Relu (S603) : gcc par son chemin, puis le programme que nous venons de compiler.
        subprocess.run(["/usr/bin/gcc", "-O1", "-o", str(binaire), str(source)], check=True)  # nosec B603  # noqa: S603
        durees = [float(subprocess.run([str(binaire)], check=True, capture_output=True, text=True, encoding="ascii").stdout)  # nosec B603  # noqa: S603
                  for _ in range(5)]
    return frequence_ghz(min(durees))


def preparer(maison: Path, effets: str = "auto") -> None:
    """Les neuf jeux « installés » (exécutables vides) et une config muette : ce que le banc copie et lit."""
    sys.path.insert(0, str(DEPOT))
    from src.core.assistant import ETAPES_RATTRAPABLES
    from src.core.config import APP_VERSION
    from src.core.game_data import load_catalog
    jeux = maison / "Games" / "AccioLauncher"
    donnees = jeux / "_Launcher"
    donnees.mkdir(parents=True, exist_ok=True)
    versions = {}
    for jeu in load_catalog().games:
        exe = jeux / jeu.executable
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_bytes(b"MZ" + bytes(1022))
        versions[jeu.id] = "1.0"
    (donnees / "config.json").write_text(json.dumps({
        "install_path": str(jeux), "cache_path": str(donnees / "cache"), "langue": "fr", "theme": "serdaigle",
        "son_coupe": True, "effets_animes": effets, "discord_presence": False, "visite_vue": True, "installed_versions": versions,
        # Sans elles, l'assistant pose ses dernières questions, et la page Nouveautés couvre l'accueil mesuré.
        "etapes_assistant": list(ETAPES_RATTRAPABLES), "version_lancee": APP_VERSION},
        indent=1), encoding="utf-8")


def _cgroup() -> Path:
    for ligne in Path("/proc/self/cgroup").read_text(encoding="ascii").splitlines():
        if ligne.startswith("0::"):
            return Path("/sys/fs/cgroup") / ligne[3:].lstrip("/")
    raise OSError("cgroup v2 absent")


def compteurs(texte: str) -> dict[str, int]:
    """Un fichier « nom valeur » du noyau (`memory.stat`, `cpu.stat`)."""
    return {nom: int(valeur) for nom, valeur in (ligne.split() for ligne in texte.splitlines())}


def lectures(texte: str) -> tuple[int, int]:
    """(octets lus sur le disque, nombre de lectures) d'un `io.stat`, tous disques compris."""
    champs = [c.split("=") for ligne in texte.splitlines() for c in ligne.split()[1:]]
    return (sum(int(v) for n, v in champs if n == "rbytes"), sum(int(v) for n, v in champs if n == "rios"))


def _lire(fichier: Path) -> dict[str, int]:
    return compteurs(fichier.read_text(encoding="ascii"))


def mesurer(resultat: Path, commande: list[str]) -> int:
    """Lance `commande` et note le pic du cgroup. `anon` : ce qui ne se relit pas sur le disque, le vrai plancher ;
    `total` compte aussi le cache de fichiers, que Linux rend quand la mémoire manque."""
    cgroup, fini, pic = _cgroup(), threading.Event(), {"anon": 0, "fichiers": 0, "echange": 0}
    echange = cgroup / "memory.swap.current"

    def relever() -> None:
        while not fini.wait(0.05):
            stat = _lire(cgroup / "memory.stat")
            pic["anon"] = max(pic["anon"], stat["anon"])
            pic["fichiers"] = max(pic["fichiers"], stat["file"])
            if echange.exists():
                pic["echange"] = max(pic["echange"], int(echange.read_text(encoding="ascii")))
    fil = threading.Thread(target=relever, daemon=True)
    debut = time.perf_counter()
    fil.start()
    code = subprocess.run(commande, check=False).returncode  # nosec B603  # noqa: S603
    fini.set()
    fil.join()
    tues = _lire(cgroup / "memory.events").get("oom_kill", 0)
    processeur = _lire(cgroup / "cpu.stat")
    octets, fois = lectures((cgroup / "io.stat").read_text(encoding="ascii")) if (cgroup / "io.stat").exists() else (0, 0)
    bilan = {"code": code, "duree_s": round(time.perf_counter() - debut, 1),
             "pic_total_mo": round(int((cgroup / "memory.peak").read_text(encoding="ascii")) / 1e6, 1),
             **{f"pic_{nom}_mo": round(valeur / 1e6, 1) for nom, valeur in pic.items()},
             "tues_faute_de_memoire": tues,
             "disque_lu_mo": round(octets / 1e6, 1), "disque_lectures": fois,
             "cpu_s": round(processeur["usage_usec"] / 1e6, 1),
             "cpu_retenu_s": round(processeur.get("throttled_usec", 0) / 1e6, 1)}
    resultat.write_text(json.dumps(bilan, indent=1), encoding="utf-8")
    print(json.dumps(bilan))
    return code or int(tues > 0)


def principal(argv: list[str]) -> int:
    if argv[:1] == ["etalon"]:
        print(f"{etalon():.3f}")
    elif argv[:1] == ["preparer"] and len(argv) in (2, 3) and argv[2:] in ([], ["non"]):
        preparer(Path(argv[1]).resolve(), *argv[2:])
    elif argv[:1] == ["mesurer"] and len(argv) > 3 and argv[2] == "--":
        return mesurer(Path(argv[1]), argv[3:])
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    os.umask(0o022)
    sys.exit(principal(sys.argv[1:]))
