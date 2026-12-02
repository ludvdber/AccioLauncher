//! Les animations de HP1 à HP3 : une animation lue a des clés qui se décodent toutes (ses bornes ont été
//! vérifiées à la lecture).
#![no_main]

use lecteurs_ea::maillages_ue::Repere;
use lecteurs_ea::ue::{cles_ue1, cles_ue2, AnimationUe1, AnimationUe2};
use libfuzzer_sys::fuzz_target;

fuzz_target!(|donnees: &[u8]| {
    let Some((&tete, corps)) = donnees.split_first() else { return };
    let noms = usize::from(tete & 0x7F);
    if tete & 0x80 == 0 {
        if let Ok(a) = AnimationUe1::lire(corps, 0, corps.len(), noms) {
            for m in &a.mouvements {
                assert!(cles_ue1(corps, a.rotations.0, a.positions.0, a.temps.0, &m.pistes).is_ok());
            }
        }
    } else if let Ok(a) = AnimationUe2::lire(corps, 0, corps.len(), noms) {
        let repere = Repere { rotation: [0.0, 0.0, 0.0, 1.0], echelle: 1.0, origine: [0.0; 3] };
        for m in &a.mouvements {
            let racines: Vec<bool> = m.os.iter().map(|&r| r == 0).collect();
            assert!(cles_ue2(corps, &m.pistes, &racines, f64::from(m.cadence), &repere).is_ok());
        }
    }
});
