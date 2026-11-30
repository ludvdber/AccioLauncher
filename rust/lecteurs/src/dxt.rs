//! Le décodage DXT1 et DXT5 (BC1, BC3) des textures d'EA et d'Unreal 2, vers B V R A (l'ordre de
//! `QImage.Format_ARGB32` en mémoire). Mêmes octets que le décodeur Python d'avant
//! (`src/core/images_ea.py`, 2026-11-16), lui-même vérifié contre un décodage de manuel.
//!
//! Un bloc de 4 × 4 pixels : deux couleurs 5-6-5, deux teintes déduites (ou, en DXT1 quand
//! c0 ≤ c1, leur moyenne et un noir transparent), 16 indices de 2 bits ; en DXT5, huit octets
//! d'alpha devant : deux alphas, six déduits (ou quatre, puis 0 et 255 quand a0 ≤ a1), 16 indices
//! de 3 bits.

use crate::{erreur, Resultat};

fn cinq(v: u16) -> u8 {
    let v = (v & 31) as u8;
    (v << 3) | (v >> 2)
}

fn six(v: u16) -> u8 {
    let v = (v & 63) as u8;
    (v << 2) | (v >> 4)
}

/// Les quatre couleurs B V R A d'un bloc.
fn couleurs(b: &[u8], dxt1: bool) -> [[u8; 4]; 4] {
    let c0 = u16::from_le_bytes([b[0], b[1]]);
    let c1 = u16::from_le_bytes([b[2], b[3]]);
    let e0 = [cinq(c0), six(c0 >> 5), cinq(c0 >> 11)];
    let e1 = [cinq(c1), six(c1 >> 5), cinq(c1 >> 11)];
    let canal = |f: fn(u16, u16) -> u16| -> [u8; 3] {
        [0, 1, 2].map(|k| f(u16::from(e0[k]), u16::from(e1[k])) as u8)
    };
    let opaque = |c: [u8; 3]| [c[0], c[1], c[2], 255];
    if !dxt1 || c0 > c1 {
        [
            opaque(e0),
            opaque(e1),
            opaque(canal(|a, b| (2 * a + b) / 3)),
            opaque(canal(|a, b| (a + 2 * b) / 3)),
        ]
    } else {
        [opaque(e0), opaque(e1), opaque(canal(|a, b| (a + b) / 2)), [0, 0, 0, 0]]
    }
}

/// Les huit alphas d'un bloc DXT5 et ses 16 indices (3 bits chacun, pixel 0 en bas).
fn alphas(b: &[u8]) -> ([u8; 8], u64) {
    let (a0, a1) = (u16::from(b[0]), u16::from(b[1]));
    let mut v = [b[0], b[1], 0, 0, 0, 0, 0, 255];
    if a0 > a1 {
        for i in 1..7u16 {
            v[usize::from(i) + 1] = (((7 - i) * a0 + i * a1) / 7) as u8;
        }
    } else {
        for i in 1..5u16 {
            v[usize::from(i) + 1] = (((5 - i) * a0 + i * a1) / 5) as u8;
        }
    }
    let mut indices = [0u8; 8];
    indices[..6].copy_from_slice(&b[2..8]);
    (v, u64::from_le_bytes(indices))
}

/// Pixels B V R A d'une image DXT (côtés multiples de 4) ; erreur si les données sont trop courtes.
/// Les octets au-delà de la dernière ligne de blocs sont ignorés.
pub fn decoder(donnees: &[u8], largeur: usize, hauteur: usize, dxt1: bool) -> Resultat<Vec<u8>> {
    if largeur % 4 != 0 || hauteur % 4 != 0 {
        return erreur("côtés DXT non multiples de 4");
    }
    let pas = if dxt1 { 8 } else { 16 };
    let (bx, by) = (largeur / 4, hauteur / 4);
    let n = bx.checked_mul(by).and_then(|n| n.checked_mul(pas));
    if n.is_none_or(|n| donnees.len() < n) {
        return erreur("image DXT tronquée");
    }
    let mut sortie = vec![0u8; largeur * hauteur * 4];
    for (i, bloc) in donnees.chunks_exact(pas).take(bx * by).enumerate() {
        let (x0, y0) = ((i % bx) * 4, (i / bx) * 4);
        let teintes = couleurs(&bloc[pas - 8..], dxt1);
        let alpha = (!dxt1).then(|| alphas(bloc));
        for y in 0..4 {
            let rangee = bloc[pas - 4 + y];
            for x in 0..4 {
                let mut px = teintes[usize::from((rangee >> (2 * x)) & 3)];
                if let Some((valeurs, indices)) = alpha {
                    px[3] = valeurs[((indices >> (3 * (4 * y + x))) & 7) as usize];
                }
                let o = ((y0 + y) * largeur + x0 + x) * 4;
                sortie[o..o + 4].copy_from_slice(&px);
            }
        }
    }
    Ok(sortie)
}

/// Vrai si un pixel B V R A au moins a un alpha sous 128 (une texture à trous : cheveux, cils).
pub fn a_de_la_transparence(pixels: &[u8]) -> bool {
    pixels.chunks_exact(4).any(|p| p[3] < 128)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dxt1_quatre_teintes_et_trois_teintes() {
        // c0 = rouge pur (0xF800) > c1 = bleu pur (0x001F) : 4 teintes ; indices 0, 1, 2, 3 sur la ligne 0.
        let bloc = [0x00, 0xF8, 0x1F, 0x00, 0b1110_0100, 0, 0, 0];
        let px = decoder(&bloc, 4, 4, true).unwrap();
        assert_eq!(&px[0..4], &[0, 0, 255, 255]);
        assert_eq!(&px[4..8], &[255, 0, 0, 255]);
        assert_eq!(&px[8..12], &[85, 0, 170, 255]);
        assert_eq!(&px[12..16], &[170, 0, 85, 255]);
        // Couleurs échangées (c0 < c1) : moyenne puis noir transparent.
        let bloc = [0x1F, 0x00, 0x00, 0xF8, 0b1110_0100, 0, 0, 0];
        let px = decoder(&bloc, 4, 4, true).unwrap();
        assert_eq!(&px[8..12], &[127, 0, 127, 255]);
        assert_eq!(&px[12..16], &[0, 0, 0, 0]);
        assert!(a_de_la_transparence(&px));
    }

    #[test]
    fn dxt5_alphas_huit_et_six() {
        let mut bloc = [0u8; 16];
        bloc[0] = 255;
        bloc[1] = 0;
        bloc[2] = 0b0000_1010; // pixel 0 : 2 ; pixel 1 : 1
        let px = decoder(&bloc, 4, 4, false).unwrap();
        assert_eq!(px[3], 218); // (6 × 255 + 0) / 7
        assert_eq!(px[7], 0);
        bloc[0] = 0;
        bloc[1] = 255;
        bloc[2] = 0b0011_1110; // pixel 0 : 6 (0), pixel 1 : 7 (255)
        let px = decoder(&bloc, 4, 4, false).unwrap();
        assert_eq!((px[3], px[7]), (0, 255));
    }

    #[test]
    fn tronquee_ou_cotes_impairs_refuses() {
        assert!(decoder(&[0; 8], 8, 8, true).is_err());
        assert!(decoder(&[0; 16], 8, 4, false).is_err());
        assert!(decoder(&[0; 64], 6, 4, true).is_err());
        assert_eq!(decoder(&[0; 16], 8, 4, true).unwrap().len(), 8 * 4 * 4);
    }

    #[test]
    fn lignes_des_blocs_a_leur_place() {
        // Deux blocs côte à côte (8 × 4) : le premier rouge, le second bleu, indice 0 partout.
        let rouge = [0x00, 0xF8, 0, 0, 0, 0, 0, 0];
        let bleu = [0x1F, 0x00, 0, 0, 0, 0, 0, 0];
        let px = decoder(&[rouge, bleu].concat(), 8, 4, true).unwrap();
        for y in 0..4 {
            assert_eq!(&px[(y * 8) * 4..(y * 8) * 4 + 4], &[0, 0, 255, 255]);
            assert_eq!(&px[(y * 8 + 4) * 4..(y * 8 + 4) * 4 + 4], &[255, 0, 0, 255]);
        }
    }
}
