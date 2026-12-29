"""Les nouveautés du launcher, montrées une fois, juste après sa mise à jour.

Maquette « Nouveautés du launcher » validée par Ludo le 2026-10-14. Une mise à
jour installée en un clic ne disait rien de ce qu'elle apportait : le joueur
voyait une barre de plus, une page refaite, et devait deviner. La page le dit
au premier lancement de la nouvelle version, puis revient à la demande depuis
le numéro de version d'À propos.

Le contenu vit dans `src/data/nouveautes.json`, EMBARQUÉ : il parle de cette
version-ci, il part avec elle, et il se lit sans réseau. Chaque texte porte
ses traductions à côté de lui (`{"fr": …, "en": …, "es": …}`), comme le
catalogue (règle 55) et pas dans les fichiers de langue : c'est du contenu, pas
de l'interface. Repli sur le français, comme le catalogue.

Un fichier absent, illisible ou sans entrée pour la version courante rend
None : la page ne s'ouvre pas, rien d'autre ne change.

La question « Mise à jour disponible » montre la une de la version PROPOSÉE
(`la_une`) : le même fichier, lu en ligne au tag de cette version (`lire`).
"""

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.core.config import APP_VERSION, NOUVEAUTES_PATH
from src.core.i18n import get_language, texte_dans
from src.core.version_utils import compare_versions

log = logging.getLogger(__name__)

# L'ordre de la liste à l'écran.
GENRES = ("nouveau", "ameliore", "corrige")
# Les brèves de la une, une phrase chacune.
_BREVES_MAX = 4
_FIN_DE_PHRASE = re.compile(r"(?<=[.!?])\s+(?=[A-ZÀ-Ý¡¿])")


@dataclass(frozen=True)
class PointFort:
    icone: str
    titre: str
    texte: str
    # Les jeux concernés, en jaquettes au pied de la carte : le texte n'a plus à les nommer.
    jeux: tuple[str, ...] = ()


@dataclass(frozen=True)
class Changement:
    genre: str
    texte: str


@dataclass(frozen=True)
class Annonce:
    """Un message à faire lire AVANT les nouveautés (1.3.1 : la fin des jeux
    livrés par le launcher, Ludo 2026-10-30). `discord` ajoute le bouton qui
    mène à la communauté."""
    titre: str
    paragraphes: tuple[str, ...]
    discord: bool = False
    # La phrase d'appel, en or au-dessus du bouton (Ludo : « insiste beaucoup
    # sur le passage sur Discord »). Vide : pas de phrase.
    appel: str = ""


@dataclass(frozen=True)
class Nouveautes:
    version: str
    depuis: str
    points_forts: tuple[PointFort, ...]
    changements: tuple[Changement, ...]
    # Le nom de la version (« Revelio · Folio Magi ») : un numéro seul ne dit
    # rien à personne. Vide : la page ne montre que le numéro.
    nom: str = ""
    annonce: Annonce | None = None


@dataclass(frozen=True)
class Une:
    """Ce qui tient dans la fenêtre de mise à jour : un titre, son texte, quelques brèves."""
    titre: str
    texte: str
    jeux: tuple[str, ...]
    breves: tuple[Changement, ...]


def mise_a_jour_installee(precedente: str) -> bool:
    """La version lancée la dernière fois est-elle plus ancienne que celle-ci ?

    Vide : la config a été écrite par une version d'avant la 1.1.6, qui ne
    notait pas encore sa version. C'est donc aussi une mise à jour. Un premier
    lancement, lui, part de `Config()`, qui porte déjà la version courante.
    """
    return not precedente or compare_versions(APP_VERSION, precedente) > 0


def _liste(valeur: object) -> list[Any]:
    return valeur if isinstance(valeur, list) else []


def _annonce(valeur: object, langue: str) -> Annonce | None:
    """L'annonce d'une version ; None sans titre ou sans un paragraphe lisible."""
    if not isinstance(valeur, dict):
        return None
    titre = texte_dans(valeur.get("titre"), langue)
    paragraphes = tuple(p for p in (texte_dans(v, langue) for v in _liste(valeur.get("paragraphes")))
                        if p)
    if not titre or not paragraphes:
        return None
    return Annonce(titre, paragraphes, valeur.get("discord") is True,
                   texte_dans(valeur.get("appel"), langue))


def charger(version: str = APP_VERSION, langue: str | None = None,
            chemin: Path = NOUVEAUTES_PATH) -> Nouveautes | None:
    """Les nouveautés de `version` dans `langue` ; None s'il n'y en a pas."""
    try:
        return lire(chemin.read_text(encoding="utf-8"), version, langue)
    except (OSError, ValueError) as exc:
        log.warning("Nouveautés illisibles (%s) : %s", chemin, exc)
        return None


def lire(brut: str, version: str, langue: str | None = None) -> Nouveautes | None:
    """`charger`, depuis un texte déjà lu, en ligne peut-être : illisible, il ne vaut rien et ne lève pas."""
    langue = langue or get_language()
    try:
        data = json.loads(brut)
    except (ValueError, RecursionError) as exc:
        log.warning("Nouveautés de la version %s illisibles : %s", version, exc)
        return None
    entrees = data.get("versions") if isinstance(data, dict) else None
    if not isinstance(entrees, list):
        return None
    entree = next((e for e in entrees if isinstance(e, dict)
                   and e.get("version") == version), None)
    if entree is None:
        return None
    points = tuple(
        PointFort(str(p.get("icone", "")), texte_dans(p.get("titre"), langue),
                  texte_dans(p.get("texte"), langue),
                  tuple(str(j) for j in _liste(p.get("jeux"))))
        for p in _liste(entree.get("points_forts")) if isinstance(p, dict))
    changements = tuple(
        Changement(str(c.get("genre")), texte_dans(c.get("texte"), langue))
        for c in _liste(entree.get("changements"))
        if isinstance(c, dict) and c.get("genre") in GENRES)
    # Un texte vide ne s'affiche pas : une carte sans titre, une ligne sans phrase.
    points = tuple(p for p in points if p.titre and p.texte)
    changements = tuple(sorted((c for c in changements if c.texte),
                               key=lambda c: GENRES.index(c.genre)))
    annonce = _annonce(entree.get("annonce"), langue)
    if not points and not changements and annonce is None:
        return None
    return Nouveautes(version, str(entree.get("depuis", "")), points, changements,
                      texte_dans(entree.get("nom"), langue), annonce)


def la_une(contenu: Nouveautes) -> Une:
    """L'annonce, sinon le premier point fort ; puis les autres points forts et les changements, abrégés. Pure."""
    points = list(contenu.points_forts)
    breves = [Changement(c.genre, _FIN_DE_PHRASE.split(c.texte)[0]) for c in contenu.changements]
    jeux: tuple[str, ...] = ()
    if contenu.annonce is not None:
        titre, texte = contenu.annonce.titre, contenu.annonce.paragraphes[0]
    elif points:
        premier = points.pop(0)
        titre, texte, jeux = premier.titre, premier.texte, premier.jeux
    else:
        titre, texte = breves.pop(0).texte, ""
    breves = [Changement("nouveau", p.titre) for p in points] + breves
    return Une(titre, texte, jeux, tuple(breves[:_BREVES_MAX]))


def a_montrer(precedente: str) -> bool:
    """Au premier lancement d'une version plus récente qui a ses nouveautés."""
    return (precedente != APP_VERSION and mise_a_jour_installee(precedente)
            and charger() is not None)
