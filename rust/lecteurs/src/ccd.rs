//! Les fichiers `.ccd` de la Coupe du Monde de Quidditch : les textes d'une langue (`language/*.ccd`) et
//! les illustrations des cartes (`frontend/TeamTent/VCPC*.ccd`).
//!
//! Relevé le 2026-12-18 et le 2026-12-29 (notes de l'atelier, `QUIDDITCH.md`) :
//! - le conteneur : `FKNL`, version, début du flux (+8), taille ouverte (+12), puis un flux RefPack d'EA
//!   (drapeaux, `0xFB`, taille ouverte gros-boutiste, commandes) ;
//! - les textes : à partir de 0x18, des couples `empreinte u32, position u32` ; à chaque position un u16,
//!   la longueur u16, puis le texte en UTF-16. Les mêmes empreintes dans les onze langues ;
//! - les images : des `SHPI` à la suite, une image chacun ; ses blocs s'enchaînent (code u8, saut u24) :
//!   0x7B les pixels sur 8 bits (largeur et hauteur u16 en +4), 0x2A une palette B V R A, 0x24 une palette
//!   R V B, 0x70 le nom.

use crate::{erreur, plus, Octets, Resultat};

/// Le plus gros `.ccd` du jeu fait moins de 6 Mo une fois ouvert.
const TAILLE_MAX: usize = 32 << 20;
const COTE_MAX: usize = 1024;
const TEXTES: usize = 0x18;

/// Ouvre le conteneur et décompresse son flux.
pub fn ouvrir(d: &[u8]) -> Resultat<Vec<u8>> {
    if !d.starts_with(b"FKNL") {
        return erreur("FKNL attendu au début du fichier");
    }
    let o = Octets(d);
    let brut = refpack(&o, o.u32(8)?)?;
    if brut.len() != o.u32(12)? {
        return erreur("FKNL : la taille ouverte n'est pas celle annoncée");
    }
    Ok(brut)
}

fn refpack(d: &Octets<'_>, debut: usize) -> Resultat<Vec<u8>> {
    let drapeaux = d.u8(debut)?;
    if d.u8(plus(debut, 1)?)? != 0xFB {
        return erreur("RefPack : 0xFB attendu");
    }
    let n = if drapeaux & 0x84 != 0 { 4 } else { 3 };
    let mut i = plus(debut, 2)?;
    if drapeaux & 0x05 == 0x01 {
        i = plus(i, n)?; // la taille compressée, avant l'autre
    }
    let taille = d.tranche(i, n)?.iter().fold(0usize, |t, &b| (t << 8) | usize::from(b));
    if taille > TAILLE_MAX {
        return erreur("RefPack : taille annoncée démesurée");
    }
    i = plus(i, n)?;
    let mut out = Vec::with_capacity(taille);
    while out.len() < taille {
        let b0 = usize::from(d.u8(i)?);
        let suite = |k: usize| -> Resultat<usize> { Ok(usize::from(d.u8(plus(i, k)?)?)) };
        // (octets de la commande, littéraux, longueur copiée, distance)
        let (pas, litteraux, longueur, distance) = match b0 {
            0x00..=0x7F => (2, b0 & 3, ((b0 >> 2) & 7) + 3, ((b0 & 0x60) << 3) + suite(1)? + 1),
            0x80..=0xBF => (3, suite(1)? >> 6, (b0 & 0x3F) + 4, ((suite(1)? & 0x3F) << 8) + suite(2)? + 1),
            0xC0..=0xDF => (
                4,
                b0 & 3,
                ((b0 & 0x0C) << 6) + suite(3)? + 5,
                ((b0 & 0x10) << 12) + (suite(1)? << 8) + suite(2)? + 1,
            ),
            0xE0..=0xFB => (1, ((b0 & 0x1F) + 1) * 4, 0, 0),
            _ => (1, b0 & 3, 0, 0),
        };
        i = plus(i, pas)?;
        out.extend_from_slice(d.tranche(i, litteraux)?);
        i = plus(i, litteraux)?;
        if b0 >= 0xFC {
            break;
        }
        if distance > out.len() {
            return erreur("RefPack : copie avant le début");
        }
        for _ in 0..longueur {
            out.push(out[out.len() - distance]);
        }
        if out.len() > TAILLE_MAX {
            return erreur("RefPack : sortie démesurée");
        }
    }
    Ok(out)
}

/// Le texte de chaque empreinte demandée, dans l'ordre ; None pour celles que le fichier n'a pas.
/// `ouvert` : le contenu rendu par [`ouvrir`].
pub fn textes(ouvert: &[u8], empreintes: &[u32]) -> Resultat<Vec<Option<String>>> {
    let o = Octets(ouvert);
    let mut trouves: Vec<Option<usize>> = vec![None; empreintes.len()];
    let mut premier = ouvert.len(); // la table s'arrête où commence le premier texte
    let mut p = TEXTES;
    while p + 8 <= premier {
        let (cle, position) = (o.u32(p)?, o.u32(p + 4)?);
        premier = premier.min(position.max(TEXTES));
        for (place, _) in trouves.iter_mut().zip(empreintes).filter(|(_, &e)| e as usize == cle) {
            *place = Some(position);
        }
        p += 8;
    }
    // Lus à la fin : une empreinte répétée mille fois ne recopie pas mille textes.
    let lire = |position: usize| {
        let longueur = usize::from(o.u16(plus(position, 2)?)?);
        let octets = o.tranche(plus(position, 4)?, longueur * 2)?;
        let mots: Vec<u16> = octets.chunks_exact(2).map(|c| u16::from_le_bytes([c[0], c[1]])).collect();
        Ok(String::from_utf16_lossy(&mots))
    };
    trouves.into_iter().map(|t| t.map(lire).transpose()).collect()
}

/// Une illustration en B V R A, opaque.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Image {
    pub nom: String,
    pub largeur: usize,
    pub hauteur: usize,
    pub bvra: Vec<u8>,
}

/// Toutes les illustrations du fichier ouvert, réduites `reduction` fois (la moyenne de chaque carré).
pub fn images(ouvert: &[u8], reduction: usize) -> Resultat<Vec<Image>> {
    if !(1..=16).contains(&reduction) {
        return erreur("réduction entre 1 et 16");
    }
    let o = Octets(ouvert);
    let mut out = Vec::new();
    let mut p = 0;
    while p < ouvert.len() {
        if o.tranche(p, 4)? != b"SHPI" {
            return erreur("SHPI attendu");
        }
        let taille = o.u32(p + 4)?;
        if taille < 24 {
            return erreur("SHPI trop court");
        }
        out.push(image(&Octets(o.tranche(p, taille)?), reduction)?);
        p = plus(p, taille)?;
        // les SHPI sont alignés sur 16
        while p < ouvert.len() && ouvert[p] == 0 {
            p += 1;
        }
    }
    Ok(out)
}

fn image(o: &Octets<'_>, reduction: usize) -> Resultat<Image> {
    let mut p = o.u32(20)?;
    let (mut taille, mut pixels, mut palette, mut nom) = ((0, 0), None, None, String::new());
    loop {
        let entete = o.u32(p)?;
        let (code, saut) = (entete & 0xFF, entete >> 8);
        match code {
            0x7B => {
                taille = (usize::from(o.u16(plus(p, 4)?)?), usize::from(o.u16(plus(p, 6)?)?));
                if taille.0 > COTE_MAX || taille.1 > COTE_MAX {
                    return erreur("image démesurée");
                }
                pixels = Some(o.tranche(plus(p, 16)?, taille.0 * taille.1)?);
            }
            0x2A => {
                let c = o.tranche(plus(p, 16)?, 1024)?;
                palette = Some(c.chunks_exact(4).map(|c| [c[0], c[1], c[2]]).collect::<Vec<_>>());
            }
            0x24 => {
                let c = o.tranche(plus(p, 16)?, 768)?;
                palette = Some(c.chunks_exact(3).map(|c| [c[2], c[1], c[0]]).collect::<Vec<_>>());
            }
            0x70 => nom = o.chaine(plus(p, 4)?)?,
            _ => {}
        }
        if saut == 0 {
            break;
        }
        p = plus(p, saut)?; // un saut non nul avance toujours : la chaîne finit
    }
    let (Some(pixels), Some(palette)) = (pixels, palette) else {
        return erreur("image sans pixels ou sans palette");
    };
    let (largeur, hauteur) = (taille.0 / reduction, taille.1 / reduction);
    if largeur == 0 || hauteur == 0 {
        return erreur("image vide");
    }
    let mut bvra = Vec::with_capacity(largeur * hauteur * 4);
    let n = reduction * reduction;
    for y in 0..hauteur {
        for x in 0..largeur {
            let mut somme = [0usize; 3];
            for j in 0..reduction {
                let debut = (y * reduction + j) * taille.0 + x * reduction;
                for &i in &pixels[debut..debut + reduction] {
                    let c = palette[usize::from(i)];
                    (0..3).for_each(|k| somme[k] += usize::from(c[k]));
                }
            }
            bvra.extend(somme.map(|s| u8::try_from(s / n).unwrap_or(u8::MAX)));
            bvra.push(u8::MAX);
        }
    }
    Ok(Image { nom, largeur, hauteur, bvra })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn conteneur(brut: &[u8]) -> Vec<u8> {
        let mut d = b"FKNL".to_vec();
        for v in [2u32, 16, u32::try_from(brut.len()).unwrap()] {
            d.extend(v.to_le_bytes());
        }
        d.extend([0x15, 0xFB]);
        d.extend(u32::try_from(brut.len()).unwrap().to_be_bytes());
        for bloc in brut.chunks(4) {
            if bloc.len() == 4 {
                d.push(0xE0);
            } else {
                d.push(0xFC + u8::try_from(bloc.len()).unwrap());
            }
            d.extend(bloc);
        }
        d
    }

    fn shpi(code: u8, palette: &[u8]) -> Vec<u8> {
        let mut d = b"SHPI\0\0\0\0\x01\0\0\0G357test\x20\0\0\0Buy ERTS".to_vec();
        d.extend(((20u32) << 8 | 0x7B).to_le_bytes());
        d.extend([2, 0, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0]);
        d.extend([0, 1, 1, 0]);
        d.extend((u32::try_from(16 + palette.len()).unwrap() << 8 | u32::from(code)).to_le_bytes());
        d.extend([0; 12]);
        d.extend(palette);
        d.extend(0x70u32.to_le_bytes());
        d.extend(b"gry_cup\0");
        let n = u32::try_from(d.len()).unwrap();
        d[4..8].copy_from_slice(&n.to_le_bytes());
        d
    }

    #[test]
    fn ouvre_copie_et_refuse() {
        let flux = [0x10, 0xFB, 0, 0, 8, 0xE0, b'a', b'b', b'a', b'b', 0x04, 0x01, 0xFC];
        assert_eq!(refpack(&Octets(&flux), 0).unwrap(), b"abababab");
        assert!(refpack(&Octets(&[0x10, 0xFB, 0, 0, 9, 0x04, 0x05]), 0).is_err());
        assert_eq!(ouvrir(&conteneur(b"bonjour")).unwrap(), b"bonjour");
        assert!(ouvrir(b"BIGF").is_err());
        assert!(ouvrir(&conteneur(b"bonjour")[..20]).is_err());
    }

    #[test]
    fn textes_par_empreinte() {
        let mut d = vec![0; TEXTES];
        for v in [7u32, 40, 9, 48] {
            d.extend(v.to_le_bytes());
        }
        d.extend([0, 0, 2, 0, b'O', 0, b'k', 0]);
        d.extend([0, 0, 1, 0, 0xE9, 0]);
        assert_eq!(textes(&d, &[9, 1, 7]).unwrap(), [Some("é".into()), None, Some("Ok".into())]);
        assert!(textes(&d[..d.len() - 1], &[9]).is_err());
    }

    /// Une empreinte répétée : la dernière position l'emporte, et un seul texte se recopie.
    #[test]
    fn empreinte_repetee() {
        let mut d = vec![0; TEXTES];
        for v in [7u32, 9000, 7, 40] {
            d.extend(v.to_le_bytes());
        }
        d.extend([0, 0, 2, 0, b'O', 0, b'k', 0]);
        assert_eq!(textes(&d, &[7]).unwrap(), [Some("Ok".into())]);
    }

    #[test]
    fn images_des_deux_palettes() {
        let mut quatre = vec![0u8; 1024];
        quatre[..8].copy_from_slice(&[10, 20, 30, 0, 50, 60, 70, 0]);
        let mut trois = vec![0u8; 768];
        trois[..6].copy_from_slice(&[30, 20, 10, 70, 60, 50]);
        let mut d = shpi(0x2A, &quatre);
        d.extend(shpi(0x24, &trois));
        let pleines = images(&d, 1).unwrap();
        assert_eq!(pleines[0].nom, "gry_cup");
        assert_eq!(pleines[0].bvra, [10, 20, 30, 255, 50, 60, 70, 255, 50, 60, 70, 255, 10, 20, 30, 255]);
        assert_eq!(pleines[0].bvra, pleines[1].bvra);
        assert_eq!(images(&d, 2).unwrap()[0].bvra, [30, 40, 50, 255]);
        assert!(images(&d[..d.len() - 9], 1).is_err());
        assert!(images(&d, 0).is_err());
    }
}
