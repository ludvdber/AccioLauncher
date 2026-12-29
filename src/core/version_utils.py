"""Utilitaires de comparaison de versions sémantiques."""
import re

# Au plus 18 chiffres : au-delà de 4300, `int()` lève (B1, audit du 2026-11-18, une version distante de 5000 chiffres).
_CHIFFRES = re.compile(r"[0-9]{1,18}")


def compare_versions(a: str, b: str) -> int:
    """Compare deux versions sémantiques. Retourne >0 si a > b, <0 si a < b, 0 si égales.

    Une pré-version (« 1.3.6-beta.1 ») vient AVANT sa version (« 1.3.6 ») et après la
    précédente (« 1.3.5 »), comme en SemVer.
    """
    def _parts(v: str) -> list[int]:
        # Un composant non numérique vaut 0 au lieu d'être SUPPRIMÉ, ce qui décalerait
        # les suivants : « 1.beta.5 » passerait pour plus récent que « 1.0.5 ». Les
        # chiffres ASCII EN TÊTE du composant : « 5rc1 » vaut 5, et « ² » passe
        # `isdigit()` mais fait lever `int()`.
        return [int(m[0]) if (m := _CHIFFRES.match(x)) else 0 for x in v.split(".")]
    noyau_a, tiret_a, pre_a = a.strip().lstrip("v").partition("+")[0].partition("-")
    noyau_b, tiret_b, pre_b = b.strip().lstrip("v").partition("+")[0].partition("-")
    pa, pb = _parts(noyau_a), _parts(noyau_b)
    while len(pa) < len(pb):
        pa.append(0)
    while len(pb) < len(pa):
        pb.append(0)
    for x, y in zip(pa, pb, strict=True):
        if x != y:
            return x - y
    if tiret_a != tiret_b:
        return -1 if tiret_a else 1
    return _comparer_pre(pre_a, pre_b)


def _comparer_pre(a: str, b: str) -> int:
    """Ordre SemVer des pré-versions : champ par champ, un nombre avant un mot,
    les nombres comme des nombres (« beta.10 » après « beta.9 »), le plus court avant."""
    for x, y in zip(a.split("."), b.split("."), strict=False):
        if x == y:
            continue
        nx, ny = _nombre(x), _nombre(y)
        if nx and ny:
            return int(x) - int(y)
        if nx != ny:
            return -1 if nx else 1
        return -1 if x < y else 1
    return len(a.split(".")) - len(b.split("."))


def _nombre(champ: str) -> bool:
    """Un champ fait de chiffres ASCII seulement (« ² » passe `isdigit()`)."""
    return champ.isascii() and champ.isdigit()


def update_disponible(installee: str | None, recommandee: str) -> bool:
    """True si `recommandee` est STRICTEMENT plus récente que `installee`.

    Source unique de cette règle, et jamais une comparaison de CHAÎNES : « 1.0 » et
    « 1.0.0 » sont la même version, et un retour en arrière du catalogue n'est pas une
    mise à jour. Sans version installée connue, on ne propose rien (`GameManager` lui
    en attribue une).
    """
    if not installee or not recommandee:
        return False
    return compare_versions(recommandee, installee) > 0
