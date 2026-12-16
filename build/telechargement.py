"""Télécharge un fichier épinglé pour un script de construction, en réessayant.

Un seul délai dépassé chez GitHub rendait la CI rouge, et aurait perdu une
release entière (`build/vgmstream.py`, run `tests` de `main` du 2026-12-16 :
« The read operation timed out »). Une erreur 4xx, elle, ne passera pas mieux
au second essai : elle remonte tout de suite. L'appelant vérifie l'empreinte.
"""

import ssl
import time
import urllib.error
import urllib.request

ESSAIS = 4
# Secondes SANS RIEN recevoir avant d'abandonner un essai, pas la durée totale.
SILENCE = 60


def telecharger(url: str) -> bytes:
    """Les octets de `url` (https, constante de l'appelant). `OSError` après le dernier essai."""
    for essai in range(1, ESSAIS + 1):
        try:
            with urllib.request.urlopen(  # nosec B310  # noqa: S310
                    url, context=ssl.create_default_context(), timeout=SILENCE) as reponse:
                return reponse.read()
        except OSError as exc:
            definitif = isinstance(exc, urllib.error.HTTPError) and exc.code < 500 and exc.code != 429
            if definitif or essai == ESSAIS:
                raise
            attente = 5 * essai
            print(f"  essai {essai}/{ESSAIS} échoué ({exc}), nouvel essai dans {attente} s")
            time.sleep(attente)
    raise AssertionError("inatteignable")
