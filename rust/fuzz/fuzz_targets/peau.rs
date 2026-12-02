//! La pose d'un modèle : des os et des influences quelconques sont refusés ou posés, jamais une panique ; chaque
//! point posé est rendu.
#![no_main]

use lecteurs_ea::peau::{monde, Influence, Os, Peau};
use libfuzzer_sys::fuzz_target;

fn reel(o: &[u8]) -> f64 {
    f64::from(i8::from_le_bytes([o[0]])) / 16.0
}

fuzz_target!(|donnees: &[u8]| {
    let Some((&n, reste)) = donnees.split_first() else { return };
    let (nb_os, nb_points) = (usize::from(n & 0x0F), usize::from(n >> 4));
    let (os_brut, reste) = reste.split_at(reste.len().min(8 * nb_os));
    let os: Vec<Os> = os_brut
        .as_chunks::<8>()
        .0
        .iter()
        .map(|o| Os {
            rotation: [reel(&o[0..]), reel(&o[1..]), reel(&o[2..]), reel(&o[3..])],
            position: [reel(&o[4..]), reel(&o[5..]), reel(&o[6..])],
            parent: usize::from(o[7] & 0x0F),
        })
        .collect();
    let influences: Vec<Influence> = reste
        .as_chunks::<4>()
        .0
        .iter()
        .map(|i| Influence {
            point: usize::from(i[0] & 0x0F),
            os: usize::from(i[1] & 0x0F),
            poids: reel(&i[2..]),
            local: [reel(&i[3..]), 0.0, 1.0],
        })
        .collect();
    let repos = vec![[1.0, 2.0, 3.0]; nb_points];
    if let Ok(peau) = Peau::new(os, influences, repos, [0.5; 3], [2.0; 3]) {
        let pose = monde(&peau.os, |r| (r == 1).then_some([0.0, 0.0, 0.6, 0.8]), |_| None);
        assert_eq!(peau.points(&pose, Some([0.0, 0.0, 0.0, 1.0])).len(), nb_points);
    }
});
