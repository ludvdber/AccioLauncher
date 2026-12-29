import hashlib
import logging
import re
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING
from collections.abc import Callable
from urllib.parse import urlparse

from PyQt6.QtCore import QObject, QThread, pyqtSignal

from src.core import reseau
from src.core.echecs import Echec, EmpreinteInvalide, TailleDepassee, cause_de
from src.core.formatting import format_bytes
from src.core.i18n import tr

if TYPE_CHECKING:
    import httpx

log = logging.getLogger(__name__)

# httpx est importé dans les méthodes du thread : ~70 ms évités au démarrage.

MAX_RETRIES = 3
BACKOFF_BASE = 1  # secondes
CHUNK_SIZE = 256 * 1024  # 256 Ko
SIZE_OVERHEAD_FACTOR = 1.5  # tolérance vs size_mb du catalog avant abandon

_ALLOWED_SCHEMES = {"https"}
_TIMEOUT_KW = {"connect": 15.0, "read": 120.0, "write": 30.0, "pool": 10.0}

# Suffixe de volume d'une archive multi-parts : « .001 », « .002 »…
_MOTIF_VOLUME = re.compile(r"\.\d{3}")


def _numero_volume(url: str, index: int) -> str:
    """Suffixe de volume à donner à la part `index`, d'après son URL. Pure.

    Le numéro que porte l'asset (« .002 ») est celui que 7z.exe lira : des parts
    listées dans le désordre ne sont pas renumérotées. Le rang ne sert qu'aux
    URLs sans numéro.
    """
    suffixe = Path(url.rsplit("/", 1)[-1]).suffix
    return suffixe if _MOTIF_VOLUME.fullmatch(suffixe) else f".{index + 1:03d}"


def _validate_url(url: str) -> None:
    """Vérifie que l'URL utilise un protocole autorisé."""
    parsed = urlparse(url)
    if parsed.scheme not in _ALLOWED_SCHEMES:
        raise ValueError(f"Protocole non autorisé : {parsed.scheme!r} (attendu https)")
    if not parsed.hostname:
        raise ValueError(f"URL invalide (pas de hostname) : {url!r}")


def _ensure_response_https(response: httpx.Response) -> None:
    """Rejette une réponse dont l'URL FINALE n'est pas https.

    `follow_redirects=True` suit un 3xx https→http silencieusement (attaque de
    rétrogradation) ; on ne valide qu'au départ, donc on re-vérifie l'arrivée.
    """
    scheme = getattr(getattr(response, "url", None), "scheme", "https")
    if scheme not in _ALLOWED_SCHEMES:
        raise OSError(f"Redirection vers un protocole non sûr : {scheme!r} (attendu https)")


def file_sha256(path: Path, cancelled: Callable[[], bool] | None = None) -> str:
    """Empreinte SHA-256 d'un fichier (lecture par blocs de 1 Mio).

    Retourne "" si annulé en cours de calcul.
    """
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            if cancelled is not None and cancelled():
                return ""
            h.update(chunk)
    return h.hexdigest()


class Downloader(QThread):
    """Télécharge un fichier (entier ou en volumes) en arrière-plan : paquet d'import, bande-annonce, mise à jour."""

    # Octets en « qlonglong » : un `int` Qt fait 32 bits, et au-delà de 2 Gio le
    # slot recevait des valeurs NÉGATIVES.
    progress = pyqtSignal("qlonglong", "qlonglong")   # (octets_téléchargés, octets_total)
    # Pas `finished` : ça masquerait le signal natif QThread.finished, qui sert au
    # nettoyage différé des threads annulés.
    download_finished = pyqtSignal(str)  # chemin du fichier téléchargé
    # (message pour la barre de statut, `echecs.Echec` : la cause).
    error = pyqtSignal(str, object)

    def __init__(
        self,
        url: str | None,
        destination: Path,
        parts: list[str] | None = None,
        expected_size_mb: int = 0,
        expected_sha256: str | None = None,
        expected_sha256_parts: list[str] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.url = url
        self.destination = destination
        self.parts = parts
        self.expected_sha256 = expected_sha256
        self.expected_sha256_parts = expected_sha256_parts or []
        # 0 = pas de plafond.
        self._max_total_bytes = (
            int(expected_size_mb * SIZE_OVERHEAD_FACTOR * 1024 * 1024)
            if expected_size_mb > 0 else 0
        )
        self._cancel_event = threading.Event()
        self._last_emit = 0.0

    def _verify_sha256(self, path: Path, expected: str | None) -> bool:
        """Vérifie l'empreinte d'un fichier complet déjà sur le disque (relecture intégrale).

        Un téléchargement frais est haché pendant le flux.
        """
        if not expected:
            return True
        log.info("Vérification SHA-256 de %s…", path.name)
        actual = file_sha256(path, cancelled=lambda: self._cancelled)
        if self._cancelled:
            return False
        if actual.lower() != expected.lower():
            log.error("SHA-256 invalide pour %s : attendu %s, obtenu %s", path, expected, actual)
            return False
        log.info("SHA-256 conforme : %s", path.name)
        return True

    @staticmethod
    def _octets_presents(*chemins: Path) -> int:
        """Ce qui reste sur le disque et servira à la reprise."""
        total = 0
        for chemin in chemins:
            try:
                total += chemin.stat().st_size
            except OSError:
                pass
        return total

    @staticmethod
    def _message_echec(base: str, conserves: int) -> str:
        """Le message d'échec, plus ce qui est gardé sur le disque.

        Le `.part` reste et la relance repart en `Range` : sans le dire, quelqu'un
        qui vient d'attendre vingt minutes renonce. Rien n'est ajouté quand il n'y
        a rien à reprendre.
        """
        if conserves <= 0:
            return base
        return base + " " + tr(
            "{} sont conservés : relancez pour reprendre là où ça s'est arrêté."
        ).format(format_bytes(conserves))

    @property
    def _cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def cancel(self) -> None:
        self._cancel_event.set()
        log.info("Annulation du téléchargement demandée")

    def run(self) -> None:
        try:
            if self.parts:
                self._run_multipart(self.parts)
            elif self.url:
                self._run_single(self.url)
            else:
                self.error.emit(tr("Aucune URL de téléchargement."), Echec())
        except Exception as exc:
            log.exception("Erreur inattendue dans le downloader")
            cause, code = cause_de(exc)
            # Le message part dans la barre d'état, que l'orchestrateur préfixe
            # déjà de « Erreur : » traduit.
            self.error.emit(str(exc), Echec(cause, code))

    # ─── Téléchargement simple (fichier unique) ───

    def _run_single(self, url: str) -> None:
        import httpx  # import différé (thread) — voir en-tête de module

        try:
            _validate_url(url)
        except ValueError as exc:
            self.error.emit(str(exc), Echec())
            return

        part_path = self.destination.with_suffix(self.destination.suffix + ".part")
        part_path.parent.mkdir(parents=True, exist_ok=True)

        # Le fichier complet est déjà dans le cache : un import qui a échoué APRÈS
        # le téléchargement. Sans empreinte, on retélécharge : un fichier abîmé
        # serait resservi à chaque essai.
        if self.destination.exists() and self.expected_sha256:
            if self._verify_sha256(self.destination, self.expected_sha256):
                log.info("Fichier déjà présent et conforme, rien à télécharger : %s",
                         self.destination)
                self.download_finished.emit(str(self.destination))
                return
            if self._cancelled:
                return
            log.warning("Fichier en cache non conforme, re-téléchargement : %s", self.destination)
            self.destination.unlink(missing_ok=True)

        derniere: BaseException | None = None
        for attempt in range(1, MAX_RETRIES + 1):
            if self._cancelled:
                return
            try:
                digest = self._download_stream(
                    url, part_path,
                    compute_sha256=bool(self.expected_sha256),
                )
                if self._cancelled:
                    return
                if self.expected_sha256 and (digest or "").lower() != self.expected_sha256.lower():
                    # Fichier corrompu : repartir de zéro (OSError → boucle de retry)
                    log.error("SHA-256 invalide pour %s : attendu %s, obtenu %s",
                              part_path, self.expected_sha256, digest)
                    part_path.unlink(missing_ok=True)
                    raise EmpreinteInvalide("empreinte SHA-256 invalide (fichier corrompu)")
                part_path.replace(self.destination)
                log.info("Téléchargement terminé : %s", self.destination)
                self.download_finished.emit(str(self.destination))
                return
            except (httpx.HTTPError, OSError) as exc:
                derniere = exc
                log.warning("Tentative %d/%d échouée : %s", attempt, MAX_RETRIES, exc)
                if attempt < MAX_RETRIES:
                    wait = BACKOFF_BASE * (2 ** (attempt - 1))
                    time.sleep(wait)

        conserves = self._octets_presents(part_path)
        cause, code = cause_de(derniere)
        self.error.emit(self._message_echec(
            tr("Échec du téléchargement après plusieurs tentatives."), conserves),
            Echec(cause, code))

    # ─── Téléchargement multi-parts ───

    def _run_multipart(self, parts: list[str]) -> None:
        import httpx  # import différé (thread) — voir en-tête de module

        for url in parts:
            try:
                _validate_url(url)
            except ValueError as exc:
                self.error.emit(str(exc), Echec())
                return

        total_parts = len(parts)
        part_paths: list[Path] = []
        cache_dir = self.destination.parent
        cache_dir.mkdir(parents=True, exist_ok=True)

        # Étape 1 : télécharger chaque part
        for i, url in enumerate(parts):
            if self._cancelled:
                return

            part_dest = cache_dir / (self.destination.name + _numero_volume(url, i))
            part_paths.append(part_dest)
            part_tmp = part_dest.with_suffix(part_dest.suffix + ".part")

            expected_part_hash = (
                self.expected_sha256_parts[i]
                if i < len(self.expected_sha256_parts) else None
            )

            derniere: BaseException | None = None
            for attempt in range(1, MAX_RETRIES + 1):
                if self._cancelled:
                    return
                # Si la part est déjà téléchargée complètement (et conforme), skip
                if part_dest.exists():
                    if self._verify_sha256(part_dest, expected_part_hash):
                        log.info("Part déjà présente : %s", part_dest)
                        break
                    if self._cancelled:
                        return
                    log.warning("Part en cache corrompue, re-téléchargement : %s", part_dest)
                    part_dest.unlink(missing_ok=True)
                try:
                    digest = self._download_stream(
                        url, part_tmp,
                        compute_sha256=bool(expected_part_hash),
                    )
                    if self._cancelled:
                        return
                    if expected_part_hash and (digest or "").lower() != expected_part_hash.lower():
                        log.error("SHA-256 invalide pour %s : attendu %s, obtenu %s",
                                  part_tmp, expected_part_hash, digest)
                        part_tmp.unlink(missing_ok=True)
                        raise EmpreinteInvalide("empreinte SHA-256 invalide (part corrompue)")
                    part_tmp.replace(part_dest)
                    log.info("Part %d/%d terminée : %s", i + 1, total_parts, part_dest)
                    break
                except (httpx.HTTPError, OSError) as exc:
                    derniere = exc
                    log.warning("Part %d tentative %d/%d échouée : %s", i + 1, attempt, MAX_RETRIES, exc)
                    if attempt < MAX_RETRIES:
                        wait = BACKOFF_BASE * (2 ** (attempt - 1))
                        time.sleep(wait)
            else:
                part_tmp.unlink(missing_ok=True)
                # Les volumes DÉJÀ complets restent, et le message le dit.
                conserves = self._octets_presents(*part_paths)
                cause, code = cause_de(derniere)
                self.error.emit(self._message_echec(
                    tr("Échec du téléchargement de la partie {}/{}.").format(
                        i + 1, total_parts), conserves),
                    Echec(cause, code))
                return

        if self._cancelled:
            return

        # 7z.exe lit nativement les multi-volumes : pas de concaténation. L'intégrité
        # est couverte par les empreintes par part.
        if self.expected_sha256 and not self.expected_sha256_parts:
            log.warning("sha256 global ignoré pour un téléchargement multi-parts — "
                        "utiliser sha256_parts dans le catalogue")
        # Le volume .001, pas la première URL (`_numero_volume`) : 7z.exe n'ouvre un
        # multi-volumes que par lui.
        first_part = min(part_paths, key=lambda p: p.suffix)
        log.info("Téléchargement multi-parts terminé : %s (%d parts)", first_part, total_parts)
        self.download_finished.emit(str(first_part))

    # ─── Streaming avec reprise ───

    def _hash_existing(self, part_path: Path, size: int) -> hashlib._Hash | None:
        """Hache le préfixe déjà téléchargé avant une reprise (lecture disque rapide).

        Retourne None si annulé en cours de lecture.
        """
        h = hashlib.sha256()
        with open(part_path, "rb") as f:
            remaining = size
            while remaining > 0:
                chunk = f.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                if self._cancelled:
                    return None
                h.update(chunk)
                remaining -= len(chunk)
        return h

    def _refuser_taille_annoncee(self, total: int) -> None:
        """Refuse un corps que le serveur annonce déjà au-dessus du plafond."""
        if self._max_total_bytes and total > self._max_total_bytes:
            raise TailleDepassee(
                f"Taille annoncée ({total} octets) dépasse la limite "
                f"({self._max_total_bytes} octets)"
            )

    def _ecrire_chunks(self, response: httpx.Response, part_path: Path, mode: str,
                       downloaded: int, total: int, hasher: hashlib._Hash | None) -> bool:
        """Écrit le corps de la réponse par blocs. False = annulé en cours.

        Boucle unique du chemin nominal ET de la reprise après un HTTP 416. Le
        plafond est re-testé PENDANT le stream : un `Content-Length` peut manquer,
        ou mentir.
        """
        # Annulé pendant l'attente des en-têtes : ne pas OUVRIR le `.part`, un
        # « wb » le tronquerait alors qu'une relance l'écrit peut-être déjà.
        if self._cancelled:
            return False
        with open(part_path, mode) as f:
            for chunk in response.iter_bytes(CHUNK_SIZE):
                if self._cancelled:
                    return False
                f.write(chunk)
                if hasher is not None:
                    hasher.update(chunk)
                downloaded += len(chunk)
                if self._max_total_bytes and downloaded > self._max_total_bytes:
                    raise TailleDepassee(
                        f"Téléchargement dépasse la limite ({downloaded} > "
                        f"{self._max_total_bytes} octets)"
                    )
                now = time.monotonic()
                if now - self._last_emit >= 0.1:
                    self.progress.emit(downloaded, total)
                    self._last_emit = now
        self.progress.emit(downloaded, total)  # final
        return True

    def _download_stream(
        self, url: str, part_path: Path,
        compute_sha256: bool = False,
    ) -> str | None:
        """Télécharge en streaming avec reprise via HTTP Range.

        `compute_sha256=True` : hache AU FIL du stream (préfixe repris inclus) et
        retourne l'empreinte hex, sans relecture (elle figeait l'UI à 100 %).
        None si le hash n'est pas demandé ou en cas d'annulation.
        """
        import httpx  # import différé (thread) — voir en-tête de module

        timeout = httpx.Timeout(**_TIMEOUT_KW)
        downloaded = part_path.stat().st_size if part_path.exists() else 0
        headers: dict[str, str] = {}
        hasher = None
        if downloaded > 0:
            headers["Range"] = f"bytes={downloaded}-"
            log.info("Reprise du téléchargement à %d octets", downloaded)
            if compute_sha256:
                hasher = self._hash_existing(part_path, downloaded)
                if hasher is None:  # annulé pendant le hachage du préfixe
                    return None
        elif compute_sha256:
            hasher = hashlib.sha256()

        needs_retry = False
        with reseau.client(timeout) as client:
            with client.stream("GET", url, headers=headers) as response:
                try:
                    response.raise_for_status()
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code == 416 and downloaded > 0:
                        if self._cancelled:
                            return None
                        log.warning("HTTP 416 : fichier .part corrompu, suppression et reprise")
                        part_path.unlink(missing_ok=True)
                        needs_retry = True
                    else:
                        raise

                if not needs_retry:
                    _ensure_response_https(response)
                    raw_length = response.headers.get("content-length", "")
                    try:
                        content_length = int(raw_length)
                    except (ValueError, TypeError):
                        content_length = 0

                    if response.status_code == 206:
                        total = downloaded + content_length
                    else:
                        # Le serveur a ignoré le Range → contenu complet, repartir de zéro
                        total = content_length
                        downloaded = 0
                        if compute_sha256:
                            hasher = hashlib.sha256()

                    self._refuser_taille_annoncee(total)
                    mode = "ab" if response.status_code == 206 else "wb"
                    if not self._ecrire_chunks(response, part_path, mode,
                                               downloaded, total, hasher):
                        return None
                    return hasher.hexdigest() if hasher is not None else None

        if not needs_retry:
            return None

        # Retry une seule fois après HTTP 416 (sans Range)
        hasher = hashlib.sha256() if compute_sha256 else None
        with reseau.client(timeout) as client:
            with client.stream("GET", url) as response:
                response.raise_for_status()
                _ensure_response_https(response)
                raw_length = response.headers.get("content-length", "")
                try:
                    total = int(raw_length)
                except (ValueError, TypeError):
                    total = 0
                self._refuser_taille_annoncee(total)
                if not self._ecrire_chunks(response, part_path, "wb",
                                           0, total, hasher):
                    return None
        return hasher.hexdigest() if hasher is not None else None
