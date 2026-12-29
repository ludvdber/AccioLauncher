"""Étapes post-extraction : fichiers de config, rangement, déblocage NTFS."""

import logging
import shutil
import stat
import sys
from pathlib import Path

from src.core.config import get_documents_dir

log = logging.getLogger(__name__)

# Extensions interdites en destination d'un config_file : aucun fichier de
# configuration légitime n'en a besoin, et elles ouvrent toutes une voie
# d'exécution (raccourci, script, DLL chargée par un jeu…).
_FORBIDDEN_DEST_SUFFIXES = frozenset({
    ".exe", ".com", ".scr", ".pif", ".msi", ".bat", ".cmd",
    ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh",
    ".lnk", ".url", ".dll", ".reg", ".hta",
})


def allowed_config_roots() -> list[Path]:
    """Dossiers dans lesquels un `config_file` du catalogue peut écrire.

    Plus ÉTROIT que le home : le dossier de démarrage de Windows y est, et une entrée
    de catalogue empoisonnée y déposerait un fichier exécuté à chaque session. Les
    jeux écrivent dans `~/Documents/<jeu>/` ; « Saved Games » est l'autre emplacement
    standard. Sous Linux, ceux du PRÉFIXE Wine, jamais le dossier personnel.
    """
    return [get_documents_dir(), _profil_windows() / "Saved Games"]


def _profil_windows() -> Path:
    """Le dossier personnel tel que le JEU le voit : `~` sous Windows, le
    profil du préfixe Wine ailleurs."""
    if sys.platform == "win32":
        return Path.home()
    from src.core import compat
    return compat.profil()


def config_dest_error(dest: Path, roots: list[Path]) -> str | None:
    """Raison du refus d'une destination de config, ou None si elle est valide.

    Fonction pure (testable sans disque ni catalogue).
    """
    if dest.suffix.lower() in _FORBIDDEN_DEST_SUFFIXES:
        return f"extension exécutable refusée ({dest.suffix})"
    try:
        resolved = dest.resolve()
    except OSError as exc:
        return f"chemin invalide ({exc})"
    for root in roots:
        try:
            resolved.relative_to(root.resolve())
            return None
        except (ValueError, OSError):
            continue
    return "hors des dossiers autorisés (Documents, Saved Games)"


def ranger_dans_sous_dossier(dossier_jeu: Path, nom: str) -> int:
    """Déplace le contenu de `dossier_jeu` dans `dossier_jeu/nom`. Rend le compte.

    HP7 parties 1 et 2 ne démarrent QUE si leurs fichiers vivent dans un sous-dossier
    `pc` sous la clé `Install Dir` du registre : à plat, sortie en 0,5 s avec le code
    0, sans un mot. Le NOM compte : `zz` échoue aussi. L'import pose les fichiers à
    plat ; les ranger est un renommage, instantané.

    Idempotent : rejoué, il ne redescend que ce qui est à plat, en écrasant l'ancien.
    """
    if not nom or not dossier_jeu.is_dir():
        return 0
    cible = dossier_jeu / nom
    cible.mkdir(parents=True, exist_ok=True)
    deplaces = 0
    for entree in list(dossier_jeu.iterdir()):
        if entree == cible:
            continue
        destination = cible / entree.name
        try:
            if destination.exists():
                # Un fichier reposé à plat par-dessus un jeu déjà rangé : sans
                # effacer l'ancien, le déplacement échouerait et on le garderait.
                if destination.is_dir():
                    shutil.rmtree(destination)
                else:
                    destination.unlink()
            entree.replace(destination)
            deplaces += 1
        except OSError as exc:
            log.warning("Impossible de ranger %s dans %s/ : %s",
                        entree.name, nom, exc)
    if deplaces:
        log.info("%d élément(s) rangé(s) dans %s/", deplaces, nom)
    return deplaces


def _rendre_remplacable(chemin: Path) -> None:
    """Retire la lecture seule d'un fichier qu'on s'apprête à remplacer.

    Le `User.ini` de HP2 est livré en LECTURE SEULE, et `copy2` recopie cet attribut
    dans Documents : la copie suivante levait `PermissionError`.
    """
    try:
        chemin.chmod(chemin.stat().st_mode | stat.S_IWRITE)
    except FileNotFoundError:
        pass


def destination_config(dest_tilde: str) -> Path:
    """Chemin réel d'une destination `config_files` (« ~/Documents/… »), pour
    l'installation comme pour le lancement
    (`pre_launch.restaurer_configs_manquantes`)."""
    # Le PRÉFIXE seul : enchaîner deux `replace` réécrivait aussi le « ~ » d'un
    # nom court 8.3 (« LUDOVI~1 ») que le premier venait d'insérer.
    if dest_tilde.startswith("~/Documents"):
        return Path(str(get_documents_dir()) + dest_tilde.removeprefix("~/Documents"))
    if dest_tilde.startswith("~"):
        return Path(str(_profil_windows()) + dest_tilde.removeprefix("~"))
    return Path(dest_tilde)


def apply_config_files(
    destination: Path, game_dir: str | None,
    config_files: list[tuple[str, str]], *, garder_existants: bool = False,
) -> None:
    """Copie les fichiers de configuration vers Documents (avec backup .bak).

    `garder_existants` (l'installation) : une config déjà là est celle du joueur, elle
    reste. Ce que le jeu exige est reposé au lancement (`ini_patches`) ; « Remettre
    la configuration d'origine » (`reparation_config`) écrase toujours.
    """
    if not config_files:
        return

    for source_rel, dest_tilde in config_files:
        try:
            base = destination / game_dir if game_dir else destination
            src = (base / source_rel).resolve()
            if not src.is_relative_to(destination.resolve()):
                log.warning("Config source hors du dossier d'installation : %s", source_rel)
                continue
            if not src.exists():
                log.warning("Fichier de config source introuvable : %s", src)
                continue

            dest = destination_config(dest_tilde)
            reason = config_dest_error(dest, allowed_config_roots())
            if reason is not None:
                log.warning("Config destination refusée (%s) : %s", reason, dest_tilde)
                continue
            if garder_existants and dest.is_file():
                log.info("Config du joueur gardée : %s", dest)
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)

            if dest.exists():
                bak = dest.with_suffix(dest.suffix + ".bak")
                _rendre_remplacable(bak)
                shutil.copy2(dest, bak)
                log.info("Backup de la config existante : %s → %s", dest, bak)

            _rendre_remplacable(dest)
            shutil.copy2(src, dest)
            log.info("Config copiée : %s → %s", src, dest)
        except OSError as exc:
            log.warning("Impossible de copier le fichier de config %s : %s", source_rel, exc)
