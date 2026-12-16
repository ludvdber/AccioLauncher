"""Envoie les fichiers d'une release à VirusTotal et résume l'analyse.

Lancé par `release.yml` (job `virustotal`), la clé dans `VT_API_KEY` :

    python3 build/virustotal.py <fichier>…

Les notes de la release portent déjà le lien de chaque analyse, déduit de
l'empreinte du fichier (`.github/release-notes.md`) : ce script fait exister
la page au bout du lien, puis écrit le compte des alertes dans le résumé du
run, à lire AVANT « Publish release ».

Code 1 si un fichier n'a pas pu être envoyé. Une alerte d'antivirus n'est pas
un échec : les faux positifs sont courants sur un exe PyInstaller non signé,
c'est à une personne d'en juger.

Bibliothèque standard seule : le job n'installe rien à côté de la clé.
"""

import hashlib
import json
import os
import sys
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

API = "https://www.virustotal.com/api/v3"
# Compte gratuit : 4 requêtes par minute. Deux fichiers relus chaque minute en font 2.
PAUSE = 60
TOURS = 20


def lien(sha256: str) -> str:
    return f"https://www.virustotal.com/gui/file/{sha256}"


def _appel(url: str, cle: str, corps: bytes | None = None, type_corps: str = "") -> Any:
    """Le champ `data` de la réponse. La clé ne part que chez VirusTotal."""
    adresse = urllib.parse.urlsplit(url)
    hote = adresse.hostname or ""
    if adresse.scheme != "https" or not (hote == "virustotal.com" or hote.endswith(".virustotal.com")):
        raise ValueError(f"adresse inattendue : {hote}")
    entetes = {"x-apikey": cle, "accept": "application/json"}
    if corps is not None:
        entetes["content-type"] = type_corps
    requete = urllib.request.Request(url, data=corps, headers=entetes)  # noqa: S310
    with urllib.request.urlopen(requete, timeout=300) as reponse:  # nosec B310  # noqa: S310
        return json.load(reponse)["data"]


def formulaire(nom: str, contenu: bytes, separateur: str) -> bytes:
    """Le corps `multipart/form-data` d'un seul fichier. Pure."""
    tete = (f'--{separateur}\r\nContent-Disposition: form-data; name="file"; filename="{nom}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n")
    return tete.encode() + contenu + f"\r\n--{separateur}--\r\n".encode()


def envoyer(nom: str, contenu: bytes, cle: str) -> str:
    """Envoie le fichier, rend l'identifiant de son analyse.

    Au-delà de 32 Mo, l'API demande d'abord une adresse d'envoi : nos deux
    fichiers y sont toujours, donc un seul chemin.
    """
    separateur = uuid.uuid4().hex
    adresse = _appel(f"{API}/files/upload_url", cle)
    analyse = _appel(adresse, cle, formulaire(nom, contenu, separateur),
                     f"multipart/form-data; boundary={separateur}")
    return str(analyse["id"])


def resumer(nom: str, sha256: str, attributs: dict[str, Any] | None) -> str:
    """Une ligne du résumé : le compte, et les antivirus qui alertent. Pure."""
    debut = f"- [{nom}]({lien(sha256)}) : "
    if attributs is None:
        return debut + "envoyé, analyse encore en cours : ouvrir le lien avant de publier."
    resultats = attributs.get("results") or {}
    alertes = sorted(f"{moteur} ({r.get('result') or r['category']})" for moteur, r in resultats.items()
                     if r.get("category") in ("malicious", "suspicious"))
    avis = sum(r.get("category") in ("malicious", "suspicious", "undetected", "harmless")
               for r in resultats.values())
    if not avis:
        return debut + "analyse finie sans aucun avis : ouvrir le lien avant de publier."
    if not alertes:
        return debut + f"aucune alerte sur {avis} antivirus."
    return debut + f"**{len(alertes)} alerte(s) sur {avis} antivirus** : {', '.join(alertes)}."


def attendre(analyses: dict[str, str], cle: str) -> dict[str, dict[str, Any]]:
    """Les attributs des analyses finies (nom → attributs), dans la limite de `TOURS`."""
    finies: dict[str, dict[str, Any]] = {}
    for _ in range(TOURS):
        if len(finies) == len(analyses):
            break
        time.sleep(PAUSE)
        for nom, identifiant in analyses.items():
            if nom in finies:
                continue
            try:
                attributs = _appel(f"{API}/analyses/{urllib.parse.quote(identifiant, safe='')}",
                                   cle)["attributes"]
            except (OSError, ValueError, KeyError) as exc:
                print(f"{nom} : lecture de l'analyse à refaire ({exc})")
                continue
            if attributs.get("status") == "completed":
                finies[nom] = attributs
    return finies


def main(argv: list[str]) -> int:
    if not argv:
        print("usage : virustotal.py <fichier>…")
        return 2
    cle = os.environ.get("VT_API_KEY", "").strip()
    if not cle:
        print("::error::VirusTotal : secret VT_API_KEY absent, envoyer les fichiers à la main.")
        return 2
    empreintes: dict[str, str] = {}
    analyses: dict[str, str] = {}
    for fichier in map(Path, argv):
        contenu = fichier.read_bytes()
        empreintes[fichier.name] = hashlib.sha256(contenu).hexdigest()
        try:
            analyses[fichier.name] = envoyer(fichier.name, contenu, cle)
            print(f"{fichier.name} : envoyé", flush=True)
        except (OSError, ValueError, KeyError) as exc:
            print(f"::error::VirusTotal n'a pas reçu {fichier.name} ({exc}) : "
                  "l'envoyer à la main sur virustotal.com avant de publier.")
    finies = attendre(analyses, cle)
    lignes = [resumer(nom, sha, finies.get(nom)) if nom in analyses
              else f"- {nom} : **pas envoyé**, à faire à la main sur virustotal.com avant de publier."
              for nom, sha in empreintes.items()]
    texte = "\n".join(["## VirusTotal", "", *lignes, ""])
    print(texte)
    if resume := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(resume, "a", encoding="utf-8") as f:
            f.write(texte)
    return 0 if len(analyses) == len(empreintes) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
