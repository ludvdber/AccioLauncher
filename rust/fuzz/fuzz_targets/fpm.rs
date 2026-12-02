//! Les modèles FPM de HP5 et HP6.
#![no_main]

use lecteurs_ea::fpm::Modele;
use libfuzzer_sys::fuzz_target;

fuzz_target!(|donnees: &[u8]| {
    if let Ok(m) = Modele::lire(donnees) {
        assert!(m.triangles.iter().all(|t| t.sommets.iter().all(|&s| s < m.points.len())));
        assert!(m.triangles.iter().all(|t| t.texture.is_none_or(|i| i < m.textures.len())));
    }
});
