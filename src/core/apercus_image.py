"""Les aperçus avant/après des réglages de la page Image.

Deux images par réglage et par jeu, tirées de paires prises EN JEU (même partie, même vue, un seul
réglage changé) : la valeur Accio livrée et une autre valeur, en 1280 × 720 pixels d'origine autour de la
fenêtre de la capture 2560 × 1440 où l'effet se voit le plus (quelques-unes de HP6 restent en 640 × 360) ; un
effet sur toute l'image (couleurs, halo, vignette…) montre la scène entière réduite. Fabriquées par l'atelier
(`apercus_image.py`), rangées dans `assets/apercus_image/<jeu>/<ident>_accio.jpg` et `_autre.jpg`,
décrites par `index.json` : `{jeu: {ident: {"autre": libellé de l'autre valeur (clé tr()), …}}}`. Un réglage
peut se montrer à trois endroits du jeu : `<ident>_2_accio.jpg`, `<ident>_3_accio.jpg` et leur `_autre`. Un
préréglage a les siennes sous `prereglage_<ident>`.

Les jeux de HP1 à HP7 partie 2 en ont, Quidditch aucun. Un réglage sans aperçu n'en montre aucun.
Aucune fonction ne lève.
"""

from dataclasses import dataclass
from pathlib import Path

from src.core import json_garde
from src.core.config import ASSETS_DIR

DOSSIER = ASSETS_DIR / "apercus_image"

# Les noms que peut porter l'autre valeur (clés tr(), traduites) : un libellé hors de cette liste
# ne s'afficherait qu'en français, l'aperçu n'est pas montré.
LIBELLES = ("Coupé", "Coupés", "Allumé", "Aucune", "D'origine", "Maximale", "Pack HD", "Filtrage ×4", "MSAA ×4", "×1,5", "×1,25",
            # HP1 à HP3 : les noms que leurs réglages donnent déjà à l'autre valeur.
            "Éteint", "Forts", "Plus nettes", "Aucun", "Celui du jeu", "Celle du jeu",
            # HP6, étalonnage (paires du 2026-12-06).
            "Plus sombre", "Relevés", "Forte",
            # Paires du 2026-12-31 : réglages de couleur.
            "Plus clairs", "Marqué", "Vert difficile à voir", "Plus rose", "Plus verte", "Plus froide",
            "Très forte",
            # Sous-titres de HP1 à HP3.
            "Jamais", "Dyslexie", "Très grande", "Jaune")


@dataclass(frozen=True, slots=True)
class Apercu:
    accio: Path       # la valeur Accio livrée
    autre: Path       # l'autre valeur
    libelle: str      # le nom de l'autre valeur (clé tr())


def apercus(jeu: str, ident: str, dossier: Path = DOSSIER) -> tuple[Apercu, ...]:
    """Les vues (trois au plus) du réglage `ident` dans le jeu `jeu` ; vide s'il n'en a pas."""
    try:
        index = json_garde.lire(dossier / "index.json")
    except (OSError, ValueError):
        return ()
    fiche = index.get(jeu, {}).get(ident) if isinstance(index, dict) else None
    if not isinstance(fiche, dict) or (libelle := fiche.get("autre")) not in LIBELLES or not isinstance(libelle, str):
        return ()
    vues = (Apercu(dossier / jeu / f"{ident}{n}_accio.jpg", dossier / jeu / f"{ident}{n}_autre.jpg", libelle)
            for n in ("", "_2", "_3"))
    return tuple(v for v in vues if v.accio.is_file() and v.autre.is_file())
