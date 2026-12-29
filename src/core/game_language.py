"""Langue d'un jeu : ce que le registre porte, ce qu'on peut lui proposer.

- une langue ne se propose que si son fichier témoin est SUR LE DISQUE (le
  registre SÉLECTIONNE, il n'installe rien) ;
- les valeurs communes et celles de la langue partent dans la MÊME écriture,
  sinon deux invites UAC de suite ;
- sans registre atteignable (Linux sans Wine, ou préfixe pas encore préparé), il
  n'y a rien à lire ni à écrire, et rien à signaler comme un échec.

`game` et `config` sont EXPLICITES : ces fonctions s'essaient sans `GameManager`,
qui y délègue.
"""

import filecmp
import logging
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

from src.core import game_registry as registre
from src.core.catalogue_blocs import GameLanguage, IniPatch, LangueFichiers
from src.core.config import Config
from src.core.game_data import GameData
from src.core.game_registry import Confirmer
from src.core.i18n import get_language
from src.core.pre_launch import ecrire_cle_ini, lire_cle_ini, resolve_safe_path, substituer_pour_le_jeu

log = logging.getLogger(__name__)

# Deux façons de porter une langue, une seule surface pour l'UI :
# - `language_registry` (HP7) : des valeurs de registre, parfois sous HKLM ;
# - `language_files` (HP1) : des clés INI et des fichiers à recopier — ni
#   registre, ni élévation, et identique sous Wine.
# Les fonctions ci-dessous lisent `game.langues` quand la règle vaut pour les
# deux, et bifurquent seulement pour lire et écrire.


def langues_disponibles(game: GameData, config: Config) -> tuple[GameLanguage | LangueFichiers, ...]:
    """Langues que CETTE installation sait réellement faire.

    Le registre ne fait que SÉLECTIONNER une langue ; les fichiers viennent du disque
    d'origine. Mesuré : HP7 partie 1 n'embarque que `DH1_French.pck`, la partie 2 les
    sept. Une langue sans `requires_file` est toujours proposée.
    """
    lr = game.langues
    if lr is None:
        return ()
    racine = config.install_path
    gardees = []
    for langue in lr.languages:
        if not langue.requires_file:
            gardees.append(langue)
            continue
        chemin = racine / langue.requires_file.replace("\\", "/")
        try:
            if chemin.exists():
                gardees.append(langue)
        except OSError:
            pass
    return tuple(gardees)


def detecter(game: GameData, config: Config | None = None) -> str | None:
    """Langue actuellement POSÉE (registre ou fichiers), None si indéterminable.

    La lecture est gratuite et c'est la seule source sûre : la clé a pu être posée
    par l'installeur d'origine ou changée à la main. Une langue portée par des
    fichiers demande `config` (chemins du jeu) ; sans lui, rien n'est lu.
    """
    if game.langue_par_fichiers:
        return _detecter_fichiers(game, config) if config is not None else None
    lr = game.language_registry
    if lr is None:
        return None
    noms = {nom for langue in lr.languages for nom, _ in langue.values}
    actuel = registre.lire_valeurs(lr.root, lr.key, sorted(noms), lr.view)
    if not actuel:
        return None
    for langue in lr.languages:
        if all(actuel.get(nom) == val for nom, val in langue.values):
            return langue.code
    return None


def resoudre(game: GameData, config: Config) -> str | None:
    """Code de la langue de CE jeu, None s'il n'en propose pas.

    1. Le choix EXPLICITE de l'utilisateur, s'il est encore proposé ;
    2. ce que le registre porte RÉELLEMENT, sans quoi le lancement voudrait le
       « corriger » (donc demander une élévation) sans que personne l'ait demandé ;
    3. la langue de l'interface si le jeu la propose, sinon la première du catalogue.

    Langue portée par des fichiers (HP1 à HP3) : 3 passe avant 2 quand le jeu a la
    langue du launcher.
    """
    lr = game.langues
    # Sans registre atteignable (Linux sans préfixe prêt), None éteint le sélecteur :
    # le choix serait sans effet. Une langue portée par des FICHIERS n'en dépend pas.
    if game.language_registry is not None and not registre.disponible():
        return None
    if lr is None or not lr.languages:
        return None
    # Le choix et la détection portent sur TOUTES les langues déclarées : on dit ce
    # que porte le registre, même sans les fichiers. Seul le DÉFAUT se restreint à ce
    # que l'installation sait faire.
    choisi = config.game_language.get(game.id)
    if isinstance(choisi, str) and choisi and lr.get(choisi) is not None:
        return choisi
    possibles = langues_disponibles(game, config) or lr.languages
    interface = get_language()
    # HP1 à HP3 : la langue du launcher passe AVANT ce que les fichiers portent. Le jeu
    # est livré en `Language=fre` : la détection seule laissait le français à un joueur
    # dont le launcher est en anglais. Aucune élévation n'est en jeu ici.
    if game.langue_par_fichiers and any(lg.code == interface for lg in possibles):
        return interface
    detecte = detecter(game, config)
    if detecte is not None:
        return detecte
    if any(lg.code == interface for lg in possibles):
        return interface
    return possibles[0].code


def memoriser(game: GameData | None, code: str, config: Config) -> None:
    """Enregistre le choix de langue d'un jeu (persisté en config)."""
    if game is None or game.langues is None:
        return
    if game.langues.get(code) is None:
        log.warning("Langue %r non proposée par %s — ignorée",
                    code, game.id if game else "?")
        return
    config.game_language[game.id] = code
    config.save()
    log.info("Langue de %s : %s", game.id, code)


def valeurs_registre(game: GameData, config: Config, code: str | None = None) -> dict[str, Any]:
    """Tout ce qui doit être posé dans la clé du jeu, langue comprise.

    Valeurs communes (« Install Dir ») et valeurs de la langue ensemble : une seule
    invite UAC. La langue passe en dernier, elle gagne en cas de collision de nom.
    """
    lr = game.language_registry
    if lr is None:
        return {}
    # Chemin tel que le JEU le lit : identique sous Windows, `Z:\…` sous Wine
    # (un `Install Dir` en chemin Unix ne mènerait le jeu nulle part).
    valeurs = {nom: substituer_pour_le_jeu(v, game, config) if isinstance(v, str) else v
               for nom, v in lr.common}
    code = code or resoudre(game, config)
    langue = lr.get(code) if code else None
    if langue is not None:
        valeurs.update(langue.as_dict)
    return valeurs


def appliquer(game: GameData, config: Config, code: str | None = None,
              confirmer: Confirmer | None = None) -> bool:
    """Écrit une langue dans le registre. True s'il n'y a rien à faire.

    `code` permet d'appliquer AVANT de persister : UAC refusé, la config ne doit pas
    garder un choix que le registre n'a pas pris. Sans `code`, `resoudre` décide.

    Une élévation n'est demandée que si les valeurs DIFFÈRENT.
    `confirmer(ruche, cle, valeurs, ecarts)` est transmis tel quel ; une langue portée
    par des fichiers ne l'appelle jamais.
    """
    if game.langue_par_fichiers:
        return _appliquer_fichiers(game, config, code)
    lr = game.language_registry
    if lr is None:
        return True
    # Sans registre atteignable il n'y a rien à écrire — et surtout pas d'avertissement à
    # journaliser À CHAQUE lancement pour une opération qu'on n'a pas tentée.
    # `launch_game` traite False comme un échec réel : ce n'en est pas un.
    if not registre.disponible():
        return True
    valeurs = valeurs_registre(game, config, code)
    if not valeurs:
        return True
    return registre.ecrire_valeurs(lr.root, lr.key, valeurs, lr.view,
                                   confirmer=confirmer)


_COPIES_GARDEES = 5      # par fichier remplacé, les plus récentes


def dossier_remplacees(game: GameData, langue: str) -> Path:
    """Où va un fichier qu'une partie plus récente vient de remplacer."""
    from src.core import config
    return config.LAUNCHER_DATA_PATH / "sauvegardes_remplacees" / game.id / langue


def porter_sauvegardes(game: GameData, config: Config) -> list[str]:
    """Recopie la partie et les réglages vers le dossier de la langue POSÉE.

    HP7 range `auto.sav` et `config.txt` dans un dossier nommé d'après son titre
    traduit : passé du français à l'anglais, il démarrait sans la partie et en 720p.
    On copie chaque fichier du dossier où l'on a joué en DERNIER
    (`sauvegardes.dossier`) vers celui de la langue posée.

    **La plus récente gagne** : un fichier n'est remplacé que s'il est plus ANCIEN et
    différent, et il part d'abord dans `dossier_remplacees` (les `_COPIES_GARDEES`
    dernières).

    Rend les noms copiés. Une erreur de fichier n'empêche jamais le lancement.
    """
    from src.core import sauvegardes

    spec = game.sauvegardes
    lr = game.language_registry
    if spec is None or lr is None or not registre.disponible():
        return []
    code = detecter(game, config)
    langue = lr.get(code) if code is not None else None
    if langue is None or not langue.saves_folder:
        return []
    base = sauvegardes.racines().get(spec.racine)
    source = sauvegardes.dossier(spec)
    if base is None or source is None:
        return []
    cible = base / langue.saves_folder
    copies: list[str] = []
    try:
        if cible.resolve() == source.resolve():
            return []
        for fichier in sorted(source.iterdir()):
            if not fichier.is_file() or fichier.is_symlink():
                continue
            existant = cible / fichier.name
            if existant.exists():
                if (existant.is_symlink() or existant.stat().st_mtime >= fichier.stat().st_mtime
                        or filecmp.cmp(existant, fichier, shallow=False)):
                    continue
                _mettre_de_cote(existant, dossier_remplacees(game, code or ""))
            cible.mkdir(parents=True, exist_ok=True)
            shutil.copy2(fichier, existant)
            copies.append(fichier.name)
    except OSError as e:
        log.warning("Sauvegardes de %s non recopiées vers %s : %s", game.id, cible, e)
    if copies:
        log.info("Langue de %s : %s recopiés de « %s » vers « %s »",
                 game.id, ", ".join(copies), source.name, cible.name)
    return copies


def _mettre_de_cote(fichier: Path, dossier: Path) -> None:
    """Copie datée de `fichier` avant qu'on le remplace ; lève OSError si elle
    échoue, et rien n'est alors remplacé."""
    dossier.mkdir(parents=True, exist_ok=True)
    date = time.strftime("%Y%m%d-%H%M%S", time.localtime(fichier.stat().st_mtime))
    shutil.copy2(fichier, dossier / f"{fichier.stem}-{date}{fichier.suffix}")
    # Les copies de CE fichier seulement : le joker de « Save-*.sav » prenait
    # aussi celles de « Save-2.sav », qui partaient à sa rotation
    #  — parfois la seule trace d'une partie remplacée.
    siennes = re.compile(re.escape(fichier.stem) + r"-\d{8}-\d{6}" + re.escape(fichier.suffix),
                         re.IGNORECASE)
    anciennes = sorted((p for p in dossier.iterdir() if siennes.fullmatch(p.name)), reverse=True)
    for vieille in anciennes[_COPIES_GARDEES:]:
        vieille.unlink(missing_ok=True)


# ─── Langue portée par des fichiers (HP1) ───

def _detecter_fichiers(game: GameData, config: Config) -> str | None:
    """La langue dont TOUTES les clés INI portent déjà la valeur, sinon None.

    Toutes : sur HP1, `HP.ini` et `Default.ini` doivent dire la même chose (avec
    `Running.ini` présent, c'est Default.ini qui décide). Sans casse : le moteur écrit
    « fre », un joueur peut avoir écrit « FRE ».
    """
    if game.language_files is None:
        return None
    for langue in game.language_files.languages:
        valeurs = [lire_cle_ini(p, game, config) for p in langue.ini]
        if all(v is not None and v.casefold() == p.value.casefold()
               for v, p in zip(valeurs, langue.ini, strict=True)):
            return langue.code
    return None


def _appliquer_fichiers(game: GameData, config: Config, code: str | None) -> bool:

    """Pose une langue dans les fichiers du jeu. True si elle y est.

    Les COPIES d'abord (l'écran de démarrage anglais de HP1) : si l'une manque, on
    n'écrit pas la langue, car HP1 en `int` sans `splashint.bmp` s'arrête au
    démarrage. Une copie existante n'est jamais écrasée, et seule une clé qui
    DIFFÈRE est réécrite.
    """
    code = code or resoudre(game, config)
    langue = game.language_files.get(code) if code and game.language_files else None
    if langue is None:
        return True
    racine = config.install_path.resolve()
    for source, destination in langue.copies:
        src = (config.install_path / source.replace("\\", "/")).resolve()
        dst = (config.install_path / destination.replace("\\", "/")).resolve()
        if not (src.is_relative_to(racine) and dst.is_relative_to(racine)):
            log.warning("Copie de langue hors du dossier des jeux, refusée : %s → %s", src, dst)
            return False
        if dst.exists():
            continue
        try:
            shutil.copyfile(src, dst)
            log.info("Langue %s de %s : %s copié en %s", code, game.id, src.name, dst.name)
        except OSError as exc:
            log.warning("Langue %s de %s non posée, copie impossible (%s) : %s",
                        code, game.id, exc, dst)
            return False
    ok = True
    for patch in langue.ini:
        actuel = lire_cle_ini(patch, game, config)
        if actuel is not None and actuel.casefold() == patch.value.casefold():
            continue
        ok = _ecrire_sans_dater(patch, game, config) and ok
    return ok


def _ecrire_sans_dater(patch: IniPatch, game: GameData, config: Config) -> bool:
    """Écrit la clé ; un fichier du DOSSIER DU JEU garde sa date d'avant.

    HP3 recrée `hppoa.ini` et `User.ini` de Documents à partir de ses modèles dès que
    `system\\Default.ini` est plus récent que `hppoa.ini` : 800×600, touches du joueur
    perdues. Poser la langue ne doit donc pas rajeunir Default.ini. Les fichiers de
    Documents se datent normalement : plus récents, ils sont gardés.
    """
    if not patch.file.startswith("%INSTALL_DIR%"):
        return ecrire_cle_ini(patch, game, config)
    chemin = resolve_safe_path(patch.file, game, config)
    try:
        avant = chemin.stat() if chemin is not None else None
    except OSError:
        avant = None
    ok = ecrire_cle_ini(patch, game, config)
    if ok and chemin is not None and avant is not None:
        try:
            os.utime(chemin, ns=(avant.st_atime_ns, avant.st_mtime_ns))
        except OSError as exc:
            log.warning("Date de %s non rendue (%s) : HP3 pourrait recréer ses réglages", chemin, exc)
    return ok
