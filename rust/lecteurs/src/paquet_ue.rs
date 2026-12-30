//! Les tables d'un paquet Unreal 1 ou 2 (HP1 à HP3, et leurs sauvegardes) : noms, imports, exports.
//!
//! Format décrit en tête de `src/core/textures_ue1.py`, qui appelle ce lecteur et lit les objets à
//! la demande. Les noms des imports et des exports restent des indices dans la table des noms,
//! vérifiés (`-n..n`, comme l'indexation de Python qui les résout).

use crate::ue::lecteur;
use crate::{erreur, Octets, Resultat};

const SIGNATURE: u32 = 0x9E2A_83C1;
/// Plus vieille version lue (HP1 : 76).
const VERSION_MIN: u32 = 63;
/// Place réservée d'avance dans une table : au-delà elle grandit avec ce qui se lit, jamais sur la foi d'un compteur.
const RESERVE: usize = 1 << 14;
/// Plus long nom de la table (avec son zéro final).
const NOM_MAX: i64 = 1024;

/// Un import : l'objet qui le contient (son paquet…), puis l'indice de son nom.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Import {
    pub dans: i32,
    pub nom: i64,
}

/// Un export : classe et parent (références d'objets), nom, drapeaux, taille et position de ses
/// données (position 0 sans données).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Export {
    pub classe: i64,
    pub parent: i64,
    pub nom: i64,
    pub drapeaux: u32,
    pub taille: i64,
    pub position: i64,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Tables {
    pub version: u32,
    /// Les noms, lus en latin-1, zéros de fin retirés.
    pub noms: Vec<String>,
    pub imports: Vec<Import>,
    pub exports: Vec<Export>,
}

/// Une position de table : dans le fichier.
fn position(v: i32, taille: usize) -> Resultat<usize> {
    usize::try_from(v).ok().filter(|&p| p <= taille).ok_or_else(|| crate::Erreur("table hors du paquet".into()))
}

impl Tables {
    pub fn lire(donnees: &[u8]) -> Resultat<Self> {
        let d = Octets(donnees);
        if d.u32(0)? as u32 != SIGNATURE {
            return erreur("pas un paquet Unreal");
        }
        let version = d.u32(4)? as u32 & 0xFFFF;
        if version < VERSION_MIN {
            return Err(crate::Erreur(format!("version {version} non prise en charge")));
        }
        let entier = |k: usize| d.i32(12 + 4 * k);
        let (nb_noms, pos_noms) = (entier(0)?, entier(1)?);
        let (nb_exports, pos_exports) = (entier(2)?, entier(3)?);
        let (nb_imports, pos_imports) = (entier(4)?, entier(5)?);
        // Chaque entrée occupe au moins un octet : un compteur plus grand que le fichier ne peut
        // être que faux (sinon des millions de tours avant l'erreur).
        let compte = |n: i32| {
            usize::try_from(n).ok().filter(|&n| n <= donnees.len()).ok_or_else(|| crate::Erreur("tables plus grandes que le paquet".into()))
        };
        let (nb_noms, nb_exports, nb_imports) = (compte(nb_noms)?, compte(nb_exports)?, compte(nb_imports)?);

        let mut lec = lecteur(donnees, position(pos_noms, donnees.len())?, donnees.len(), 0);
        let mut noms = Vec::with_capacity(nb_noms.min(RESERVE));
        for _ in 0..nb_noms {
            let taille = lec.index()?;
            if !(0..=NOM_MAX).contains(&taille) {
                return erreur("nom illisible");
            }
            let taille = taille as usize; // entre 0 et 1024 : vérifié juste avant
            let brut = donnees.get(lec.p..(lec.p + taille).min(donnees.len())).unwrap_or_default();
            let fin = brut.iter().rposition(|&b| b != 0).map_or(0, |i| i + 1);
            noms.push(brut[..fin].iter().map(|&b| char::from(b)).collect());
            lec.p += taille + 4;
        }
        let mut lec = lecteur(donnees, position(pos_imports, donnees.len())?, donnees.len(), noms.len());
        let mut imports = Vec::with_capacity(nb_imports.min(RESERVE));
        for _ in 0..nb_imports {
            lec.index()?; // paquet de la classe
            lec.index()?; // classe
            let dans = lec.i32()?;
            imports.push(Import { dans, nom: lec.nom()? });
        }
        let mut lec = lecteur(donnees, position(pos_exports, donnees.len())?, donnees.len(), noms.len());
        let mut exports = Vec::with_capacity(nb_exports.min(RESERVE));
        for _ in 0..nb_exports {
            let classe = lec.index()?;
            let parent = lec.index()?;
            lec.i32()?; // paquet
            let nom = lec.nom()?;
            let drapeaux = lec.i32()? as u32;
            let taille = lec.index()?;
            let position = if taille > 0 { lec.index()? } else { 0 };
            exports.push(Export { classe, parent, nom, drapeaux, taille, position });
        }
        Ok(Self { version, noms, imports, exports })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::ue::tests::index;

    /// Un paquet de deux noms, un import et deux exports (le second sans données).
    fn paquet() -> Vec<u8> {
        let mut d = Vec::new();
        d.extend(SIGNATURE.to_le_bytes());
        d.extend(76u32.to_le_bytes());
        d.extend(0u32.to_le_bytes());
        let tables = 12 + 24;
        let mut noms = Vec::new();
        for nom in [&b"Texture\0"[..], b"Harry\0\0"] {
            noms.extend(index(nom.len() as i64));
            noms.extend(nom);
            noms.extend([0u8; 4]);
        }
        let mut imports = Vec::new();
        imports.extend(index(0));
        imports.extend(index(0));
        imports.extend((-1i32).to_le_bytes());
        imports.extend(index(0));
        let mut exports = Vec::new();
        for (taille, position) in [(100, 5000), (0, 0)] {
            exports.extend(index(-1));
            exports.extend(index(0));
            exports.extend(0i32.to_le_bytes());
            exports.extend(index(1));
            exports.extend(0x0007_0004u32.to_le_bytes());
            exports.extend(index(taille));
            if taille > 0 {
                exports.extend(index(position));
            }
        }
        let (pn, pi) = (tables, tables + noms.len());
        let pe = pi + imports.len();
        for v in [2, pn, 2, pe, 1, pi] {
            d.extend((v as i32).to_le_bytes());
        }
        d.extend(noms);
        d.extend(imports);
        d.extend(exports);
        d
    }

    #[test]
    fn tables_lues() {
        let t = Tables::lire(&paquet()).unwrap();
        assert_eq!(t.version, 76);
        assert_eq!(t.noms, vec!["Texture".to_string(), "Harry".to_string()]);
        assert_eq!(t.imports, vec![Import { dans: -1, nom: 0 }]);
        assert_eq!(t.exports[0], Export { classe: -1, parent: 0, nom: 1, drapeaux: 0x0007_0004, taille: 100, position: 5000 });
        assert_eq!((t.exports[1].taille, t.exports[1].position), (0, 0));
    }

    #[test]
    fn tronque_ou_abime_sans_panique() {
        let d = paquet();
        for n in 0..d.len() {
            assert!(Tables::lire(&d[..n]).is_err(), "tronqué à {n}");
        }
        for i in 0..d.len() {
            for octet in [0x00, 0x3F, 0x7F, 0xC0, 0xFF] {
                let mut abime = d.clone();
                abime[i] = octet;
                let _ = Tables::lire(&abime);
            }
        }
        let mut vieux = d.clone();
        vieux[4] = 62;
        assert!(Tables::lire(&vieux).is_err());
    }
}
