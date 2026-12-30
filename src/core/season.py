"""L'Almanach de Poudlard : quelle ambiance, à quelle date, et à quoi elle ressemble.

`config.season` vaut "auto" (selon la date) ou l'identifiant d'une ambiance.
Un changement depuis Paramètres s'applique EN DIRECT (les particules sont
re-semées), contrairement au thème qui demande un redémarrage.

**Ce module ne peint rien et n'importe pas Qt** : le calendrier, et le `Profil`
de chaque ambiance (tous les nombres qui la distinguent). `particles.py` les
peint. Ajouter une ambiance est une ligne de table, qui s'essaie sans fenêtre.
"""

from dataclasses import dataclass, field
from datetime import date

# `None` dans une palette = l'accent du THÈME en cours : une couleur figée ici
# casserait le thème de maison.
Couleur = tuple[int, int, int] | None
Palette = tuple[tuple[Couleur, float], ...]


@dataclass(frozen=True)
class Profil:
    """Tout ce qui distingue une ambiance, en NOMBRES.

    Les intervalles sont des `(min, max)` tirés au hasard par particule. Les
    défauts décrivent l'ambiance ordinaire : une autre ne déclare que ce qu'elle
    change.
    """

    nombre: int = 35
    forme: str = "point"
    # Part des particules qui portent la forme ; le reste reste en points.
    # C'est ce qui donne la « poudreuse » derrière les flocons.
    part_forme: float = 1.0
    palette: Palette = field(
        default_factory=lambda: ((None, 0.7), ((200, 200, 230), 0.3)))
    taille: tuple[float, float] = (1.5, 4.0)
    # Négatif = monte (braises, poussière), positif = tombe (flocons, cendres).
    vitesse_y: tuple[float, float] = (-0.5, -0.2)
    derive_x: tuple[float, float] = (-0.2, 0.2)
    oscillation: float = 0.15
    vitesse_phase: float = 0.008
    scintillement: tuple[float, float] = (1.5, 1.5)
    opacite: tuple[float, float] = (0.10, 0.35)
    variation: tuple[float, float] = (0.05, 0.15)
    proba_halo: float = 0.15
    halo: tuple[float, float] = (8.0, 14.0)
    vitesse_rotation: tuple[float, float] = (0.0, 0.0)
    # Taille des particules qui N'ONT PAS la forme (poudreuse de fond).
    taille_fond: tuple[float, float] | None = None


_ORDINAIRE = Profil()

# Effets animés coupés (`effets.saison_des_particules`) : aucune particule. Ce n'est pas une ambiance à choisir :
# « aucune » garde les poussières dorées ordinaires.
SANS_PARTICULES = "sans_particules"
_VIDE = Profil(nombre=0)

PROFILS: dict[str, Profil] = {
    "aucune": _ORDINAIRE,

    # ── 31 octobre · Halloween ──────────────────────────────────────────
    # Braises de feu de sorcière : orange et violet, halo large et fréquent,
    # scintillement rapide, montée plus vive.
    "halloween": Profil(
        nombre=45,
        palette=(((255, 140, 0), 0.60), ((150, 90, 220), 0.25),
                 ((200, 200, 230), 0.15)),
        taille=(1.5, 3.5),
        vitesse_y=(-0.75, -0.35),
        oscillation=0.30,
        scintillement=(3.0, 5.0),
        opacite=(0.15, 0.40),
        variation=(0.12, 0.28),
        proba_halo=0.55,
        halo=(10.0, 18.0),
    ),

    # ── Décembre · Noël ─────────────────────────────────────────────────
    # Vrais flocons à six branches qui TOMBENT en tournoyant, sur un fond de
    # poudreuse plus fine.
    "noel": Profil(
        nombre=55,
        forme="flocon",
        part_forme=0.75,
        palette=(((235, 240, 255), 0.8), ((200, 210, 240), 0.2)),
        taille=(2.5, 5.0),
        taille_fond=(1.2, 2.5),
        vitesse_y=(0.25, 0.6),
        oscillation=0.50,
        vitesse_phase=0.012,
        opacite=(0.20, 0.45),
        proba_halo=0.10,
        vitesse_rotation=(-0.8, 0.8),
    ),

    # ── 1ᵉʳ septembre · La rentrée ──────────────────────────────────────
    # Les lettres de Poudlard DESCENDENT en tournoyant, leur cachet de cire à
    # l'accent du thème ; quelques escarbilles dorées montent derrière. La taille
    # est un seuil de lisibilité : à 3–5,5 px, elles se lisaient comme des grains
    # de poussière. Il faut une douzaine de pixels pour voir le rabat ; en
    # contrepartie on en met MOINS.
    "rentree": Profil(
        nombre=30,
        forme="enveloppe",
        part_forme=0.5,
        palette=(((244, 236, 214), 0.75), ((214, 196, 150), 0.25)),
        taille=(6.5, 11.0),
        taille_fond=(1.2, 2.4),
        vitesse_y=(0.18, 0.45),
        derive_x=(-0.25, 0.25),
        oscillation=0.55,
        vitesse_phase=0.010,
        opacite=(0.18, 0.42),
        variation=(0.06, 0.14),
        proba_halo=0.12,
        halo=(8.0, 13.0),
        vitesse_rotation=(-0.45, 0.45),
    ),

    # ── 31 juillet · L'anniversaire ─────────────────────────────────────
    # Les bougies de la Grande Salle : des flammes presque immobiles, avec un halo
    # chaud sur PRESQUE toutes (c'est lui qui fait la scène).
    "anniversaire": Profil(
        nombre=28,
        forme="flamme",
        part_forme=0.8,
        palette=(((255, 205, 110), 0.6), ((255, 170, 60), 0.3),
                 ((255, 240, 200), 0.1)),
        # Même leçon que les lettres : à 2,2 px la goutte sortait en filament
        # d'un pixel de large, donc en trait et non en flamme.
        taille=(3.2, 5.6),
        taille_fond=(1.0, 2.0),
        vitesse_y=(-0.16, -0.05),
        derive_x=(-0.06, 0.06),
        oscillation=0.08,
        vitesse_phase=0.014,
        scintillement=(2.0, 3.4),
        opacite=(0.22, 0.48),
        variation=(0.10, 0.20),
        proba_halo=0.85,
        halo=(12.0, 22.0),
    ),

    # ── 2 mai · La bataille de Poudlard ─────────────────────────────────
    # Des cendres froides qui tombent lentement et dérivent beaucoup ; quelques
    # braises mourantes. Une commémoration : rien n'y brille.
    "bataille": Profil(
        nombre=50,
        palette=(((168, 172, 186), 0.55), ((120, 126, 142), 0.30),
                 ((196, 110, 70), 0.15)),
        taille=(1.2, 3.0),
        vitesse_y=(0.10, 0.35),
        derive_x=(-0.35, 0.35),
        oscillation=0.42,
        vitesse_phase=0.006,
        scintillement=(0.8, 1.6),
        opacite=(0.12, 0.30),
        variation=(0.04, 0.10),
        proba_halo=0.08,
        halo=(6.0, 11.0),
    ),
}

# Ordre d'affichage dans Paramètres (le sélecteur le lit). "auto" est résolu via
# `current_season()`.
SEASONS = ("auto", "aucune", "halloween", "noel",
           "rentree", "anniversaire", "bataille")

# Libellés du sélecteur. Ils portent la DATE : « 2 mai » seul ne dit rien à qui
# n'a pas la référence. Résolus par `tr()` À L'APPEL : ces clés doivent exister
# dans chaque `src/data/i18n/*.json`.
SEASON_LABELS: dict[str, str] = {
    "auto": "Automatique (selon la date)",
    "aucune": "Aucune",
    "halloween": "Halloween (octobre)",
    "noel": "Noël (décembre)",
    "rentree": "La rentrée (1ᵉʳ septembre)",
    "anniversaire": "L'anniversaire (31 juillet)",
    "bataille": "La bataille de Poudlard (2 mai)",
}

# ── L'Almanach : un MOIS, une ambiance ───────────────────────────────────
# Chaque ambiance tient tout son mois : limitée à son jour exact, la plupart des
# gens ne la verraient jamais. Le JOUR ne compte que pour le fait du jour
# (`almanach.py`).
_MOIS: dict[int, str] = {
    5: "bataille",       # mai — la bataille de Poudlard (2 mai 1998)
    7: "anniversaire",   # juillet — l'anniversaire de Harry (31 juillet)
    9: "rentree",        # septembre — le Poudlard Express (1ᵉʳ septembre)
    10: "halloween",     # octobre
    12: "noel",          # décembre
}
# Les douze jours de Noël débordent sur janvier : le launcher reste en tenue
# de fête pendant les vacances scolaires, pas seulement en décembre.
_NOEL_JANVIER = 6


def profil(season: str) -> Profil:
    """Le `Profil` d'une ambiance ; l'ordinaire si elle est inconnue (une config
    écrite par une version plus récente du launcher)."""
    return _VIDE if season == SANS_PARTICULES else PROFILS.get(season, _ORDINAIRE)


def current_season(today: date | None = None) -> str:
    """L'ambiance du jour selon l'Almanach."""
    today = today or date.today()
    if today.month == 1 and today.day <= _NOEL_JANVIER:
        return "noel"
    return _MOIS.get(today.month, "aucune")


def resolve(config_value: str, today: date | None = None) -> str:
    """Traduit la valeur de config en ambiance effective ("auto" → date du jour)."""
    if config_value == "auto":
        return current_season(today)
    return config_value if config_value in SEASONS else "aucune"
