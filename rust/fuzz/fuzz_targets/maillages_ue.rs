//! Les modèles de HP1 à HP3 : le premier octet choisit le format et la taille de la table des noms.
#![no_main]

use lecteurs_ea::maillages_ue::{MaillageUe1, MaillageUe2};
use libfuzzer_sys::fuzz_target;

fuzz_target!(|donnees: &[u8]| {
    let Some((&tete, corps)) = donnees.split_first() else { return };
    let noms = usize::from(tete & 0x7F);
    if tete & 0x80 == 0 {
        if let Ok(m) = MaillageUe1::lire(corps, 0, corps.len(), noms) {
            // Ce qui est rendu se tient : faces et influences dans leurs tableaux.
            assert!(m.faces.iter().all(|f| f.sommets.iter().all(|&s| s < m.points.len()) && f.materiau < m.materiaux.len()));
            assert!(m.influences.iter().all(|i| i.point < m.points.len() && i.os < m.os.len()));
        }
    } else if let Ok(m) = MaillageUe2::lire(corps, 0, corps.len(), noms) {
        assert!(m.faces.iter().all(|f| f.sommets.iter().all(|&s| s < m.points.len()) && f.materiau < m.materiaux.len()));
        assert!(m.influences.iter().all(|i| i.point < m.points.len() && i.os < m.os.len()));
    }
});
