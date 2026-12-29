"""Les téléchargements d'archives restés en plan avant la 1.6.3 (`restes_archives`)."""

from src.core.restes_archives import nettoyer


def _poser(cache, *noms: str) -> None:
    for nom in noms:
        (cache / nom).write_bytes(b"x" * 10)


def test_les_morceaux_et_leurs_volumes_partent(tmp_path):
    _poser(tmp_path, "hp5_v1.12.7z.001", "hp5_v1.12.7z.002.part", "hp1_v1.10.7z.part")
    assert nettoyer(tmp_path, {"hp1", "hp5"}) == 30
    assert not list(tmp_path.iterdir())


def test_ce_qui_sert_encore_reste(tmp_path):
    """Une archive entière s'importe, un paquet d'import se reprend, le reste du cache n'est pas à nous."""
    gardes = ("hp5_v1.12.7z.001", "hp5_v1.12.7z.002", "hp3_v1.10.7z", "paquet.7z.part", "inconnu_v1.0.7z.part",
              "hp3_trailer.mp4.part")
    _poser(tmp_path, *gardes)
    assert nettoyer(tmp_path, {"hp3", "hp5"}) == 0
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(gardes)


def test_un_fichier_verrouille_ne_bloque_pas_les_autres(tmp_path, monkeypatch):
    from pathlib import Path
    _poser(tmp_path, "hp1_v1.10.7z.part", "hp2_v1.10.7z.part")
    vrai = Path.unlink

    def unlink(self, missing_ok=False):
        if self.name.startswith("hp1"):
            raise PermissionError(32, "utilisé par un autre processus")
        vrai(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    assert nettoyer(tmp_path, {"hp1", "hp2"}) == 10
    assert [p.name for p in tmp_path.iterdir()] == ["hp1_v1.10.7z.part"]


def test_un_cache_absent_ne_leve_rien(tmp_path):
    assert nettoyer(tmp_path / "absent", {"hp1"}) == 0
