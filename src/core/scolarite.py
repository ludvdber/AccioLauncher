"""Les sept années : lire le catalogue comme une scolarité.

Rien de neuf n'est collecté : l'année vient du catalogue (`GameData.annee`), le reste
de l'état d'installation et du temps de jeu.

① **L'année vient du catalogue, jamais du rang du jeu dans la liste** : sans `annee`
(la Coupe du Monde de Quidditch), un jeu est hors des cours.

② **Une année peut porter plusieurs jeux** (les deux parties de HP7).

③ **On ne prétend pas savoir qu'un jeu est TERMINÉ** : l'année en cours est la plus
haute année COMMENCÉE.
"""

from dataclasses import dataclass
from enum import StrEnum
from collections.abc import Callable, Iterable, Sequence

from src.core.game_data import GameData

# Les sept années s'affichent même quand aucun jeu ne les remplit.
ANNEES = 7


class Statut(StrEnum):
    """Où en est une année. Jamais « terminée » : on ne le sait pas."""

    ABSENTE = "absente"        # aucun jeu installé, jamais joué
    EN_ATTENTE = "en_attente"  # installé, jamais lancé — « elle vous attend »
    COMMENCEE = "commencee"    # du temps de jeu enregistré


@dataclass(frozen=True)
class Annee:
    """Une année de scolarité, et les jeux qui la racontent."""

    numero: int
    jeux: tuple[GameData, ...]
    statut: Statut
    secondes: int

    @property
    def vide(self) -> bool:
        """Aucun jeu du catalogue ne porte cette année."""
        return not self.jeux


def _statut(jeux: Sequence[GameData], installe: Callable[[str], bool], secondes: int) -> Statut:
    if secondes > 0:
        return Statut.COMMENCEE
    if any(installe(j.id) for j in jeux):
        return Statut.EN_ATTENTE
    return Statut.ABSENTE


def annees(games: Iterable[GameData], installe: Callable[[str], bool],
           temps: Callable[[str], int]) -> list[Annee]:
    """Les sept années, dans l'ordre, remplies par le catalogue.

    `installe(game_id) -> bool` et `temps(game_id) -> int` (secondes) sont passés
    EXPLICITEMENT : le module reste pur.
    """
    par_annee: dict[int, list[GameData]] = {n: [] for n in range(1, ANNEES + 1)}
    for jeu in games:
        if 1 <= jeu.annee <= ANNEES:
            par_annee[jeu.annee].append(jeu)

    resultat = []
    for numero in range(1, ANNEES + 1):
        jeux = tuple(par_annee[numero])
        secondes = sum(temps(j.id) for j in jeux)
        resultat.append(Annee(numero=numero, jeux=jeux,
                              statut=_statut(jeux, installe, secondes),
                              secondes=secondes))
    return resultat


def annee_courante(liste: Sequence[Annee]) -> int:
    """L'année où l'on se trouve : la plus haute qui soit COMMENCÉE, sinon 0 (« la
    lettre vient d'arriver »).

    Pas la première non commencée : quelqu'un qui joue HP5 sans avoir touché HP1 est
    en 5ᵉ année.
    """
    return max((a.numero for a in liste if a.statut is Statut.COMMENCEE),
               default=0)
