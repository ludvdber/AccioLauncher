"""Les vues déjà bâties d'une rubrique, une par jeu : revenir sur un jeu ne rebâtit rien.

`VuesGardees` est une pile de widgets rangés par jeu, chacun avec la SIGNATURE de ce
qu'il montre (morceaux ouverts, sauvegardes…). Même signature : la vue ressort telle
quelle, là où on l'avait laissée. Autre signature : elle est détruite et rebâtie.
Au-delà de `memoire.vues_gardees()`, la plus ancienne s'en va.
"""

from collections.abc import Callable

from PyQt6.QtWidgets import QStackedWidget, QWidget

from src.core import memoire


class VuesGardees[V: QWidget]:
    """Les vues par jeu d'une pile, qui peut porter aussi d'autres pages."""

    def __init__(self, pile: QStackedWidget, en_partant: Callable[[V], None] = lambda _vue: None) -> None:
        self._pile = pile
        self._en_partant = en_partant         # ce que la vue fait tourner s'arrête avant sa destruction
        self._vues: dict[str, tuple[object, V]] = {}

    def __contains__(self, jeu: str) -> bool:
        return jeu in self._vues

    def toutes(self) -> list[V]:
        return [vue for _signature, vue in self._vues.values()]

    def trouver(self, jeu: str) -> V | None:
        entree = self._vues.get(jeu)
        return entree[1] if entree is not None else None

    def prendre(self, jeu: str, signature: object, batir: Callable[[], V]) -> tuple[V, bool]:
        """La vue de `jeu` et si elle vient d'être bâtie. Elle devient la plus récente."""
        entree = self._vues.pop(jeu, None)
        if entree is not None and entree[0] == signature:
            self._vues[jeu] = entree
            return entree[1], False
        if entree is not None:
            self._detruire(entree[1])
        vue = batir()
        if self._pile.indexOf(vue) < 0:
            self._pile.addWidget(vue)
        self._vues[jeu] = (signature, vue)
        while len(self._vues) > memoire.vues_gardees():
            self._detruire(self._vues.pop(next(iter(self._vues)))[1])
        return vue, True

    def vider(self) -> None:
        while self._vues:
            self._detruire(self._vues.popitem()[1][1])

    def _detruire(self, vue: V) -> None:
        self._en_partant(vue)
        self._pile.removeWidget(vue)
        vue.hide()
        vue.deleteLater()
