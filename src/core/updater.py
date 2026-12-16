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
from src.core.version_utils import compare_versions, update_disponible

log = logging.getLogger(__name__)

# httpx est importé paresseusement dans les méthodes du thread (~70 ms d'import
# évités au démarrage — partagé avec le Downloader, le premier des deux paie).
_TIMEOUT_KW = {"connect": 5.0, "read": 5.0, "write": 5.0, "pool": 5.0}
_LAUNCHER_API = "https://api.github.com/repos/ludvdber/AccioLauncher/releases/latest"
_GAMES_RELEASES_API = liens.RELEASES_JEUX_API
_LOCAL_CATALOG_PATH = LOCAL_CATALOG_PATH


_SHA256_PREFIX = "sha256:"

# Plafond du catalogue distant. Le catalogue embarqué pèse ~30 Ko ; cette borne
# laisse vingt fois plus de jeux et de langues, tout en empêchant une réponse
# aberrante de saturer la mémoire puis le disque.
_CATALOG_MAX_BYTES = 4 * 1024 * 1024


def _assets_publies(releases: list[dict[str, Any]]) -> Iterator[tuple[str, dict[str, Any]]]:
    """Parcourt les assets exploitables des releases : (url, asset).

    Les trois extracteurs qui suivent (empreintes, tailles, compteurs) lisaient
    la MÊME réponse GitHub avec le MÊME préambule recopié trois fois. Le
    troisième portait même le commentaire « mêmes gardes que ci-dessus » : le
    dédoublement était connu, documenté, et laissé en place — c'est-à-dire une
    règle de sécurité tenue par la vigilance de qui relit.

    Ces gardes ne sont pas décoratives. Sans elles, une release nulle ou un
    asset non-objet levait `AttributeError`, qui n'est PAS dans le tuple
    `except` de l'appelant : l'exception sortait de `QThread.run()` et
    l'utilisateur recevait un rapport de plantage pour une réponse HTTP
    inattendue — portail captif, proxy, page d'erreur.

    L'URL est exigée non vide ET de type `str` : c'est la plus stricte des trois
    variantes d'origine, et elle évite d'indexer un dictionnaire sur un nombre
    le jour où l'API renverrait autre chose.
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


# Balisage inline rabattu par `_sans_balisage` : un lien garde son
# libellé et perd son URL, une balise HTML disparaît. Le gras et les
# accents de code sont retirés par simple remplacement — une expression
# régulière pour `**gras**` mangerait les `*` d'une liste mal fermée.
_LIEN_MD = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_BALISE_HTML = re.compile(r"<[^>]+>")


def extract_release_notes(data: dict[str, Any], max_lignes: int = 12) -> str:
    """Les notes de release, mises au propre pour une boîte de dialogue.

    GitHub renvoie déjà le corps de la release dans la MÊME réponse que le
    numéro de version et l'empreinte de l'asset : on ne fait pas une requête
    de plus, on cesse simplement de jeter ce qu'on a demandé.

    Le texte est du Markdown écrit à la main et **il est DISTANT** : il ne
    peut pas voyager tel quel vers l'écran. On en garde les lignes de contenu,
    on rabote le balisage, on coupe à `max_lignes` — une boîte plus haute que
    la fenêtre n'a plus de bouton à cliquer —, et l'appelant l'affiche en
    texte BRUT (`PlainText`), jamais en RichText.

    **Un trait horizontal (`---`) TERMINE les notes.** Nos notes de release
    portent, après le changelog, tout ce qui sert à les lire sur GitHub :
    comment télécharger, l'empreinte SHA-256, la commande d'attestation, la
    licence. Rien de tout ça n'a sa place dans la boîte — elle explique déjà
    elle-même comment la mise à jour s'installe, et ces lignes mangeaient la
    moitié des douze disponibles (constaté en rejouant le vrai modèle de
    `.github/release-notes.md`). Le trait est le séparateur que Markdown
    prévoit exactement pour ça, il se voit dans l'éditeur de GitHub, et il ne
    demande à personne de retenir une règle.

    Le balisage restant est rabattu plutôt que montré : les blocs de code
    disparaissent (l'empreinte SHA-256 ne dit rien à qui veut savoir ce qui
    change), le gras et les accents de code perdent leurs signes, un lien
    garde son libellé et perd son URL, et une ligne de HTML est écartée.
    """
    corps = data.get("body", "")
    if not isinstance(corps, str) or not corps.strip():
        return ""
    lignes: list[str] = []
    dans_bloc_code = False
    dans_commentaire = False
    for brute in corps.replace("\r\n", "\n").split("\n"):
        ligne = brute.strip()
        # Commentaire HTML, y compris sur PLUSIEURS lignes. Ne sauter que la
        # ligne qui commence par `<!--` laissait passer les suivantes : le
        # commentaire qui explique le modèle de release s'affichait dans la
        # boîte de mise à jour, amputé de sa première ligne (constaté en
        # rejouant le vrai `.github/release-notes.md`). Lu AVANT les blocs de
        # code : un « ``` » dans un commentaire ouvrait un bloc jamais refermé,
        # qui avalait toutes les notes suivantes (audit du 2026-11-16).
        if dans_commentaire:
            dans_commentaire = "-->" not in ligne
            continue
        if ligne.startswith("```"):
            dans_bloc_code = not dans_bloc_code
            continue
        if dans_bloc_code or not ligne:
            continue
        if ligne.startswith("<!--"):
            dans_commentaire = "-->" not in ligne
            continue
        # Trait horizontal : fin des notes, pas une ligne à sauter. « === »
        # n'en est pas un en Markdown : il souligne le titre qui le précède
        # (et coupait toutes les notes sous ce titre).
        if len(ligne) >= 3 and set(ligne) <= {"-", "*", "_"}:
            break
        if set(ligne) <= {"-", "=", "*", "_"}:
            continue                      # « -- », trop court ; « === », soulignement
        ligne = ligne.lstrip("#").strip()
        if ligne.startswith(("- ", "* ", "+ ")):
            ligne = "• " + ligne[2:].strip()
        ligne = _sans_balisage(ligne)
        if not ligne:
            continue
        # La coupe se décide quand une ligne de TROP arrive : douze lignes
        # tout juste ne sont pas coupées.
        if len(lignes) >= max_lignes:
            lignes.append("…")
            break
        lignes.append(ligne)
    return "\n".join(lignes)


def _sans_balisage(ligne: str) -> str:
    """Rabat le balisage INLINE d'une ligne de Markdown.

    Sans ça on lisait « Téléchargez **AccioLauncher.exe** ci-dessous » dans la
    boîte, astérisques comprises : la fonction rabotait les titres et les
    listes, jamais le gras.

    `**` et `__` sont retirés, mais PAS les `*` et `_` isolés : un nom de
    fichier comme `hp1_video.mp4` en porte, et les mutiler serait pire que
    laisser passer une emphase que nos notes n'emploient pas.
    """
    ligne = _LIEN_MD.sub(r"\1", ligne)
    ligne = ligne.replace("**", "").replace("__", "").replace("`", "")
    if ligne.startswith("<"):
        return ""                        # <details>, <summary>, <sub>…
    return _BALISE_HTML.sub("", ligne).strip()


def extract_asset_digests(releases: list[dict[str, Any]]) -> dict[str, str]:
    """URL d'asset → empreinte SHA-256 (hex), depuis les releases GitHub.

    GitHub calcule et publie lui-même l'empreinte de chaque asset (champ
    `digest`, format « sha256:<hex> »). La récupérer ici évite de la recopier
    à la main dans games.json à chaque release — une empreinte fausse ou
    oubliée serait pire que pas d'empreinte du tout, puisqu'elle inspirerait
    une confiance qu'elle ne mérite pas.

    Aucune requête supplémentaire : la réponse est déjà téléchargée pour les
    compteurs de téléchargement.

    Les entrées non conformes (algorithme inconnu, longueur inattendue) sont
    ignorées silencieusement — un asset sans empreinte exploitable doit
    dégrader vers « pas de vérification », jamais vers un échec de download.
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


def extract_asset_sizes(releases: list[dict[str, Any]]) -> dict[str, int]:
    """URL d'asset → taille RÉELLE en octets, depuis les releases GitHub. Pure.

    Le catalogue déclare un `size_mb` qui s'est révélé être la taille du jeu
    UNE FOIS INSTALLÉ, pas celle de l'archive : mesuré le 2026-08-21, il vaut de
    1,77 à 2,30 fois le téléchargement réel (HP3 annonçait « 775 Mo » pour
    337 Mo). Le bouton promettait donc presque le double de ce que la barre de
    progression comptait ensuite — l'interface se contredisait d'un écran à
    l'autre.

    Plutôt que de demander qu'on recopie la bonne valeur à la main dans
    `games.json` — un chiffre saisi à la main se périme au premier réenrobage —
    on prend celui que GitHub publie, dans la MÊME réponse que les compteurs et
    les empreintes : aucune requête supplémentaire. Absent (API injoignable,
    archive hébergée ailleurs) → l'appelant retombe sur `size_mb`, comme avant.
    """
    tailles: dict[str, int] = {}
    for url, asset in _assets_publies(releases):
        taille = asset.get("size")
        # `not isinstance(taille, bool)` : en Python `True` EST un entier, et
        # `tailles[url] = True` passerait ensuite pour une taille de 1 octet.
        if isinstance(taille, int) and not isinstance(taille, bool) and taille > 0:
            tailles[url] = taille
    return tailles


def aggregate_download_counts(
    releases: list[dict[str, Any]], games_asset_urls: dict[str, list[list[str]]],
) -> dict[str, int]:
    """Compte les téléchargements GitHub par jeu, TOUTES versions confondues.

    `games_asset_urls` : game_id → liste de versions → liste d'URLs d'assets
    (download_url + download_parts). Une version multi-parts compte chaque part
    séparément côté GitHub : on prend le MAX des parts (≈ téléchargements
    complets de cette version), puis on SOMME les versions du jeu.
    """
    url_counts: dict[str, int] = {}
    for url, asset in _assets_publies(releases):
        try:
            url_counts[url] = max(0, int(asset.get("download_count", 0) or 0))
        except (TypeError, ValueError):
            url_counts[url] = 0

    # Index insensible à la casse, comme les empreintes et les tailles
    # (`GameManager.set_asset_digests`) : le catalogue écrit « hp6.7z.001 »,
    # l'asset s'appelle « HP6.7z.001 », et la comparaison exacte rendait le
    # compteur de HP6 muet — 25 téléchargements réels invisibles, relevé le
    # 2026-09-18. Une ambiguïté de casse est ignorée plutôt que devinée.
    minuscules: dict[str, int] = {}
    ambigus: set[str] = set()
    for url, n in url_counts.items():
        cle = url.lower()
        if cle in minuscules and minuscules[cle] != n:
            ambigus.add(cle)
        minuscules[cle] = n
    for cle in ambigus:
        del minuscules[cle]

    def compte(u: str) -> int:
        return url_counts[u] if u in url_counts else minuscules.get(u.lower(), 0)

    totals: dict[str, int] = {}
    for game_id, versions in games_asset_urls.items():
        total = 0
        for urls in versions:
            counts = [compte(u) for u in urls if u]
            if counts:
                total += max(counts)
        if total > 0:
            totals[game_id] = total
    return totals


# Un paquet de base par import, un correctif par import et par mise à jour : « on compte tout » (Ludo, 2026-12-14).
# Les langues et les paquets de différences, plusieurs par import, gonfleraient le nombre. Les noms d'`import_paquets`,
# recopiés : l'importer ici chargerait le lecteur Rust au démarrage (`test_remise` tient les deux d'accord).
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


def compteur_par_jeu(games: Iterable[GameData], archives: dict[str, int], paquets: dict[str, int]) -> dict[str, int]:
    """Archives et paquets réunis. Le nombre figé du catalogue remplace celui des archives retirées ; tant qu'elles
    sont là, le plus grand des deux l'emporte, jamais leur somme. Pure."""
    totaux = {g.id: max(archives.get(g.id, 0), g.telechargements_archives) + paquets.get(g.id, 0) for g in games}
    return {jeu: n for jeu, n in totaux.items() if n}


# Architectures qu'un nom d'AppImage peut porter, ramenées à la forme de
# `platform.machine()` (« amd64 » et « x86_64 » désignent la même chose).
_ARCHITECTURES = {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "aarch64",
                  "arm64": "aarch64", "armhf": "armv7l", "i686": "i686", "i386": "i686"}


def asset_de_la_plateforme(assets: Iterable[dict[str, Any]], plateforme: str | None = None,
                           machine: str | None = None) -> dict[str, Any] | None:
    """L'asset de mise à jour qui convient à CETTE plateforme, ou None. Pure.

    Une release porte désormais l'exe Windows ET l'AppImage Linux, plus leurs
    preuves de provenance (`….sigstore.json`). Windows garde exactement sa
    règle d'avant : le premier `.exe` en https. Linux prend l'AppImage de SON
    architecture, ou à défaut une AppImage qui n'en nomme aucune — jamais
    celle d'une AUTRE : un launcher qui téléchargerait l'exe, ou l'AppImage
    x86_64 sur une machine ARM, remplacerait son programme par un fichier qui
    ne peut pas démarrer. Rien qui convienne → None → page de release.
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
    launcher_update = pyqtSignal(str, str, str, str, str)  # (version, url_release, url_asset_exe, sha256 hex, notes)
    update_counts = pyqtSignal(int)             # nombre de jeux avec mise à jour dispo
    tables_recues = pyqtSignal()                # des tables d'import neuves : mises à jour et imports à relire
    download_counts = pyqtSignal(object)        # dict game_id → téléchargements GitHub cumulés
    asset_digests = pyqtSignal(object)          # dict url_asset → sha256 hex (publié par GitHub)
    asset_sizes = pyqtSignal(object)            # dict url_asset → taille réelle en octets
    network_status = pyqtSignal(bool)           # False = aucun serveur joignable (hors ligne)

    def __init__(self, catalog_url: str, current_catalog_version: str,
                 installed_versions: dict[str, str],
                 games_asset_urls: dict[str, list[list[str]]] | None = None,
                 parent: QObject | None = None, force: bool = False) -> None:

        super().__init__(parent)
        self._catalog_url = catalog_url
        self._current_version = current_catalog_version
        # « Vérifier » des Paramètres : la MÊME version se recharge aussi.
        # Jamais une plus ancienne : le dépôt des jeux peut retarder sur le
        # catalogue embarqué, et la v0.42 de Ludo était redescendue en 0.41.
        self._force = force
        self._installed_versions = dict(installed_versions)  # snapshot thread-safe
        self._games_asset_urls = games_asset_urls or {}      # snapshot (compteur ⬇)
        # Diagnostic réseau. `_contact` passe à True dès qu'un serveur RÉPOND,
        # même par une erreur HTTP : un 403 (rate limit) ou un 404 prouvent que
        # la connexion fonctionne. Seules les erreurs de transport (DNS, connexion
        # refusée, timeout) comptent comme « injoignable ».
        self._contact = False
        self._transport_errors = 0
        # Le catalogue distant s'il n'est pas plus ancien que le local : ses tables d'import d'abord.
        self._catalogue_lu: Catalog | None = None

    def run(self) -> None:
        """Quatre étapes réseau séquentielles, interruptibles entre chacune.

        `requestInterruption()` ne peut pas avorter une requête HTTP en cours
        (httpx n'expose pas d'annulation), mais tester le drapeau entre les
        étapes ramène le pire cas d'une trentaine de secondes (3 requêtes) à
        une dizaine (1 requête en vol) — la fenêtre pendant laquelle une
        fermeture de fenêtre peut détruire un thread encore actif.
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

        Deux garde-fous volontaires : sans tentative du tout (aucune URL à
        vérifier), on ne déclare pas l'utilisateur hors ligne ; et une seule
        réponse, fût-elle une erreur HTTP, suffit à prouver qu'il est en ligne.
        Un faux « hors ligne » désactiverait le bouton de téléchargement d'un
        utilisateur parfaitement connecté — c'est le seul échec inacceptable ici.
        """
        return self._contact or self._transport_errors == 0

    def _note_transport_error(self, exc: Exception) -> None:
        """Distingue « serveur injoignable » de « serveur qui répond mal »."""
        import httpx  # import différé (thread) — voir en-tête de module

        if isinstance(exc, httpx.TransportError):
            self._transport_errors += 1

    def _check_download_counts(self) -> None:
        """Lit les releases du repo des jeux : compteurs ⬇ ET empreintes SHA-256.

        Une seule requête sert les deux usages — voir `extract_asset_digests`. Une seconde compte les paquets.
        """
        import httpx  # import différé (thread) — voir en-tête de module

        from src.core.game_data import load_catalog

        if not self._games_asset_urls:
            return
        try:
            with reseau.client(httpx.Timeout(**_TIMEOUT_KW)) as client:
                resp = client.get(_GAMES_RELEASES_API)
                self._contact = True
                if resp.status_code == 403:
                    log.warning("GitHub API rate limit atteint (compteurs ⬇)")
                    return
                resp.raise_for_status()
                releases = resp.json()
            if not isinstance(releases, list):
                return
            games = (self._catalogue_lu or load_catalog()).games
            totals = compteur_par_jeu(games, aggregate_download_counts(releases, self._games_asset_urls),
                                      self._compteurs_des_paquets(games))
            if totals:
                log.info("Compteurs de téléchargement : %s", totals)
                self.download_counts.emit(totals)
            # Même réponse, zéro requête de plus : les empreintes publiées par
            # GitHub servent à vérifier l'intégrité des archives téléchargées.
            digests = extract_asset_digests(releases)
            if digests:
                log.info("Empreintes SHA-256 récupérées pour %d asset(s)", len(digests))
                self.asset_digests.emit(digests)
            # Toujours la même réponse : la taille réelle des archives, que le
            # catalogue ne sait pas donner (son `size_mb` est la taille une fois
            # installé). Voir `extract_asset_sizes`.
            tailles = extract_asset_sizes(releases)
            if tailles:
                log.info("Tailles réelles récupérées pour %d asset(s)", len(tailles))
                self.asset_sizes.emit(tailles)
        except (httpx.HTTPError, json.JSONDecodeError, ValueError,
                AttributeError, TypeError, RecursionError) as exc:
            self._note_transport_error(exc)
            log.warning("Impossible de récupérer les compteurs de téléchargement : %s", exc)

    def _compteurs_des_paquets(self, games: Iterable[GameData]) -> dict[str, int]:
        """Les téléchargements des paquets d'import ; vide si le dépôt ne répond pas (le compteur reste celui des
        archives jusqu'à la prochaine vérification)."""
        import httpx  # import différé (thread) — voir en-tête de module

        codes = {g.id: g.import_.code for g in games if g.import_ is not None}
        if not codes:
            return {}
        try:
            with reseau.client(httpx.Timeout(**_TIMEOUT_KW)) as client:
                resp = client.get(liens.RELEASES_PAQUETS_API)
                resp.raise_for_status()
                releases = resp.json()
            return compter_les_paquets(releases, codes) if isinstance(releases, list) else {}
        except (httpx.HTTPError, ValueError, AttributeError, TypeError, RecursionError) as exc:
            log.warning("Compteurs des paquets d'import non récupérés : %s", exc)
            return {}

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
                    ecrire_octets_atomique(destination, brut)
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
                # En streaming, avec un plafond : le téléchargeur d'archives en
                # a un (SIZE_OVERHEAD_FACTOR), la récupération du catalogue n'en
                # avait aucun. `client.get()` charge en mémoire tout ce que le
                # serveur envoie, puis on l'écrivait sur disque. Le catalogue
                # réel pèse ~30 Ko ; 4 Mo laissent de la marge pour vingt fois
                # plus de jeux et vingt langues.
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
                    # Atomique : une coupure en pleine écriture laissait un
                    # cache tronqué (audit du 2026-10-29). Les octets reçus,
                    # tels quels (4 Mo au plus) : `json.dumps(raw, indent=2)`
                    # coûte la profondeur AU CARRÉ en indentation. Un JSON
                    # imbriqué 100 000 fois que `json.loads` accepte (pile de
                    # Linux plus grande) en faisait plus de 14 Go : le runner
                    # de la CI tué en plein test le 2026-11-03.
                    ecrire_octets_atomique(_LOCAL_CATALOG_PATH, brut)
                except OSError as exc:
                    log.warning("Impossible de sauvegarder le catalogue local : %s", exc)

                log.info("Catalogue mis à jour : v%s → v%s",
                         self._current_version, catalog.catalog_version)
                self.catalog_updated.emit(catalog)

                # Compter les mises à jour disponibles
                # Même règle que `GameManager.has_update` — elle vit dans
                # version_utils pour ne pas pouvoir diverger d'un site à l'autre.
                from src.core.import_preparation import version_visee
                count = sum(update_disponible(posee, version_visee(game)) for game in catalog.games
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

    def _check_launcher(self) -> None:
        """Vérifie si une nouvelle version du launcher est disponible."""
        import httpx  # import différé (thread) — voir en-tête de module

        try:
            with reseau.client(httpx.Timeout(**_TIMEOUT_KW)) as client:
                resp = client.get(_LAUNCHER_API)
                self._contact = True
                if resp.status_code == 403:
                    log.warning("GitHub API rate limit atteint")
                    return
                resp.raise_for_status()
                data = resp.json()

            # `resp.json()` peut rendre une liste (page d'erreur, proxy) : sans
            # ce garde, `data.get` levait `AttributeError`, hors du tuple
            # `except` ci-dessous, donc hors de `QThread.run()` — rapport de
            # plantage affiché à l'utilisateur. Voir aussi la note dans
            # `aggregate_download_counts`.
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
                    # GitHub publie l'empreinte de l'asset : elle évite d'avoir
                    # à la recopier à la main dans le code à chaque release,
                    # et sans elle l'auto-update installait un exe non vérifié.
                    asset_sha256 = extract_asset_digests([data]).get(asset_url, "")
                log.info("Nouvelle version du launcher disponible : %s (actuelle: %s)", tag, APP_VERSION)
                if asset_url and not asset_sha256:
                    log.warning("Aucune empreinte publiée pour %s — mise à jour non vérifiée", asset_url)
                self.launcher_update.emit(tag.lstrip("v"), html_url, asset_url,
                                          asset_sha256, extract_release_notes(data))
            else:
                log.info("Launcher à jour (v%s)", APP_VERSION)

        except (httpx.HTTPError, json.JSONDecodeError, ValueError,
                AttributeError, TypeError, RecursionError) as exc:
            self._note_transport_error(exc)
            log.warning("Impossible de vérifier la version du launcher : %s", exc)
