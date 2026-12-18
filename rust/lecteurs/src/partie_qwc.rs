//! La partie de Coupe du Monde de Quidditch : `Documents/EA Games Saves/Harry Potter - <titre>/Harry
//! Potter - <titre>`, un fichier par langue jouée (bloc `saves` du catalogue).
//!
//! Format relevé le 2026-12-18 sur une vraie partie et dans `QWC.exe` (notes de l'atelier,
//! `QUIDDITCH.md`) : un en-tête de 0x1C octets, puis des entrées `clé u32, genre u32, nombre u16,
//! taille u16` suivies de `nombre × taille` octets alignés sur 4, jusqu'à une clé nulle (le reste du
//! fichier est une réserve d'entrées vides). Les clés sont des empreintes dont le jeu a perdu les
//! noms ; seules celles dont le sens est établi ont une lecture ici :
//! - `acfe6233`, 15 × u16 : les cartes POSSÉDÉES, le bit `r` du mot `g` pour la carte `r` du groupe
//!   `g` ; 10 cartes dans les groupes 0 à 3, 4 dans le groupe 4, 6 dans les groupes 5 à 14, soit 104
//!   (la fonction du jeu qui donne une carte, et celle qui les donne toutes, en 0x4FE950 et 0x4FEA30) ;
//! - `a20daf5d` : le nombre de cartes gagnées, `a4bebcdd` : les records battus (écran « Statut » du
//!   Vestiaire) ;
//! - `f82cee20`, 4 × 316 octets : une fiche par maison (son rang : l'octet en +4, 0 = Gryffondor), six
//!   défis de 0x1C octets à partir de +0x20 : état (u32), résultat (un temps, en secondes), un mot vide,
//!   puis les trois temps à battre en +12, +16 et +20.

use crate::{erreur, plus, Octets, Resultat};

const DEBUT: usize = 0x1C;
/// Un fichier de partie fait 15 908 octets : au-delà de 1 Mio, ce n'en est pas un.
const TAILLE_MAX: usize = 1 << 20;

pub const CARTES_POSSEDEES: u32 = 0xACFE_6233;
pub const CARTES_GAGNEES: u32 = 0xA20D_AF5D;
pub const RECORDS_BATTUS: u32 = 0xA4BE_BCDD;
pub const MAISONS: u32 = 0xF82C_EE20;

/// Le nombre de cartes de chacun des 15 groupes.
pub const CARTES_PAR_GROUPE: [u8; 15] = [10, 10, 10, 10, 4, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6];
/// Toutes les cartes du jeu.
pub const CARTES: usize = 104;

const FICHE_MAISON: usize = 316;
const DEFIS: usize = 6;
const DEFI: usize = 0x1C;
const PREMIER_DEFI: usize = 0x20;

/// Une entrée : sa clé, son genre (0 octet, 1 u16, 2 et 6 u32, 8 flottant, 9 fiches), le nombre et la
/// taille de ses valeurs, et la position de la première dans le fichier.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Entree {
    pub cle: u32,
    pub genre: u32,
    pub nombre: u16,
    pub taille: u16,
    pub position: usize,
}

/// Un défi d'une maison : son état tel que le jeu l'écrit (3 et 5 vus), le temps du joueur et les trois
/// temps à battre, en secondes.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Defi {
    pub maison: u8,
    pub rang: u8,
    pub etat: u32,
    pub resultat: f32,
    pub temps: [f32; 3],
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Partie {
    pub entrees: Vec<Entree>,
    donnees: Vec<u8>,
}

impl Partie {
    pub fn lire(donnees: &[u8]) -> Resultat<Self> {
        if donnees.len() > TAILLE_MAX {
            return erreur("trop grand pour une partie de Quidditch");
        }
        let d = Octets(donnees);
        let mut entrees = Vec::new();
        let mut p = DEBUT;
        while p + 12 <= donnees.len() {
            let cle = d.u32(p)? as u32;
            if cle == 0 {
                break;
            }
            let (genre, nombre, taille) = (d.u32(p + 4)? as u32, d.u16(p + 8)?, d.u16(p + 10)?);
            let longueur = usize::from(nombre) * usize::from(taille);
            let position = p + 12;
            if plus(position, longueur)? > donnees.len() {
                return erreur("entrée hors du fichier");
            }
            entrees.push(Entree {
                cle,
                genre,
                nombre,
                taille,
                position,
            });
            p = plus(position, (longueur + 3) & !3)?;
        }
        if entrees.is_empty() {
            return erreur("pas une partie de Quidditch");
        }
        Ok(Partie {
            entrees,
            donnees: donnees.to_vec(),
        })
    }

    /// Les octets de la première entrée de cette clé.
    pub fn valeur(&self, cle: u32) -> Option<&[u8]> {
        let e = self.entrees.iter().find(|e| e.cle == cle)?;
        self.donnees
            .get(e.position..e.position + usize::from(e.nombre) * usize::from(e.taille))
    }

    fn entier(&self, cle: u32) -> Option<u32> {
        let v = self.valeur(cle)?;
        Some(u32::from_le_bytes(v.get(..4)?.try_into().ok()?))
    }

    pub fn cartes_gagnees(&self) -> Option<u32> {
        self.entier(CARTES_GAGNEES)
    }

    pub fn records_battus(&self) -> Option<u32> {
        self.entier(RECORDS_BATTUS)
    }

    /// Les cartes possédées, `(groupe, rang)`, dans l'ordre ; les bits au-delà des cartes d'un groupe
    /// sont ignorés.
    pub fn cartes(&self) -> Vec<(u8, u8)> {
        let Some(v) = self.valeur(CARTES_POSSEDEES) else {
            return Vec::new();
        };
        let mut cartes = Vec::new();
        for (g, (mot, &n)) in v.chunks_exact(2).zip(CARTES_PAR_GROUPE.iter()).enumerate() {
            let bits = u16::from_le_bytes([mot[0], mot[1]]);
            cartes.extend(
                (0..n)
                    .filter(|r| bits & (1 << r) != 0)
                    .map(|r| (g as u8, r)),
            );
        }
        cartes
    }

    /// Les défis de chaque maison, dans l'ordre des fiches.
    pub fn defis(&self) -> Vec<Defi> {
        let Some(e) = self.entrees.iter().find(|e| e.cle == MAISONS) else {
            return Vec::new();
        };
        if usize::from(e.taille) != FICHE_MAISON {
            return Vec::new();
        }
        let d = Octets(&self.donnees);
        let mut defis = Vec::new();
        for k in 0..usize::from(e.nombre) {
            let fiche = e.position + k * FICHE_MAISON;
            let Ok(maison) = d.u8(fiche + 4) else {
                continue;
            };
            for rang in 0..DEFIS {
                let q = fiche + PREMIER_DEFI + rang * DEFI;
                let lu = (|| -> Resultat<Defi> {
                    Ok(Defi {
                        maison,
                        rang: rang as u8,
                        etat: d.u32(q)? as u32,
                        resultat: d.f32(q + 4)?,
                        temps: [d.f32(q + 12)?, d.f32(q + 16)?, d.f32(q + 20)?],
                    })
                })();
                if let Ok(defi) = lu {
                    defis.push(defi);
                }
            }
        }
        defis
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn entree(cle: u32, genre: u32, nombre: u16, taille: u16, valeur: &[u8]) -> Vec<u8> {
        let mut v = Vec::new();
        v.extend(cle.to_le_bytes());
        v.extend(genre.to_le_bytes());
        v.extend(nombre.to_le_bytes());
        v.extend(taille.to_le_bytes());
        v.extend(valeur);
        while v.len() % 4 != 0 {
            v.push(0);
        }
        v
    }

    fn maisons() -> Vec<u8> {
        let mut fiches = vec![0u8; 4 * FICHE_MAISON];
        for k in 0..4 {
            let f = k * FICHE_MAISON;
            fiches[f + 4] = k as u8;
            for r in 0..DEFIS {
                let q = f + PREMIER_DEFI + r * DEFI;
                fiches[q..q + 4].copy_from_slice(&5u32.to_le_bytes());
            }
        }
        // Gryffondor, défi 1 : fait en 89,83 s, temps à battre 35,1, 59,6 et 119,9 (partie de Ludo : l'octet
        // en +5 de sa fiche vaut 1, le mot en +8 du défi 0).
        fiches[5] = 1;
        let q = PREMIER_DEFI;
        fiches[q..q + 4].copy_from_slice(&3u32.to_le_bytes());
        fiches[q + 4..q + 8].copy_from_slice(&89.83f32.to_le_bytes());
        for (i, t) in [35.1f32, 59.6, 119.9].iter().enumerate() {
            fiches[q + 12 + 4 * i..q + 16 + 4 * i].copy_from_slice(&t.to_le_bytes());
        }
        fiches
    }

    fn partie() -> Vec<u8> {
        let mut d = vec![0u8; DEBUT];
        d[..4].copy_from_slice(&0xE65B_DADFu32.to_le_bytes());
        d.extend(entree(0x01B2_3891, 2, 1, 4, &421_227_211u32.to_le_bytes()));
        let mut cartes = [0u8; 30];
        cartes[0] = 1; // groupe 0, carte 0
        cartes[8] = 0b1111_0001; // groupe 4 : cartes 0 et (au-delà des 4) bits ignorés
        cartes[28] = 0b0010_0000; // groupe 14, carte 5
        d.extend(entree(CARTES_POSSEDEES, 1, 15, 2, &cartes));
        d.extend(entree(CARTES_GAGNEES, 6, 1, 4, &3u32.to_le_bytes()));
        d.extend(entree(RECORDS_BATTUS, 6, 1, 4, &1u32.to_le_bytes()));
        d.extend(entree(0x136E_A64F, 0, 1, 1, &[1]));
        d.extend(entree(MAISONS, 9, 4, FICHE_MAISON as u16, &maisons()));
        d.extend(vec![0u8; 24]);
        d
    }

    #[test]
    fn lit_les_entrees_et_s_arrete_a_la_reserve() {
        let p = Partie::lire(&partie()).unwrap();
        assert_eq!(p.entrees.len(), 6);
        assert_eq!(p.entrees[0].position, DEBUT + 12);
        assert_eq!(p.valeur(0x136E_A64F), Some(&[1u8][..]));
        assert_eq!(p.valeur(0xDEAD_BEEF), None);
    }

    #[test]
    fn cartes_compteurs_et_defis() {
        let p = Partie::lire(&partie()).unwrap();
        assert_eq!(p.cartes(), vec![(0, 0), (4, 0), (14, 5)]);
        assert_eq!(p.cartes_gagnees(), Some(3));
        assert_eq!(p.records_battus(), Some(1));
        let defis = p.defis();
        assert_eq!(defis.len(), 24);
        assert_eq!(
            defis[0],
            Defi {
                maison: 0,
                rang: 0,
                etat: 3,
                resultat: 89.83,
                temps: [35.1, 59.6, 119.9]
            }
        );
        assert!(defis[1..].iter().all(|d| d.etat == 5));
        assert_eq!(defis[23].maison, 3);
    }

    #[test]
    fn total_des_cartes() {
        assert_eq!(
            CARTES_PAR_GROUPE
                .iter()
                .map(|&n| usize::from(n))
                .sum::<usize>(),
            CARTES
        );
    }

    #[test]
    fn fichiers_abimes() {
        assert!(Partie::lire(&[]).is_err());
        assert!(Partie::lire(&[0u8; 64]).is_err(), "aucune entrée");
        let mut coupee = partie();
        coupee.truncate(DEBUT + 12 + 2);
        assert!(Partie::lire(&coupee).is_err(), "valeur coupée");
        let mut enorme = vec![0u8; DEBUT];
        enorme.extend(entree(1, 9, 0xFFFF, 0xFFFF, &[]));
        assert!(Partie::lire(&enorme).is_err(), "taille hors du fichier");
        assert!(Partie::lire(&vec![1u8; TAILLE_MAX + 1]).is_err());
    }
}
