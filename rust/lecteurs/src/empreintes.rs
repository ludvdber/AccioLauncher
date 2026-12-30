//! Les empreintes SHA-256 d'une liste de fichiers, sur plusieurs cœurs.
//!
//! L'import d'une copie (« Apportez votre copie », 1.6) compare chaque fichier du joueur à ceux du jeu par leur
//! SHA-256, puis revérifie chaque fichier posé : des milliers de fichiers, plusieurs gigaoctets. Chaque fil prend le
//! fichier suivant de la liste (les plus gros d'abord, pour finir ensemble) et le lit par blocs. Le [`Suivi`],
//! partagé, dit combien d'octets sont lus et quel fichier, et porte l'annulation : un fil la voit à chaque bloc.
//!
//! Un fichier illisible donne son erreur à sa place, les autres continuent.

use std::fs::File;
use std::io::{ErrorKind, Read};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering};
use std::sync::Mutex;
use std::thread;

use sha2::{Digest, Sha256};

/// La taille d'un bloc lu : assez grande pour qu'un disque lise d'un trait, assez petite pour que l'annulation
/// réponde vite. Sous Miri, qui interprète chaque instruction : de petits blocs, le même chemin.
const BLOC: usize = if cfg!(miri) { 1 << 12 } else { 1 << 20 };

/// L'empreinte d'un fichier lu jusqu'au bout.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Empreinte {
    pub sha256: [u8; 32],
    pub taille: u64,
}

impl Empreinte {
    /// Le SHA-256 en hexadécimal minuscule, comme `hashlib` et les tables d'empreintes.
    pub fn hex(&self) -> String {
        self.sha256.iter().map(|o| format!("{o:02x}")).collect()
    }
}

/// Ce que les fils montrent pendant le travail, et l'annulation.
#[derive(Debug, Default)]
pub struct Suivi {
    fait: AtomicU64,
    annule: AtomicBool,
    courant: Mutex<String>,
}

impl Suivi {
    /// Les octets lus jusqu'ici, tous fichiers confondus.
    pub fn fait(&self) -> u64 {
        self.fait.load(Ordering::Relaxed)
    }

    /// Le dernier fichier commencé.
    pub fn courant(&self) -> String {
        self.courant.lock().map(|c| c.clone()).unwrap_or_default()
    }

    pub fn annuler(&self) {
        self.annule.store(true, Ordering::Relaxed);
    }

    pub fn annule(&self) -> bool {
        self.annule.load(Ordering::Relaxed)
    }

    fn commencer(&self, chemin: &Path) {
        if let Ok(mut c) = self.courant.lock() {
            *c = chemin.display().to_string();
        }
    }
}

/// L'erreur rendue à la place d'un fichier quand le travail a été annulé.
pub const ANNULE: &str = "annulé";

/// L'empreinte d'un fichier, lu par blocs ; s'arrête sur une annulation.
pub fn empreinte(chemin: &Path, suivi: &Suivi) -> Result<Empreinte, String> {
    let mut fichier = File::open(chemin).map_err(|e| format!("{} : {e}", chemin.display()))?;
    let mut h = Sha256::new();
    let mut taille = 0u64;
    let mut tampon = vec![0u8; BLOC];
    loop {
        if suivi.annule() {
            return Err(ANNULE.to_string());
        }
        let n = match fichier.read(&mut tampon) {
            Ok(0) => break,
            Ok(n) => n,
            Err(e) if e.kind() == ErrorKind::Interrupted => continue,
            Err(e) => return Err(format!("{} : {e}", chemin.display())),
        };
        h.update(&tampon[..n]);
        taille += n as u64;
        suivi.fait.fetch_add(n as u64, Ordering::Relaxed);
    }
    Ok(Empreinte { sha256: h.finalize().into(), taille })
}

/// Le nombre de fils par défaut : les cœurs de la machine, au plus 8 (au-delà, le disque ne suit plus).
pub fn fils_par_defaut() -> usize {
    thread::available_parallelism().map_or(4, |n| n.get()).clamp(1, 8)
}

/// Le résultat de chaque fichier, dans l'ordre donné : son empreinte ou son erreur.
pub type Resultats = Vec<Result<Empreinte, String>>;

/// Les empreintes de `chemins`, dans leur ordre, calculées par `fils` fils (0 : [`fils_par_defaut`]).
pub fn empreintes(chemins: &[PathBuf], fils: usize, suivi: &Suivi) -> Resultats {
    let fils = if fils == 0 { fils_par_defaut() } else { fils }.min(chemins.len().max(1));
    // Les plus gros d'abord : le dernier fil ne finit pas seul sur un fichier de plusieurs gigaoctets.
    let mut ordre: Vec<usize> = (0..chemins.len()).collect();
    let taille = |i: &usize| std::fs::metadata(&chemins[*i]).map_or(0, |m| m.len());
    ordre.sort_by_cached_key(|i| std::cmp::Reverse(taille(i)));
    let suivant = AtomicUsize::new(0);
    let resultats: Vec<Mutex<Option<Result<Empreinte, String>>>> = chemins.iter().map(|_| Mutex::new(None)).collect();
    thread::scope(|s| {
        for _ in 0..fils {
            s.spawn(|| loop {
                let rang = suivant.fetch_add(1, Ordering::Relaxed);
                let Some(&i) = ordre.get(rang) else { break };
                let chemin = &chemins[i];
                suivi.commencer(chemin);
                let r = if suivi.annule() { Err(ANNULE.to_string()) } else { empreinte(chemin, suivi) };
                if let Ok(mut place) = resultats[i].lock() {
                    *place = Some(r);
                }
            });
        }
    });
    resultats.into_iter().map(|m| m.into_inner().ok().flatten().unwrap_or_else(|| Err(ANNULE.to_string()))).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn dossier(nom: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("accio-empreintes-{nom}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn les_empreintes_connues() {
        let d = dossier("connues");
        let vide = d.join("vide");
        let abc = d.join("abc");
        let gros = d.join("gros");
        std::fs::write(&vide, b"").unwrap();
        std::fs::write(&abc, b"abc").unwrap();
        // Plus de deux blocs : la lecture par morceaux donne la même empreinte que d'un trait.
        let contenu: Vec<u8> = (0..(2 * BLOC + 12_345)).map(|i| (i * 31 % 251) as u8).collect();
        std::fs::write(&gros, &contenu).unwrap();
        let suivi = Suivi::default();
        let r = empreintes(&[vide, abc, gros.clone(), d.join("absent")], 3, &suivi);
        assert_eq!(r[0].as_ref().unwrap().hex(), "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
        assert_eq!(r[1].as_ref().unwrap().hex(), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
        let attendu: [u8; 32] = Sha256::digest(&contenu).into();
        assert_eq!(r[2].as_ref().unwrap(), &Empreinte { sha256: attendu, taille: contenu.len() as u64 });
        assert!(r[3].as_ref().unwrap_err().contains("absent"), "un fichier illisible donne son erreur à sa place");
        assert_eq!(suivi.fait(), 3 + contenu.len() as u64);
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn une_annulation_arrete_tout() {
        let d = dossier("annulation");
        let f = d.join("f");
        std::fs::write(&f, b"contenu").unwrap();
        let suivi = Suivi::default();
        suivi.annuler();
        let r = empreintes(&[f.clone(), f], 2, &suivi);
        assert!(r.iter().all(|e| e.as_ref().unwrap_err() == ANNULE));
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn une_liste_vide() {
        assert!(empreintes(&[], 0, &Suivi::default()).is_empty());
    }
}
