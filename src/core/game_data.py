"""Le catalogue des jeux : versions, fiche de jeu, chargement et fusion.

Les blocs secondaires et leurs validateurs vivent dans `catalogue_blocs`.
"""
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cmp_to_key
from typing import Any
from pathlib import Path

from src.core.version_utils import compare_versions
from src.core.config import GAMES_JSON_PATH, LAUNCHER_DIR_NAME
from src.core.chemins import refus_de_chemin
from src.core import course_regles
from src.core.catalogue_blocs import (  # noqa: F401  (réexportés)
    _taille_mo,
    _loc,
    ConfigFile,
    IniPatch,
    LanguageRegistry,
    ManetteRegistre,
    LanguageFiles,
    _parse_language_files,
    _parse_manette_registre,
    _parse_language_registry,
    Resolution,
    _parse_resolution,
    Difficulte,
    _parse_difficulte,
    PreLaunch,
    PostInstall,
    _annee_valide,
    _ips_max_valide,
    _url_aide_valide,
    _sous_dossier_valide,
    _surcharges_dll_valides,
    _fichiers_essentiels_valides,
    _videos_de_lancement_valides,
    Sauvegardes,
    _tous_les_noms,
    _touche_capture,
    _motifs_captures,
    _parse_sauvegardes,
    _JETON_SUR,
    Trailer,
    _parse_trailers,
    Contributor,
    _parse_contributors,
    ImportJeu,
    _parse_import,
)

log = logging.getLogger(__name__)

_cle_de_version = cmp_to_key(compare_versions)


def composants_de_chemin(chemin: str) -> tuple[str, ...]:
    """Les composants d'un chemin du catalogue, « / » ou « \\ » (règle 77 : sous
    POSIX, `Path("HP1\\System\\HP.exe").parts` n'a qu'un composant)."""
    return tuple(c for c in chemin.replace("\\", "/").split("/") if c not in ("", "."))


def dossier_de(executable: str) -> str:
    """Le dossier du jeu sous `install_path` : le premier composant de son
    `executable`. Ce que « Désinstaller » efface, où `%INSTALL_DIR%` mène."""
    return composants_de_chemin(executable)[0]

# Le jeu se joue-t-il à la manette ? Vocabulaire FERMÉ : le libellé affiché en
# dépend et le catalogue est distant. Toute autre valeur vaut « non renseigné ».
NIVEAUX_MANETTE = ("yes", "partial", "no")


def _jetons_surs(brut: object) -> tuple[str, ...]:
    """Les jetons sûrs d'une liste du catalogue ; tout le reste est ignoré."""
    if not isinstance(brut, list):
        return ()
    return tuple(r for r in brut if isinstance(r, str) and _JETON_SUR.match(r))


def _niveau_manette(valeur: object) -> str:
    """`yes` / `partial` / `no`, sinon vide. Jamais une valeur devinée."""
    if isinstance(valeur, str) and valeur in NIVEAUX_MANETTE:
        return valeur
    if valeur not in (None, ""):
        log.warning("Niveau de manette inconnu ignoré : %r", valeur)
    return ""


# Aides intégrées qu'une mise en garde du catalogue peut nommer. Une valeur
# inconnue (catalogue plus récent que le launcher) est ignorée : le bandeau
# reste lisible sans son lien.
AIDES_AVERTISSEMENT = frozenset({"antivirus"})


@dataclass(frozen=True, slots=True)
class GameVersion:
    """Une version Accio d'un jeu : sa date, sa taille une fois installée et ce qu'elle change."""
    version: str
    date: str
    size_mb: int
    changes: tuple[str, ...]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GameVersion:
        # Même jeton que les bandes-annonces.
        version = data.get("version", "1.0")
        if not isinstance(version, str) or not _JETON_SUR.match(version):
            raise ValueError(f"version non sûre : {str(version)[:40]!r}")
        return cls(
            version=version,
            date=data.get("date", ""),
            size_mb=_taille_mo(data.get("size_mb", 0)),
            changes=tuple(_loc(data, "changes", [])),
        )



def _versions(brut: object, game_id: str) -> tuple[GameVersion, ...]:
    """Les entrées `versions` du catalogue, une mauvaise ÉCARTÉE seule.

    Elles servent au journal des changements et à la taille du jeu : une ancienne entrée mal formée ne doit pas
    faire écarter le jeu entier.
    """
    if not isinstance(brut, list):
        return ()
    gardees = []
    for entree in brut:
        try:
            if not isinstance(entree, dict):
                raise ValueError(f"entrée {type(entree).__name__}")
            gardees.append(GameVersion.from_dict(entree))
        except (ValueError, TypeError) as exc:
            log.warning("Catalogue : %s, une version écartée (%s)", game_id, exc)
    return tuple(gardees)


def _chemins_listes(brut: object, champ: str) -> tuple[str, ...]:
    """`delete_files` / `create_files` : les chaînes d'une LISTE, rien d'autre.

    `tuple()` découperait une chaîne seule lettre par lettre, et une entrée non
    chaîne ne casserait qu'au clic sur JOUER.
    """
    if not isinstance(brut, list):
        if brut:
            log.warning("Catalogue : %s ignoré (liste attendue)", champ)
        return ()
    gardes = tuple(e for e in brut if isinstance(e, str) and e)
    if len(gardes) != len(brut):
        log.warning("Catalogue : %s, %d entrée(s) écartée(s)", champ, len(brut) - len(gardes))
    return gardes


def _compte_valide(valeur: object) -> int:
    return valeur if isinstance(valeur, int) and not isinstance(valeur, bool) and valeur > 0 else 0


def _blocs_listes[T](brut: object, champ: str, lire: Callable[[dict[str, Any]], T]) -> tuple[T, ...]:
    """`ini_patches` / `config_files` : un bloc mal formé ÉCARTÉ seul."""
    if not isinstance(brut, list):
        if brut:
            log.warning("Catalogue : %s ignoré (liste attendue)", champ)
        return ()
    gardes = []
    for entree in brut:
        try:
            if not isinstance(entree, dict):
                raise TypeError(f"entrée {type(entree).__name__}")
            gardes.append(lire(entree))
        except (KeyError, TypeError) as exc:
            log.warning("Catalogue : %s, une entrée écartée (%s)", champ, exc)
    return tuple(gardes)


@dataclass(frozen=True, slots=True)
class GameData:
    """Données immuables d'un jeu du catalogue."""

    id: str
    name: str
    year: int
    description: str
    developer: str
    executable: str
    cover_image: str
    latest_version: str
    recommended_version: str
    versions: tuple[GameVersion, ...] = ()
    post_install: PostInstall = field(default_factory=PostInstall)
    pre_launch: PreLaunch | None = None
    # Runtimes exigés par le jeu, en plus du socle commun. HP7 réclame Visual C++
    # 2005, distinct du 2015-2022 vérifié pour tous : sans lui, il se referme
    # aussitôt lancé, sans message.
    requires: tuple[str, ...] = ()
    # Mise en garde propre à CE jeu, affichée dans le bandeau d'alerte avant
    # l'import et une fois installé (HP7 partie 2 : une DLL mise en quarantaine
    # par les antivirus, et le jeu ne démarre pas, sans message). Vide ailleurs.
    warning: str = ""
    warning_url: str = ""   # « En savoir plus » — https uniquement, validé au parsing
    # Aide intégrée « Que faire ? » de la mise en garde. Le catalogue NOMME une
    # aide connue (AIDES_AVERTISSEMENT), jamais son texte : les étapes passent par
    # `tr()` et le bouton ouvre un réglage de Windows.
    warning_help: str = ""
    # Langues proposées par le jeu + ce qu'elles écrivent dans le registre.
    # None quand le jeu n'en propose pas par le registre (seuls HP7a et HP7b le
    # font) ; sans aucun bloc de langue, le sélecteur n'apparaît nulle part.
    language_registry: LanguageRegistry | None = None
    # Même chose pour un jeu qui lit sa langue dans ses FICHIERS (HP1). Un jeu
    # déclare l'un OU l'autre ; `langues` rend celui qui existe.
    language_files: LanguageFiles | None = None
    # Où le jeu range « jouer à la manette » (HP5, HP6) ; None ailleurs.
    manette_registre: ManetteRegistre | None = None
    # Lancer ce jeu en le déclarant conscient du DPI ? Sinon Windows multiplie sa
    # fenêtre par la mise à l'échelle de l'écran. Mesuré sur les deux parties de
    # HP7, que leur `d3d9.dll` force en fenêtré : 3200×1800 sur un écran de
    # 2560×1440 à 125 %. Invisible en plein écran exclusif. Par jeu : on ne change
    # pas l'environnement d'un jeu qui va bien.
    dpi_aware: bool = False
    # Les options vidéo DU JEU sont-elles un piège ? HP1 et HP2 ne livrent que
    # `d3d11drv.dll`, mais leur menu propose tous les rendus du .ini d'origine. En
    # choisir un autre donne « Assertion failed: RenDev » : le jeu ne redémarre plus.
    display_locked: bool = False
    # Le jeu se RELANCE-t-il lui-même (le processus lancé meurt, un autre prend sa
    # place) ? HP1 et HP2 : leur assistant UE1 ré-exécute un enfant au chargement
    # d'une sauvegarde. Le launcher attend alors 10 s avant de les croire fermés.
    relance: bool = False
    # « Se joue à la manette » : `yes`, `partial` ou `no`, vide (rien ne s'affiche)
    # tant que le jeu n'a pas été ESSAYÉ manette en main. `controller_note` dit CE
    # qui manque (traduisible), en infobulle de la pastille.
    controller: str = ""
    controller_note: str = ""
    # Où écrire la taille de la fenêtre (`catalogue_blocs.Resolution`) ; None :
    # le launcher ne règle pas la résolution de ce jeu.
    resolution: Resolution | None = None
    # Où écrire la taille de l'écran entier pour le plein écran du jeu (HP3,
    # `fullscreen_size`) ; rien à choisir, rien dans l'interface. None : rien.
    plein_ecran: Resolution | None = None
    # Où le jeu range sa propre difficulté (`catalogue_blocs.Difficulte`) ; None :
    # le launcher ne la propose pas pour ce jeu.
    difficulte: Difficulte | None = None
    # Année de scolarité que ce jeu raconte, 1 à 7, ou 0 pour « hors programme ».
    # Vient du CATALOGUE, jamais du RANG dans la liste : la Coupe du Monde de
    # Quidditch n'est l'année de personne et décalerait la suite. Plusieurs jeux
    # peuvent porter la même (les deux parties de HP7).
    annee: int = 0
    # Où le jeu range ses sauvegardes ; None tant qu'on ne l'a pas relevé.
    sauvegardes: Sauvegardes | None = None
    # DLL que le jeu LIVRE et que Wine fournit aussi : sans consigne, Wine charge
    # SA version même quand celle du jeu est à côté de l'exe (vérifié sous Wine 9.0,
    # docs/LINUX.md § 3), et le jeu démarre sans son wrapper, en silence. Chaque nom
    # part en `n,b` (la DLL du jeu d'abord) dans `WINEDLLOVERRIDES`. Ignoré sous
    # Windows, qui charge d'office la DLL du dossier du jeu.
    dll_overrides: tuple[str, ...] = ()
    # Plafond d'images/s sous Linux (0 = aucun), passé à DXVK (`DXVK_FRAME_RATE`).
    # HP3 : sous Windows, dgVoodoo le tient (`FPSLimit = 60`) ; sous Proton, dgVoodoo
    # plante et c'est DXVK qui rend le jeu. Ignoré sous Windows.
    max_fps: int = 0
    # Réglages du correctif PC que le launcher peut changer, CONFIRMÉS en jeu un
    # par un (`reglages_correctif.py`). Dans le catalogue pour en ouvrir un sans
    # republier l'exécutable. Un identifiant inconnu est ignoré à l'affichage.
    fix_settings: tuple[str, ...] = ()
    # Tous les noms du jeu, un par langue du catalogue. Le dossier des captures
    # porte le nom LISIBLE du jeu : changer de langue ne doit pas en créer un second.
    noms: tuple[str, ...] = ()
    # Bloc `screenshots` : la touche de capture du jeu, telle qu'on la montre
    # (« F12 »), et où le JEU dépose ses captures (motifs relatifs au dossier des
    # jeux). Le launcher les en sort, pour qu'une désinstallation ne les emporte pas.
    touche_capture: str = ""
    captures: tuple[str, ...] = ()
    # Fichiers sans lesquels le jeu ne démarre pas, en plus de l'exécutable,
    # relatifs au dossier des jeux (`d3d11drv.dll` de HP2, retiré par un antivirus).
    # Relevés dans les jeux installés, jamais devinés : un nom faux serait signalé
    # « manquant » à tout le monde. Vérifiés sur demande ou après un échec, jamais
    # au lancement : un mod qui en remplace un ne bloque rien.
    fichiers_essentiels: tuple[str, ...] = ()
    # Logos joués au démarrage (HP3), relatifs au dossier des jeux : la rubrique
    # « Passer les logos » les renomme (`videos_lancement.py`).
    videos_lancement: tuple[str, ...] = ()
    # Bloc `race` (1.5) : catégories, temps qui classe, départ et arrivée, version du correctif qui sait
    # chronométrer (`course_regles`). None : ce jeu n'a pas de course (HP7 parties 1 et 2).
    course: course_regles.Regles | None = None
    # Bloc `import` (1.6) : la version par paquets du jeu. None : jeu annoncé, pas encore importable.
    import_: ImportJeu | None = None
    # Téléchargements des archives d'avant l'import, relevés juste avant leur retrait (une release supprimée emporte
    # son compteur). Le compteur du jeu y ajoute ceux des paquets (`updater.compteur_par_jeu`).
    telechargements_archives: int = 0

    @property
    def langues(self) -> LanguageRegistry | LanguageFiles | None:
        """Le bloc de langues du jeu, registre ou fichiers : ce que voit l'UI."""
        return self.language_registry or self.language_files

    @property
    def langue_par_fichiers(self) -> bool:
        """True si la langue passe par les FICHIERS du jeu. Le registre, déclaré,
        l'emporte toujours, comme dans `langues`."""
        return self.language_registry is None and self.language_files is not None

    @property
    def version_recommandee(self) -> GameVersion | None:
        """Retourne la version recommandée (ou, si elle manque, la plus récente).

        « La plus récente » par numéro, pas par position : rien n'oblige le
        catalogue distant à lister ses versions dans un ordre donné.
        """
        for v in self.versions:
            if v.version == self.recommended_version:
                return v
        return max(self.versions, key=lambda v: _cle_de_version(v.version), default=None)

    @property
    def importable(self) -> bool:
        """Faux pour un jeu annoncé au catalogue dont les paquets ne sont pas encore publiés : la vignette et la fiche
        disent « Bientôt disponible »."""
        return self.import_ is not None

    @property
    def version_importee(self) -> str:
        """Le numéro Accio de la version que l'import pose (« 1.11 »), celle vers laquelle un jeu installé se met à
        jour. `recommended_version` reste celle de la dernière archive, que les launchers d'avant la 1.6 lisent."""
        return self.import_.version if self.import_ is not None else self.recommended_version

    def get_version(self, version_str: str) -> GameVersion | None:
        """Retourne une version spécifique par son numéro."""
        for v in self.versions:
            if v.version == version_str:
                return v
        return None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GameData:
        """Crée un GameData depuis un dictionnaire JSON."""
        required = ("id", "name", "year", "description", "developer",
                     "executable", "cover_image")
        missing = [k for k in required if k not in data]
        if missing:
            raise ValueError(f"Champs manquants dans games.json : {missing}")

        # `"name": null` a la clé mais donnerait une fiche sans titre : un jeu mal
        # formé est IGNORÉ par `_parse_catalog`, pas affiché à moitié.
        for champ in ("id", "name", "developer", "executable", "cover_image"):
            valeur = data[champ]
            if not isinstance(valeur, str) or not valeur.strip():
                raise ValueError(
                    f"Champ {champ!r} invalide dans games.json : {valeur!r} "
                    "(chaîne non vide attendue)")

        # Validation anti path-traversal de l'executable au parsing (défense en
        # profondeur) : la barrière commune à tout chemin venu du dehors.
        executable = data["executable"]
        raison = refus_de_chemin(executable)
        if raison is not None:
            raise ValueError(f"executable non sûr ({raison}) : {executable[:60]!r}")
        # Le manager en tire le dossier du jeu (son premier composant) :
        # « . » ou « ./ » passeraient la barrière sans nommer aucun fichier.
        composants = composants_de_chemin(executable)
        if not composants:
            raise ValueError(f"executable sans nom de fichier : {executable!r}")
        # Ce premier composant est ce que « Désinstaller » efface : jamais les
        # données du launcher (config, journaux, copies de sauvegardes).
        if composants[0].casefold() == LAUNCHER_DIR_NAME.casefold():
            raise ValueError(f"executable dans {LAUNCHER_DIR_NAME} : {executable!r}")
        # L'identifiant finit lui aussi dans des noms de fichiers (copies de
        # sauvegardes, cache du texte) : même jeton que la version.
        if not _JETON_SUR.match(data["id"]):
            raise ValueError(f"identifiant non sûr : {data['id'][:40]!r}")
        pi = data.get("post_install")
        if not isinstance(pi, dict):
            pi = {}
        pl = data.get("pre_launch")
        versions = _versions(data.get("versions"), data["id"])
        pre_launch: PreLaunch | None = None
        if isinstance(pl, dict) and pl:
            pre_launch = PreLaunch(
                ini_patches=_blocs_listes(pl.get("ini_patches"), "ini_patches", IniPatch.from_dict),
                delete_files=_chemins_listes(pl.get("delete_files"), "delete_files"),
                create_files=_chemins_listes(pl.get("create_files"), "create_files"),
            )
        return cls(
            id=data["id"],
            name=_loc(data, "name", ""),
            year=int(data["year"]),
            description=_loc(data, "description", ""),
            developer=data["developer"],
            executable=data["executable"],
            cover_image=data["cover_image"],
            latest_version=data.get("latest_version", "1.0"),
            recommended_version=data.get("recommended_version", "1.0"),
            versions=versions,
            requires=tuple(r for r in data.get("requires", []) or ()
                           if isinstance(r, str)),
            warning=_loc(data, "warning", ""),
            warning_url=_url_aide_valide(data.get("warning_url", "")),
            warning_help=(data.get("warning_help", "")
                          if data.get("warning_help") in AIDES_AVERTISSEMENT else ""),
            language_registry=_parse_language_registry(data.get("language_registry")),
            # `language_files_v2` d'abord : même bloc, mais la 1.3.2 ne le connaît pas,
            # et c'est voulu. Elle écrit system\Default.ini de HP3 sans lui rendre sa
            # date, et HP3 recrée alors les réglages du joueur (800×600, touches
            # perdues). Un jeu dont les langues exigent la 1.3.3 les déclare là.
            language_files=(None if data.get("language_registry") is not None
                            else _parse_language_files(data.get("language_files_v2")
                                                       or data.get("language_files"))),
            manette_registre=_parse_manette_registre(data.get("controller_registry")),
            # `is True` et non `bool(...)` : le catalogue est DISTANT, et une
            # chaîne non vide ou un nombre y suffiraient à activer un réglage
            # qui change la façon dont on lance un exécutable.
            dpi_aware=data.get("dpi_aware") is True,
            display_locked=data.get("display_locked") is True,
            relance=data.get("relance") is True,
            controller=_niveau_manette(data.get("controller")),
            controller_note=_loc(data, "controller_note", ""),
            # `resolution_v2` d'abord (Quidditch) : la 1.6.0 ne connaît pas `d3d8.ini` et y écrirait la taille
            # d'une fenêtre à cadre, qui n'est pas un mode de l'écran.
            resolution=_parse_resolution(data.get("resolution_v2") or data.get("resolution")),
            plein_ecran=_parse_resolution(data.get("fullscreen_size")),
            difficulte=_parse_difficulte(data.get("difficulty")),
            annee=_annee_valide(data.get("annee")),
            sauvegardes=_parse_sauvegardes(data.get("saves")),
            dll_overrides=_surcharges_dll_valides(data.get("dll_overrides")),
            max_fps=_ips_max_valide(data.get("max_fps")),
            fix_settings=_jetons_surs(data.get("fix_settings")),
            noms=_tous_les_noms(data),
            touche_capture=_touche_capture(data.get("screenshots")),
            captures=_motifs_captures(data.get("screenshots")),
            fichiers_essentiels=_fichiers_essentiels_valides(data.get("essential_files")),
            videos_lancement=_videos_de_lancement_valides(data.get("launch_videos")),
            course=course_regles.lire(data.get("race")),
            import_=_parse_import(data.get("import")),
            telechargements_archives=_compte_valide(data.get("telechargements_archives")),
            post_install=PostInstall(
                config_files=_blocs_listes(pi.get("config_files"), "config_files",
                                           ConfigFile.from_dict),
                sous_dossier=_sous_dossier_valide(pi.get("sous_dossier", "")),
            ),
            pre_launch=pre_launch,
        )


@dataclass(frozen=True, slots=True)
class Catalog:
    """Catalogue complet de jeux avec métadonnées."""
    catalog_version: str
    catalog_url: str
    games: tuple[GameData, ...]
    trailers: tuple[Trailer, ...] = ()
    contributors: tuple[Contributor, ...] = ()


def _parse_catalog(raw: dict[str, Any] | list[Any]) -> Catalog:
    """Parse un JSON brut en Catalog. Accepte l'ancien format (liste) et le nouveau (dict).

    Tolère un JSON mal typé (cache trafiqué / tronqué) : un jeu invalide est
    ignoré, un contenu aberrant lève ValueError (rattrapée par load_catalog qui
    retombe sur le catalogue embarqué). Ne JAMAIS laisser un TypeError remonter.
    """
    if isinstance(raw, list):
        entries = raw
        version, url = "0", ""
        trailers: tuple[Trailer, ...] = ()
        contributors: tuple[Contributor, ...] = ()
    elif isinstance(raw, dict):
        entries = raw.get("games", [])
        version = raw.get("catalog_version", "0")
        url = raw.get("catalog_url", "")
        trailers = _parse_trailers(raw.get("trailers"))
        contributors = _parse_contributors(raw.get("contributors"))
    else:
        raise ValueError(f"catalogue de type {type(raw).__name__}, attendu objet ou liste")

    if not isinstance(entries, list):
        raise ValueError(f"'games' de type {type(entries).__name__}, attendu liste")

    games = []
    # Un identifiant ou un dossier déjà pris : le second jeu est écarté. Deux jeux
    # sur le même dossier, et « Désinstaller » l'un effacerait l'autre. Sans casse :
    # Windows ne la distingue pas.
    ids: set[str] = set()
    dossiers: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            log.warning("Entrée de catalogue ignorée (type %s)", type(entry).__name__)
            continue
        try:
            jeu = GameData.from_dict(entry)
            dossier = dossier_de(jeu.executable).casefold()
            if jeu.id.casefold() in ids or dossier in dossiers:
                log.warning("Jeu ignoré : identifiant ou dossier déjà pris (%s, %s)", jeu.id, dossier)
                continue
            ids.add(jeu.id.casefold())
            dossiers.add(dossier)
            games.append(jeu)
        # OverflowError : `"year": 1e999` est du JSON valide, lu comme l'infini, et
        # `int()` le refuse par cette exception, qui n'est PAS une ValueError.
        except (ValueError, TypeError, AttributeError, KeyError, OverflowError) as exc:
            log.warning("Jeu invalide ignoré dans le catalogue : %s", exc)
    return Catalog(catalog_version=str(version), catalog_url=str(url),
                   games=tuple(games), trailers=trailers,
                   contributors=contributors)


def load_catalog(path: Path | None = None) -> Catalog:
    """Charge le catalogue le plus récent (embarqué ou cache local)."""
    from src.core.config import LOCAL_CATALOG_PATH as _LOCAL_CATALOG_PATH

    src = path or GAMES_JSON_PATH
    try:
        raw = json.loads(src.read_text(encoding="utf-8"))
        catalog = _parse_catalog(raw)
    # RecursionError : un JSON imbriqué très profond (« [[[[… ») n'est PAS une
    # ValueError, et `json.loads` la lève avant toute analyse.
    except (json.JSONDecodeError, OSError, ValueError, TypeError, AttributeError,
            RecursionError) as e:
        log.error("Impossible de charger le catalogue de jeux : %s", e)
        catalog = Catalog(catalog_version="0", catalog_url="", games=())

    # Charger le cache local s'il est plus récent
    if path is None:
        try:
            if _LOCAL_CATALOG_PATH.exists():
                raw_cache = json.loads(_LOCAL_CATALOG_PATH.read_text(encoding="utf-8"))
                cached = _parse_catalog(raw_cache)
                if cached.games and compare_versions(cached.catalog_version, catalog.catalog_version) > 0:
                    log.info("Cache local plus récent : v%s > v%s", cached.catalog_version, catalog.catalog_version)
                    return cached
        except (json.JSONDecodeError, OSError, ValueError, TypeError, AttributeError,
                RecursionError) as e:
            log.warning("Cache catalogue invalide, ignoré : %s", e)

    return catalog
