"""Tests pour src/core/system_checks.py — prérequis système (sans Qt)."""

from src.core.system_checks import (
    VCREDIST_URL, check_vcredist_x86, invalidate_vcredist_cache,
)


class TestInvalidationDuCache:
    """Le résultat est mémorisé pour le lancement des jeux, mais il est
    maintenant AFFICHÉ : figé, il mentirait à qui vient d'installer le paquet."""

    def test_le_cache_est_bien_vide(self):
        check_vcredist_x86()
        assert check_vcredist_x86.cache_info().currsize == 1
        invalidate_vcredist_cache()
        assert check_vcredist_x86.cache_info().currsize == 0

    def test_idempotent(self):
        invalidate_vcredist_cache()
        invalidate_vcredist_cache()  # ne doit pas lever sur un cache déjà vide
        assert check_vcredist_x86.cache_info().currsize == 0


class TestUrlDuCorrectif:
    def test_https_et_officielle(self):
        """Elle vit à côté du test qui détecte le manque : les deux ne doivent
        pas pouvoir diverger (elle était dupliquée dans la couche UI)."""
        assert VCREDIST_URL.startswith("https://")
        assert "vc_redist" in VCREDIST_URL
