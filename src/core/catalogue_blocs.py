"""Blocs du catalogue et leurs barrières.

Tout ce que `games.json` déclare à côté d'une version de jeu (langues,
manette, sauvegardes, captures, bandes-annonces, contributeurs) et les
validateurs qui le séparent de la machine : le catalogue est DISTANT.
`game_data` les réexporte ; sorti de `game_data` le 2026-10-03 (1 172 lignes).
"""
import logging
import re
from dataclasses import dataclass
from typing import Any, TypeGuard

from src.core import game_registry as registre
from src.core.chemins import chemin_relatif_sur
from src.core.i18n import SOURCE_LANGUAGE, get_language

log = logging.getLogger(__name__)


def _https_ou_rien(url: object) -> str | list[str] | None:
    """Écarte au PARSING toute URL de téléchargement non-https.

    Le téléchargeur refuse déjà tout sauf https ; ceci avance le MOMENT du
    refus : une coquille `http` donne « bientôt disponible » au lieu d'une
    erreur technique au clic. Chaîne ou liste de parts ; None si écarté.
    """
    if isinstance(url, str):
        return url if url.startswith("https://") else None
    if isinstance(url, (list, tuple)):
        gardees = [u for u in url if isinstance(u, str) and u.startswith("https://")]
        # Tout ou rien : une liste de parts trouée décalerait les empreintes.
        return gardees if len(gardees) == len(url) and gardees else None
    return None


def _sha256_valide(value: object) -> str | None:
    """Empreinte hexadécimale de 64 caractères, ou None (une coquille du
    catalogue faisait planter le comparateur sur `.lower()`)."""
    if not isinstance(value, str):
        return None
    hexa = value.strip().lower()
    if len(hexa) == 64 and all(c in "0123456789abcdef" for c in hexa):
        return hexa
    if value:
        log.warning("Empreinte SHA-256 mal formée dans le catalogue, ignorée : %r", value)
    return None


def _taille_mo(value: Any) -> int:
    """Taille annoncée en Mo, jamais négative : négative, elle passait la
    vérification d'espace et DÉSACTIVAIT le plafond du téléchargeur."""
    try:
        taille: int = int(value)
    # OverflowError : `1e999` est du JSON valide, lu comme l'infini ; elle
    # traversait `_versions` et faisait écarter le jeu ENTIER.
    except (TypeError, ValueError, OverflowError):
        return 0
    return max(0, taille)


def _loc(data: dict[str, Any], key: str, default: Any) -> Any:
    """Valeur du champ `key` dans la langue active, sinon en français.

    Traductions DANS le catalogue (bloc `i18n`, règle 55) : un jeu ajouté
    arrive traduit sans republier l'exe. Résolu au parsing (`set_language()`
    tourne avant `load_catalog()`). Repli par CHAMP.
    """
    lang = get_language()
    if lang != SOURCE_LANGUAGE:
        block = data.get("i18n")
        if isinstance(block, dict):
            translated = block.get(lang)
            if isinstance(translated, dict) and key in translated:
                value = translated[key]
                # Un bloc i18n trafiqué ne doit pas changer le TYPE du champ…
                if isinstance(value, type(default)):
                    # …ni le VIDER (fiche sans titre) : vide = absent → français.
                    if isinstance(value, str) and not value.strip():
                        log.warning("Traduction vide (%s/%s) — repli sur le français", lang, key)
                    else:
                        return value
    return data.get(key, default)


@dataclass(frozen=True, slots=True)
class ConfigFile:
    """Fichier de configuration à copier après installation."""
    source: str       # relatif au dossier du jeu (ex: "config/hppoa.ini")
    destination: str   # chemin avec ~ (ex: "~/Documents/MonJeu/hppoa.ini")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ConfigFile:
        source, destination = data["source"], data["destination"]
        if not isinstance(source, str) or not isinstance(destination, str):
            raise TypeError("config_files : chaînes attendues")
        return cls(source=source, destination=destination)


@dataclass(frozen=True, slots=True)
class IniPatch:
    """Patch INI à appliquer avant le lancement du jeu."""
    file: str       # chemin avec %DOCUMENTS% comme variable
    section: str    # ex: "FirstRun"
    key: str        # ex: "Reconfig"
    value: str      # ex: "0"
    fallback: str | None = None  # valeur de repli si la valeur principale échoue

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> IniPatch:
        champs = (data["file"], data["section"], data["key"], data["value"])
        fallback = data.get("fallback")
        if not all(isinstance(c, str) for c in champs) or not isinstance(fallback, str | None):
            raise TypeError("ini_patches : chaînes attendues")
        return cls(file=champs[0], section=champs[1], key=champs[2], value=champs[3],
                   fallback=fallback)


@dataclass(frozen=True, slots=True)
class GameLanguage:
    """Une langue proposée par un jeu, et ce qu'elle écrit dans le registre."""
    code: str                                  # « fr », « en »… (code i18n)
    label: str                                 # écrit DANS sa propre langue
    values: tuple[tuple[str, str | int], ...]  # (nom, valeur) — frozen ⇒ tuple
    # Fichier dont la PRÉSENCE prouve la langue installée (le registre ne fait
    # que sélectionner, règle 73). Relatif au dossier ; vide = toujours proposée.
    requires_file: str = ""
    # Dossier de sauvegarde que le jeu crée pour CETTE langue, relatif à la
    # racine du bloc `saves` (HP7 nomme le sien d'après son titre traduit).
    # Vide = le jeu n'en change pas avec la langue.
    saves_folder: str = ""

    @property
    def as_dict(self) -> dict[str, Any]:
        return dict(self.values)


@dataclass(frozen=True, slots=True)
class LanguageRegistry:
    """Où un jeu lit sa langue, et ce qu'il faut y écrire pour chacune.

    Au catalogue : valeurs propres à chaque jeu (« French », « fr_FR »,
    DWORD…), corrigeables sans republier l'exe.
    """
    root: str
    key: str
    view: int
    languages: tuple[GameLanguage, ...]
    # Posées AVEC toute langue, même clé, donc une seule invite UAC : HP7 ne
    # démarre pas sans « Install Dir » (écrit d'ordinaire par l'installeur EA).
    # `%INSTALL_DIR%` substitué à l'écriture.
    common: tuple[tuple[str, str | int], ...] = ()

    def get(self, code: str) -> GameLanguage | None:
        return next((lg for lg in self.languages if lg.code == code), None)

    @property
    def codes(self) -> tuple[str, ...]:
        return tuple(lg.code for lg in self.languages)


@dataclass(frozen=True, slots=True)
class ManetteRegistre:
    """Où un jeu range « jouer à la manette », et les deux valeurs qui le disent.

    HP5/HP6 ne lisent la manette que choisie dans leur menu, choix rangé sous
    `HKCU\\Software\\Electronic Arts\\<jeu>\\ControllerConfig`,
    `CurrentSelection` : 0 = désactivée, 4 = manette. Au catalogue, comme la langue.
    """
    root: str
    key: str
    view: int
    value: str
    on: int
    off: int


@dataclass(frozen=True, slots=True)
class LangueFichiers:
    """Une langue d'un jeu qui la lit dans ses FICHIERS, pas dans le registre.

    HP1 : `Language=fre|int` dans `HP.ini` ET `System\\Default.ini` (qui
    décide avec `Running.ini`), plus `Help\\splash<langue>.bmp`, sans lequel
    « Assertion failed: Bitmap.LoadFile ».
    """
    code: str
    label: str
    ini: tuple[IniPatch, ...]
    # (source, destination) relatifs au dossier d'installation, comme
    # `requires_file` ; copiés seulement si la destination MANQUE.
    copies: tuple[tuple[str, str], ...] = ()
    requires_file: str = ""


@dataclass(frozen=True, slots=True)
class LanguageFiles:
    """Pendant de `LanguageRegistry` pour les jeux qui lisent leur langue dans
    des fichiers : même surface (`languages`, `get`, `codes`), donc le
    sélecteur et la fiche n'ont pas à savoir d'où vient la langue. Pas de
    registre : ni élévation, ni invite UAC, et ça marche tel quel sous Wine."""
    languages: tuple[LangueFichiers, ...]

    def get(self, code: str) -> LangueFichiers | None:
        return next((lg for lg in self.languages if lg.code == code), None)

    @property
    def codes(self) -> tuple[str, ...]:
        return tuple(lg.code for lg in self.languages)


# Un caractère de contrôle ajouterait des lignes à l'ini du jeu ; crochets et
# « = » dans section/clé en changeraient la structure.
_INI_INTERDIT_NOM = re.compile(r"[\x00-\x1f\x7f\[\]=]")
_INI_INTERDIT_VALEUR = re.compile(r"[\x00-\x1f\x7f]")


def _chaines(data: dict[str, Any], cles: tuple[str, ...], *, strip: bool = False) -> list[str] | None:
    """Les valeurs de `cles`, dans l'ordre, si TOUTES sont des chaînes non vides
    (non blanches avec `strip`) ; sinon None. Tout ou rien."""
    valeurs = [data.get(k) for k in cles]
    chaines = [v for v in valeurs if isinstance(v, str) and (v.strip() if strip else v)]
    return chaines if len(chaines) == len(cles) else None


def _parse_language_files(data: Any) -> LanguageFiles | None:
    """Lit le bloc `language_files`, ou None s'il est absent ou douteux.

    Tout ou rien, comme `language_registry` : une langue à moitié posée donne
    un jeu à moitié traduit — ou qui ne démarre pas (le splash de HP1).
    """
    if not isinstance(data, dict):
        return None
    brut = data.get("languages")
    if not isinstance(brut, dict) or not brut:
        return None
    langues: list[LangueFichiers] = []
    for code, entree in brut.items():
        if not isinstance(code, str) or not _JETON_SUR.match(code) or not isinstance(entree, dict):
            return None
        patches = entree.get("ini")
        if not isinstance(patches, list) or not patches:
            return None
        ini: list[IniPatch] = []
        for p in patches:
            if not isinstance(p, dict):
                return None
            champs = _chaines(p, ("file", "section", "key", "value"))
            if champs is None:
                return None
            fichier, section, cle, valeur = champs
            if not fichier.startswith(("%DOCUMENTS%", "%INSTALL_DIR%")) \
                    or ".." in fichier.replace("\\", "/").split("/") \
                    or _INI_INTERDIT_VALEUR.search(fichier) \
                    or _INI_INTERDIT_NOM.search(section) or _INI_INTERDIT_NOM.search(cle) \
                    or _INI_INTERDIT_VALEUR.search(valeur):
                log.warning("Bloc language_files ignoré (patch INI douteux) : %r", p)
                return None
            ini.append(IniPatch(file=fichier, section=section, key=cle, value=valeur))
        copies: list[tuple[str, str]] = []
        brut_copies = entree.get("copy", [])
        if not isinstance(brut_copies, list):
            return None
        for c in brut_copies:
            if not isinstance(c, dict):
                return None
            src, dst = c.get("from"), c.get("to")
            if not (isinstance(src, str) and isinstance(dst, str)
                    and chemin_relatif_sur(src) and chemin_relatif_sur(dst)):
                log.warning("Bloc language_files ignoré (copie douteuse) : %r", c)
                return None
            copies.append((src, dst))
        temoin = entree.get("requires_file", "")
        if not isinstance(temoin, str) or (temoin and not chemin_relatif_sur(temoin)):
            return None
        label = entree.get("label")
        if not isinstance(label, str) or not label.strip():
            label = code
        langues.append(LangueFichiers(code=code, label=label, ini=tuple(ini),
                                      copies=tuple(copies), requires_file=temoin))
    return LanguageFiles(languages=tuple(langues))


def _parse_manette_registre(data: Any) -> ManetteRegistre | None:
    """Lit le bloc `controller_registry`, ou None s'il est absent ou douteux.

    Mêmes barrières que `language_registry` (clé et valeur passent par
    `refus_de_cle` / `refus_de_valeur`), plus : deux entiers distincts. Les
    booléens sont refusés explicitement — `True` EST un `int`.
    """
    if not isinstance(data, dict):
        return None
    root = data.get("root", "HKCU")
    cle = data.get("key", "")
    try:
        view = int(data.get("view", 32))
    except (TypeError, ValueError):
        return None
    if view not in (32, 64):
        return None
    raison = registre.refus_de_cle(root, cle)
    if raison is not None:
        log.warning("Bloc controller_registry ignoré (%s) : %r", raison, cle)
        return None
    nom, on, off = data.get("value"), data.get("on"), data.get("off")
    if (not isinstance(nom, str) or not isinstance(on, int) or not isinstance(off, int)
            or isinstance(on, bool) or isinstance(off, bool) or on == off):
        return None
    for v in (on, off):
        raison = registre.refus_de_valeur(nom, v)
        if raison is not None:
            log.warning("Bloc controller_registry ignoré (%s) : %r", raison, nom)
            return None
    return ManetteRegistre(root=root, key=cle, view=view, value=nom, on=on, off=off)


def _parse_language_registry(data: Any) -> LanguageRegistry | None:
    """Lit le bloc `language_registry`, ou None s'il est absent ou douteux.

    TOUT ou RIEN : jamais la moitié des valeurs dans le registre de quelqu'un.
    """
    if not isinstance(data, dict):
        return None
    root = data.get("root", "HKCU")
    cle = data.get("key", "")
    try:
        view = int(data.get("view", 32))
    except (TypeError, ValueError):
        return None
    if view not in (32, 64):
        return None
    raison = registre.refus_de_cle(root, cle)
    if raison is not None:
        log.warning("Bloc language_registry ignoré (%s) : %r", raison, cle)
        return None

    brut = data.get("languages")
    if not isinstance(brut, dict) or not brut:
        return None
    langues: list[GameLanguage] = []
    for code, entree in brut.items():
        # Le code finit dans un nom de dossier (`dossier_remplacees`).
        if not isinstance(code, str) or not _JETON_SUR.match(code) or not isinstance(entree, dict):
            return None
        valeurs = entree.get("values")
        if not isinstance(valeurs, dict) or not valeurs:
            return None
        paires: list[tuple[str, str | int]] = []
        for nom, valeur in valeurs.items():
            raison = registre.refus_de_valeur(nom, valeur)
            if raison is not None:
                log.warning("Valeur de langue refusée (%s) : %r", raison, nom)
                return None
            paires.append((nom, valeur))
        label = entree.get("label")
        if not isinstance(label, str) or not label.strip():
            label = code
        fichier = entree.get("requires_file", "")
        if not isinstance(fichier, str):
            return None
        # Même validation que `executable`.
        if fichier and not chemin_relatif_sur(fichier):
            log.warning("requires_file non sûr, bloc de langue ignoré : %r", fichier)
            return None
        # Un NOM exact, pas un motif : le launcher y écrit (copie à l'arrivée
        # d'une nouvelle langue), il ne s'agit plus seulement de lire des dates.
        dossier = entree.get("saves_folder", "")
        if not isinstance(dossier, str) or (dossier and (
                not chemin_relatif_sur(dossier) or any(c in dossier for c in "*?[]"))):
            log.warning("saves_folder non sûr, bloc de langue ignoré : %r", dossier)
            return None
        langues.append(GameLanguage(code=code, label=label, values=tuple(paires),
                                    requires_file=fichier, saves_folder=dossier))

    # Valeurs communes, tout ou rien. Contrôle du GABARIT ici ; le vrai
    # garde-fou est `ecrire_valeurs`, qui revalide après substitution.
    communes: list[tuple[str, str | int]] = []
    brut_communes = data.get("values", {})
    if not isinstance(brut_communes, dict):
        return None
    for nom, valeur in brut_communes.items():
        raison = registre.refus_de_valeur(nom, valeur)
        if raison is not None:
            log.warning("Valeur commune refusée (%s) : %r", raison, nom)
            return None
        communes.append((nom, valeur))

    return LanguageRegistry(root=root, key=cle, view=view, languages=tuple(langues),
                            common=tuple(communes))


@dataclass(frozen=True, slots=True)
class ChoixRegistre:
    """Une valeur entière du registre que le launcher remet à `valeur` au lancement."""
    root: str
    key: str
    value: str
    valeur: int
    view: int = 32


@dataclass(frozen=True, slots=True)
class Resolution:
    """Où le jeu lit la taille de sa fenêtre : deux clés d'un `.ini`.

    HP1 et HP2 (UE1, 2026-10-03) : `[WinDrv.WindowsClient] WindowedViewportX/Y`,
    VU en jeu le 2026-10-01 — le moteur ouvre sa fenêtre sans bordure à cette
    taille. Le launcher y écrit celle de l'écran à chaque lancement, ou celle que
    la personne a choisie (`resolution_jeu`). Même forme pour `fullscreen_size`
    (HP3, `FullscreenViewportX/Y`, l'écran entier, sans interface).
    """
    file: str       # chemin avec %DOCUMENTS% / %INSTALL_DIR%, un `.ini`
    section: str
    width: str      # clé de la largeur
    height: str     # clé de la hauteur
    # HP5 et HP6 (2026-11-13) : le choix de résolution de leur MENU, un rang gardé dans le
    # registre (`GameSettings\OptionResolution`). Le rang 0 est la taille que pose le correctif
    # (`[Accio.Game] Width/Height`) ; un autre rang l'emporte sur elle (HP5 restait en 800×600
    # avec 2560×1440 dans l'ini). Le launcher le remet à 0 au lancement, en prévenant.
    registre: ChoixRegistre | None = None


def _parse_choix_registre(data: Any) -> ChoixRegistre | None:
    """Lit `option_registry` d'un bloc `resolution` ; mêmes barrières que `controller_registry`."""
    if not isinstance(data, dict):
        return None
    root, cle, nom, valeur = data.get("root", "HKCU"), data.get("key", ""), data.get("value"), data.get("set", 0)
    try:
        view = int(data.get("view", 32))
    except (TypeError, ValueError):
        return None
    if view not in (32, 64) or not isinstance(nom, str) or not isinstance(valeur, int) \
            or isinstance(valeur, bool):
        return None
    raison = registre.refus_de_cle(root, cle) or registre.refus_de_valeur(nom, valeur)
    if raison is not None:
        log.warning("Bloc option_registry ignoré (%s) : %r", raison, cle)
        return None
    return ChoixRegistre(root=root, key=cle, value=nom, valeur=valeur, view=view)


def _parse_resolution(data: Any) -> Resolution | None:
    """Lit le bloc `resolution`, ou None s'il est absent ou douteux.

    Mêmes barrières que les patchs de `language_files` : rien qui puisse
    ajouter une ligne ou une section à l'ini. Le chemin, lui, est encore
    contrôlé à l'écriture (`resolve_safe_path` : un `.ini`, dans Documents ou
    le dossier des jeux).
    """
    if not isinstance(data, dict):
        return None
    champs = _chaines(data, ("file", "section", "width", "height"), strip=True)
    if champs is None:
        return None
    fichier, section, largeur, hauteur = champs
    if _INI_INTERDIT_VALEUR.search(fichier) or largeur == hauteur or any(
            _INI_INTERDIT_NOM.search(c) for c in (section, largeur, hauteur)):
        log.warning("Bloc resolution ignoré (douteux) : %r", data)
        return None
    choix = None
    if "option_registry" in data:
        choix = _parse_choix_registre(data["option_registry"])
        if choix is None:
            # Tout ou rien : sans la remise du rang, la taille écrite ne compterait pas.
            log.warning("Bloc resolution ignoré (option_registry douteux) : %r", data)
            return None
    return Resolution(file=fichier, section=section, width=largeur, height=hauteur, registre=choix)


@dataclass(frozen=True, slots=True)
class Difficulte:
    """Où le jeu range SA difficulté : une clé d'un `.ini`, trois valeurs.

    HP2 (catalogue 0.50, 2026-10-30) : `[Engine.PlayerPawn] Difficulty` de
    `User.ini`, `DifficultyEasy` / `DifficultyMedium` / `DifficultyHard`, que le
    code du jeu prévoit mais qu'aucun de ses menus ne montre (VU le 2026-10-30). Les valeurs
    vont du plus facile au plus difficile ; le launcher les nomme Facile, Moyen,
    Difficile (`difficulte_jeu.NIVEAUX`).
    """
    file: str                        # chemin avec %DOCUMENTS% / %INSTALL_DIR%, un `.ini`
    section: str
    key: str
    values: tuple[str, str, str]     # facile, moyen, difficile


def _parse_difficulte(data: Any) -> Difficulte | None:
    """Lit le bloc `difficulty`, ou None s'il est absent ou douteux.

    Mêmes barrières que `resolution` ; exactement trois valeurs distinctes,
    tout ou rien.
    """
    if not isinstance(data, dict):
        return None
    champs = _chaines(data, ("file", "section", "key"), strip=True)
    brutes = data.get("values")
    if champs is None or not isinstance(brutes, list) or len(brutes) != 3:
        return None
    valeurs = [v.strip() for v in brutes if isinstance(v, str) and v.strip()]
    fichier, section, cle = champs
    if (len(valeurs) != 3 or len(set(valeurs)) != 3 or _INI_INTERDIT_VALEUR.search(fichier)
            or any(_INI_INTERDIT_NOM.search(c) for c in (section, cle, *valeurs))):
        log.warning("Bloc difficulty ignoré (douteux) : %r", data)
        return None
    return Difficulte(file=fichier, section=section, key=cle,
                      values=(valeurs[0], valeurs[1], valeurs[2]))


@dataclass(frozen=True, slots=True)
class PreLaunch:
    """Données de pré-lancement d'un jeu."""
    ini_patches: tuple[IniPatch, ...] = ()
    delete_files: tuple[str, ...] = ()
    create_files: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PostInstall:
    """Données de post-installation d'un jeu."""
    config_files: tuple[ConfigFile, ...] = ()
    # Sous-dossier dans lequel ranger le jeu après extraction (« pc » pour HP7).
    # Vide = on ne range rien, ce qui est le cas des sept autres jeux.
    sous_dossier: str = ""


def _annee_valide(brut: Any) -> int:
    """Année de scolarité déclarée par le catalogue : 1 à 7, sinon 0 (« hors
    programme », légitime). Booléens refusés : `True` vaudrait « 1ʳᵉ année »."""
    if isinstance(brut, bool) or not isinstance(brut, int):
        return 0
    return brut if 1 <= brut <= 7 else 0


def _ips_max_valide(brut: Any) -> int:
    """Plafond d'images/s déclaré par le catalogue : 1 à 1000, sinon 0 (aucun).

    Booléens refusés comme pour `annee` : `true` vaudrait « 1 image/s ».
    """
    if isinstance(brut, bool) or not isinstance(brut, int):
        return 0
    return brut if 1 <= brut <= 1000 else 0


def _url_aide_valide(brut: Any) -> str:
    """URL d'aide du catalogue, ou chaîne vide si elle n'est pas acceptable.

    HTTPS seul, jamais d'exception : cette chaîne finit dans `openUrl`. Mal
    formée, on perd le lien, pas l'avertissement.
    """
    if not isinstance(brut, str):
        return ""
    url = brut.strip()
    if not url.lower().startswith("https://") or len(url) <= len("https://"):
        if url:
            log.warning("URL d'aide refusée (https attendu) : %r", url)
        return ""
    # « httPs:// » EST du https : rendu sous forme canonique (écart trouvé
    # par le fuzzing avec le contrôle des téléchargements).
    return "https://" + url[len("https://"):]


def _sous_dossier_valide(brut: Any) -> str:
    """Nom du sous-dossier de rangement, ou chaîne vide s'il n'est pas sûr.

    On y DÉPLACE tout un jeu : un seul composant, jamais un chemin
    (`_JETON_SUR` refuse `..`, `/`, `\\` et `:`).
    """
    if not isinstance(brut, str) or not brut:
        return ""
    nom = brut.strip()
    if not _JETON_SUR.match(nom) or nom in (".", ".."):
        log.warning("Sous-dossier de rangement refusé : %r", brut)
        return ""
    return nom


# Au-delà, un bloc `dll_overrides` n'a rien d'un relevé : les jeux du catalogue
# en déclarent un à quatre (docs/LINUX.md, § 3).
_MAX_SURCHARGES_DLL = 16


def _surcharges_dll_valides(brut: Any) -> tuple[str, ...]:
    """DLL livrées avec le jeu que Wine doit charger AVANT les siennes.

    Finissent dans `WINEDLLOVERRIDES`, où `=`, `,` et `;` réécriraient le
    réglage d'une autre DLL : `_JETON_SUR` les refuse. `.dll` retiré,
    doublons fusionnés. Tout ou rien : sinon les DLL de Wine.
    """
    if brut is None:
        return ()
    if not isinstance(brut, list) or len(brut) > _MAX_SURCHARGES_DLL:
        log.warning("Bloc dll_overrides ignoré : %r", brut)
        return ()
    noms: list[str] = []
    for nom in brut:
        if not isinstance(nom, str):
            log.warning("Bloc dll_overrides ignoré (entrée %r)", nom)
            return ()
        propre = nom.strip()
        if propre.lower().endswith(".dll"):
            propre = propre[:-4]
        if not _JETON_SUR.match(propre) or len(propre) > 64:
            log.warning("Bloc dll_overrides ignoré (nom %r)", nom)
            return ()
        if propre.lower() not in noms:
            noms.append(propre.lower())
    return tuple(noms)


# Au-delà, un bloc `essential_files` n'a rien d'une sélection : les jeux du
# catalogue en déclarent 3 à 31 (programmes livrés à côté de l'exécutable).
_MAX_FICHIERS_ESSENTIELS = 64


def _fichiers_essentiels_valides(brut: Any) -> tuple[str, ...]:
    """Fichiers dont l'absence empêche le jeu de démarrer, relatifs au dossier des jeux.

    Seulement LUS (« ce fichier est-il là ? ») par `fichiers_essentiels`, mais
    le chemin vient du dehors : la garde commune de `chemins`. Séparateur
    ramené à « / », doublons fusionnés. Tout ou rien : une liste à moitié
    retenue annoncerait « tout est là » sur la foi d'un catalogue abîmé.
    """
    if brut is None:
        return ()
    if not isinstance(brut, list) or len(brut) > _MAX_FICHIERS_ESSENTIELS:
        log.warning("Bloc essential_files ignoré : %r", brut)
        return ()
    chemins: list[str] = []
    for chemin in brut:
        if not isinstance(chemin, str) or not chemin_relatif_sur(chemin):
            log.warning("Bloc essential_files ignoré (chemin %r)", chemin)
            return ()
        propre = chemin.replace("\\", "/")
        if propre not in chemins:
            chemins.append(propre)
    return tuple(chemins)


# Ces fichiers-là, le launcher les RENOMME : un catalogue abîmé ne doit pouvoir
# nommer que des vidéos Bink, jamais une DLL ou une sauvegarde.
_EXTENSIONS_VIDEO = (".bik", ".bk2")


def _videos_de_lancement_valides(brut: Any) -> tuple[str, ...]:
    """Logos joués au démarrage, que « Passer les logos » renomme.

    Même garde que `essential_files`, tout ou rien, plus l'extension.
    """
    chemins = _fichiers_essentiels_valides(brut)
    if not all(c.lower().endswith(_EXTENSIONS_VIDEO) for c in chemins):
        log.warning("Bloc launch_videos ignoré : %r", brut)
        return ()
    return chemins


# Où un jeu range ses sauvegardes. Les racines sont une LISTE FERMÉE : le
# catalogue distant choisit parmi elles, il n'écrit jamais un chemin absolu.
RACINES_SAUVEGARDES = ("documents", "localappdata")


@dataclass(frozen=True, slots=True)
class Sauvegardes:
    """Emplacement des sauvegardes d'un jeu, tel que le déclare le catalogue.

    Au catalogue : le nom du dossier dépend de la LANGUE d'installation
    (« …prisonnier d'Azkaban », « …Reliques de la Mort (TM) – Première Partie »).

    `dossiers` : motifs glob relatifs à la racine (le premier qui existe) ;
    `fichiers` : motif relatif au dossier, un niveau au plus (« Slot*/Save0.usa »
    pour HP2) ; `exclure` : noms écartés (miroirs `Save100.usa` de HP3) ;
    `premier` : numéro du premier emplacement (0 « Save0.usa », 1 « Slot1 »).
    """

    racine: str
    dossiers: tuple[str, ...]
    fichiers: str
    exclure: tuple[str, ...] = ()
    premier: int = 0
    # Les emplacements rangés DANS un seul fichier (« slots » au catalogue) :
    # HP4 garde ses trois parties dans `HPGOF`. Vide : un fichier = une sauvegarde.
    emplacements: str = ""
    # Les fichiers qui vont AVEC chaque sauvegarde (« with » au catalogue),
    # motifs dans le même dossier qu'elle, « {n} » pour son numéro : les états
    # de zone `*_pa.usa` de HP2, `GameSaveInfo{n}` de HP1. Copiés et remis avec
    # elle : un vieux `Save0.usa` à côté d'états de zone récents mélange deux parties.
    compagnons: tuple[str, ...] = ()


# Formats d'emplacements que ce launcher sait lire (`sauvegardes._EMPLACEMENTS`).
# Un format inconnu est ignoré, pas le bloc : un launcher plus ancien que son
# catalogue voit alors le fichier comme une seule sauvegarde, ce qui reste vrai.
FORMATS_EMPLACEMENTS = ("hp4", "hp5")


def _motif_sur(motif: object) -> TypeGuard[str]:
    """Un motif de catalogue ne sert qu'à LIRE des dates de fichier, mais il
    compose un chemin sur le disque de l'utilisateur : mêmes refus que
    `executable` (`chemins.refus_de_chemin`), plus « ** » (un motif récursif
    parcourrait tout Documents à chaque partie)."""
    return isinstance(motif, str) and chemin_relatif_sur(motif) and "**" not in motif


def _tous_les_noms(data: dict[str, Any]) -> tuple[str, ...]:
    """Le nom du jeu dans chaque langue du catalogue, français d'abord, sans doublon."""
    noms = [data.get("name")]
    bloc = data.get("i18n")
    if isinstance(bloc, dict):
        noms += [t.get("name") for t in bloc.values() if isinstance(t, dict)]
    vus: list[str] = []
    for nom in noms:
        if isinstance(nom, str) and nom.strip() and nom.strip() not in vus:
            vus.append(nom.strip())
    return tuple(vus)


def _touche_capture(data: Any) -> str:
    """Nom de touche affiché tel quel (« F12 », « Impr. écran ») : court, sur une ligne."""
    touche = data.get("key") if isinstance(data, dict) else None
    if not isinstance(touche, str) or not 0 < len(touche.strip()) <= 24 \
            or any(ord(c) < 32 or c in "<>&" for c in touche):
        return ""
    return touche.strip()


def _motifs_captures(data: Any) -> tuple[str, ...]:
    """Motifs `screenshots.collect` : tout ou rien, au plus 8, chacun sous un dossier de jeu.

    Un motif sans « / » viserait la RACINE des jeux ; ce qu'il attraperait
    serait DÉPLACÉ, pas seulement lu : un motif douteux n'a pas de seconde chance.
    """
    data = data.get("collect") if isinstance(data, dict) else None
    if not isinstance(data, list) or not data or len(data) > 8:
        return ()
    if not all(_motif_sur(m) and "/" in m.replace("\\", "/").strip("/") for m in data):
        log.warning("Bloc screenshots ignoré : %r", data)
        return ()
    return tuple(m.replace("\\", "/") for m in data)


def _parse_sauvegardes(data: Any) -> Sauvegardes | None:
    """Tout ou rien, comme `language_registry` : un bloc douteux est ignoré en
    entier, et le jeu n'a simplement pas de sauvegardes affichées."""
    if not isinstance(data, dict):
        return None
    racine = data.get("root")
    dossiers = data.get("folders")
    fichiers = data.get("files")
    exclure = data.get("exclude", [])
    premier = data.get("first", 0)
    if racine not in RACINES_SAUVEGARDES:
        return None
    if isinstance(dossiers, str):
        dossiers = [dossiers]
    if (not isinstance(dossiers, list) or not dossiers or len(dossiers) > 8
            or not all(_motif_sur(d) for d in dossiers)):
        log.warning("Bloc saves ignoré (dossiers) : %r", dossiers)
        return None
    if not _motif_sur(fichiers) or fichiers.replace("\\", "/").count("/") > 1:
        log.warning("Bloc saves ignoré (fichiers) : %r", fichiers)
        return None
    if not isinstance(exclure, list) or not all(isinstance(e, str) for e in exclure):
        return None
    if not isinstance(premier, int) or isinstance(premier, bool) or not 0 <= premier <= 9:
        return None
    emplacements = data.get("slots", "")
    if emplacements not in FORMATS_EMPLACEMENTS:
        emplacements = ""
    compagnons = data.get("with", [])
    if (not isinstance(compagnons, list) or len(compagnons) > 8
            or not all(_motif_sur(c) and "/" not in c.replace("\\", "/") for c in compagnons)):
        log.warning("Bloc saves ignoré (with) : %r", compagnons)
        return None
    return Sauvegardes(racine=racine,
                       dossiers=tuple(d.replace("\\", "/") for d in dossiers),
                       fichiers=fichiers.replace("\\", "/"),
                       exclure=tuple(exclure), premier=premier,
                       emplacements=emplacements, compagnons=tuple(compagnons))


# Pour tout ce qui finit dans un NOM DE FICHIER (identifiant, version) :
# « ../../../evil » écrirait hors du dossier.
# `\Z` et non `$` : `$` accepte un saut de ligne final (« 1\n » passait).
_JETON_SUR = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\Z")


@dataclass(frozen=True, slots=True)
class Trailer:
    """Bande-annonce d'un jeu, hébergée HORS de l'exécutable (règle 90)."""

    game_id: str
    version: str
    url: str
    size_mb: int = 0
    sha256: str | None = None
    # Où commence l'image (`debut_s` du catalogue) : la bande-annonce de HP6 ouvre
    # sur 4,3 s de noir, la fiche semblait ne rien lancer (Ludo, 2026-11-02).
    debut_ms: int = 0

    @property
    def filename(self) -> str:
        """Nom du fichier LOCAL, qui porte la VERSION (règle 91) : l'asset
        ne la porte pas, et l'ancienne vidéo rejouerait pour toujours."""
        return f"{self.game_id}_video_v{self.version}.mp4"


_DEBUT_MAX_S = 30.0


def _debut_ms(game_id: object, valeur: object) -> int:
    """`debut_s` en millisecondes ; absent, négatif ou au-delà de 30 s : 0 (le début)."""
    if valeur is None:
        return 0
    if isinstance(valeur, bool) or not isinstance(valeur, (int, float)) or not 0 <= valeur <= _DEBUT_MAX_S:
        log.warning("Bande-annonce %s : debut_s ignoré (%r)", game_id, valeur)
        return 0
    return round(valeur * 1000)


def _parse_trailers(raw: Any) -> tuple[Trailer, ...]:
    """Lit le bloc `trailers` du catalogue. Une entrée douteuse est IGNORÉE.

    Jamais d'exception : une bande-annonce est un ornement, et un catalogue
    trafiqué ne doit pas priver quelqu'un de sa bibliothèque de jeux.
    """
    if not isinstance(raw, dict):
        return ()
    trailers = []
    for game_id, entree in raw.items():
        if not isinstance(entree, dict):
            log.warning("Bande-annonce ignorée (%s) : entrée de type %s",
                        game_id, type(entree).__name__)
            continue
        version = entree.get("version")
        url = _https_ou_rien(entree.get("url"))
        # Une bande-annonce est UN fichier : une liste de parts n'a pas de sens ici.
        if not isinstance(version, str) or not isinstance(url, str):

            log.warning("Bande-annonce ignorée (%s) : version ou url absente/non-https", game_id)
            continue
        if not _JETON_SUR.match(str(game_id)) or not _JETON_SUR.match(version):
            log.warning("Bande-annonce refusée (%s v%s) : identifiant ou version "
                        "impropre à un nom de fichier", game_id, version)
            continue
        taille = entree.get("size_mb", 0)
        trailers.append(Trailer(
            game_id=str(game_id),
            version=version,
            url=url,
            size_mb=taille if isinstance(taille, int) and taille >= 0 else 0,
            sha256=_sha256_valide(entree.get("sha256")),
            debut_ms=_debut_ms(game_id, entree.get("debut_s")),
        ))
    return tuple(trailers)


@dataclass(frozen=True, slots=True)
class Contributor:
    """Quelqu'un à remercier dans l'À propos.

    Au catalogue : remercier ne doit pas attendre une release. `role`
    traduisible (`i18n`) ; `url` facultative, validée https comme `warning_url`.
    """
    name: str
    role: str = ""
    url: str = ""


def _parse_contributors(raw: Any) -> tuple[Contributor, ...]:

    """Bloc `contributors` du catalogue. Tolérant : une entrée fautive est sautée."""
    if not isinstance(raw, list):
        if raw is not None:
            log.warning("'contributors' de type %s, ignoré", type(raw).__name__)
        return ()
    sortie: list[Contributor] = []
    for entree in raw:
        if not isinstance(entree, dict):
            log.warning("Contributeur ignoré (type %s)", type(entree).__name__)
            continue
        nom = _loc(entree, "name", "")
        if not isinstance(nom, str) or not nom.strip():
            log.warning("Contributeur sans nom, ignoré")
            continue
        role = _loc(entree, "role", "")
        sortie.append(Contributor(
            name=nom.strip(),
            role=role.strip() if isinstance(role, str) else "",
            url=_url_aide_valide(entree.get("url", "")),
        ))
    return tuple(sortie)


# Les tables d'import (1.6) ne viennent que de ces hôtes : le catalogue est distant, la table dit quoi poser.
HOTES_TABLES = frozenset({"raw.githubusercontent.com"})


@dataclass(frozen=True, slots=True)
class ImportJeu:
    """Bloc `import` d'un jeu (1.6, atelier `notes/doc/import/DISTRIBUTION_PAQUETS.md` § 2).

    Lu par la 1.6 seule. Une version par paquets a aussi son entrée dans `versions`, sans archive, pour ses nouveautés ;
    elle n'est jamais `recommended_version`, que la 1.5.x proposerait sans archive. La table, un fichier par version jamais réécrit, est épinglée par son
    SHA-256 ; ses paquets portent leurs adresses complètes."""
    version: str          # numéro Accio du jeu importé
    cible: str            # identifiant de l'archive de référence dans la table
    code: str             # nom de code du jeu dans le dépôt de fichiers (compteur)
    table: str            # adresse HTTPS de la table
    table_sha256: str


def _parse_import(raw: Any) -> ImportJeu | None:
    """None si le bloc manque ou si un champ est faux : sans table sûre, pas d'import."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        log.warning("'import' de type %s, ignoré", type(raw).__name__)
        return None
    jetons = [raw.get(c) for c in ("version", "cible", "code")]
    table, sha = raw.get("table"), _sha256_valide(raw.get("table_sha256"))
    hote = table.removeprefix("https://").split("/", 1)[0] if isinstance(table, str) else ""
    if (not all(isinstance(j, str) and _JETON_SUR.match(j) for j in jetons) or sha is None
            or not isinstance(table, str) or not table.startswith("https://") or hote not in HOTES_TABLES):
        log.warning("Bloc 'import' invalide, ignoré")
        return None
    version, cible, code = (str(j) for j in jetons)
    return ImportJeu(version=version, cible=cible, code=code, table=table, table_sha256=sha)
