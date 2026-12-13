"""Installer d'un seul clic les composants Windows qui manquent (ACT-054).

Sous Windows, chaque composant manquant s'installait à la main, un à la fois,
depuis une page Microsoft en anglais ; la saga en demande jusqu'à cinq. Sous
Linux, le launcher les installait déjà lui-même (`preparation_wine`). Ici, le
pendant Windows :

1. chaque installeur est téléchargé chez Microsoft — rien n'est redistribué ;
2. sa signature Authenticode est vérifiée : valide, et au nom de « Microsoft
   Corporation ». Un fichier qui ne passe pas n'est JAMAIS exécuté ;
3. tous s'exécutent en mode silencieux, depuis UN script lancé derrière UNE
   invite administrateur, annoncée avant (règle 69) ;
4. la RELECTURE fait foi : on refait les tests de `system_checks` ; le code de
   sortie d'un installeur ne dit pas si le jeu trouvera sa DLL.

Adresses et options relevées le 2026-10-07 : les cinq fichiers téléchargés
portaient une signature valide de Microsoft Corporation. Les options
silencieuses sont celles que documente Microsoft pour chaque famille ; elles
n'ont pas encore été vues sur un Windows où ces composants manquent.

Rien ne se voit ici : le fil exécute et émet ; `ui/installateur_composants.py`
dit ce qui s'affiche.
"""

import base64
import hashlib
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from collections.abc import Callable, Iterable
from pathlib import Path

from PyQt6.QtCore import QObject, QThread, pyqtSignal

from src.core import reseau, system_checks
from src.core.formatting import format_bytes
from src.core.i18n import tr

log = logging.getLogger(__name__)

# Raisons d'échec émises avec `installation_terminee` (vide = réussie).
ANNULEE = "annulee"
TELECHARGEMENT = "telechargement"
SIGNATURE = "signature"
REFUSEE = "refusee"          # l'invite administrateur a été refusée
COMPOSANTS = "composants"    # installés, mais la relecture en trouve encore un absent

# Règle 6 : la constante n'existe que sous Windows, nommée ici sous garde.
if sys.platform == "win32":
    _SANS_FENETRE = subprocess.CREATE_NO_WINDOW
else:
    _SANS_FENETRE = 0


@dataclass(frozen=True, slots=True)
class Paquet:
    """Un installeur Microsoft, et comment le faire taire."""

    cle: str            # nom du fichier posé, et clé du résultat
    nom: str            # nom de produit, non traduit
    url: str
    arguments: str      # options silencieuses
    taille_mo: int      # poids de l'installeur, pour l'annoncer avant


# Ordre d'installation : les plus anciens d'abord, DirectX en dernier.
PAQUETS = {
    "vc2005": Paquet("vc2005", "Visual C++ 2005",
                     "https://download.microsoft.com/download/8/B/4/"
                     "8B42259F-5D70-43F4-AC2E-4B208FD8D66A/vcredist_x86.EXE", "/q", 3),
    "vc2008": Paquet("vc2008", "Visual C++ 2008",
                     "https://download.microsoft.com/download/5/D/8/"
                     "5D8C65CB-C849-4025-8E95-C3966CAFD8AE/vcredist_x86.exe", "/q", 5),
    "vc2010": Paquet("vc2010", "Visual C++ 2010",
                     "https://download.microsoft.com/download/1/6/5/"
                     "165255E7-1014-4D0A-B094-B6A430A6BFFC/vcredist_x86.exe", "/q /norestart", 9),
    "vc2022": Paquet("vc2022", "Visual C++ 2015-2022", system_checks.VCREDIST_URL,
                     "/install /quiet /norestart", 14),
    # L'installeur web : il ne télécharge que ce qui manque du runtime de juin 2010.
    "directx": Paquet("directx", "DirectX",
                      "https://download.microsoft.com/download/1/7/1/"
                      "1718CCC4-6315-4D8E-9543-8E28A4E18C4C/dxwebsetup.exe", "/Q", 1),
}

# Identifiant de prérequis du catalogue → paquet qui le fournit.
PAQUET_DU_PREREQUIS = {
    "vcredist_x86": "vc2022",
    "vcredist2005_x86": "vc2005",
    "vcredist2008_x86": "vc2008",
    "vcredist2010_x86": "vc2010",
    **dict.fromkeys(system_checks.DLL_DIRECTX9, "directx"),
    **dict.fromkeys(system_checks.DLL_COMPILATEUR, "directx"),
}


def paquets_pour(manquants: Iterable[str]) -> list[Paquet]:
    """Les installeurs qui couvrent ces prérequis, une fois chacun, dans l'ordre
    de `PAQUETS`. Un identifiant inconnu est ignoré. Pure."""
    voulus = {PAQUET_DU_PREREQUIS[m] for m in manquants if m in PAQUET_DU_PREREQUIS}
    return [p for cle, p in PAQUETS.items() if cle in voulus]


def disponible() -> bool:
    """L'installation en un clic n'existe que sous Windows (Linux : winetricks)."""
    return sys.platform == "win32"


# ──────────────────── Script élevé ────────────────────

# Le bilan revient par le CODE DE SORTIE de PowerShell, jamais par un fichier :
# un processus élevé qui écrit dans un dossier de l'utilisateur peut être
# redirigé (jonction, lien) vers n'importe quel fichier du système. Trois bits
# par paquet, dans l'ordre ; la marque distingue ce bilan du code 1 d'un script
# arrêté par une exception. Il ne sert qu'au journal : la relecture fait foi.
MARQUE_BILAN = 1 << 16
_ISSUES = {0: "non lancé", 1: "réussi", 2: "redémarrage demandé", 3: "déjà installé",
           4: "copie refusée", 5: "échec"}


def _ps(texte: str) -> str:
    """Chaîne PowerShell entre apostrophes : la seule échappée est l'apostrophe."""
    return "'" + texte.replace("'", "''") + "'"


def script_d_installation(paquets: Iterable[Paquet], source: Path,
                          empreintes: dict[str, str]) -> str:
    """Le script PowerShell lancé ÉLEVÉ, derrière UNE invite. Pure.

    Il ne lance RIEN depuis `source`, que l'utilisateur (donc tout programme
    sans privilège sous son compte) peut encore modifier pendant l'invite UAC
    (audit du 2026-10-29) : chaque installeur est COPIÉ dans un dossier neuf
    sous `C:\\Windows\\Temp`, créé par le processus élevé (nom aléatoire,
    propriétaire Administrateurs), et la copie n'est lancée que si son
    SHA-256 est celui relevé après la vérification de signature côté
    utilisateur ET si sa signature Authenticode est encore celle de
    Microsoft. Le script lui-même voyage dans la ligne de commande
    (`-EncodedCommand`), qu'aucun fichier ne porte. Le dossier Windows vient
    de `GetFolderPath`, jamais de `%SystemRoot%`, qu'un utilisateur peut
    redéfinir dans son environnement.
    """
    lignes = [
        "$ErrorActionPreference = 'Stop'",
        "$bilan = 0",
        f"$source = {_ps(str(source))}",
        "$win = [Environment]::GetFolderPath('Windows')",
        "$d = Join-Path $win ('Temp\\accio_composants_' + [guid]::NewGuid().ToString('N'))",
        "New-Item -ItemType Directory -Path $d | Out-Null",
        "try {",
    ]
    for rang, p in enumerate(paquets):
        lignes += [
            f"  $cible = Join-Path $d {_ps(p.cle + '.exe')}",
            f"  Copy-Item -LiteralPath (Join-Path $source {_ps(p.cle + '.exe')}) -Destination $cible",
            "  $h = (Get-FileHash -LiteralPath $cible -Algorithm SHA256).Hash",
            "  $s = Get-AuthenticodeSignature -LiteralPath $cible",
            f"  if ($h -ne {_ps(empreintes[p.cle])} -or [string]$s.Status -ne 'Valid' -or "
            "[string]$s.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation') {",
            "    $n = 4",
            "  } else {",
            f"    $proc = Start-Process -FilePath $cible -ArgumentList {_ps(p.arguments)} "
            "-Wait -PassThru -WindowStyle Hidden",
            "    $c = $proc.ExitCode",
            "    $n = if ($c -eq 0) { 1 } elseif ($c -eq 3010 -or $c -eq 1641) { 2 } "
            "elseif ($c -eq 1638) { 3 } else { 5 }",
            "  }",
            f"  $bilan += $n * {8 ** rang}",
        ]
    lignes += [
        "} finally {",
        "  Remove-Item -LiteralPath $d -Recurse -Force -ErrorAction SilentlyContinue",
        "}",
        f"exit ($bilan + {MARQUE_BILAN})",
    ]
    return "\n".join(lignes) + "\n"


def lire_bilan(code: int, paquets: Iterable[Paquet]) -> dict[str, str]:
    """Le code de sortie du script élevé → {"vc2005": "réussi", ...}. Pure.

    Vide si ce n'est pas un bilan (script arrêté par une exception, code 1).
    """
    if not MARQUE_BILAN <= code < 2 * MARQUE_BILAN:
        return {}
    bilan = code - MARQUE_BILAN
    return {p.cle: _ISSUES.get((bilan >> (3 * rang)) & 7, "échec")
            for rang, p in enumerate(paquets)}


# ──────────────────── Signature ────────────────────

# Le chemin passe par l'ENVIRONNEMENT, jamais dans le texte de la commande :
# rien de ce qu'on vérifie ne peut s'y glisser comme code.
_SCRIPT_SIGNATURE = (
    "$s = Get-AuthenticodeSignature -LiteralPath $env:ACCIO_FICHIER; "
    "[Console]::Out.Write([string]$s.Status + '|' + [string]$s.SignerCertificate.Subject)")


def est_signe_par_microsoft(statut: str, sujet: str) -> bool:
    """Signature valide ET au nom de Microsoft Corporation. Pure.

    `Valid` dit que la chaîne remonte à une racine de confiance et que le
    fichier n'a pas bougé depuis la signature ; le sujet dit QUI a signé.
    """
    if statut.strip() != "Valid":
        return False
    champs = {c.strip() for c in sujet.split(",")}
    return "O=Microsoft Corporation" in champs and "CN=Microsoft Corporation" in champs


def signature_microsoft(fichier: Path) -> bool:
    """Lit la signature Authenticode du fichier (Windows) ; False au moindre doute."""
    if sys.platform != "win32":
        return False
    from src.core.win_utils import dossier_systeme

    powershell = Path(dossier_systeme()) / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    commande = base64.b64encode(_SCRIPT_SIGNATURE.encode("utf-16-le")).decode("ascii")
    # Sans PSModulePath : lancé depuis un terminal PowerShell 7 (ou la CI, dont c'est le shell),
    # il en hérite, Windows PowerShell charge alors le module de sécurité de PowerShell 7,
    # échoue, et ne répond RIEN (vu le 2026-10-25). Absent, il reprend ses propres modules.
    env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    env["ACCIO_FICHIER"] = str(fichier)
    try:
        # PowerShell par chemin système ABSOLU (règle 1), liste d'arguments, aucun shell ; le script
        # est une constante d'ici, et le fichier arrive par l'environnement, jamais dans la commande.
        sortie = subprocess.run(  # nosec B603  # noqa: S603
            [str(powershell), "-NoProfile", "-NonInteractive", "-EncodedCommand", commande],
            capture_output=True, timeout=60, env=env, creationflags=_SANS_FENETRE)
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("Signature de %s illisible : %s", fichier.name, exc)
        return False
    texte = sortie.stdout.decode("utf-8", "replace")
    statut, _, sujet = texte.partition("|")
    ok = est_signe_par_microsoft(statut, sujet)
    log.info("Signature de %s : %s (%s)", fichier.name, statut or "?", sujet or "aucun signataire")
    return ok


# ──────────────────── Élévation ────────────────────

_ERREUR_ANNULEE = 1223   # ERROR_CANCELLED : l'invite UAC a été refusée


ABANDON = -1   # le launcher se ferme : on cesse d'attendre les installeurs


def commande_powershell_elevee(script: str) -> tuple[str, str]:
    """(programme, paramètres) qui exécutent `script` dans un PowerShell élevé.

    Le script est DANS la ligne de commande (`-EncodedCommand`, UTF-16 en
    base64) : aucun fichier à remplacer entre l'écriture et l'invite UAC.
    PowerShell par son chemin système ABSOLU (règle 1). Pure hors Windows :
    le chemin n'est calculé que là.
    """
    encode = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    parametres = f"-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -EncodedCommand {encode}"
    if sys.platform != "win32":
        return "powershell.exe", parametres
    from src.core.win_utils import dossier_systeme

    return str(Path(dossier_systeme()) / "WindowsPowerShell" / "v1.0" / "powershell.exe"), parametres


def executer_eleve(script: str, abandonner: Callable[[], bool] = lambda: False) -> int | None:
    """Exécute le script PowerShell derrière une invite administrateur et ATTEND sa fin.

    None : l'invite a été refusée (ou l'élévation est impossible). `ABANDON` :
    `abandonner()` est devenu vrai pendant l'attente — les installeurs de
    Microsoft vont au bout sans nous, on ne coupe pas un MSI. Sinon, le code
    de sortie de PowerShell. Aucun fichier n'est lancé élevé : voir
    `commande_powershell_elevee` (audit du 2026-10-29).
    """
    if sys.platform != "win32":
        return None
    return executer_programme_eleve(*commande_powershell_elevee(script), abandonner=abandonner)


def executer_programme_eleve(programme: str, parametres: str,
                             abandonner: Callable[[], bool] = lambda: False) -> int | None:
    """`programme parametres` derrière une invite administrateur, attendu jusqu'à sa fin.

    Mêmes retours que `executer_eleve`. `programme` est un chemin système absolu, choisi par l'appelant."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    from src.core.win_utils import dossier_windows

    class _Info(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", wintypes.HWND),
            ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR),
            ("lpParameters", wintypes.LPCWSTR), ("lpDirectory", wintypes.LPCWSTR),
            ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
            ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR),
            ("hkeyClass", wintypes.HKEY), ("dwHotKey", wintypes.DWORD),
            ("hIconOrMonitor", wintypes.HANDLE), ("hProcess", wintypes.HANDLE),
        ]

    see_mask_nocloseprocess, see_mask_noasync = 0x40, 0x100
    info = _Info()
    info.cbSize = ctypes.sizeof(_Info)
    info.fMask = see_mask_nocloseprocess | see_mask_noasync
    info.lpVerb = "runas"
    info.lpFile, info.lpParameters = programme, parametres
    info.lpDirectory = dossier_windows()
    info.nShow = 0
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(_Info)]
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        erreur = ctypes.get_last_error()
        log.info("Élévation %s (erreur %d)",
                 "refusée" if erreur == _ERREUR_ANNULEE else "impossible", erreur)
        return None
    if not info.hProcess:
        return None
    try:
        wait_timeout = 0x102
        while kernel32.WaitForSingleObject(wintypes.HANDLE(info.hProcess), 500) == wait_timeout:
            if abandonner():
                return ABANDON
        code = wintypes.DWORD()
        kernel32.GetExitCodeProcess(wintypes.HANDLE(info.hProcess), ctypes.byref(code))
        return int(code.value)
    finally:
        kernel32.CloseHandle(wintypes.HANDLE(info.hProcess))


# ──────────────────── Le fil ────────────────────

_TRANCHE = 64 * 1024
_ECART_AVANCEMENT_S = 0.25


class InstallationComposants(QThread):
    """Télécharge, vérifie, puis installe d'une traite les composants demandés."""

    # (« telechargement » | « installation », noms séparés par « , »)
    etape = pyqtSignal(str, str)
    # Une ligne lisible : « Visual C++ 2005 : 1,2 Mo sur 2,6 Mo ».
    avancement = pyqtSignal(str)
    # (réussie, raison) — nommé, jamais `finished` (règle 7)
    installation_terminee = pyqtSignal(bool, str)

    def __init__(self, prerequis: Iterable[str], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._prerequis = tuple(prerequis)
        self._paquets = paquets_pour(self._prerequis)

    def annuler(self) -> None:
        """Arrête les téléchargements. Une fois l'invite acceptée, les
        installeurs de Microsoft vont au bout : on ne coupe pas un MSI."""
        self.requestInterruption()

    def run(self) -> None:
        # Nom aléatoire (règle 70) : défense en profondeur, le processus élevé ne
        # lance que des copies revérifiées (`script_d_installation`).
        dossier = Path(tempfile.mkdtemp(prefix="accio_composants_"))
        try:
            reussie, raison = self._installer(dossier)
        except (OSError, ValueError) as exc:
            log.warning("Installation des composants interrompue : %s", exc)
            reussie, raison = False, TELECHARGEMENT
        finally:
            shutil.rmtree(dossier, ignore_errors=True)
        log.info("Composants Windows : %s%s", "installés" if reussie else "échec",
                 f" ({raison})" if raison else "")
        self.installation_terminee.emit(reussie, raison)

    def _installer(self, dossier: Path) -> tuple[bool, str]:
        self.etape.emit("telechargement", ", ".join(p.nom for p in self._paquets))
        for paquet in self._paquets:
            fichier = dossier / f"{paquet.cle}.exe"
            if not self._telecharger(paquet, fichier):
                return False, ANNULEE if self.isInterruptionRequested() else TELECHARGEMENT
            if not signature_microsoft(fichier):
                log.warning("%s : signature refusée, rien n'est exécuté", paquet.nom)
                return False, SIGNATURE
        if self.isInterruptionRequested():
            return False, ANNULEE
        # L'empreinte de ce qui VIENT d'être vérifié : le processus élevé ne
        # lancera que des copies identiques (voir `script_d_installation`).
        empreintes = {p.cle: hashlib.sha256((dossier / f"{p.cle}.exe").read_bytes()).hexdigest()
                      for p in self._paquets}
        script = script_d_installation(self._paquets, dossier, empreintes)
        self.etape.emit("installation", ", ".join(p.nom for p in self._paquets))
        code = executer_eleve(script, self.isInterruptionRequested)
        if code is None:
            return False, REFUSEE
        if code == ABANDON:
            return False, ANNULEE
        log.info("Installeurs : %s", lire_bilan(code, self._paquets) or f"aucun bilan (code {code})")
        # La relecture fait foi, pas les codes (3010, 1638… ne disent pas tout).
        system_checks.invalidate_vcredist_cache()
        restants = system_checks.prerequis_manquants(self._prerequis)
        if restants:
            log.warning("Toujours absents après installation : %s", ", ".join(restants))
            return False, COMPOSANTS
        return True, ""

    def _telecharger(self, paquet: Paquet, fichier: Path) -> bool:
        import httpx

        try:
            with reseau.client(httpx.Timeout(30.0)) as client:
                with client.stream("GET", paquet.url) as reponse:
                    reponse.raise_for_status()
                    total = int(reponse.headers.get("Content-Length") or 0)
                    recu, dernier = 0, 0.0
                    with open(fichier, "wb") as sortie:
                        for morceau in reponse.iter_bytes(_TRANCHE):
                            if self.isInterruptionRequested():
                                return False
                            sortie.write(morceau)
                            recu += len(morceau)
                            maintenant = time.monotonic()
                            if maintenant - dernier >= _ECART_AVANCEMENT_S:
                                dernier = maintenant
                                self.avancement.emit(_ligne(paquet.nom, recu, total))
        except (httpx.HTTPError, OSError) as exc:
            log.warning("%s : téléchargement impossible (%s)", paquet.nom, exc)
            return False
        self.avancement.emit(_ligne(paquet.nom, recu, total or recu))
        return True


def _ligne(nom: str, recu: int, total: int) -> str:
    """« Visual C++ 2005 : 1,2 Mo sur 2,6 Mo », dans la langue de l'interface."""
    if total:
        return tr("{} : {} sur {}").format(nom, format_bytes(recu), format_bytes(total))
    return tr("{} : {}").format(nom, format_bytes(recu))
