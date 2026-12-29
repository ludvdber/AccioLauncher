"""Journal des sessions de jeu, et tout ce qui s'en déduit.

**Un journal, pas une collection de compteurs.** On enregistre l'ÉVÉNEMENT (quel
jeu, quand, combien de temps) et tout le reste se calcule sur cette liste : une
statistique imaginée plus tard vaut aussi pour l'historique déjà constitué.

**L'histoire d'avant le journal n'est pas perdue.** À sa création, le journal
prend un instantané des cumuls déjà en config (`herite`). Ce temps compte dans les
totaux, mais n'a ni date ni durée de session : `Historique.sessions` ne contient
que de vraies sessions, et seul `temps_par_jeu` additionne les deux. Aucune
moyenne ne peut donc être faussée par de l'hérité.

**Le chemin du fichier est résolu À L'APPEL** depuis `config.CONFIG_FILE_PATH`,
que `tests/conftest.py` redirige : un chemin figé laisserait un test écraser les
vraies statistiques de jeu (c'est arrivé).
"""

import json
import logging
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path
from typing import Any

from src.core import json_garde
from src.core.ecriture_atomique import ecrire_atomique, marquer_illisible, mettre_de_cote, ne_pas_ecraser

log = logging.getLogger(__name__)

JOURNAL_NAME = "sessions.json"

# La partie EN COURS, dans son propre fichier, réécrite pendant qu'on joue : si le
# launcher est quitté ou tué en route, la partie n'est pas perdue. Plus elle était
# longue, plus elle risquait de l'être, ce qui biaisait toutes les statistiques.
# À part, pour ne pas réécrire tout le journal chaque minute. `vu_a` est une date
# OBSERVÉE, jamais estimée.
EN_COURS_NAME = "session_en_cours.json"

# Une session par jour pendant 54 ans. Le plafond n'est pas là pour oublier de
# l'histoire — il borne ce qu'un fichier corrompu ou trafiqué peut charger en
# mémoire, au même titre que le plafond d'octets du téléchargeur.
_MAX_SESSIONS = 20_000

# En dessous, ce n'est pas une partie : un double-clic malheureux, un jeu qui
# refuse de démarrer. `GameManager.add_playtime` le lit ici : en dessous, le
# lancement est consigné comme TENTATIVE (`enregistrer_tentative`).
DUREE_MINIMALE = 10
# Un jeu qui a écrit un arrêt fatal (`config_cassee`) : sa boîte d'erreur le garde
# en vie tant qu'on la regarde. Sous ce seuil, la durée peut n'être QUE la boîte :
# tentative. Au-delà, une partie a bien été jouée avant le plantage.
DUREE_MINIMALE_APRES_ARRET = 600


@dataclass(frozen=True, slots=True)
class Tentative:
    """Un lancement qui n'est jamais devenu une partie.

    Un vieux jeu sur Windows 11 échoue souvent en silence (HP7 : sortie 0 en 0,5 s,
    aucun fichier, aucune fenêtre) : on l'enregistre au moment où on le voit.

    **Liste SÉPARÉE de `sessions`, jamais un drapeau dedans**, pour la même raison
    que `herite` ; et `_parse_session` jette de toute façon une durée sous le seuil.
    """

    jeu: str
    debut: datetime
    duree: int          # secondes, < DUREE_MINIMALE (< DUREE_MINIMALE_APRES_ARRET après un arrêt fatal)
    code: int | None    # code de sortie du processus, None si inconnu


@dataclass(frozen=True, slots=True)
class Session:
    """Une partie : quel jeu, quand elle a commencé, combien de temps."""

    jeu: str
    debut: datetime
    duree: int  # secondes
    # Ce qu'une version plus récente a noté sur la partie et que celle-ci ne lit
    # pas, gardé tel quel à la réécriture. Hors comparaison : deux parties restent
    # les mêmes.
    autres: tuple[tuple[str, Any], ...] = field(default=(), compare=False)

    @property
    def jour(self) -> date:
        return self.debut.date()


@dataclass(frozen=True, slots=True)
class Historique:
    """Ce que le launcher a observé : `sessions` est le détail depuis la création du
    journal, `herite` le temps cumulé AVANT lui (en-tête du module)."""

    sessions: tuple[Session, ...] = ()
    herite: dict[str, int] = field(default_factory=dict)
    demarrages: int = 0
    octets_telecharges: int = 0
    tentatives: tuple[Tentative, ...] = ()
    # Clés du fichier que cette version ne connaît pas, réécrites telles quelles.
    inconnus: dict[str, Any] = field(default_factory=dict)

    @property
    def vide(self) -> bool:
        """Aucune session ET aucun temps hérité : il n'y a rien à montrer."""
        return not self.sessions and not any(self.herite.values())


# ─── Fichier ───

# Ce que cette version lit ; le reste est gardé tel quel (`inconnus`, `autres`).
_CLES_JOURNAL = frozenset({"version", "herite", "demarrages", "octets_telecharges",
                           "sessions", "tentatives"})
_CLES_SESSION = frozenset({"jeu", "debut", "duree"})


def chemin_journal() -> Path:
    """Résolu à l'appel, jamais à l'import — voir l'en-tête du module."""
    from src.core.config import CONFIG_FILE_PATH
    return CONFIG_FILE_PATH.parent / JOURNAL_NAME


def _lire_brut(chemin: Path) -> dict[str, Any]:
    if not chemin.exists():
        return {}
    try:
        texte = chemin.read_text(encoding="utf-8")
    except OSError as exc:
        # Pas ouvert (verrou), donc pas corrompu : ni mis de côté, ni écrasé
        # par un journal repartant de vide.
        log.warning("Journal de sessions non lu (%s) — rien ne sera écrit par-dessus", exc)
        marquer_illisible(chemin)
        return {}
    marquer_illisible(chemin, False)
    try:
        data = json_garde.decoder(texte)
    except ValueError as exc:
        # Mis de côté sous un autre nom, jamais écrasé : un historique personnel ne
        # se reconstruit pas.
        log.warning("Journal de sessions illisible (%s) — mis de côté", exc)
        mettre_de_cote(chemin)
        return {}
    if not isinstance(data, dict):
        # JSON valide d'une autre forme (une liste) : tout aussi illisible, et
        # la prochaine écriture l'écrasait sans copie.
        log.warning("Journal de sessions d'une forme inattendue (%s) — mis de côté",
                    type(data).__name__)
        mettre_de_cote(chemin)
        return {}
    return data


def _date(valeur: object) -> datetime:
    """Une date du journal, en heure locale SANS fuseau ; lève ValueError ou TypeError.

    Une date à fuseau (journal retouché, importé) ferait lever le tri contre les
    autres, et tout le journal tomberait.
    """
    d = datetime.fromisoformat(str(valeur))
    return d.astimezone().replace(tzinfo=None) if d.tzinfo is not None else d


def _parse_session(brut: Any) -> Session | None:
    """Une entrée fautive est ignorée, jamais fatale — le reste de l'historique
    vaut mieux que rien."""
    if not isinstance(brut, dict):
        return None
    jeu = brut.get("jeu")
    duree = brut.get("duree")
    if not isinstance(jeu, str) or not jeu:
        return None
    if not isinstance(duree, int) or isinstance(duree, bool) or duree < DUREE_MINIMALE:
        return None
    try:
        debut = _date(brut.get("debut"))
    except (ValueError, TypeError):
        return None
    autres = tuple((k, v) for k, v in brut.items() if k not in _CLES_SESSION)
    return Session(jeu=jeu, debut=debut, duree=duree, autres=autres)


def _parse_tentative(brut: Any) -> Tentative | None:
    """Une tentative fautive est ignorée, jamais fatale — comme une session."""
    if not isinstance(brut, dict):
        return None
    jeu = brut.get("jeu")
    duree = brut.get("duree")
    if not isinstance(jeu, str) or not jeu:
        return None
    if not isinstance(duree, int) or isinstance(duree, bool) or duree < 0:
        return None
    code = brut.get("code")
    if not isinstance(code, int) or isinstance(code, bool):
        code = None
    try:
        debut = _date(brut.get("debut"))
    except (ValueError, TypeError):
        return None
    return Tentative(jeu=jeu, debut=debut, duree=duree, code=code)


def charger(chemin: Path | None = None) -> Historique:
    """Lit le journal. Un fichier absent, vide ou fautif rend un historique vide."""
    data = _lire_brut(chemin or chemin_journal())
    brutes = data.get("sessions")
    sessions: list[Session] = []
    if isinstance(brutes, list):
        for entree in brutes[-_MAX_SESSIONS:]:
            s = _parse_session(entree)
            if s is not None:
                sessions.append(s)
    sessions.sort(key=lambda s: s.debut)

    # Types vérifiés et non `or {}` : un JSON VALIDE d'un mauvais type
    # (`"herite": 5`) levait à chaque retour de partie, sans jamais être mis
    # de côté.
    herite_brut = data.get("herite")
    herite = {}
    for gid, secondes in (herite_brut.items() if isinstance(herite_brut, dict) else ()):
        if isinstance(gid, str) and isinstance(secondes, int) and not isinstance(secondes, bool):
            herite[gid] = max(0, secondes)

    tentatives: list[Tentative] = []
    tentatives_brutes = data.get("tentatives")
    for entree in (tentatives_brutes if isinstance(tentatives_brutes, list) else [])[-_MAX_SESSIONS:]:
        t = _parse_tentative(entree)
        if t is not None:
            tentatives.append(t)
    tentatives.sort(key=lambda t: t.debut)

    def _entier(cle: str) -> int:
        v = data.get(cle)
        return max(0, v) if isinstance(v, int) and not isinstance(v, bool) else 0

    return Historique(tuple(sessions), herite,
                      _entier("demarrages"), _entier("octets_telecharges"),
                      tuple(tentatives),
                      {k: v for k, v in data.items() if k not in _CLES_JOURNAL})


def _ecrire_donnees(data: dict[str, Any], chemin: Path) -> None:
    """Écriture atomique (tmp + rename), même contrat que `Config.save`."""
    if ne_pas_ecraser(chemin):
        raise PermissionError(f"journal non lu cette session, non écrasé : {chemin}")
    chemin.parent.mkdir(parents=True, exist_ok=True)
    texte = json.dumps(data, indent=1, ensure_ascii=False)
    ecrire_atomique(chemin, texte)


def _ecrire(hist: Historique, chemin: Path) -> None:
    """Sérialise l'historique complet, sessions comprises."""
    _ecrire_donnees(
        hist.inconnus | {
            "version": 1,
            "herite": hist.herite,
            "demarrages": hist.demarrages,
            "octets_telecharges": hist.octets_telecharges,
            "sessions": [
                dict(s.autres) | {"jeu": s.jeu, "debut": s.debut.isoformat(timespec="seconds"),
                                  "duree": s.duree}
                for s in hist.sessions[-_MAX_SESSIONS:]
            ],
            "tentatives": [
                {"jeu": t.jeu, "debut": t.debut.isoformat(timespec="seconds"),
                 "duree": t.duree, "code": t.code}
                for t in hist.tentatives[-_MAX_SESSIONS:]
            ],
        },
        chemin,
    )


def amorcer(playtime_seconds: dict[str, int], chemin: Path | None = None) -> bool:
    """Crée le journal s'il n'existe pas, en y gelant les cumuls déjà connus.

    Ne touche plus à `herite` ensuite : le temps joué depuis serait recompté à
    chaque démarrage. Rend True si le journal vient d'être créé.
    """
    chemin = chemin or chemin_journal()
    if chemin.exists():
        return False
    herite = {gid: int(s) for gid, s in (playtime_seconds or {}).items()
              if isinstance(s, int) and not isinstance(s, bool) and s > 0}
    try:
        _ecrire(Historique(herite=herite), chemin)
    except OSError as exc:
        log.warning("Journal de sessions non créé : %s", exc)
        return False
    log.info("Journal de sessions créé (%d jeu(x) hérité(s))", len(herite))
    return True


def _muter(chemin: Path | None, transformer: Callable[[Historique], Historique]) -> None:
    """Lit, applique `transformer`, réécrit. Un échec d'écriture ne remonte
    jamais : perdre une statistique n'est pas une raison d'interrompre une
    partie qui vient de se terminer."""
    chemin = chemin or chemin_journal()
    try:
        _ecrire(transformer(charger(chemin)), chemin)
    except OSError as exc:
        log.warning("Journal de sessions non mis à jour : %s", exc)


def _muter_compteur(chemin: Path | None, cle: str, delta: int) -> None:
    """Incrémente un des deux compteurs SANS matérialiser l'historique.

    Appelé AVANT le premier rendu de la fenêtre : 43 ms au plafond de 20 000
    sessions, contre 105 par `_muter`. Le reste du fichier est réécrit tel quel.
    """
    chemin = chemin or chemin_journal()
    data = _lire_brut(chemin)
    if not data:
        # Journal encore inexistant : le chemin complet sait en écrire un neuf.
        # N'arrive pas en pratique — `amorcer` tourne à la construction du
        # GameManager, donc avant qu'aucun compteur ne bouge.
        _muter(chemin, lambda h: replace(h, **{cle: getattr(h, cle) + delta}))
        return
    ancien = data.get(cle)
    if not isinstance(ancien, int) or isinstance(ancien, bool):
        ancien = 0
    data[cle] = max(0, ancien + delta)
    try:
        _ecrire_donnees(data, chemin)
    except OSError as exc:
        log.warning("Journal de sessions non mis à jour : %s", exc)


def enregistrer_session(jeu: str, debut: datetime, duree: int, chemin: Path | None = None) -> None:
    """Ajoute une partie au journal."""
    if not jeu or duree < DUREE_MINIMALE:
        return
    session = Session(jeu=jeu, debut=debut, duree=int(duree))
    # `replace` et non un `Historique(...)` reconstruit champ par champ : les
    # quatre étaient recopiés POSITIONNELLEMENT à trois endroits, donc un champ
    # ajouté un jour au milieu aurait décalé les valeurs en silence.
    _muter(chemin, lambda h: replace(h, sessions=h.sessions + (session,)))


def enregistrer_demarrage(chemin: Path | None = None) -> None:
    """Un démarrage du launcher de plus."""
    _muter_compteur(chemin, "demarrages", 1)


def enregistrer_telechargement(octets: int, chemin: Path | None = None) -> None:
    """Cumule ce que le launcher a réellement rapatrié."""
    if octets <= 0:
        return
    _muter_compteur(chemin, "octets_telecharges", int(octets))


def enregistrer_tentative(jeu: str, debut: datetime, duree: int,
                          code: int | None = None, chemin: Path | None = None) -> None:
    """Consigne un lancement qui n'a pas donné de partie.

    Rien ne l'affiche aujourd'hui, et c'est volontaire : ce qui n'est pas noté
    maintenant est perdu, l'affichage pourra se calculer après coup.
    """
    if not jeu or duree < 0:
        return
    t = Tentative(jeu=jeu, debut=debut, duree=int(duree), code=code)
    _muter(chemin, lambda h: replace(h, tentatives=h.tentatives + (t,)))


# ─── Partie en cours ───

def chemin_en_cours() -> Path:
    """Résolu à l'appel, comme `chemin_journal` — même garde de test."""
    from src.core.config import CONFIG_FILE_PATH
    return CONFIG_FILE_PATH.parent / EN_COURS_NAME


def ouvrir_session(jeu: str, debut: datetime, chemin: Path | None = None) -> None:
    """Note qu'une partie commence. À appeler AU LANCEMENT."""
    _ecrire_en_cours(jeu, debut, debut, chemin)


def battre_session(vu_a: datetime, chemin: Path | None = None) -> None:
    """Rafraîchit « dernière fois où on a vu le jeu tourner », pendant la partie."""
    chemin = chemin or chemin_en_cours()
    data = _lire_brut(chemin)
    jeu, debut = data.get("jeu"), data.get("debut")
    if not isinstance(jeu, str) or not jeu or not isinstance(debut, str):
        return
    try:
        _ecrire_en_cours(jeu, _date(debut), vu_a, chemin)
    except ValueError:
        return


def fermer_session(chemin: Path | None = None) -> None:
    """La partie s'est terminée normalement : plus rien à récupérer."""
    chemin = chemin or chemin_en_cours()
    try:
        chemin.unlink(missing_ok=True)
    except OSError as exc:
        log.warning("Partie en cours non effacée : %s", exc)


def recuperer_session_interrompue(chemin: Path | None = None) -> Session | None:
    """Rattrape une partie que le launcher n'a pas vue se terminer.

    La durée retenue est `vu_a - debut`, ce qu'on a OBSERVÉ : une borne basse, jamais
    une estimation. Le fichier est effacé dans tous les cas.

    Rend la session enregistrée, ou None s'il n'y avait rien à rattraper.
    """
    chemin = chemin or chemin_en_cours()
    data = _lire_brut(chemin)
    fermer_session(chemin)
    jeu = data.get("jeu")
    if not isinstance(jeu, str) or not jeu:
        return None
    try:
        debut = _date(data.get("debut"))
        vu_a = _date(data.get("vu_a"))
    except (ValueError, TypeError):
        return None
    duree = int((vu_a - debut).total_seconds())
    if duree < DUREE_MINIMALE:
        return None
    enregistrer_session(jeu, debut, duree)
    log.info("Partie interrompue rattrapée : %s, %d s observées", jeu, duree)
    return Session(jeu=jeu, debut=debut, duree=duree)


def _ecrire_en_cours(jeu: str, debut: datetime, vu_a: datetime, chemin: Path | None) -> None:
    chemin = chemin or chemin_en_cours()
    try:
        _ecrire_donnees({"jeu": jeu,
                         "debut": debut.isoformat(timespec="seconds"),
                         "vu_a": vu_a.isoformat(timespec="seconds")}, chemin)
    except OSError as exc:
        # Perdre le filet ne doit pas empêcher de jouer.
        log.warning("Partie en cours non notée : %s", exc)


# ─── Dérivations (pures) ───

def temps_par_jeu(hist: Historique) -> dict[str, int]:
    """Secondes par jeu, hérité COMPRIS — c'est la seule dérivation où il entre."""
    total = Counter(hist.herite)
    for s in hist.sessions:
        total[s.jeu] += s.duree
    return {gid: secondes for gid, secondes in total.items() if secondes > 0}


def temps_total(hist: Historique) -> int:
    return sum(temps_par_jeu(hist).values())


def parties_par_jeu(hist: Historique) -> dict[str, int]:
    return dict(Counter(s.jeu for s in hist.sessions))


def plus_longue(hist: Historique) -> Session | None:
    return max(hist.sessions, key=lambda s: s.duree, default=None)


def derniere_par_jeu(hist: Historique) -> dict[str, date]:
    dernier: dict[str, date] = {}
    for s in hist.sessions:
        jour = s.jour
        if jour > dernier.get(s.jeu, date.min):
            dernier[s.jeu] = jour
    return dernier


def par_mois(hist: Historique) -> dict[tuple[int, int], int]:
    """Secondes par (année, mois) de DÉBUT de partie.

    Une partie se rattache à son DÉBUT : commencée le 31 à 23 h, elle compte pour
    le mois où on l'a lancée. Le temps hérité n'a pas de date, il n'entre pas.
    """
    mois: Counter[tuple[int, int]] = Counter()

    for s in hist.sessions:
        mois[(s.debut.year, s.debut.month)] += s.duree
    return dict(mois)


def douze_mois(hist: Historique, aujourdhui: date | None = None) -> list[tuple[int, int, int]]:
    """Les douze derniers mois, le courant en dernier : [(année, mois, secondes)].

    Toujours douze cases, même vides — c'est l'axe du graphique, pas une
    donnée ; un axe qui rétrécit quand on joue peu a l'air cassé.
    """
    aujourdhui = aujourdhui or date.today()
    cumul = par_mois(hist)
    cases = []
    for recul in range(11, -1, -1):
        rang = aujourdhui.year * 12 + (aujourdhui.month - 1) - recul
        annee, mois = divmod(rang, 12)
        cases.append((annee, mois + 1, cumul.get((annee, mois + 1), 0)))
    return cases


def temps_annee(hist: Historique, annee: int) -> int:
    return sum(s for (a, _), s in par_mois(hist).items() if a == annee)
