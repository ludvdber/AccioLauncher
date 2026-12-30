"""Les rapports de dépannage et de plantage, rangés avec le journal daté du launcher : `_Launcher/logs/`.

Ils allaient sur le Bureau du joueur sans qu'il l'ait demandé (Ludo, 2026-12-30). Un seul dossier porte tout, et
s'ouvre par un bouton : page « À propos » et fenêtre de plantage.

Un rapport de plantage est écrit ENTIER dès le plantage, avec tout le journal de sa session : le ticket #132 n'en
montrait que le début, coupé par la longueur d'une adresse web.
"""

import logging
import os
from datetime import datetime
from pathlib import Path

from src.core import config, diagnostic

log = logging.getLogger(__name__)

_DEBUT_PLANTAGE = "plantage "
# Un launcher qui plante à chaque démarrage ne doit pas remplir le disque.
PLANTAGES_GARDES = 10
_JOURNAL = "accio_launcher.log"
_MARQUE_SESSION = " INFO: ===== "


def dossier() -> Path:
    """`_Launcher/logs/`, à côté du journal ; résolu À L'APPEL (les tests le déplacent)."""
    return config.LOG_DIR


def ecrire(nom: str, contenu: str) -> Path | None:
    """Le rapport `nom`, qui remplace le précédent du même nom ; None s'il n'a pas pu s'écrire."""
    chemin = dossier() / nom
    try:
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text(contenu, encoding="utf-8", errors="replace")
    except OSError as exc:
        log.warning("Rapport non écrit (%s) : %s", chemin, exc)
        return None
    return chemin


def ecrire_plantage(contenu: str, quand: datetime | None = None) -> Path | None:
    """Un fichier par plantage ; seuls les `PLANTAGES_GARDES` derniers restent."""
    quand = quand or datetime.now()
    chemin = ecrire(f"{_DEBUT_PLANTAGE}{quand:%Y-%m-%d %Hh%Mm%S}.txt", contenu)
    if chemin is not None:
        # Le nom porte la date : l'ordre des noms est celui du temps.
        for vieux in plantages()[PLANTAGES_GARDES:]:
            try:
                vieux.unlink()
            except OSError as exc:
                log.info("Ancien rapport gardé (%s) : %s", vieux.name, exc)
    return chemin


def plantages() -> list[Path]:
    """Les rapports de plantage gardés, du plus récent au plus ancien."""
    return sorted(dossier().glob(f"{_DEBUT_PLANTAGE}*.txt"), reverse=True)


def dernier_plantage() -> Path | None:
    return next(iter(plantages()), None)


def entete_de_session() -> str:
    """La ligne qui ouvre chaque session du journal. Le numéro du processus la retrouve : un second lancement, qui
    ne fait que réveiller la fenêtre, écrit la sienne au milieu de la session en cours."""
    return f"===== {diagnostic.identite()} · {_processus(os.getpid())} ====="


def _processus(pid: int) -> str:
    return f"processus {pid}"


def session_du_journal(journal: str, pid: int, jusqu_a: int | None = None) -> str | None:
    """Les lignes du processus `pid`, jusqu'à l'en-tête du processus `jusqu_a` ; None si `pid` n'a pas d'en-tête."""
    lignes = journal.splitlines()

    def entete(numero: int) -> int | None:
        marque = f" · {_processus(numero)} ====="
        return next((i for i in range(len(lignes) - 1, -1, -1)
                     if _MARQUE_SESSION in lignes[i] and lignes[i].endswith(marque)), None)

    debut = entete(pid)
    if debut is None:
        return None
    fin = entete(jusqu_a) if jusqu_a is not None else None
    return "\n".join(lignes[debut:fin if fin is not None and fin > debut else None])


def journal_de_la_session(pid: int, jusqu_a: int | None = None) -> str:
    """Le journal d'une session, `diagnostic.JOURNAL_MAX` caractères au plus (la fin) ; vide s'il est introuvable.

    La session peut avoir commencé dans le journal d'avant (rotation). Sans en-tête à son numéro (le launcher vient
    d'être mis à jour) : tout ce qu'on a, plutôt que rien.
    """
    textes = []
    for nom in (f"{_JOURNAL}.1", _JOURNAL):
        try:
            textes.append((config.LOG_DIR / nom).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    tout = "\n".join(t.rstrip("\n") for t in textes)
    texte = session_du_journal(tout, pid, jusqu_a)
    if texte is None:
        texte = tout
    if len(texte) > diagnostic.JOURNAL_MAX:
        texte = "[…]\n" + texte[-diagnostic.JOURNAL_MAX:].split("\n", 1)[-1]
    return texte
