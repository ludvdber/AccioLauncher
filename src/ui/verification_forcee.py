"""« Vérifier les mises à jour » depuis les Paramètres (rubrique À propos).

Parler au dialogue qui l'a demandé, seulement tant qu'il vit, puis dire le
RÉSULTAT (tout ce qui a changé) sans affirmer ce qu'on n'a pas vu. Ce qui arrive
au catalogue ou au launcher est rendu à la fenêtre par les rappels.
"""

from src.core.i18n import tr, trn


def verifier(checker, dlg, *, sur_catalogue, sur_launcher, en_ligne, url_launcher) -> None:
    """Lance `checker` et rend compte à `dlg`.

    `sur_catalogue(catalogue)` et `sur_launcher(version, url, asset, sha, gazette)`
    sont ceux de la fenêtre ; `en_ligne()` et `url_launcher()` sont LUS à la
    fin, pas avant : `network_status` est la dernière instruction de `run()`.
    """
    etat: dict = {"catalogue": "", "launcher": "", "jeux": 0, "vivant": True}
    dlg.destroyed.connect(lambda *_: etat.update(vivant=False))

    def vivant() -> bool:
        if not etat["vivant"]:
            return False
        try:
            dlg.isVisible()
            return True
        except RuntimeError:     # objet C++ détruit sans que `destroyed` soit passé
            etat["vivant"] = False
            return False

    def catalogue(nouveau) -> None:
        etat["catalogue"] = nouveau.catalog_version
        sur_catalogue(nouveau)
        if vivant():
            dlg.update_catalog_version(nouveau.catalog_version)

    def launcher(version, url, asset_url="", asset_sha256="", gazette="") -> None:
        # Tous les arguments sont DÉCLARÉS : PyQt tronque en silence ceux qu'un slot
        # n'a pas, et l'empreinte SHA-256 partirait vide (tests/test_notif_update.py).
        sur_launcher(version, url, asset_url, asset_sha256, gazette)
        etat["launcher"] = version

    def jeux(nombre: int) -> None:
        etat["jeux"] = nombre

    def fin() -> None:
        if not vivant():
            return
        # Hors ligne, l'absence de catalogue ressemble à un catalogue à jour.
        if not en_ligne():
            dlg.show_update_status(tr("Hors ligne : vérifiez la connexion, puis réessayez."), success=False)
            return
        # Chaque nouveauté sur sa ligne : un message n'efface pas l'autre.
        changes = []
        if etat["launcher"]:
            changes.append(tr("Launcher v{} disponible !").format(etat["launcher"]))
        if etat["catalogue"]:
            changes.append(tr("Liste des jeux mise à jour."))
        if etat["jeux"]:
            changes.append(trn(etat["jeux"], "1 jeu a une mise à jour disponible",
                               "{} jeux ont une mise à jour disponible").format(etat["jeux"]))
        if changes:
            dlg.show_update_status("\n".join(changes))
        elif url_launcher() or dlg.jeux_a_mettre_a_jour():
            # Une mise à jour déjà connue attend (launcher annoncé, jeu pas
            # encore mis à jour) : « Tout est à jour » serait faux.
            dlg.show_update_status(tr("Catalogue déjà à jour"))
        else:
            dlg.show_update_status(tr("Tout est à jour"))

    checker.catalog_updated.connect(catalogue)
    checker.launcher_update.connect(launcher)
    checker.update_counts.connect(jeux)
    checker.finished.connect(fin)
    checker.start()
