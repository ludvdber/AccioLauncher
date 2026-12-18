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
    _https_ou_rien,
    _sha256_valide,
    _taille_mo,
    _loc,
    ConfigFile,
    IniPatch,
    GameLanguage,
    LanguageRegistry,
    ManetteRegistre,
    LangueFichiers,
    LanguageFiles,
    _INI_INTERDIT_NOM,
    _INI_INTERDIT_VALEUR,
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
    _MAX_SURCHARGES_DLL,
    _surcharges_dll_valides,
    _fichiers_essentiels_valides,
    _videos_de_lancement_valides,
    RACINES_SAUVEGARDES,
    Sauvegardes,
    FORMATS_EMPLACEMENTS,
    _motif_sur,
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

# Le jeu se joue-t-il à la manette ? Trois réponses, jamais davantage : un
# vocabulaire FERMÉ, parce que le libellé affiché en dépend et que le catalogue
# est distant. Toute autre valeur vaut « non renseigné » (rien ne s'affiche).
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
    """Une version téléchargeable d'un jeu."""
    version: str
    date: str
    download_url: str | None
    download_parts: list[str] | None
    size_mb: int
    changes: tuple[str, ...]
    # Empreintes SHA-256 (hex) — optionnelles : la vérification est sautée si absentes.
    sha256: str | None = None              # fichier final (téléchargement simple)
    sha256_parts: tuple[str, ...] = ()     # une empreinte par part (multi-parts)

    @property
    def is_available(self) -> bool:
        """True si cette version a réellement une archive à télécharger.

        Une entrée de catalogue peut exister sans source publiée : un jeu
        annoncé dont les archives ne sont pas encore en ligne. Sans ce
        contrôle, le bouton « TÉLÉCHARGER » reste actif, le téléchargeur
        échoue sur « Aucune URL de téléchargement », et l'utilisateur reçoit
        « Vérifiez votre connexion internet » — le launcher accuse sa
        connexion alors que c'est le catalogue qui est incomplet.
        """
        return bool(self.download_url or self.download_parts)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GameVersion:
        # Chacun sa forme : une liste en `download_url` ou une chaîne en
        # `download_parts` (dont on itérerait les caractères) est écartée.
        url = _https_ou_rien(data.get("download_url"))
        parts = _https_ou_rien(data.get("download_parts"))
        # La version finit dans un NOM DE FICHIER (`chemin_archive` :
        # `<id>_v<version>.7z`) : « ../../x » écrivait l'archive hors du cache
        # (audit du 2026-10-29). Même jeton que les bandes-annonces.
        version = data.get("version", "1.0")
        if not isinstance(version, str) or not _JETON_SUR.match(version):
            raise ValueError(f"version non sûre : {str(version)[:40]!r}")
        return cls(
            version=version,
            date=data.get("date", ""),
            download_url=url if isinstance(url, str) else None,
            download_parts=parts if isinstance(parts, list) else None,

            size_mb=_taille_mo(data.get("size_mb", 0)),
            changes=tuple(_loc(data, "changes", [])),
            sha256=_sha256_valide(data.get("sha256")),
            sha256_parts=tuple(
                h for h in (_sha256_valide(x) for x in data.get("sha256_parts", []) or ())
                if h is not None
            ),
        )



def _versions(brut: object, game_id: str) -> tuple[GameVersion, ...]:
    """Les entrées `versions` du catalogue, une mauvaise ÉCARTÉE seule.

    Une seule archive par jeu depuis le 2026-10-30 (Ludo, correctif 2.3.0) :
    le launcher ne télécharge que la recommandée (`current_download`), et les
    autres entrées ne servent plus qu'au journal des changements. Une
    ancienne entrée mal formée ne doit donc plus faire écarter le jeu entier.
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

    Une chaîne seule passait `tuple()` lettre par lettre, et une entrée non
    chaîne ne cassait qu'au clic sur JOUER (grand audit du 2026-11-02).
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
    # Runtimes exigés par le jeu, en plus du socle commun. Déclaré par le
    # CATALOGUE (donc modifiable sans republier l'exécutable) et non codé en
    # dur : HP7 réclame Visual C++ 2005, qui est un runtime distinct du
    # 2015-2022 vérifié pour tous les jeux. Sans cette déclaration, HP7 se
    # serait lancé puis refermé aussitôt, sans le moindre message.
    requires: tuple[str, ...] = ()
    # Mise en garde propre à CE jeu, affichée dans le bandeau d'alerte avant
    # le téléchargement ET une fois installé. Déclarée par le CATALOGUE, donc
    # traduisible (bloc `i18n`) et modifiable à distance : le cas qui l'a fait
    # naître est HP7 partie 2, dont une DLL est mise en quarantaine par les
    # antivirus — le jeu s'installe « avec succès » puis refuse de démarrer,
    # sans le moindre message. Vide pour les sept autres jeux : un bandeau ne
    # s'affiche que lorsqu'il y a une DÉVIATION à signaler.
    warning: str = ""
    warning_url: str = ""   # « En savoir plus » — https uniquement, validé au parsing
    # Aide intégrée « Que faire ? » attachée à la mise en garde. Le catalogue
    # NOMME une aide que le launcher connaît (AIDES_AVERTISSEMENT) et n'envoie
    # jamais son texte : les étapes passent par `tr()` et le bouton ouvre un
    # réglage de Windows, deux choses qu'une chaîne distante ne doit pas porter.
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
    # Ce jeu doit-il être lancé en se déclarant conscient du DPI ?
    #
    # Windows VIRTUALISE un programme qui ne l'est pas : sur un écran mis à
    # l'échelle, il multiplie par le facteur tout ce que le programme demande,
    # fenêtre comprise. Invisible en plein écran exclusif ; visible dès qu'une
    # vraie fenêtre existe. Mesuré le 2026-08-30 sur les deux parties de HP7,
    # que leur wrapper `d3d9.dll` force en mode fenêtré : 3200×1800 sur un
    # écran de 2560×1440 à 125 %, soit exactement le facteur d'échelle.
    #
    # Déclaré PAR JEU et par le CATALOGUE, comme `requires` — donc modifiable à
    # distance sans republier l'exécutable, et surtout : les six autres jeux ne
    # changent pas de comportement. Consigne explicite de Ludo (2026-08-30),
    # et c'est la bonne règle — aucun d'eux n'a été mesuré, et un jeu qui va
    # bien n'a pas besoin qu'on lui change son environnement de lancement.
    dpi_aware: bool = False
    # Les options vidéo DU JEU sont-elles un piège ?
    #
    # Relevé le 2026-09-20 dans HP1 et HP2 : une seule carte de rendu est
    # livrée, `d3d11drv.dll`. Ni SoftDrv, ni D3DDrv, ni OpenGLDrv (vérifié,
    # zéro fichier). Or le menu vidéo du moteur, lui, les propose TOUTES —
    # elles sont écrites dans le .ini d'origine. En choisir une autre donne un
    # paquet introuvable, donc `RenDev` nul, donc « Assertion failed: RenDev
    # [WinViewport.cpp:351] » à l'initialisation : le jeu ne redémarre plus.
    #
    # À partir de HP5 le moteur change et ses réglages fonctionnent : le champ
    # est donc PAR JEU, et rien ne s'affiche pour ceux qui vont bien.
    display_locked: bool = False
    # Le jeu se RELANCE-t-il lui-même (le processus lancé meurt, un autre prend
    # sa place) ? Vrai pour HP1 et HP2, dont l'assistant UE1 ré-exécute un
    # enfant au chargement d'une sauvegarde : le launcher attend alors 10 s
    # avant de les croire fermés. Mesuré le 2026-10-07 (audit P6-005) : HP3 à
    # HP6 ne se relancent pas, et leur joueur attendait ces 10 s pour rien
    # devant son bureau. Faux par défaut, donc sans attente.
    relance: bool = False
    # « Se joue à la manette » : `yes`, `partial` ou `no`, vide tant que le jeu
    # n'a pas été ESSAYÉ manette en main (une affirmation fausse discrédite la
    # fiche, donc « non renseigné » ne s'affiche pas). Par jeu et dans le
    # catalogue, comme `requires` : la réponse diffère d'un jeu à l'autre et
    # change quand un correctif arrive. `controller_note` dit CE qui manque
    # (traduisible), en infobulle de la pastille.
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
    # Année de scolarité que ce jeu raconte — 1 à 7, ou 0 pour « hors
    # programme ».
    #
    # Elle vient du CATALOGUE et jamais du RANG du jeu dans la liste, et c'est
    # tout l'intérêt du champ : le catalogue accueillera un jour la Coupe du
    # Monde de Quidditch, qui n'est l'année de personne. Déduire l'année d'un
    # index aurait fait de ce jeu une « 9ᵉ année » et décalé tout ce qui le
    # suit ; sans `annee`, il est simplement hors des cours.
    #
    # Une année peut porter PLUSIEURS jeux : les deux parties des Reliques de
    # la Mort sont la même septième année, celle qui ne s'est pas passée à
    # Poudlard. C'est ce que disent leurs titres, donc le modèle le dit aussi.
    annee: int = 0
    # Où le jeu range ses sauvegardes ; None tant qu'on ne l'a pas relevé.
    sauvegardes: Sauvegardes | None = None
    # DLL que le jeu LIVRE et que Wine fournit aussi : sous Linux, Wine
    # charge SA version si on ne lui dit rien, même quand celle du jeu est à
    # côté de l'exe (vérifié sous Wine 9.0, docs/LINUX.md § 3). Le jeu
    # démarre alors sans son wrapper — plus de fenêtré forcé, de bride FPS
    # ni de champ de vision corrigé —, sans que rien ne le signale. Chaque nom
    # part en `n,b` (la DLL du jeu d'abord) dans `WINEDLLOVERRIDES`.
    #
    # Relevé DANS les archives, jamais deviné : c'est l'intersection entre ce
    # qu'elles livrent et ce que Wine fournit. Ignoré sous Windows, qui charge
    # d'office la DLL du dossier du jeu. Par jeu et dans le catalogue, comme
    # `dpi_aware` : un jeu ajouté déclare les siennes sans nouvelle release.
    dll_overrides: tuple[str, ...] = ()
    # Plafond d'images/s sous Linux (0 = aucun), passé à DXVK (`DXVK_FRAME_RATE`).
    # HP3 : sous Windows, c'est dgVoodoo qui le tient (`FPSLimit = 60`) ; sous
    # Proton dgVoodoo plante et c'est DXVK qui rend le jeu (2026-10-01), donc le
    # plafond doit voyager AVEC le jeu, pas avec le wrapper. Ignoré sous Windows.
    max_fps: int = 0
    # Réglages du correctif PC (HP4-HP6) que le lanceur peut changer, CONFIRMÉS
    # en jeu un par un (`src/core/reglages_correctif.py`). Dans le catalogue et
    # non dans le code : un réglage vu en jeu un mardi doit pouvoir s'ouvrir le
    # mardi, sans republier l'exécutable. Un identifiant que ce lanceur ne
    # connaît pas est ignoré à l'affichage.
    fix_settings: tuple[str, ...] = ()
    # Tous les noms du jeu, une entrée par langue du catalogue. Le dossier des
    # captures porte le nom LISIBLE du jeu ; quelqu'un qui change la langue du
    # lanceur doit retrouver le sien, pas en voir naître un second.
    noms: tuple[str, ...] = ()
    # Bloc `screenshots` : la touche de capture du jeu, telle qu'on la montre
    # (« F12 »), et où le JEU dépose lui-même ses captures (motifs relatifs au
    # dossier des jeux) — le lanceur les en sort vers le dossier des captures,
    # pour qu'une désinstallation ne les emporte pas. Mêmes gardes que `saves`.
    touche_capture: str = ""
    captures: tuple[str, ...] = ()
    # Fichiers sans lesquels le jeu ne démarre pas, en plus de l'exécutable,
    # relatifs au dossier des jeux comme lui. Né d'un rapport du 2026-10-09 :
    # l'antivirus avait retiré `d3d11drv.dll` de HP2 après l'installation, et
    # le launcher proposait de remettre la configuration. Relevés DANS les
    # archives publiées (les programmes livrés à côté de l'exécutable), jamais
    # devinés : un fichier déclaré que l'archive n'a pas serait signalé
    # « manquant » à tout le monde. Vérifiés seulement sur demande ou après un
    # échec, jamais au lancement : un mod qui en remplace un ne bloque rien.
    fichiers_essentiels: tuple[str, ...] = ()
    # Logos joués au démarrage (HP3), relatifs au dossier des jeux : la rubrique
    # « Passer les logos » les renomme (`videos_lancement.py`).
    videos_lancement: tuple[str, ...] = ()
    # Bloc `race` (1.5) : catégories, temps qui classe, départ et arrivée, version du correctif qui sait
    # chronométrer (`course_regles`). None : ce jeu n'a pas de course (HP7 parties 1 et 2).
    course: course_regles.Regles | None = None
    # Bloc `import` (1.6) : la version par paquets du jeu. None : le jeu ne s'importe que par sa table embarquée.
    import_: ImportJeu | None = None
    # Téléchargements des archives d'avant l'import, figés juste avant leur retrait (une release supprimée emporte son
    # compteur). 0 tant qu'elles sont en ligne.
    telechargements_archives: int = 0

    @property
    def langues(self) -> LanguageRegistry | LanguageFiles | None:
        """Le bloc de langues du jeu, registre ou fichiers : ce que voit l'UI."""
        return self.language_registry or self.language_files

    @property
    def langue_par_fichiers(self) -> bool:
        """True si la langue passe par les FICHIERS du jeu. Le registre, déclaré,
        l'emporte toujours — la même règle que `langues`, en un seul endroit
        (un test a greffé un registre sur HP1, qui a aussi ses fichiers : tester
        `language_files` d'abord partait sur le mauvais chemin)."""
        return self.language_registry is None and self.language_files is not None

    @property
    def current_download(self) -> GameVersion | None:
        """Retourne la version recommandée (ou, si elle manque, la plus récente).

        « La plus récente » par numéro, pas par position : rien n'oblige le
        catalogue distant à lister ses versions dans un ordre donné.
        """
        for v in self.versions:
            if v.version == self.recommended_version:
                return v
        return max(self.versions, key=lambda v: _cle_de_version(v.version), default=None)

    @property
    def is_downloadable(self) -> bool:
        """True si la version que le launcher téléchargerait a une archive.

        Faux pour un jeu annoncé au catalogue dont aucune archive n'est encore
        publiée : l'UI affiche « Bientôt disponible » à la place du bouton. Lu
        sur `current_download`, comme le bouton : la vignette et la fiche ne
        peuvent pas se contredire.
        """
        version = self.current_download
        return version is not None and version.is_available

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

        # La présence d'une clé ne dit rien de son contenu : `"name": null`
        # passait le contrôle et donnait une fiche de jeu sans titre. Un jeu mal
        # formé doit être IGNORÉ par `_parse_catalog`, pas affiché à moitié.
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
        # L'identifiant finit lui aussi dans des noms de fichiers (archive,
        # copies de sauvegardes, cache du texte) : même jeton que la version.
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
    # Un identifiant ou un dossier déjà pris : le second jeu est écarté.
    # `get_game_path` rend `install_path/<dossier>` et « Désinstaller » l'efface ;
    # deux jeux sur le même dossier, et désinstaller l'un effaçait l'autre
    # (audit du 2026-11-16). Sans casse : Windows ne la distingue pas.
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
        # OverflowError : `"year": 1e999` est du JSON valide, lu comme l'infini,
        # et `int()` le refuse par cette exception-là — qui n'est PAS une
        # ValueError. Elle traversait `load_catalog` : un cache abîmé faisait
        # planter chaque démarrage. Trouvé en préparant le fuzzing.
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
