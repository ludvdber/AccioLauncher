"""Les étapes du démarrage, annoncées par ceux qui les font.

Une étape n'est dite qu'au moment où son travail commence VRAIMENT (règle 123).
Le catalogue et vos jeux se font dans `GameManager`, la bibliothèque dans
`MainWindow`, la fenêtre dans `main.py` : chacun annonce la sienne ici, et
l'écran de démarrage écoute. Sans écran (tests, assistant), l'annonce ne coûte
rien.

Pas de bandes-annonces dans la liste : elles se téléchargent APRÈS l'ouverture,
en arrière-plan, et c'est la barre du bas qui le dit.
"""

from collections.abc import Callable

CATALOGUE = "catalogue"
JEUX = "jeux"
BIBLIOTHEQUE = "bibliotheque"
FENETRE = "fenetre"

# L'ordre de la ligne à l'écran.
ETAPES = (CATALOGUE, JEUX, BIBLIOTHEQUE, FENETRE)

_auditeur: Callable[[str], None] | None = None


def ecouter(auditeur: Callable[[str], None] | None) -> None:
    """Un seul auditeur : l'écran de démarrage. None le retire."""
    global _auditeur
    _auditeur = auditeur


def annoncer(etape: str) -> None:
    """`etape` commence. Une étape inconnue ou sans auditeur ne fait rien."""
    if _auditeur is not None and etape in ETAPES:
        _auditeur(etape)
