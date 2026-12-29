#![no_main]
//! Les `.ccd` de Quidditch : ni panique ni lecture hors du tampon, conteneur ouvert ou non.
use lecteurs_ea::ccd;
use libfuzzer_sys::fuzz_target;

fuzz_target!(|donnees: &[u8]| {
    if let Ok(brut) = ccd::ouvrir(donnees) {
        let _ = ccd::images(&brut, 4);
    }
    let _ = ccd::textes(donnees, &[1, 2]);
    let _ = ccd::images(donnees, 2);
});
