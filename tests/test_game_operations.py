"""L'orchestrateur des mises à jour et des réparations : une opération à la fois, et rien qui fuit d'une à l'autre.

Le parcours complet (comparer, télécharger, poser) est dans `test_remise`, dont ce fichier reprend le petit jeu.
"""

import pytest

pytest.importorskip("pytestqt")

from src.core.game_manager import GameState  # noqa: E402
from tests.test_remise import FauxTelechargeur, _relever, jeu  # noqa: E402, F401

CHAMPS = ("_active_game", "_remise", "_phase", "_reglages_gardes", "derniere_progression")


def _propre(operations) -> bool:
    return not any(getattr(operations, champ) for champ in CHAMPS) and not operations.is_busy


def _lancer_bloquee(jeu, qtbot):  # noqa: F811
    """Une mise à jour arrêtée au milieu de son téléchargement."""
    operations, _manager, game, _racine = jeu
    _relever()
    FauxTelechargeur.bloquer = True
    operations.mettre_a_jour(game)
    qtbot.waitUntil(lambda: bool(FauxTelechargeur.recus), timeout=8000)


def test_qui_ecoute_voit_une_operation_en_cours(jeu, qtbot):  # noqa: F811
    """Parcours du 2026-09-30 : `state_changed` partait AVANT la création du fil, et la barre du bas restait cachée."""
    operations, _manager, game, _racine = jeu
    vus: list[bool] = []
    operations.state_changed.connect(lambda: vus.append(operations.is_busy))
    operations.mettre_a_jour(game)
    assert vus == [True]


def test_une_seule_operation_a_la_fois(jeu, qtbot):  # noqa: F811
    _lancer_bloquee(jeu, qtbot)
    operations, _manager, game, _racine = jeu
    premiere, messages = operations._remise, []
    operations.status_message.connect(messages.append)
    operations.repair(game)
    operations.mettre_a_jour(game)
    assert operations._remise is premiere
    assert len(messages) == 2 and all("déjà en cours" in m for m in messages)


def test_un_import_en_cours_compte_comme_une_operation(jeu):  # noqa: F811
    operations, _manager, game, _racine = jeu
    operations.importe = game
    assert operations.is_busy and operations.active_game is game
    operations.mettre_a_jour(game)
    assert operations._remise is None


def test_annuler_ne_laisse_rien_et_garde_le_jeu(jeu, qtbot):  # noqa: F811
    """Annuler une MISE À JOUR ne fait pas croire à une désinstallation : l'état est relu, pas forcé."""
    _lancer_bloquee(jeu, qtbot)
    operations, manager, game, _racine = jeu
    operations.cancel_download()
    assert _propre(operations) and manager.get_state(game.id) == GameState.INSTALLED


def test_un_fil_sourd_se_gare_et_bloque_la_relance(jeu, qtbot, monkeypatch):  # noqa: F811
    """Un fil bloqué sur le réseau tient encore le dossier de travail (audit du 2026-10-29) : il n'est pas détruit
    vivant, et le même jeu ne repart qu'à sa vraie fin."""
    _lancer_bloquee(jeu, qtbot)
    operations, _manager, game, _racine = jeu
    sourd = operations._remise
    monkeypatch.setattr(sourd, "wait", lambda _ms: False)
    monkeypatch.setattr(sourd, "cancel", lambda: None)
    operations.cancel_download()
    assert operations._zombies == [sourd] and _propre(operations)

    messages: list[str] = []
    operations.status_message.connect(messages.append)
    operations.mettre_a_jour(game)
    assert operations._remise is None and "déjà en cours" in messages[0]

    FauxTelechargeur.bloquer = False
    qtbot.waitUntil(lambda: operations._zombies == [], timeout=8000)


def test_un_programme_disparu_apres_la_pose_se_dit(jeu, qtbot):  # noqa: F811
    """Le plus souvent, un antivirus l'a retiré : le jeu ne passe pas pour installé."""
    operations, manager, game, racine = jeu
    (racine / "Game.exe").unlink()
    with qtbot.waitSignal(operations.operation_error, timeout=1000) as recu:
        assert not operations._conclure(game, "2.0", {})
    assert "antivirus" in recu.args[1]
    assert manager.get_state(game.id) == GameState.NOT_INSTALLED
    assert manager.installed_version(game.id) == "1.0"


def test_sans_table_l_operation_ne_part_pas(jeu, qtbot, monkeypatch):  # noqa: F811
    from src.core import import_preparation
    operations, _manager, game, _racine = jeu
    monkeypatch.setattr(import_preparation, "table_du_jeu", lambda _g: None)
    with qtbot.waitSignal(operations.operation_error, timeout=1000) as recu:
        operations.repair(game)
    assert "Vérifiez votre connexion" in recu.args[1] and _propre(operations)
