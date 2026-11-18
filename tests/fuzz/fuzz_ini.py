"""Fuzzing des INI des jeux : le patch du lancement, les réglages du correctif, la
fusion des réglages conservés, et l'aller-retour de `lecture_ini`.

Les INI sont écrits par le JEU (sous Wine : dans la page ANSI du préfixe), parfois
retouchés à la main : encodages mêlés, BOM, lignes géantes, sections en double,
fins de ligne CR seules.
"""

import sys

from _commun import connu

import atheris

with atheris.instrument_imports():
    from tests.fuzz import entrees


def test_un(data: bytes) -> None:
    fdp = atheris.FuzzedDataProvider(data)
    section = fdp.ConsumeUnicodeNoSurrogates(fdp.ConsumeIntInRange(0, 12))
    cle = fdp.ConsumeUnicodeNoSurrogates(fdp.ConsumeIntInRange(0, 12))
    valeur = fdp.ConsumeUnicodeNoSurrogates(fdp.ConsumeIntInRange(0, 24))
    contenu = fdp.ConsumeBytes(fdp.remaining_bytes())
    texte = contenu.decode("utf-8", errors="replace")
    try:
        entrees.lignes_aller_retour(contenu)
        # B4 (prouvé, non corrigé) : une valeur portant une fin de ligne que
        # `str.splitlines` reconnaît (\x0b, \x0c, \x1c…) est écrite, puis relue coupée.
        # B6 (prouvé, non corrigé) : une clé qui porte des espaces autour (« Reconfig »
        # suivi d'une espace) n'est jamais reconnue, et chaque lancement ajoute une ligne.
        if not any(c in entrees.FINS_DE_LIGNE for c in valeur) :
            entrees.patch_ini(contenu, section, cle, valeur)
        entrees.reglage_correctif(texte, section, cle, valeur)
        moitie = len(texte) // 2
        neuf = texte[:moitie]
        # B5 (prouvé, non corrigé) : `fusionner` découpe sur LA fin de ligne du fichier,
        # `valeurs` sur `splitlines` ; dès que les deux découpages diffèrent (fins mêlées,
        # \r isolé, \x0b…), une ligne est tronquée ou prend la valeur d'une autre section.
        fin = "\r\n" if "\r\n" in neuf else "\n"
        decoupe = neuf.split(fin)
        if decoupe[-1:] == [""]:
            decoupe.pop()
        if decoupe == neuf.splitlines():
            entrees.fusion(neuf, texte[moitie:], texte[moitie // 2:])
    except Exception as exc:
        if connu(exc):
            return
        raise


if __name__ == "__main__":
    atheris.Setup(sys.argv, test_un)
    atheris.Fuzz()
