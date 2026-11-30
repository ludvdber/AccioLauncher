"""Le module natif du launcher : les lecteurs Rust des formats d'EA (rust/lecteurs)."""

Point = tuple[float, float, float]
UV = tuple[float, float]

def lire_fpm(donnees: bytes, decalage: int = 0, hausse: float = 0.0, exclure: str = "",
             ) -> tuple[list[Point], list[tuple[tuple[int, int, int], tuple[UV, UV, UV], str]]]:
    """Points et triangles (sommets, UV, texture) du niveau de détail 0 d'un FPM4 ou FPM8 ;
    ValueError si le fichier ne se lit pas comme relevé."""

def decoder_dxt(donnees: bytes, largeur: int, hauteur: int, dxt1: bool) -> bytes:
    """Pixels B V R A d'une image DXT1 ou DXT5 (côtés multiples de 4) ; ValueError si tronquée."""

def a_de_la_transparence(pixels: bytes) -> bool:
    """Vrai si un pixel B V R A au moins a un alpha sous 128."""
