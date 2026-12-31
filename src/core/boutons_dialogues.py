"""Le bouton de la manette, à côté de la touche que nomment les conseils (HP1 à HP3, issue #67).

« Maintiens le bouton gauche de la souris [R2/RT] » : la phrase reste celle que dit la voix, la manette
s'ajoute derrière, une fois par réplique et par bouton. Les noms valent pour les manettes PlayStation et
Xbox, avec les boutons que le launcher et son correctif leur donnent dans ces jeux.

Seules les consignes dont le bouton est sûr sont complétées. Les cours de sorts de HP2 et les flèches de
HP3 gardent leur texte. `noms_dialogues` lit et écrit les fichiers, pour les deux aides en une fois.
"""

import re

_LANGUES = ("fr", "en", "es")
_TIR = "R2/RT"
_SAUT = ("croix/A", "Cross/A", "equis/A")
_MENU = "Options/Start"
_GAUCHE = ("stick gauche", "left stick", "stick izquierdo")
_DROIT = ("stick droit", "right stick", "stick derecho")

# Pour chaque bouton, sa touche telle que la nomment les dialogues français, anglais et espagnols.
_CLIC_GAUCHE = (r"bouton (?:gauche )?de la souris", r"(?<!right )(?:left )?mouse button",
                r"bot[oó]n (?:izquierdo )?del rat[oó]n")
_CLIC_DROIT = (r"bouton droit de la souris", r"right mouse button", r"bot[oó]n derecho del rat[oó]n")
_SAUTER = (r"touche de saut", r"jump button", r"bot[oó]n saltar")
_ECHAP = (r"touche (?:<[eé]chap>|[eé]chap)", r"escape (?:\(esc\) )?key|<esc>|pressing escape",
          r"puls\w+ escape|<esc>")
_FLECHES = (r"touches fléchées", r"arrow keys", r"teclas de (?:flechas?|dirección)")

# HP1 : le balai et les objets que l'on fait voler suivent le stick de la souris, à droite.
_FLECHES_DE = {"hp1": _DROIT, "hp2": _GAUCHE}
# HP2, « Pour accélérer… le bouton droit de la souris » : la croix y attrape le Vif, elle n'accélère pas.
_SAUF = frozenset({"pc_owd_quidintro_07"})

_REPLIQUE = re.compile(r"(?m)^(?P<nom>[^=\r\n;\[]+)=(?P<texte>[^\r\n]*)")
_POSES = re.compile(r" \[(?:" + "|".join(re.escape(b) for b in (_TIR, _MENU, *_SAUT, *_GAUCHE, *_DROIT)) + r")\]")


def _regles(game_id: str, langue: str) -> list[tuple[re.Pattern[str], str]]:
    i = _LANGUES.index(langue)
    regles = [(_CLIC_GAUCHE[i], _TIR), (_CLIC_DROIT[i], _SAUT[i]), (_SAUTER[i], _SAUT[i]), (_ECHAP[i], _MENU)]
    if fleches := _FLECHES_DE.get(game_id):
        regles.append((_FLECHES[i], fleches[i]))
    return [(re.compile(motif, re.IGNORECASE), bouton) for motif, bouton in regles]


def transformer(game_id: str, texte: str, langue: str, oui: bool) -> str:
    """Le fichier avec les boutons, ou sans : partir de l'un ou de l'autre donne le même résultat."""
    nu = _POSES.sub("", texte)
    if not oui:
        return nu
    regles = _regles(game_id, langue)

    def ligne(m: re.Match[str]) -> str:
        if m["nom"].strip().lower() in _SAUF:
            return m[0]
        replique = m["texte"]
        for motif, bouton in regles:
            replique = motif.sub(lambda t, b=bouton: f"{t[0]} [{b}]", replique, count=1)
        return f"{m['nom']}={replique}"
    return _REPLIQUE.sub(ligne, nu)
