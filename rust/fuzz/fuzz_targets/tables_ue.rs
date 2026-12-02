//! Les tables d'un paquet Unreal : des octets quelconques donnent une erreur, jamais une panique.
#![no_main]

use lecteurs_ea::paquet_ue::Tables;
use libfuzzer_sys::fuzz_target;

fuzz_target!(|donnees: &[u8]| {
    if let Ok(t) = Tables::lire(donnees) {
        // Tout nom d'import ou d'export se résout dans la table (indices `-n..n`, comme Python).
        let n = t.noms.len() as i64;
        assert!(t.imports.iter().all(|i| (-n..n).contains(&i.nom)));
        assert!(t.exports.iter().all(|e| (-n..n).contains(&e.nom)));
    }
});
