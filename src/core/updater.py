"""Vérification des mises à jour du catalogue et du launcher en arrière-plan."""

import hashlib
import json
import logging
import platform
import re
import sys
from collections.abc import Iterable, Iterator
from typing import Any

from PyQt6.QtCore import QObject, QThread, pyqtSignal

from src.core import classement, liens, reseau
from src.core.config import APP_VERSION, LOCAL_CATALOG_PATH
from src.core.ecriture_atomique import ecrire_octets_atomique
from src.core.game_data import Catalog, GameData, _parse_catalog
from src.core.version_utils import compare_versions

log = logging.getLogger(__name__)

# httpx est importé paresseusement dans les méthodes du thread (~70 ms d'import
# évités au démarrage — partagé avec le Downloader, le premier des deux paie).
_TIMEOUT_KW = {"connect": 5.0, "read": 5.0, "write": 5.0, "pool": 5.0}
_LAUNCHER_API = "https://api.github.com/repos/ludvdber/AccioLauncher/releases/latest"
_LOCAL_CATALOG_PATH = LOCAL_CATALOG_PATH


_SHA256_PREFIX = "sha256:"

# Plafond du catalogue distant et des tables d'import : une réponse aberrante ne
# doit pas saturer la mémoire puis le disque.
_CATALOG_MAX_BYTES = 4 * 1024 * 1024
# Les réponses de l'API GitHub : 175 Ko pour les cent releases des paquets.
_API_MAX_BYTES = 4 * 1024 * 1024
# 130 Ko à la 1.6.3, une entrée de plus par version.
_NOUVEAUTES_MAX_BYTES = 2 * 1024 * 1024
# Le tag d'une release finit dans une adresse.
_TAG_SUR = re.compile(r"v?\d[A-Za-z0-9.-]*")


def _assets_publies(releases: list[dict[str, Any]]) -> Iterator[tuple[str, dict[str, Any]]]:
    """Parcourt les assets exploitables des releases : (url, asset).

    Une release nulle ou un asset non-objet (portail captif, proxy, page
    d'erreur) lèverait `AttributeError`, hors du tuple `except` de certains
    appelants : rapport de plantage pour une réponse HTTP inattendue. L'URL est
    exigée non vide ET de type `str`.
    """
    for rel in releases:
        if not isinstance(rel, dict):
            continue
        for asset in rel.get("assets", []) or []:
            if not isinstance(asset, dict):
                continue
            url = asset.get("browser_download_url", "")
            if url and isinstance(url, str):
                yield url, asset


def extract_asset_digests(releases: list[dict[str, Any]]) -> dict[str, str]:
    """URL d'asset → empreinte SHA-256 (hex), depuis les releases GitHub.

    GitHub publie lui-même l'empreinte de chaque asset (champ `digest`, format
    « sha256:<hex> ») : rien à recopier à la main, aucune requête de plus. Une
    entrée non conforme est ignorée : pas de vérification, jamais un échec.
    """
    digests: dict[str, str] = {}
    for url, asset in _assets_publies(releases):
        raw = asset.get("digest") or ""
        if not isinstance(raw, str) or not raw.startswith(_SHA256_PREFIX):
            continue
        hexa = raw[len(_SHA256_PREFIX):].strip().lower()
        if len(hexa) == 64 and all(c in "0123456789abcdef" for c in hexa):
            digests[url] = hexa
    return digests


# Un paquet de base par import, un correctif par import et par mise à jour. Les langues et les paquets de différences,
# plusieurs par import, gonfleraient le nombre. Les noms d'`import_paquets`, recopiés : l'importer ici chargerait le
# lecteur Rust au démarrage (`test_remise` tient les deux d'accord).
_PAQUETS_COMPTES = ("noyau", "complement", "correctif")


def compter_les_paquets(releases: list[dict[str, Any]], codes: dict[str, str]) -> dict[str, int]:
    """Téléchargements des paquets d'import par jeu, d'après le nom de code qui ouvre celui de chaque asset
    (`dolomie-noyau-1.11.7z`) : toutes les versions publiées comptent, pas seulement celle que la table cite. Pure."""
    totaux: dict[str, int] = {}
    for url, asset in _assets_publies(releases):
        code, _, suite = url.rsplit("/", 1)[-1].partition("-")
        n = asset.get("download_count", 0)
        if suite.split("-", 1)[0] not in _PAQUETS_COMPTES or not isinstance(n, int) or isinstance(n, bool) or n <= 0:
            continue
        for jeu, attendu in codes.items():
            if code == attendu:
                totaux[jeu] = totaux.get(jeu, 0) + n
    return totaux


def compteur_par_jeu(games: Iterable[GameData], paquets: dict[str, int]) -> dict[str, int]:
    """Le nombre relevé avant le retrait des archives, plus les téléchargements des paquets d'import. Pure."""
    totaux = {g.id: g.telechargements_archives + paquets.get(g.id, 0) for g in games}
    return {jeu: n for jeu, n in totaux.items() if n}


# Architectures qu'un nom d'AppImage peut porter, ramenées à la forme de
# `platform.machine()` (« amd64 » et « x86_64 » désignent la même chose).
_ARCHITECTURES = {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "aarch64",
                  "arm64": "aarch64", "armhf": "armv7l", "i686": "i686", "i386": "i686"}


def asset_de_la_plateforme(assets: Iterable[dict[str, Any]], plateforme: str | None = None,
                           machine: str | None = None) -> dict[str, Any] | None:
    """L'asset de mise à jour qui convient à CETTE plateforme, ou None. Pure.

    Windows : le premier `.exe` en https. Linux : l'AppImage de SON architecture,
    à défaut une AppImage qui n'en nomme aucune, jamais celle d'une AUTRE (un
    programme qui ne démarre pas remplacerait le bon). None → page de release.
    """
    plateforme = plateforme or sys.platform
    valides = []
    for asset in assets or []:
        if not isinstance(asset, dict):
            continue
        url = asset.get("browser_download_url", "")
        nom = asset.get("name", "")
        if isinstance(url, str) and isinstance(nom, str) and url.startswith("https://"):
            valides.append((nom.lower(), asset))
    if plateforme == "win32":
        return next((a for nom, a in valides if nom.endswith(".exe")), None)
    machine = (machine or platform.machine()).lower()
    machine = _ARCHITECTURES.get(machine, machine)
    generiques = []
    for nom, asset in valides:
        if not nom.endswith(".appimage"):
            continue
        archis = {v for k, v in _ARCHITECTURES.items()
                  if re.search(rf"(?<![a-z0-9]){k}(?![a-z0-9])", nom)}
        if machine in archis:
            return asset
        if not archis:
            generiques.append(asset)
    return generiques[0] if generiques else None


def _lire_borne(resp: Any, maximum: int, quoi: str) -> bytes:
    """Le corps d'une réponse en streaming, `ValueError` au-delà de `maximum` octets : `client.get()`
    chargerait en mémoire tout ce que le serveur envoie."""
    morceaux: list[bytes] = []
    recus = 0
    for bloc in resp.iter_bytes(64 * 1024):
        recus += len(bloc)
        if recus > maximum:
            raise ValueError(f"{quoi} trop volumineux (> {maximum} octets), ignoré")
        morceaux.append(bloc)
    return b"".join(morceaux)


class UpdateChecker(QThread):
    """Vérifie les mises à jour du catalogue et du launcher en arrière-plan."""

    catalog_updated = pyqtSignal(object)        # Catalog
    # (version, url_release, url_asset_exe, sha256 hex, texte du nouveautes.json de cette version)
    launcher_update = pyqtSignal(str, str, str, str, str)
    update_counts = pyqtSignal(int)             # nombre de jeux avec mise à jour dispo
    tables_recues = pyqtSignal()                # des tables d'import neuves : mises à jour et imports à relire
    download_counts = pyqtSignal(object)        # dict game_id → téléchargements GitHub cumulés
    network_status = pyqtSignal(bool)           # False = aucun serveur joignable (hors ligne)

    def __init__(self, catalog_url: str, current_catalog_version: str,
                 installed_versions: dict[str, str],
                 parent: QObject | None = None, force: bool = False) -> None:

        super().__init__(parent)
        self._catalog_url = catalog_url
        self._current_version = current_catalog_version
        # « Vérifier » des Paramètres : la MÊME version se recharge aussi. Jamais
        # une plus ancienne : le dépôt des jeux peut retarder sur l'embarqué.
        self._force = force
        self._installed_versions = dict(installed_versions)  # snapshot thread-safe
        # `_contact` passe à True dès qu'un serveur RÉPOND, même par une erreur
        # HTTP (403, 404). Seules les erreurs de transport (DNS, connexion refusée,
        # timeout) comptent comme « injoignable ».
        self._contact = False
        self._transport_errors = 0
        # Le catalogue distant s'il n'est pas plus ancien que le local : ses tables d'import d'abord.
        self._catalogue_lu: Catalog | None = None

    def run(self) -> None:
        """Les étapes réseau l'une après l'autre, interruptibles entre chacune.

        httpx ne sait pas annuler une requête en cours : tester le drapeau entre
        les étapes borne l'attente d'une fermeture à une seule requête.
        """
        self._contact = False
        self._transport_errors = 0
        self._check_catalog()
        if self.isInterruptionRequested():
            log.info("Vérification des mises à jour interrompue (après catalogue)")
            return
        self._check_tables()
        if self.isInterruptionRequested():
            log.info("Vérification des mises à jour interrompue (après tables d'import)")
            return
        self._check_launcher()
        if self.isInterruptionRequested():
            log.info("Vérification des mises à jour interrompue (après launcher)")
            return
        self._check_download_counts()
        if self.isInterruptionRequested():
            log.info("Vérification des mises à jour interrompue (après compteurs)")
            return
        self._check_classement()
        self.network_status.emit(self.is_online)

    @property
    def is_online(self) -> bool:
        """False seulement si AUCUN serveur n'a répondu ET qu'au moins une
        tentative a échoué au transport.

        Sans tentative, ou avec une seule réponse, même une erreur HTTP, on est en
        ligne : un faux « hors ligne » est le seul échec inacceptable ici.
        """
        return self._contact or self._transport_errors == 0

    def _note_transport_error(self, exc: Exception) -> None:
        """Distingue « serveur injoignable » de « serveur qui répond mal »."""
        import httpx  # import différé (thread) — voir en-tête de module

        if isinstance(exc, httpx.TransportError):
            self._transport_errors += 1

    def _lire_api(self, client: Any, url: str, quoi: str) -> Any:
        """La réponse JSON de l'API GitHub, bornée ; None si le quota est atteint (403)."""
        with client.stream("GET", url) as resp:
            self._contact = True
            if resp.status_code == 403:
                log.warning("GitHub API rate limit atteint (%s)", quoi)
                return None
            resp.raise_for_status()
            return json.loads(_lire_borne(resp, _API_MAX_BYTES, quoi))

    def _check_download_counts(self) -> None:
        """Les téléchargements des paquets d'import, ajoutés aux nombres relevés du catalogue. Le dépôt ne répond pas :
        rien n'est émis, la fiche garde ce qu'elle montre."""
        import httpx  # import différé (thread) — voir en-tête de module

        from src.core.game_data import load_catalog

        games = (self._catalogue_lu or load_catalog()).games
        codes = {g.id: g.import_.code for g in games if g.import_ is not None}
        if not codes:
            return
        try:
            with reseau.client(httpx.Timeout(**_TIMEOUT_KW)) as client:
                releases = self._lire_api(client, liens.RELEASES_PAQUETS_API, "compteurs ⬇")
            if not isinstance(releases, list):
                return
            totals = compteur_par_jeu(games, compter_les_paquets(releases, codes))
            if totals:
                log.info("Compteurs de téléchargement : %s", totals)
                self.download_counts.emit(totals)
        except (httpx.HTTPError, json.JSONDecodeError, ValueError,
                AttributeError, TypeError, RecursionError) as exc:
            self._note_transport_error(exc)
            log.warning("Impossible de récupérer les compteurs de téléchargement : %s", exc)

    def _check_tables(self) -> None:
        """Les tables d'import (1.6) que le catalogue épingle et que le launcher n'a pas encore : téléchargées,
        gardées sous leur SHA-256 si elles sont bien celles du catalogue. La préparation d'un import ne lit que
        ce cache ou la table embarquée (`import_preparation.chemin_table`) : jamais le réseau."""
        import httpx  # import différé (thread) — voir en-tête de module

        from src.core.game_data import load_catalog
        from src.core.import_preparation import chemin_table, chemin_en_cache

        catalogue = self._catalogue_lu or load_catalog()
        manquantes = [g.import_ for g in catalogue.games if g.import_ is not None and chemin_table(g) is None]
        if not manquantes:
            return
        gardees = 0
        try:
            with reseau.client(httpx.Timeout(**_TIMEOUT_KW)) as client:
                for imp in manquantes:
                    with client.stream("GET", imp.table) as resp:
                        self._contact = True
                        resp.raise_for_status()
                        brut = _lire_borne(resp, _CATALOG_MAX_BYTES, "table d'import")
                    if hashlib.sha256(brut).hexdigest() != imp.table_sha256:
                        log.warning("Table d'import %s : empreinte différente du catalogue, ignorée", imp.table)
                        continue
                    destination = chemin_en_cache(imp.table_sha256)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    ecrire_octets_atomique(destination, brut, jetable=True)
                    gardees += 1
                    log.info("Table d'import gardée : %s", imp.table)
        except (httpx.HTTPError, OSError, ValueError) as exc:
            self._note_transport_error(exc)
            log.warning("Tables d'import non récupérées : %s", exc)
        if gardees:
            self.tables_recues.emit()

    def _check_catalog(self) -> None:
        """Télécharge et valide le catalogue distant."""
        import httpx  # import différé (thread) — voir en-tête de module

        if not self._catalog_url or not self._catalog_url.startswith("https://"):
            return
        try:
            with reseau.client(httpx.Timeout(**_TIMEOUT_KW)) as client:
                # En streaming, avec un plafond : `client.get()` charge en mémoire
                # tout ce que le serveur envoie.
                with client.stream("GET", self._catalog_url) as resp:
                    self._contact = True
                    resp.raise_for_status()
                    brut = _lire_borne(resp, _CATALOG_MAX_BYTES, "catalogue distant")
            raw = json.loads(brut.decode("utf-8"))

            catalog = _parse_catalog(raw)
            if not catalog.games:
                log.warning("Catalogue distant vide, ignoré")
                return
            if compare_versions(catalog.catalog_version, self._current_version) >= 0:
                self._catalogue_lu = catalog

            ecart = compare_versions(catalog.catalog_version, self._current_version)
            if ecart > 0 or (self._force and ecart == 0):
                # Sauvegarder localement
                try:
                    _LOCAL_CATALOG_PATH.parent.mkdir(parents=True, exist_ok=True)
                    # Atomique : une coupure en pleine écriture laisserait un cache
                    # tronqué. Les octets reçus tels quels : `json.dumps(raw, indent=2)`
                    # coûte la profondeur AU CARRÉ (14 Go sur un JSON imbriqué 100 000
                    # fois).
                    ecrire_octets_atomique(_LOCAL_CATALOG_PATH, brut, jetable=True)
                except OSError as exc:
                    log.warning("Impossible de sauvegarder le catalogue local : %s", exc)

                log.info("Catalogue mis à jour : v%s → v%s",
                         self._current_version, catalog.catalog_version)
                self.catalog_updated.emit(catalog)

                # Compter les mises à jour disponibles
                # Même règle que `GameManager.has_update` : une seule fonction pour les deux.
                from src.core.import_preparation import mise_a_jour_proposee
                count = sum(mise_a_jour_proposee(game, posee) for game in catalog.games
                            if (posee := self._installed_versions.get(game.id)) is not None)
                if count > 0:
                    self.update_counts.emit(count)
            else:
                log.info("Catalogue à jour (v%s)", self._current_version)

        except (httpx.HTTPError, json.JSONDecodeError, ValueError, KeyError,
                AttributeError, TypeError, RecursionError) as exc:
            self._note_transport_error(exc)
            log.warning("Impossible de vérifier le catalogue distant : %s", exc)

    def _check_classement(self) -> None:
        """Le classement Accio publié à côté du catalogue (`classement.py`), gardé en cache pour le Carnet.
        Pas encore publié (404) : rien à dire."""
        import httpx  # import différé (thread) — voir en-tête de module

        try:
            with reseau.client(httpx.Timeout(**_TIMEOUT_KW)) as client:
                with client.stream("GET", liens.CLASSEMENT_URL) as resp:
                    self._contact = True
                    if resp.status_code == 404:
                        return
                    resp.raise_for_status()
                    brut = _lire_borne(resp, classement.OCTETS_MAX, "classement distant")
            classement.garder(brut)
        except (httpx.HTTPError, ValueError) as exc:
            self._note_transport_error(exc)
            log.warning("Impossible de récupérer le classement : %s", exc)

    def _nouveautes(self, tag: str) -> str:
        """Le `nouveautes.json` de la version proposée ; vide s'il manque : la question se pose sans lui."""
        import httpx  # import différé (thread) — voir en-tête de module

        if not _TAG_SUR.fullmatch(tag):
            return ""
        try:
            with reseau.client(httpx.Timeout(**_TIMEOUT_KW)) as client:
                with client.stream("GET", liens.NOUVEAUTES_URL.format(tag)) as resp:
                    resp.raise_for_status()
                    return _lire_borne(resp, _NOUVEAUTES_MAX_BYTES, "nouveautés de la version").decode("utf-8")
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("Nouveautés de la version %s non lues : %s", tag, exc)
            return ""

    def _check_launcher(self) -> None:
        """Vérifie si une nouvelle version du launcher est disponible."""
        import httpx  # import différé (thread) — voir en-tête de module

        try:
            with reseau.client(httpx.Timeout(**_TIMEOUT_KW)) as client:
                data = self._lire_api(client, _LAUNCHER_API, "version du launcher")

            if data is None:
                return
            # Une page d'erreur ou un proxy peut rendre une liste.
            if not isinstance(data, dict):
                log.warning("Réponse de release inattendue (%s), ignorée",
                            type(data).__name__)
                return

            tag = data.get("tag_name", "")
            if not tag or not isinstance(tag, str):
                return

            if compare_versions(tag, APP_VERSION) > 0:
                html_url = data.get("html_url", liens.DERNIERE_VERSION_URL)
                if not isinstance(html_url, str) or not html_url.startswith("https://github.com/"):
                    log.warning("URL de release suspecte ignorée : %s", html_url)
                    html_url = liens.DERNIERE_VERSION_URL
                # Asset de SA plateforme pour l'auto-update — l'exe sous Windows,
                # l'AppImage sous Linux (vide si introuvable → page de release).
                asset_url = ""
                asset_sha256 = ""
                asset = asset_de_la_plateforme(data.get("assets", []))
                if asset is not None:
                    asset_url = asset["browser_download_url"]
                    # L'empreinte publiée par GitHub : sans elle, l'exe installé
                    # n'est pas vérifié.
                    asset_sha256 = extract_asset_digests([data]).get(asset_url, "")
                log.info("Nouvelle version du launcher disponible : %s (actuelle: %s)", tag, APP_VERSION)
                if asset_url and not asset_sha256:
                    log.warning("Aucune empreinte publiée pour %s — mise à jour non vérifiée", asset_url)
                self.launcher_update.emit(tag.lstrip("v"), html_url, asset_url,
                                          asset_sha256, self._nouveautes(tag))
            else:
                log.info("Launcher à jour (v%s)", APP_VERSION)

        except (httpx.HTTPError, json.JSONDecodeError, ValueError,
                AttributeError, TypeError, RecursionError) as exc:
            self._note_transport_error(exc)
            log.warning("Impossible de vérifier la version du launcher : %s", exc)
