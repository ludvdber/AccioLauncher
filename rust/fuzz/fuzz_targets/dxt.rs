//! Le décodage DXT1 et DXT5 : les deux premiers octets donnent les côtés (multiples de 4, 64 au plus), le troisième
//! le format. Une image décodée a exactement 4 octets par pixel.
#![no_main]

use lecteurs_ea::dxt::decoder;
use libfuzzer_sys::fuzz_target;

fuzz_target!(|donnees: &[u8]| {
    let [l, h, f, reste @ ..] = donnees else { return };
    let (largeur, hauteur) = (4 * usize::from(l % 17), 4 * usize::from(h % 17));
    if let Ok(pixels) = decoder(reste, largeur, hauteur, f & 1 == 1) {
        assert_eq!(pixels.len(), 4 * largeur * hauteur);
    }
});
