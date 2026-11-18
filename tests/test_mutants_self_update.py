"""Tests qui tuent les mutants SURVIVANTS de `self_update` (audit du 2026-11-18).

L'auto-mise à jour REMPLACE le programme. Trois choses qu'aucun test ne tenait :
- depuis les SOURCES, jamais d'AppImage « courante », même si `$APPIMAGE` est posé
  (le mutant laissait remplacer le fichier que désigne une variable d'environnement) ;
- la nouvelle AppImage est exécutable pour tous (0o755), pas un cran de travers ;
- la relance part dans sa PROPRE session, détachée du launcher qui se ferme.
"""

import subprocess
import sys

import pytest

from src.core import self_update

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="AppImage et /bin/sh : Linux")


class TestAppImageCourante:
    def test_depuis_les_sources_jamais(self, tmp_path, monkeypatch):
        """L67 : pas gelé → None, même avec `$APPIMAGE` qui désigne un vrai fichier."""
        faux = tmp_path / "AccioLauncher.AppImage"
        faux.write_bytes(b"x")
        monkeypatch.setenv("APPIMAGE", str(faux))
        monkeypatch.delattr(sys, "frozen", raising=False)
        assert self_update.appimage_courante() is None

    def test_gele_avec_appimage(self, tmp_path, monkeypatch):
        faux = tmp_path / "AccioLauncher.AppImage"
        faux.write_bytes(b"x")
        monkeypatch.setenv("APPIMAGE", str(faux))
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        assert self_update.appimage_courante() == faux


class TestRemplacement:
    def test_la_nouvelle_appimage_est_en_0755(self, tmp_path, monkeypatch):
        """L328."""
        cible = tmp_path / "AccioLauncher.AppImage"
        cible.write_bytes(b"ancienne")
        cible.chmod(0o700)
        nouvelle = tmp_path / "telechargee.AppImage"
        nouvelle.write_bytes(b"nouvelle")
        monkeypatch.setattr(self_update, "appimage_courante", lambda: cible)
        monkeypatch.setattr(self_update, "_relancer_apres_la_fin", lambda commande: True)
        assert self_update._remplacer_l_appimage(nouvelle)
        assert cible.read_bytes() == b"nouvelle"
        assert cible.stat().st_mode & 0o7777 == 0o755


class TestRelance:
    def test_dans_sa_propre_session(self, monkeypatch):
        """L306 : `start_new_session=True` : la relance survit à la fermeture du launcher."""
        vus: list[dict] = []

        class _Popen:
            def __init__(self, args, **kw):
                vus.append(kw)
        monkeypatch.setattr(subprocess, "Popen", _Popen)
        assert self_update._relancer_apres_la_fin(["/bin/true"])
        (kw,) = vus
        assert kw["start_new_session"] is True and kw["close_fds"] is True
        assert kw["stdin"] is subprocess.DEVNULL


class TestEchecsAnnonces:
    def test_relance_impossible_dit_non(self, monkeypatch):
        """L309 : si `/bin/sh` ne part pas, « non » : sinon le launcher se ferme en croyant revenir."""
        def refuse(*a, **kw):
            raise OSError("pas de /bin/sh")
        monkeypatch.setattr(subprocess, "Popen", refuse)
        assert self_update._relancer_apres_la_fin(["/bin/true"]) is False

    def test_sans_appimage_rien_a_remplacer(self, tmp_path, monkeypatch):
        """L324 : pas d'AppImage courante → « non », et le téléchargement reste où il est."""
        nouvelle = tmp_path / "telechargee.AppImage"
        nouvelle.write_bytes(b"nouvelle")
        monkeypatch.setattr(self_update, "appimage_courante", lambda: None)
        assert self_update._remplacer_l_appimage(nouvelle) is False
        assert nouvelle.exists()
