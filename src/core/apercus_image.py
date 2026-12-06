"""Les aperçus avant/après des réglages de la page Image (décision de Ludo du 2026-11-12, point 4).

Deux images par réglage et par jeu, tirées de paires prises EN JEU (même partie, même vue, un seul
réglage changé) : la valeur Accio livrée et une autre valeur, sur la fenêtre 640 × 360 de la capture
2560 × 1440 où l'effet se voit le plus, pixels d'origine. Fabriquées par l'atelier
(`apercus_image.py`), rangées dans `assets/apercus_image/<jeu>/<ident>_accio.jpg` et `_autre.jpg`,
décrites par `index.json` : `{jeu: {ident: {"autre": libellé de l'autre valeur (clé tr()), …}}}`. Un réglage
peut se montrer à trois endroits du jeu : `<ident>_2_accio.jpg`, `<ident>_3_accio.jpg` et leur `_autre`. Un
préréglage a les siennes sous `prereglage_<ident>`.

HP1, HP2, HP3, HP5 et HP6 en ont (2026-11-29) ; HP4 aucun (sa caméra ne revient jamais au même point),
HP7 et HP8 n'ont pas de réglage d'image. Un réglage sans aperçu n'en montre aucun.
Aucune fonction ne lève.
"""

from dataclasses import dataclass
from pathlib import Path

from src.core import json_garde
from src.core.config import ASSETS_DIR

DOSSIER = ASSETS_DIR / "apercus_image"

# Les noms que peut porter l'autre valeur (clés tr(), traduites) : un libellé hors de cette liste
# ne s'afficherait qu'en français, l'aperçu n'est pas montré.
LIBELLES = ("Coupé", "Coupés", "Allumé", "Aucune", "D'origine", "Maximale", "Pack HD", "Filtrage ×4", "MSAA ×4", "×1,5",
            # HP1 à HP3 (2026-11-28) : les noms que leurs réglages donnent déjà à l'autre valeur.
            "Éteint", "Forts", "Plus nettes", "Aucun", "Celui du jeu", "Celle du jeu",
            # HP6, étalonnage (paires du 2026-12-06).
            "Plus sombre", "Relevés", "Forte")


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
