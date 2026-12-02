//! Les images à palette de HP1 à HP3 (256 couleurs) en pixels B V R A.

/// Une couleur de palette : rouge, vert, bleu (l'alpha de la palette ne sert pas).
pub type Couleur = [u8; 3];

/// Les pixels B V R A de `indices` (un octet par pixel). Un indice hors de la palette est noir et
/// transparent ; si `masquee`, l'indice 0 est transparent ; tout le reste est opaque.
pub fn bgra(indices: &[u8], palette: &[Couleur], masquee: bool) -> Vec<u8> {
    let mut table = [[0u8; 4]; 256];
    for (i, &[r, v, b]) in palette.iter().take(256).enumerate() {
        table[i] = [b, v, r, if masquee && i == 0 { 0 } else { 255 }];
    }
    indices.iter().flat_map(|&i| table[usize::from(i)]).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn couleurs_et_transparence() {
        let palette = [[10, 20, 30], [40, 50, 60]];
        assert_eq!(bgra(&[1, 0, 2], &palette, false), vec![60, 50, 40, 255, 30, 20, 10, 255, 0, 0, 0, 0]);
        assert_eq!(bgra(&[0], &palette, true), vec![30, 20, 10, 0]);
        assert!(bgra(&[], &palette, true).is_empty());
    }
}
