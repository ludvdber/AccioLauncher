import ctypes
import ctypes.wintypes
import json
import logging
import os
import sys
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from src.core import json_garde
from src.core.ecriture_atomique import ecrire_atomique, marquer_illisible, mettre_de_cote, ne_pas_ecraser

log = logging.getLogger(__name__)


def get_documents_dir() -> Path:
    """Retourne le vrai dossier Documents via l'API Windows (gère OneDrive, dossiers redirigés).

    Fallback sur %USERPROFILE%/Documents si l'API échoue.

    Hors Windows, c'est le Documents du PRÉFIXE Wine : c'est lui que lisent
    les jeux (HP1-HP3 y rangent configuration et sauvegardes), pas celui de
    l'utilisateur. Résolu, comme sous Windows : `pre_launch.resolve_safe_path`
    compare des chemins résolus, et Wine fait parfois de ce dossier un lien.
    """
    if sys.platform != "win32":
        from src.core import compat
        return compat.documents().resolve()
    try:
        CSIDL_PERSONAL = 5
        buf = ctypes.create_unicode_buffer(ctypes.wintypes.MAX_PATH)
        ctypes.windll.shell32.SHGetFolderPathW(None, CSIDL_PERSONAL, None, 0, buf)
        if buf.value:
            return Path(buf.value).resolve()
    except (OSError, ValueError):
        pass
    return (Path(os.path.expandvars("%USERPROFILE%")) / "Documents").resolve()


# --- Mode frozen (PyInstaller) ---
IS_FROZEN = getattr(sys, "frozen", False)

if IS_FROZEN:
    # PyInstaller extrait les données dans sys._MEIPASS
    _BUNDLE_DIR = Path(sys._MEIPASS)  # type: ignore[attr-defined]
else:
    # Mode développement : racine du projet
    _BUNDLE_DIR = Path(__file__).parent.parent

# --- Chemins des ressources embarquées ---
GAMES_JSON_PATH = _BUNDLE_DIR / "data" / "games.json"
I18N_DIR = _BUNDLE_DIR / "data" / "i18n"
NOUVEAUTES_PATH = _BUNDLE_DIR / "data" / "nouveautes.json"
ATELIER_PATH = _BUNDLE_DIR / "data" / "atelier.json"
DISCOGRAPHIE_PATH = _BUNDLE_DIR / "data" / "discographie.json"
CINEMATIQUES_PATH = _BUNDLE_DIR / "data" / "cinematiques.json"
ENCYCLOPEDIE_PATH = _BUNDLE_DIR / "data" / "encyclopedie.json"
# Les tables d'empreintes de l'import 1.6 (`import_preparation`) : une par jeu importable.
IMPORT_DIR = _BUNDLE_DIR / "data" / "import"

# Langue proposee quand rien n'est encore choisi. Volontairement l'anglais
# et non le francais : le launcher vise un public international, et le
# premier lancement demande de toute facon la langue (onboarding).
DEFAULT_LANGUAGE = "en"
ASSETS_DIR = _BUNDLE_DIR.parent / "assets" if not IS_FROZEN else _BUNDLE_DIR / "assets"

# --- Chemins utilisateur (toujours dans ~/Games/AccioLauncher) ---
#
# UN SEUL sous-dossier pour tout ce qui appartient au launcher, et la racine
# pour les jeux : une plomberie visible invite à la supprimer au hasard. Le
# tiret bas pose le dossier en tête de liste, loin des identifiants de jeu.
DEFAULT_INSTALL_PATH = Path.home() / "Games" / "AccioLauncher"
LAUNCHER_DIR_NAME = "_Launcher"
# Donnees du launcher : emplacement FIXE, independant de `install_path`.
# Deplacer ses jeux sur un autre disque ne doit ni deplacer la configuration ni
# rendre les journaux introuvables au moment ou on en a besoin.
LAUNCHER_DATA_PATH = DEFAULT_INSTALL_PATH / LAUNCHER_DIR_NAME
CONFIG_FILE_PATH = LAUNCHER_DATA_PATH / "config.json"
LOCAL_CATALOG_PATH = LAUNCHER_DATA_PATH / "catalog_cache.json"
LOG_DIR = LAUNCHER_DATA_PATH / "logs"

# Le cache de telechargement, LUI, suit les jeux : les paquets d'un import
# s'y telechargent et s'y extraient, et doivent etre sur le meme volume que le jeu,
# sinon la verification d'espace disque ment et chaque lien dur devient une copie.
DEFAULT_CACHE_PATH = DEFAULT_INSTALL_PATH / LAUNCHER_DIR_NAME / "cache"


def cache_pour(install_path: Path) -> Path:
    """Ou ranger les telechargements quand les jeux vivent dans `install_path`."""
    return Path(install_path) / LAUNCHER_DIR_NAME / "cache"


# Traductions fournies par l'utilisateur, appliquees par-dessus celles
# embarquees : permet a un traducteur de tester son fichier sans release.
USER_I18N_DIR = LAUNCHER_DATA_PATH / "i18n"

APP_VERSION = "1.6.3"


def _as_str(value: object, default: str) -> str:
    """Coerce une valeur JSON en str, sinon le défaut (config trafiquée à la main)."""
    return value if isinstance(value, str) else default


def _as_dict(value: object) -> dict[str, Any]:
    """Coerce une valeur JSON en dict, sinon un dict vide (config trafiquée à la main)."""
    return value if isinstance(value, dict) else {}


def _as_bool(value: object, default: bool) -> bool:
    """Coerce une valeur JSON en bool, sinon le défaut."""
    return value if isinstance(value, bool) else default


def _as_volume(value: object) -> int:
    """Un volume de 0 à 100 ; 35 si absent ou mal typé (un bool n'est pas un volume)."""
    if isinstance(value, bool) or not isinstance(value, int):
        return 35
    return max(0, min(100, value))


def _as_coin(value: object) -> int:
    """Un coin de l'écran, de 1 à 4 (`Position` du correctif) ; 4, en bas à droite, sinon."""
    return value if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 4 else 4


def _as_liste(value: object) -> list[str]:
    """Une liste de textes ; tout le reste est écarté (absent = vide)."""
    if not isinstance(value, list):
        return []
    return [v for v in value if isinstance(v, str)]


def _as_map(value: object, type_valeur: type) -> dict[str, Any]:
    """Dict dont on ne garde QUE les paires (str → type_valeur) exploitables.

    Une VALEUR mal typée n'exploserait que bien plus loin : `last_played` mêlant
    str et int faisait planter `last_played_game_id()` à l'ouverture.
    """
    brut = _as_dict(value)
    return {k: v for k, v in brut.items()
            if isinstance(k, str) and isinstance(v, type_valeur)
            and not isinstance(v, bool)}


def _as_oui_non(value: object) -> dict[str, bool]:
    """id → oui ou non ; toute autre valeur est écartée."""
    return {k: v for k, v in _as_dict(value).items() if isinstance(k, str) and isinstance(v, bool)}


def _as_rendu(value: object) -> dict[str, dict[str, str]]:
    """id → {clé → valeur}, textes seulement : un jeu ou une clé mal typés sont écartés."""
    return {jeu: cles for jeu, brut in _as_dict(value).items()
            if isinstance(jeu, str) and (cles := _as_map(brut, str))}


# Les jeux qui savent reprendre (`reprise.JEUX`), pour reprendre un ancien choix.
_JEUX_REPRISE = ("hp1", "hp2", "hp3")


def _as_reprise(data: dict[str, Any]) -> dict[str, bool]:
    """Le choix « Reprendre ouvre la dernière partie », jeu par jeu.

    Une vieille config n'a qu'un seul choix pour les trois jeux (`reprise_directe`,
    `reprise_demandee`) : s'il a été fait, il vaut pour chacun. Un « oui » jamais
    demandé n'était qu'un défaut : rien.
    """
    brut = data.get("reprise")
    if isinstance(brut, dict):
        return _as_oui_non(brut)
    if _as_bool(data.get("reprise_demandee"), False):
        choix = _as_bool(data.get("reprise_directe"), False)
        return dict.fromkeys(_JEUX_REPRISE, choix)
    return {}


@dataclass(slots=True)
class Config:
    """Charge et sauvegarde les préférences utilisateur."""

    install_path: Path = field(default_factory=lambda: DEFAULT_INSTALL_PATH)
    cache_path: Path = field(default_factory=lambda: DEFAULT_CACHE_PATH)
    langue: str = DEFAULT_LANGUAGE
    theme: str = "poudlard"
    season: str = "auto"  # ambiance de l'Almanach ; voir src/core/season.py
    # Effets animés (`src/core/effets.py`) : « auto » (selon ce PC), « oui », « non ».
    effets_animes: str = "auto"
    # Le fait du jour, dans la barre de statut. OUI par défaut : il prend la place
    # de « Prêt » et s'efface dès que le launcher a quelque chose à dire.
    faits_du_jour: bool = True
    # La barre lumineuse d'une manette PlayStation aux couleurs de la maison
    # (`src/core/manette.py`). Oui par défaut : sans manette, rien ne se passe.
    couleur_manette: bool = True
    # Naviguer dans le launcher à la manette (`src/ui/manette_nav.py`). Oui par
    # défaut : sans manette, rien n'est lu plus de deux fois par seconde, et
    # rien du tout pendant une partie.
    navigation_manette: bool = True
    # Une copie de chaque sauvegarde qui a changé, avant chaque partie
    # (`src/core/copies_sauvegardes.py`). Oui par défaut : c'est le seul filet
    # contre une sauvegarde abîmée par un plantage, et il coûte quelques Mo.
    copies_sauvegardes: bool = True
    # « Reprendre » ouvre la dernière partie de HP1 à HP3 sans le menu du jeu
    # (`src/core/reprise.py`) : id → choix. Un jeu ABSENT n'a pas encore répondu :
    # menu du jeu, et la question après sa première partie (`ui/question_reprise.py`).
    reprise: dict[str, bool] = field(default_factory=dict)
    # HP1 : sortir le son à 44 100 Hz (`voix_hp1`) ; None, jamais réglé : `HP.ini` garde sa ligne.
    voix_claires: bool | None = None
    # HP2 : la Coupe des Quatre Maisons suit les vrais points (`coupe_hp2`).
    coupe_vrais_points: bool = False
    autoplay_videos: bool = True
    # Muet par DÉFAUT : un logiciel qui fait du bruit dès sa première
    # ouverture est une mauvaise surprise, et le son se rétablit d'un clic
    # sur la barre audio qui accompagne la vidéo.
    mute_videos: bool = True
    # L'utilisateur veut-il les bandes-annonces ? PERSISTÉ : un téléchargement coupé
    # reprend tout seul au démarrage suivant. Non par défaut : un launcher mis à jour
    # ne télécharge rien sans qu'on le lui demande.
    trailers_optin: bool = False
    discord_presence: bool = True
    # Le lieu et l'avancement lus dans la sauvegarde, en seconde ligne de la
    # carte Discord (Ludo, 2026-10-30 : le lieu révèle un peu l'intrigue aux amis).
    discord_partie: bool = True
    dismissed_launcher_version: str = ""
    # Un seul remerciement Ko-fi dans la vie du launcher, à la première mise à
    # jour installée (le nom date du cap des 2 h de jeu, remplacé par ACT-072).
    kofi_milestone_thanked: bool = False
    # Visite guidée de l'interface déjà montrée (`src/ui/visite_guidee.py`).
    # Faux sur une config neuve ET sur une config d'avant la visite : elle
    # vient une fois après l'assistant, et une fois après la mise à jour.
    visite_vue: bool = False
    # Musique de fond du launcher (`src/ui/fond_sonore.py`) : « hp1/Common_Room »,
    # vide = aucune. Choisie dans la page Musique, jamais d'office.
    musique_fond: str = ""
    volume_musique: int = 35
    # Le haut-parleur de la barre du bas : tout le son du launcher, musique et
    # bandes-annonces, coupé d'un clic. Distinct de `mute_videos`, qui ne règle
    # que les bandes-annonces et revient tel quel quand on rallume.
    son_coupe: bool = False
    # Le fantôme du Mode course (1.5, Ludo 2026-11-22) : l'écart à son record de la catégorie, montré sur la
    # ligne ACCIO à chaque carte quittée (`course.fantome`). Une préférence, choisie dans la boîte de départ.
    course_fantome: bool = True
    # Ce que le correctif montre de la course dans le jeu (2026-11-26, maquette « Course ») : Simple (le chrono,
    # l'écart, les images/s, puis l'identifiant et les versions) ou Complet (en plus les cartes et leurs écarts,
    # le record), dans le coin choisi (1 haut gauche, 2 haut droite, 3 bas gauche, 4 bas droite).
    course_complet: bool = False
    course_coin: int = 4
    # Version du launcher lancée la dernière fois : c'est en la voyant monter
    # qu'on sait qu'une mise à jour vient d'être installée. Une config neuve
    # porte la version courante ; une config d'avant la 1.1.6 se charge VIDE.
    version_lancee: str = APP_VERSION
    # Étapes de l'assistant déjà MONTRÉES (`src/core/assistant.py`). Une config neuve
    # les porte toutes ; une config d'avant la 1.1.6 se charge VIDE, ce qui montre une
    # fois celles qu'elle n'a pas connues.
    etapes_assistant: list[str] = field(default_factory=lambda: ["choixpeau", "touches"])
    installed_versions: dict[str, str] = field(default_factory=dict)
    # Stats de jeu : cumul par jeu (secondes) et date de dernière session (ISO)
    playtime_seconds: dict[str, int] = field(default_factory=dict)
    last_played: dict[str, str] = field(default_factory=dict)
    # Langue choisie POUR CHAQUE JEU (id → code i18n), distincte de `langue`, celle de
    # l'interface. Voir `GameManager.game_language`.
    game_language: dict[str, str] = field(default_factory=dict)
    # Taille de fenêtre choisie POUR CHAQUE JEU (id → « 2560x1440 »). Absent :
    # celle de l'écran, recalculée à chaque lancement (`resolution_jeu`).
    resolution_jeu: dict[str, str] = field(default_factory=dict)
    # Taille du texte de HP1 à HP3 (id → « petit », « grand », « tres_grand »,
    # « origine »). Absent : automatique, d'après la hauteur de l'image (`texte_ue1`).
    taille_texte: dict[str, str] = field(default_factory=dict)
    # Viser d'un clic (HP1 à HP3, id → oui) : absent, `User.ini` garde sa ligne (`visee`).
    visee_d_un_clic: dict[str, bool] = field(default_factory=dict)
    # Le nom devant chaque sous-titre (HP1 à HP3, id → oui) : absent, leurs textes restent tels quels (`noms_dialogues`).
    noms_dialogues: dict[str, bool] = field(default_factory=dict)
    # Le ton après ce nom (HP2 et HP3, id → oui) : « Ron (peur) : ».
    ton_dialogues: dict[str, bool] = field(default_factory=dict)
    # Les langues des sous-titres (HP1 à HP3, id → code) : absent, celle des voix, et pas de deuxième (`sous_titres`).
    sous_titres: dict[str, str] = field(default_factory=dict)
    sous_titres_deux: dict[str, str] = field(default_factory=dict)
    # Le bouton de la manette dans les conseils (HP1 à HP3, id → oui) : absent, selon la manette branchée.
    boutons_dialogues: dict[str, bool] = field(default_factory=dict)
    # Le rendu D3D11 de HP1/HP2 réglé dans le launcher (id → {clé de `[D3D11Drv.D3D11RenderDevice]` →
    # valeur écrite}), posé à chaque lancement (`qualite_rendu`). Une clé absente : l'ini garde la sienne.
    rendu_d3d11: dict[str, dict[str, str]] = field(default_factory=dict)
    # 1.3.6-beta.1 : un niveau par jeu (« maximale », « equilibree », « legere »), changé en clés par
    # `qualite_rendu` à sa première lecture, puis retiré.
    qualite_rendu: dict[str, str] = field(default_factory=dict)
    # Avertissement « écran sur la puce intégrée » fermé : la carte dédiée qu'il nommait
    # (`ecran_branche.signature`). Il revient si la situation change.
    ecran_ignore: str = ""
    # Panne du correctif déjà signalée au retour d'une partie (id → empreinte des lignes du journal,
    # `journal_correctif.signature`) : la même panne à chaque lancement ne se redit pas.
    correctif_signale: dict[str, str] = field(default_factory=dict)
    # Les clés que CETTE version ne connaît pas, recopiées telles quelles : sans elles,
    # revenir d'une version plus récente effaçait en silence ce qu'elle avait ajouté.
    inconnus: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def exists(cls) -> bool:
        """Vérifie si un fichier de configuration existe déjà."""
        return CONFIG_FILE_PATH.exists()

    @classmethod
    def load(cls) -> Config:
        """Charge la configuration depuis le fichier JSON."""
        if CONFIG_FILE_PATH.exists():
            try:
                data = json_garde.decoder(CONFIG_FILE_PATH.read_text(encoding="utf-8"))
                marquer_illisible(CONFIG_FILE_PATH, False)
                if not isinstance(data, dict):
                    raise ValueError(f"racine JSON de type {type(data).__name__}, attendu objet")
                return cls(
                    install_path=Path(_as_str(data.get("install_path"), str(DEFAULT_INSTALL_PATH))),
                    cache_path=Path(_as_str(data.get("cache_path"), str(DEFAULT_CACHE_PATH))),
                    # Tous les champs texte passent par `_as_str` : `langue=42`
                    # arrivait tel quel jusqu'au sélecteur de langue.
                    langue=_as_str(data.get("langue"), DEFAULT_LANGUAGE),
                    theme=_as_str(data.get("theme"), "poudlard"),
                    season=_as_str(data.get("season"), "auto"),
                    effets_animes=_as_str(data.get("effets_animes"), "auto"),
                    faits_du_jour=_as_bool(data.get("faits_du_jour"), True),
                    couleur_manette=_as_bool(data.get("couleur_manette"), True),
                    navigation_manette=_as_bool(data.get("navigation_manette"), True),
                    copies_sauvegardes=_as_bool(data.get("copies_sauvegardes"), True),
                    reprise=_as_reprise(data),
                    voix_claires=v if isinstance(v := data.get("voix_claires"), bool) else None,
                    coupe_vrais_points=_as_bool(data.get("coupe_vrais_points"), False),
                    autoplay_videos=_as_bool(data.get("autoplay_videos"), True),
                    mute_videos=_as_bool(data.get("mute_videos"), True),
                    trailers_optin=_as_bool(data.get("trailers_optin"), False),
                    discord_presence=_as_bool(data.get("discord_presence"), True),
                    discord_partie=_as_bool(data.get("discord_partie"), True),
                    dismissed_launcher_version=_as_str(
                        data.get("dismissed_launcher_version"), ""),
                    kofi_milestone_thanked=_as_bool(
                        data.get("kofi_milestone_thanked"), False),
                    visite_vue=_as_bool(data.get("visite_vue"), False),
                    musique_fond=_as_str(data.get("musique_fond"), ""),
                    volume_musique=_as_volume(data.get("volume_musique")),
                    son_coupe=_as_bool(data.get("son_coupe"), False),
                    course_fantome=_as_bool(data.get("course_fantome"), True),
                    course_complet=_as_bool(data.get("course_complet"), False),
                    course_coin=_as_coin(data.get("course_coin")),
                    version_lancee=_as_str(data.get("version_lancee"), ""),
                    etapes_assistant=_as_liste(data.get("etapes_assistant")),
                    installed_versions=_as_map(data.get("installed_versions"), str),
                    playtime_seconds=_as_map(data.get("playtime_seconds"), int),
                    last_played=_as_map(data.get("last_played"), str),
                    game_language=_as_map(data.get("game_language"), str),
                    resolution_jeu=_as_map(data.get("resolution_jeu"), str),
                    taille_texte=_as_map(data.get("taille_texte"), str),
                    visee_d_un_clic=_as_oui_non(data.get("visee_d_un_clic")),
                    noms_dialogues=_as_oui_non(data.get("noms_dialogues")),
                    ton_dialogues=_as_oui_non(data.get("ton_dialogues")),
                    sous_titres=_as_map(data.get("sous_titres"), str),
                    sous_titres_deux=_as_map(data.get("sous_titres_deux"), str),
                    boutons_dialogues=_as_oui_non(data.get("boutons_dialogues")),
                    rendu_d3d11=_as_rendu(data.get("rendu_d3d11")),
                    qualite_rendu=_as_map(data.get("qualite_rendu"), str),
                    ecran_ignore=_as_str(data.get("ecran_ignore"), ""),
                    correctif_signale=_as_map(data.get("correctif_signale"), str),
                    inconnus={k: v for k, v in data.items() if k not in _CLES_CONNUES},
                )
            except (OSError, ValueError, TypeError, AttributeError) as exc:
                log.warning("Config corrompue, valeurs par défaut : %s", exc)
                # Mise de côté : la prochaine sauvegarde écraserait sinon le temps
                # de jeu et les versions installées, récupérables à la main.
                # Fichier verrouillé, ou renommage échoué : la session tourne sur
                # les défauts, mais `save()` ne l'écrasera pas.
                if isinstance(exc, OSError) or mettre_de_cote(CONFIG_FILE_PATH) is None:
                    marquer_illisible(CONFIG_FILE_PATH)
                return cls()
        return cls()

    def save(self) -> bool:
        """Sauvegarde la configuration dans le fichier JSON (écriture atomique).

        Rend False si rien n'est écrit. Un échec (disque plein, fichier verrouillé)
        est journalisé, jamais levé : les slots d'interface le laisseraient remonter
        jusqu'au dialogue de plantage. La sauvegarde suivante réécrit tout.
        """
        if ne_pas_ecraser(CONFIG_FILE_PATH):
            log.warning("Config illisible au démarrage : non écrasée par les défauts de la session")
            return False
        data = json.dumps(
            # Les inconnues d'abord : une clé connue l'emporte toujours.
            self.inconnus | {
                "install_path": str(self.install_path),
                "cache_path": str(self.cache_path),
                "langue": self.langue,
                "theme": self.theme,
                "season": self.season,
                "effets_animes": self.effets_animes,
                "faits_du_jour": self.faits_du_jour,
                "couleur_manette": self.couleur_manette,
                "navigation_manette": self.navigation_manette,
                "copies_sauvegardes": self.copies_sauvegardes,
                "reprise": self.reprise,
                "voix_claires": self.voix_claires,
                "coupe_vrais_points": self.coupe_vrais_points,
                "autoplay_videos": self.autoplay_videos,
                "mute_videos": self.mute_videos,
                "trailers_optin": self.trailers_optin,
                "discord_presence": self.discord_presence,
                "discord_partie": self.discord_partie,
                "dismissed_launcher_version": self.dismissed_launcher_version,
                "kofi_milestone_thanked": self.kofi_milestone_thanked,
                "visite_vue": self.visite_vue,
                "musique_fond": self.musique_fond,
                "volume_musique": self.volume_musique,
                "son_coupe": self.son_coupe,
                "course_fantome": self.course_fantome,
                "course_complet": self.course_complet,
                "course_coin": self.course_coin,
                "version_lancee": self.version_lancee,
                "etapes_assistant": self.etapes_assistant,
                "installed_versions": self.installed_versions,
                "playtime_seconds": self.playtime_seconds,
                "last_played": self.last_played,
                "game_language": self.game_language,
                "resolution_jeu": self.resolution_jeu,
                "taille_texte": self.taille_texte,
                "visee_d_un_clic": self.visee_d_un_clic,
                "noms_dialogues": self.noms_dialogues,
                "ton_dialogues": self.ton_dialogues,
                "sous_titres": self.sous_titres,
                "sous_titres_deux": self.sous_titres_deux,
                "boutons_dialogues": self.boutons_dialogues,
                "rendu_d3d11": self.rendu_d3d11,
                "qualite_rendu": self.qualite_rendu,
                "ecran_ignore": self.ecran_ignore,
                "correctif_signale": self.correctif_signale,
            },
            indent=4,
            ensure_ascii=False,
        )
        try:
            CONFIG_FILE_PATH.parent.mkdir(parents=True, exist_ok=True)
            ecrire_atomique(CONFIG_FILE_PATH, data)
        except OSError:
            log.warning("Configuration non enregistrée", exc_info=True)
            return False
        return True


# Les clés du JSON que cette version lit : les noms des champs, `inconnus` à part.
_CLES_CONNUES = frozenset(f.name for f in fields(Config)) - {"inconnus"}


# --- Migration de l'ancienne arborescence (avant le 2026-08-26) ---

# Ce que la racine contenait en vrac avant `_Launcher/`, et où chaque chose va.
# Les dossiers de JEUX restent où ils sont. Destinations TOUTES relatives à la
# racine : une entrée qui dérogerait partirait au mauvais endroit, en silence.
_A_DEPLACER = tuple(
    (ancien, f"{LAUNCHER_DIR_NAME}/{destination}") for ancien, destination in (
        ("config.json", "config.json"),
        ("catalog_cache.json", "catalog_cache.json"),
        ("i18n", "i18n"),
        ("trailers", "trailers"),
        ("accio_launcher.log", "logs/accio_launcher.log"),
        ("accio_launcher.log.1", "logs/accio_launcher.log.1"),
        ("accio_launcher.log.2", "logs/accio_launcher.log.2"),
        ("accio_launcher.log.3", "logs/accio_launcher.log.3"),
        (".cache", "cache"),
    )
)


def migrer_arborescence(racine: Path | None = None) -> list[str]:
    """Range l'ancien fourre-tout dans `_Launcher/`. Idempotent, sans réseau.

    Doit tourner AVANT `Config.exists()` : sinon le launcher croit `config.json`
    absent et rouvre l'assistant de premier lancement.

    Même volume, donc de simples renommages. Ce qui existe déjà à l'arrivée n'est
    jamais écrasé. Retourne la liste de ce qui a bougé, pour le journal.
    """
    racine = Path(racine) if racine is not None else DEFAULT_INSTALL_PATH
    if not racine.is_dir():
        return []
    donnees = racine / LAUNCHER_DIR_NAME
    deplaces: list[str] = []

    for ancien_nom, destination in _A_DEPLACER:
        source = racine / ancien_nom
        if not source.exists():
            continue
        cible = racine / destination
        if cible.exists():
            continue
        try:
            cible.parent.mkdir(parents=True, exist_ok=True)
            os.replace(source, cible)
        except OSError as exc:
            # Un fichier verrouille (journal ouvert par une autre instance) ne
            # doit pas empecher le reste : on reessaiera au prochain demarrage.
            log.warning("Migration impossible pour %s : %s", ancien_nom, exc)
            continue
        deplaces.append(ancien_nom)

    if deplaces:
        _corriger_cache_path(donnees / "config.json", racine)
    return deplaces


def _corriger_cache_path(fichier: Path, racine: Path) -> None:
    """Repointe `cache_path` s'il désigne encore l'ancien `.cache`.

    Le chemin est PERSISTÉ : sans correction, un `.cache` renaîtrait à la racine
    au premier téléchargement.
    """
    try:
        data = json_garde.decoder(fichier.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    # Tourne AVANT le journal et la QApplication (`main.py` n'y rattrape que
    # OSError) : une racine qui n'est pas un objet, ou un `install_path` qui
    # n'est pas une chaîne, sortait en trace brute.
    if not isinstance(data, dict):
        return
    ancien = data.get("cache_path")
    if not isinstance(ancien, str):
        return
    if Path(ancien) != racine / ".cache":
        return
    # Là où la migration vient de RANGER `.cache`, pas sous `install_path` : des
    # jeux sur un autre disque y envoyaient la valeur.
    data["cache_path"] = str(cache_pour(racine))
    try:
        ecrire_atomique(fichier, json.dumps(data, indent=4, ensure_ascii=False))
    except OSError as exc:
        log.warning("cache_path non corrige : %s", exc)
