//! La partie de Quidditch : des octets quelconques donnent une erreur, jamais une panique.
#![no_main]

use lecteurs_ea::partie_qwc::{Partie, CARTES_PAR_GROUPE};
use libfuzzer_sys::fuzz_target;

fuzz_target!(|donnees: &[u8]| {
    if let Ok(p) = Partie::lire(donnees) {
        // Chaque carte rendue existe ; chaque entrée tient dans le fichier.
        assert!(p.cartes().iter().all(|&(g, r)| r < CARTES_PAR_GROUPE[usize::from(g)]));
        assert!(p.entrees.iter().all(|e| e.position + usize::from(e.nombre) * usize::from(e.taille) <= donnees.len()));
        let _ = (p.defis(), p.cartes_gagnees(), p.records_battus());
    }
});
