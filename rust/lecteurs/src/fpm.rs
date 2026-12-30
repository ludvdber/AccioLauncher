//! Les modèles 3D de HP5 et HP6 : le format EA « FPM » (FPM4, FPM8), niveau de détail 0.
//!
//! Relevé dans l'atelier (`notes/RENDERWARE.md`) et décrit en tête de `src/core/maillages_fpm.py`,
//! qui appelle ce lecteur :
//!
//! - F+0x80 {n parties, offset} → parties de 0x30 → niveaux de détail de 0x40 → fiches de 0x30
//!   {…, +0x20 offset du sous-maillage, +0x2C matériau}.
//! - Sous-maillage `PH` : S+0x02 indices, S+0x14 offset des indices (depuis F + u32(F+0x0C)),
//!   S+0x24 pas du sommet, S+0x25 & 0x80 disposition haute, S+0x26 sommets, sommets à S+0x40.
//!   Indices : une bande de triangles (les dégénérés s'écartent).
//! - Matériaux (16 octets à F+u32(F+0x8C)) : u32 offset d'une fiche dont le u16 de tête est
//!   l'indice de texture ; textures nommées à F+u32(F+0x94).
//! - Repère : Y en haut, le modèle regarde +Z ; rendu dans celui de la visionneuse (X devant,
//!   Y à sa gauche, Z en haut) : (x, y, z) du fichier → (z, x, y).

use crate::{erreur, plus, Octets, Resultat};

/// Des fiches peuvent viser les mêmes sommets : sans plafond, un petit fichier remplirait la mémoire. Le plus gros
/// modèle des jeux a 56 948 points, 33 073 triangles et 107 textures.
const POINTS_MAX: usize = 1 << 19;
const TRIANGLES_MAX: usize = 1 << 19;
const TEXTURES_MAX: usize = 4096;
const FICHES_MAX: usize = 1 << 16;

/// Un triangle : ses trois sommets (dans [`Modele::points`]), leurs UV, sa texture.
#[derive(Debug, Clone, PartialEq)]
pub struct Triangle {
    pub sommets: [usize; 3],
    pub uv: [[f32; 2]; 3],
    /// Indice dans [`Modele::textures`] ; None si la fiche n'en nomme pas.
    pub texture: Option<usize>,
}

/// Le niveau de détail 0 (le plus fin) de chaque partie d'un FPM.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct Modele {
    /// Dans le repère de la visionneuse.
    pub points: Vec<[f32; 3]>,
    pub triangles: Vec<Triangle>,
    pub textures: Vec<String>,
}

fn decale(base: usize, pas: usize, i: usize) -> Resultat<usize> {
    let ecart = pas.checked_mul(i).ok_or_else(|| crate::Erreur("décalage hors du fichier".into()))?;
    plus(base, ecart)
}

/// Les triangles d'une bande, dégénérés écartés, un sur deux retourné.
pub fn bande(indices: &[u16]) -> Vec<[u16; 3]> {
    indices
        .windows(3)
        .enumerate()
        .filter(|(_, t)| t[0] != t[1] && t[1] != t[2] && t[0] != t[2])
        .map(|(i, t)| if i % 2 == 0 { [t[0], t[1], t[2]] } else { [t[0], t[2], t[1]] })
        .collect()
}

impl Modele {
    pub fn lire(donnees: &[u8]) -> Resultat<Modele> {
        if !(donnees.starts_with(b"FPM4") || donnees.starts_with(b"FPM8")) {
            return erreur("pas un FPM4 / FPM8");
        }
        let d = Octets(donnees);
        let base_idx = d.u32(0x0C)?;
        let (nb_mat, off_mat) = (d.u32(0x88)?, d.u32(0x8C)?);
        let (nb_tex, off_tex) = (d.u32(0x90)?, d.u32(0x94)?);
        if nb_tex > TEXTURES_MAX {
            return erreur("trop de textures");
        }
        let textures = (0..nb_tex).map(|i| d.chaine(d.u32(decale(off_tex, 4, i)?)?)).collect::<Resultat<Vec<_>>>()?;
        let mat_tex = (0..nb_mat)
            .map(|i| Ok(usize::from(d.u16(d.u32(decale(off_mat, 16, i)?)?)?)))
            .collect::<Resultat<Vec<_>>>()?;
        let mut m = Modele { textures, ..Modele::default() };
        let (nb_parties, off_parties) = (d.u32(0x80)?, d.u32(0x84)?);
        let mut fiches = 0usize;
        for a in 0..nb_parties {
            let partie = decale(off_parties, 0x30, a)?;
            if d.u32(plus(partie, 0x20)?)? == 0 {
                continue;
            }
            let niveau = d.u32(plus(partie, 0x24)?)?;
            let (nb_fiches, off_fiches) = (d.u32(plus(niveau, 0x20)?)?, d.u32(plus(niveau, 0x28)?)?);
            fiches = plus(fiches, nb_fiches)?;
            if fiches > FICHES_MAX {
                return erreur("trop de sous-maillages");
            }
            for c in 0..nb_fiches {
                let fiche = decale(off_fiches, 0x30, c)?;
                m.sous_maillage(&d, fiche, base_idx, &mat_tex)?;
            }
        }
        Ok(m)
    }

    fn sous_maillage(&mut self, d: &Octets<'_>, fiche: usize, base_idx: usize, mat_tex: &[usize]) -> Resultat<()> {
        let s = d.u32(plus(fiche, 0x20)?)?;
        if d.0.get(s..plus(s, 2)?) != Some(b"PH") {
            return erreur("sous-maillage introuvable");
        }
        let (nb_idx, nb_som) = (usize::from(d.u16(s + 2)?), usize::from(d.u16(plus(s, 0x26)?)?));
        let (pas, haute) = (usize::from(d.u8(plus(s, 0x24)?)?), d.u8(plus(s, 0x25)?)? & 0x80 != 0);
        let o_uv = if haute { pas.wrapping_sub(8) } else { 24 };
        let i0 = plus(base_idx, d.u32(plus(s, 0x14)?)?)?;
        let premier_sommet = plus(s, 0x40)?;
        if pas < 32 || decale(premier_sommet, pas, nb_som)? > i0 || decale(i0, 2, nb_idx)? > d.0.len() {
            return erreur("sous-maillage hors du fichier");
        }
        if self.points.len() + nb_som > POINTS_MAX || self.triangles.len() + nb_idx > TRIANGLES_MAX {
            return erreur("modèle démesuré");
        }
        let materiau = usize::from(d.u8(plus(fiche, 0x2C)?)?);
        let texture = mat_tex.get(materiau).copied().filter(|&t| t < self.textures.len());
        let premier = self.points.len();
        let mut uvs = Vec::with_capacity(nb_som);
        for k in 0..nb_som {
            // Bornes déjà vérifiées : premier_sommet + nb_som × pas ≤ i0 ≤ la taille, et pas ≥ 32.
            let p = premier_sommet + k * pas;
            let (x, y, z) = (d.f32(p)?, d.f32(p + 4)?, d.f32(p + 8)?);
            self.points.push([z, x, y]);
            uvs.push([d.f32(p + o_uv)?, d.f32(p + o_uv + 4)?]);
        }
        let indices = (0..nb_idx).map(|k| d.u16(i0 + 2 * k)).collect::<Resultat<Vec<_>>>()?;
        for t in bande(&indices) {
            let [a, b, c] = t.map(usize::from);
            if a.max(b).max(c) >= nb_som {
                return erreur("indice hors du sous-maillage");
            }
            self.triangles.push(Triangle {
                sommets: [premier + a, premier + b, premier + c],
                uv: [uvs[a], uvs[b], uvs[c]],
                texture,
            });
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn mettre_u32(d: &mut [u8], p: usize, v: u32) {
        d[p..p + 4].copy_from_slice(&v.to_le_bytes());
    }

    fn mettre_u16(d: &mut [u8], p: usize, v: u16) {
        d[p..p + 2].copy_from_slice(&v.to_le_bytes());
    }

    /// La même fiche, répétée : quelques octets de table, des millions de sommets.
    #[test]
    #[cfg_attr(miri, ignore = "des millions de lectures : trop long sous Miri")]
    fn fiches_repetees_refusees() {
        let n: usize = 0xFFFF;
        let mut d = petit_fpm();
        d.resize(0x240 + 32 * n, 0);
        mettre_u16(&mut d, 0x226, n as u16);
        let (indices, fiches) = (d.len(), d.len() + 16);
        mettre_u32(&mut d, 0x0C, indices as u32);
        d.extend([0u8; 16]);
        for _ in 0..40 {
            let mut fiche = vec![0u8; 0x30];
            mettre_u32(&mut fiche, 0x20, 0x200);
            d.extend(fiche);
        }
        mettre_u32(&mut d, 0x140 + 0x28, fiches as u32);
        assert_eq!(Modele::lire(&d).unwrap().points.len(), n);
        mettre_u32(&mut d, 0x140 + 0x20, 40);
        assert!(Modele::lire(&d).is_err());
    }

    #[test]
    fn trop_de_textures_ou_nom_trop_long() {
        let mut d = petit_fpm();
        let table = d.len();
        for _ in 0..=TEXTURES_MAX {
            d.extend(0x1B0u32.to_le_bytes());
        }
        mettre_u32(&mut d, 0x94, table as u32);
        mettre_u32(&mut d, 0x90, TEXTURES_MAX as u32);
        assert!(Modele::lire(&d).is_ok());
        mettre_u32(&mut d, 0x90, TEXTURES_MAX as u32 + 1);
        assert!(Modele::lire(&d).is_err());
        let mut d = petit_fpm();
        let nom = d.len();
        d.extend(vec![b'a'; crate::CHAINE_MAX + 1]);
        d.push(0);
        mettre_u32(&mut d, 0x190, nom as u32);
        assert!(Modele::lire(&d).is_err());
    }

    /// Un FPM8 minimal : une partie, un niveau, une fiche, un sous-maillage de 4 sommets (pas 32,
    /// disposition basse : UV à +24) et une bande de 5 indices dont un dégénéré ; une texture.
    fn petit_fpm() -> Vec<u8> {
        let mut d = vec![0u8; 0x400];
        d[..4].copy_from_slice(b"FPM8");
        mettre_u32(&mut d, 0x0C, 0x300); // base des indices
        mettre_u32(&mut d, 0x80, 1);
        mettre_u32(&mut d, 0x84, 0x100); // parties
        mettre_u32(&mut d, 0x88, 1);
        mettre_u32(&mut d, 0x8C, 0x180); // matériaux
        mettre_u32(&mut d, 0x90, 1);
        mettre_u32(&mut d, 0x94, 0x190); // textures
        mettre_u32(&mut d, 0x100 + 0x20, 1);
        mettre_u32(&mut d, 0x100 + 0x24, 0x140); // niveau 0
        mettre_u32(&mut d, 0x140 + 0x20, 1);
        mettre_u32(&mut d, 0x140 + 0x28, 0x1C0); // fiches
        mettre_u32(&mut d, 0x180, 0x1A0); // fiche du matériau 0 → texture 0
        mettre_u32(&mut d, 0x190, 0x1B0);
        d[0x1B0..0x1B8].copy_from_slice(b"tex_cm\0\0");
        mettre_u32(&mut d, 0x1C0 + 0x20, 0x200); // sous-maillage
        d[0x200..0x202].copy_from_slice(b"PH");
        mettre_u16(&mut d, 0x202, 5);
        mettre_u32(&mut d, 0x214, 0);
        d[0x224] = 32;
        mettre_u16(&mut d, 0x226, 4);
        for k in 0..4u8 {
            let p = 0x240 + 32 * usize::from(k);
            for (j, v) in [1.0f32, 2.0, 3.0].iter().enumerate() {
                d[p + 4 * j..p + 4 * j + 4].copy_from_slice(&(v + f32::from(k)).to_le_bytes());
            }
            d[p + 24..p + 28].copy_from_slice(&(f32::from(k) / 4.0).to_le_bytes());
            d[p + 28..p + 32].copy_from_slice(&0.5f32.to_le_bytes());
        }
        for (k, i) in [0u16, 1, 2, 2, 3].iter().enumerate() {
            mettre_u16(&mut d, 0x300 + 2 * k, *i);
        }
        d
    }

    #[test]
    fn bande_ecarte_les_degeneres_et_retourne_un_sur_deux() {
        assert_eq!(bande(&[0, 1, 2, 3]), vec![[0, 1, 2], [1, 3, 2]]);
        assert_eq!(bande(&[0, 1, 1, 2]), Vec::<[u16; 3]>::new());
        assert!(bande(&[0, 1]).is_empty());
    }

    #[test]
    fn lit_points_triangles_et_texture() {
        let m = Modele::lire(&petit_fpm()).unwrap();
        assert_eq!(m.textures, vec!["tex_cm".to_string()]);
        assert_eq!(m.points.len(), 4);
        assert_eq!(m.points[0], [3.0, 1.0, 2.0]); // (x, y, z) → (z, x, y)
        // Bande 0 1 2 2 3 : (0 1 2), puis trois dégénérés.
        assert_eq!(m.triangles.len(), 1);
        assert_eq!(m.triangles[0].sommets, [0, 1, 2]);
        assert_eq!(m.triangles[0].uv[2], [0.5, 0.5]);
        assert_eq!(m.triangles[0].texture, Some(0));
    }

    #[test]
    fn un_fichier_abime_donne_une_erreur_jamais_une_panique() {
        let bon = petit_fpm();
        assert!(Modele::lire(b"FPM8").is_err());
        assert!(Modele::lire(b"RIFF....").is_err());
        // Chaque octet de l'en-tête et du sous-maillage mis à 0xFF : erreur ou lecture, sans panique.
        for p in 0..0x340 {
            let mut d = bon.clone();
            d[p] = 0xFF;
            let _ = Modele::lire(&d);
        }
        // Toutes les longueurs tronquées.
        for n in 0..bon.len() {
            let _ = Modele::lire(&bon[..n]);
        }
    }

    #[test]
    fn indice_hors_du_sous_maillage_refuse() {
        let mut d = petit_fpm();
        mettre_u16(&mut d, 0x300, 9);
        assert_eq!(Modele::lire(&d).unwrap_err().0, "indice hors du sous-maillage");
    }
}
