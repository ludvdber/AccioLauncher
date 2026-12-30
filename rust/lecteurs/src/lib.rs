//! Les lecteurs des formats des jeux, pour le launcher : modèles et textures d'EA (HP4 à HP6),
//! tables, modèles, animations et images à palette des paquets Unreal (HP1 à HP3), et la pose des
//! modèles à chaque image, et la partie, les textes et les cartes de la Coupe du Monde de Quidditch.
//!
//! Ils lisent des fichiers venus du disque de l'utilisateur : aucune lecture ne sort du tampon (toute
//! position passe par [`Octets`]) et un fichier mal formé donne une [`Erreur`], jamais une panique.
//! Le module Python natif (`../python`) les expose. Une seule dépendance : `sha2`, pour les empreintes de
//! l'import des copies ([`empreintes`]).

#![forbid(unsafe_code)]

pub mod ccd;
pub mod dxt;
pub mod empreintes;
pub mod fpm;
pub mod maillages_ue;
pub mod paquet_ue;
pub mod palette;
pub mod partie_qwc;
pub mod peau;
pub mod ue;

/// Une erreur de lecture : le message dit ce qui ne se lit pas.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Erreur(pub String);

impl std::fmt::Display for Erreur {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for Erreur {}

/// Plus longue chaîne lue (un nom de texture ou d'image).
pub(crate) const CHAINE_MAX: usize = 1024;

pub type Resultat<T> = Result<T, Erreur>;

pub(crate) fn erreur<T>(message: &str) -> Resultat<T> {
    Err(Erreur(message.to_string()))
}

/// Un tampon lu en petit-boutiste, à des positions vérifiées.
pub(crate) struct Octets<'a>(pub &'a [u8]);

impl Octets<'_> {
    fn tranche(&self, p: usize, n: usize) -> Resultat<&[u8]> {
        p.checked_add(n).and_then(|fin| self.0.get(p..fin)).ok_or_else(|| Erreur("lecture hors du fichier".into()))
    }

    pub fn u8(&self, p: usize) -> Resultat<u8> {
        Ok(self.tranche(p, 1)?[0])
    }

    pub fn u16(&self, p: usize) -> Resultat<u16> {
        let b = self.tranche(p, 2)?;
        Ok(u16::from_le_bytes([b[0], b[1]]))
    }

    pub fn u32(&self, p: usize) -> Resultat<usize> {
        let b = self.tranche(p, 4)?;
        Ok(u32::from_le_bytes([b[0], b[1], b[2], b[3]]) as usize)
    }

    pub fn i32(&self, p: usize) -> Resultat<i32> {
        let b = self.tranche(p, 4)?;
        Ok(i32::from_le_bytes([b[0], b[1], b[2], b[3]]))
    }

    pub fn f32(&self, p: usize) -> Resultat<f32> {
        let b = self.tranche(p, 4)?;
        Ok(f32::from_le_bytes([b[0], b[1], b[2], b[3]]))
    }

    /// La chaîne terminée par un zéro qui commence en p ([`CHAINE_MAX`] octets au plus), lue en latin-1 (un octet = un caractère).
    pub fn chaine(&self, p: usize) -> Resultat<String> {
        let reste = self.0.get(p..).ok_or_else(|| Erreur("chaîne hors du fichier".into()))?;
        let fin = reste.iter().take(CHAINE_MAX + 1).position(|&b| b == 0).ok_or_else(|| Erreur("chaîne sans fin".into()))?;
        Ok(reste[..fin].iter().map(|&b| char::from(b)).collect())
    }
}

/// p + n, ou une erreur si la somme déborde (un décalage absurde dans un fichier abîmé).
pub(crate) fn plus(p: usize, n: usize) -> Resultat<usize> {
    p.checked_add(n).ok_or_else(|| Erreur("décalage hors du fichier".into()))
}
