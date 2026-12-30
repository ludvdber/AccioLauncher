//! Les animations de HP1 à HP3 : objets `Animation` d'Unreal 1 (HP1, HP2) et `MeshAnimation`
//! d'Unreal 2 (HP3), lus dans un paquet.
//!
//! Formats relevés et décrits en tête de `src/core/maillages_ue1.py` et `maillages_ue2.py`, qui
//! appellent ces lecteurs. Ils lisent les EN-TÊTES (os, mouvements, pistes, séquences) et vérifient
//! toutes les bornes ; les clés elles-mêmes restent dans le tampon, que Python décode au premier
//! usage d'un mouvement. Les noms restent des indices dans la table des noms du paquet, tels que le
//! fichier les donne : Python les résout comme avant.
//!
//! Chaque lecture commence après les propriétés de l'objet (`Paquet.objet`) et doit finir pile sur
//! sa fin, comme le Python d'avant : tout écart au format relevé est une erreur.

use crate::maillages_ue::Repere;
use crate::peau::{Point, Quat};
use crate::{erreur, plus, Erreur, Octets, Resultat};

/// Plus grand tableau d'un objet (`_COMPTE_MAX` de `maillages_ue1`).
pub(crate) const COMPTE_MAX: i64 = 65536;
/// Plus de clés d'un objet `Animation` (Harry en a 80 686).
const CLES_MAX: i64 = 1 << 24;
/// Version attendue d'un `MeshAnimation` de HP3.
const VERSION_UE2: i32 = 4;

/// Un curseur sur le tampon d'un paquet.
pub(crate) struct Lecteur<'a> {
    pub(crate) d: Octets<'a>,
    pub(crate) p: usize,
    pub(crate) fin: usize,
    /// Taille de la table des noms du paquet.
    noms: usize,
}

impl Lecteur<'_> {
    pub(crate) fn sauter(&mut self, n: usize) -> Resultat<()> {
        self.p = plus(self.p, n)?;
        Ok(())
    }

    pub(crate) fn octet(&mut self) -> Resultat<u8> {
        let v = self.d.u8(self.p)?;
        self.p += 1;
        Ok(v)
    }

    pub(crate) fn i32(&mut self) -> Resultat<i32> {
        let v = self.d.i32(self.p)?;
        self.p += 4;
        Ok(v)
    }

    pub(crate) fn f32(&mut self) -> Resultat<f32> {
        let v = self.d.f32(self.p)?;
        self.p += 4;
        Ok(v)
    }

    /// L'entier compact d'Unreal : signe et 6 bits, puis 7 bits par octet (cinq octets au plus).
    pub(crate) fn index(&mut self) -> Resultat<i64> {
        let b = self.octet()?;
        let negatif = b & 0x80 != 0;
        let mut valeur = i64::from(b & 0x3F);
        let mut decalage = 6;
        let mut suite = b & 0x40 != 0;
        while suite {
            if decalage > 27 {
                return erreur("entier compact trop long");
            }
            let b = self.octet()?;
            valeur |= i64::from(b & 0x7F) << decalage;
            decalage += 7;
            suite = b & 0x80 != 0;
        }
        Ok(if negatif { -valeur } else { valeur })
    }

    /// L'indice d'un nom : dans la table, ou compté depuis sa fin s'il est négatif (comme Python
    /// le résolvait, `noms[-1]`).
    pub(crate) fn nom(&mut self) -> Resultat<i64> {
        let i = self.index()?;
        let n = self.noms as i64;
        if !(-n..n).contains(&i) {
            return erreur("nom hors de la table");
        }
        Ok(i)
    }

    /// Le compte d'un tableau dont chaque élément occupe au moins `taille` octets : entre 0 et
    /// `maxi`, et le tableau doit tenir avant la fin de l'objet.
    pub(crate) fn compte(&mut self, taille: usize, maxi: i64) -> Resultat<usize> {
        let n = self.index()?;
        let hors = || Erreur("tableau hors de l'objet".into());
        if !(0..=maxi).contains(&n) {
            return Err(hors());
        }
        let n = usize::try_from(n).map_err(|_| hors())?;
        let bout = n.checked_mul(taille).and_then(|t| self.p.checked_add(t)).ok_or_else(hors)?;
        if bout > self.fin {
            return Err(hors());
        }
        Ok(n)
    }

    /// Un tableau rangé tel quel : (position, nombre) de ses éléments, le curseur passé derrière.
    pub(crate) fn tableau(&mut self, taille: usize, maxi: i64) -> Resultat<(usize, usize)> {
        let n = self.compte(taille, maxi)?;
        let debut = self.p;
        self.sauter(n * taille)?;
        Ok((debut, n))
    }

    /// Les os de référence : l'indice du nom de chacun (drapeaux et parent sautés).
    pub(crate) fn os(&mut self) -> Resultat<Vec<i64>> {
        let n = self.compte(9, COMPTE_MAX)?;
        let mut os = Vec::with_capacity(n);
        for _ in 0..n {
            os.push(self.nom()?);
            self.sauter(8)?;
        }
        Ok(os)
    }

    /// La table des os d'un mouvement : des entiers sur 4 octets.
    pub(crate) fn indices(&mut self) -> Resultat<Vec<i64>> {
        let n = self.compte(4, COMPTE_MAX)?;
        (0..n).map(|_| self.i32().map(i64::from)).collect()
    }
}

/// Sans table d'os, une piste par os dans l'ordre ; puis chaque piste doit viser un os connu.
fn os_des_pistes(indices: Vec<i64>, pistes: usize, nb_os: usize) -> Resultat<Vec<usize>> {
    let indices = if indices.is_empty() { (0..pistes as i64).collect() } else { indices };
    let rangs: Option<Vec<usize>> =
        indices.iter().map(|&i| usize::try_from(i).ok().filter(|&r| r < nb_os)).collect();
    match rangs {
        Some(rangs) if rangs.len() == pistes => Ok(rangs),
        _ => erreur("pistes et os ne se répondent pas"),
    }
}

/// Le lecteur d'un objet du paquet : `debut` après ses propriétés, `fin` sa fin.
pub(crate) fn lecteur(donnees: &[u8], debut: usize, fin: usize, noms: usize) -> Lecteur<'_> {
    Lecteur { d: Octets(donnees), p: debut, fin, noms }
}

/// Un tableau plat de clés : (position, nombre), entièrement dans le tampon.
fn cles(lec: &mut Lecteur<'_>, taille: usize) -> Resultat<(usize, usize)> {
    let (debut, n) = lec.tableau(taille, CLES_MAX)?;
    if lec.p > lec.d.0.len() {
        return erreur("clés hors du fichier");
    }
    Ok((debut, n))
}

/// Une piste de HP1-HP2 et où ses clés commencent dans les trois tableaux plats.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct PisteUe1 {
    /// Premières rotation, position et clé de temps de la piste.
    pub iq: usize,
    pub ip: usize,
    pub it: usize,
    /// Rotations (autant que de temps) et positions (1 ou autant que de rotations).
    pub nq: usize,
    pub npos: usize,
    /// Échelle des positions et durée d'une image de temps.
    pub echelle: f32,
    pub pas: f32,
}

/// Un mouvement de HP1-HP2 : sa séquence, sa durée, ses os (rangs dans [`AnimationUe1::os`]).
#[derive(Debug, Clone, PartialEq)]
pub struct MouvementUe1 {
    pub nom: i64,
    pub groupe: i64,
    pub duree: f32,
    pub images: i32,
    pub os: Vec<usize>,
    pub pistes: Vec<PisteUe1>,
}

/// Un objet `Animation` d'Unreal 1. Les trois tableaux plats sont (position, nombre) : rotations
/// en 3 × int16, positions en 3 × int16, temps en un octet.
#[derive(Debug, Clone, PartialEq)]
pub struct AnimationUe1 {
    pub os: Vec<i64>,
    pub mouvements: Vec<MouvementUe1>,
    pub rotations: (usize, usize),
    pub positions: (usize, usize),
    pub temps: (usize, usize),
}

impl AnimationUe1 {
    /// `noms` : la taille de la table des noms du paquet.
    pub fn lire(donnees: &[u8], debut: usize, fin: usize, noms: usize) -> Resultat<Self> {
        let mut lec = lecteur(donnees, debut, fin, noms);
        let os = lec.os()?;
        // Par mouvement : durée, table des os, pistes (nq, npos, échelle, pas).
        let mut en_tetes = Vec::new();
        for _ in 0..lec.compte(25, COMPTE_MAX)? {
            lec.sauter(12)?; // RootSpeed3D
            let duree = lec.f32()?;
            lec.sauter(8)?; // StartBone, Flags
            let indices = lec.indices()?;
            let n = lec.compte(15, COMPTE_MAX)?;
            let mut pistes = Vec::with_capacity(n);
            for _ in 0..n {
                lec.sauter(4)?; // drapeaux, toujours 0
                let (nq, npos, nt) = (lec.index()?, lec.index()?, lec.index()?);
                let (echelle, pas) = (lec.f32()?, lec.f32()?);
                if nt != nq || (npos != 1 && npos != nq) || nq.min(npos).min(nt) < 0 {
                    return erreur("piste hors du format relevé");
                }
                // Positifs (vérifié juste avant) : la conversion ne peut pas échouer.
                pistes.push((nq as usize, npos as usize, echelle, pas));
            }
            let rangs = os_des_pistes(indices, pistes.len(), os.len())?;
            en_tetes.push((duree, rangs, pistes));
        }
        let mut sequences = Vec::new();
        for _ in 0..lec.compte(11, COMPTE_MAX)? {
            let (nom, groupe) = (lec.nom()?, lec.nom()?);
            lec.sauter(4)?; // StartFrame
            let images = lec.i32()?;
            for _ in 0..lec.compte(5, COMPTE_MAX)? {
                lec.sauter(4)?; // Notifys : temps, fonction
                lec.index()?;
            }
            lec.sauter(4)?; // Rate
            sequences.push((nom, groupe, images));
        }
        if sequences.len() != en_tetes.len() {
            return erreur("séquences et mouvements ne se répondent pas");
        }
        let rotations = cles(&mut lec, 6)?;
        let positions = cles(&mut lec, 6)?;
        let temps = cles(&mut lec, 1)?;
        if lec.p != fin {
            return erreur("fin d'animation inattendue");
        }
        // Les bornes de toutes les pistes, ici : seul le décodage des clés attend le jeu.
        let (mut iq, mut ip, mut it) = (0, 0, 0);
        let mut mouvements = Vec::with_capacity(en_tetes.len());
        for ((duree, rangs, pistes), (nom, groupe, images)) in en_tetes.into_iter().zip(sequences) {
            let mut lues = Vec::with_capacity(pistes.len());
            for (nq, npos, echelle, pas) in pistes {
                if iq + nq > rotations.1 || ip + npos > positions.1 || it + nq > temps.1 {
                    return erreur("plus de clés annoncées que rangées");
                }
                lues.push(PisteUe1 { iq, ip, it, nq, npos, echelle, pas });
                (iq, ip, it) = (iq + nq, ip + npos, it + nq);
            }
            mouvements.push(MouvementUe1 { nom, groupe, duree, images, os: rangs, pistes: lues });
        }
        if (iq, ip, it) != (rotations.1, positions.1, temps.1) {
            return erreur("clés rangées sans piste");
        }
        Ok(Self { os, mouvements, rotations, positions, temps })
    }
}

/// Une piste de HP3 : (position, nombre) de ses rotations (`FQuat`, 16 octets), positions (12)
/// et temps (4).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct PisteUe2 {
    pub rotations: (usize, usize),
    pub positions: (usize, usize),
    pub temps: (usize, usize),
}

/// Un mouvement de HP3. `groupe` : le premier groupe de la séquence, None sans groupe.
#[derive(Debug, Clone, PartialEq)]
pub struct MouvementUe2 {
    pub nom: i64,
    pub groupe: Option<i64>,
    pub images: i32,
    pub cadence: f32,
    pub os: Vec<usize>,
    pub pistes: Vec<PisteUe2>,
}

/// Un objet `MeshAnimation` d'Unreal 2.
#[derive(Debug, Clone, PartialEq)]
pub struct AnimationUe2 {
    pub os: Vec<i64>,
    pub mouvements: Vec<MouvementUe2>,
}

fn piste_ue2(lec: &mut Lecteur<'_>) -> Resultat<PisteUe2> {
    lec.sauter(4)?; // drapeaux
    let rotations = lec.tableau(16, COMPTE_MAX)?;
    let positions = lec.tableau(12, COMPTE_MAX)?;
    let temps = lec.tableau(4, COMPTE_MAX)?;
    let (nq, npos, nt) = (rotations.1, positions.1, temps.1);
    if nq != 0 && (nt != nq || (npos != 1 && npos != nq)) {
        return erreur("piste hors du format relevé");
    }
    Ok(PisteUe2 { rotations, positions, temps })
}

impl AnimationUe2 {
    /// `noms` : la taille de la table des noms du paquet.
    pub fn lire(donnees: &[u8], debut: usize, fin: usize, noms: usize) -> Resultat<Self> {
        let mut lec = lecteur(donnees, debut, fin, noms);
        if lec.i32()? != VERSION_UE2 {
            return erreur("version d'animation inattendue");
        }
        let os = lec.os()?;
        let mut en_tetes = Vec::new();
        for _ in 0..lec.compte(28, COMPTE_MAX)? {
            lec.sauter(12 + 4 + 8)?; // vitesse racine, durée, os de départ, drapeaux
            let indices = lec.indices()?;
            let n = lec.compte(7, COMPTE_MAX)?;
            let pistes = (0..n).map(|_| piste_ue2(&mut lec)).collect::<Resultat<Vec<_>>>()?;
            piste_ue2(&mut lec)?; // RootTrack
            if lec.compte(0, COMPTE_MAX)? != 0 {
                return erreur("tableau inattendu après la piste racine");
            }
            let rangs = os_des_pistes(indices, pistes.len(), os.len())?;
            en_tetes.push((rangs, pistes));
        }
        let mut sequences = Vec::new();
        for _ in 0..lec.compte(18, COMPTE_MAX)? {
            lec.sauter(4)?;
            let nom = lec.nom()?;
            let mut groupe = None;
            for _ in 0..lec.compte(1, COMPTE_MAX)? {
                let g = lec.nom()?;
                groupe.get_or_insert(g);
            }
            lec.sauter(4)?; // StartFrame
            let images = lec.i32()?;
            for _ in 0..lec.compte(6, COMPTE_MAX)? {
                lec.sauter(4)?; // Notifys : temps, fonction, objet
                lec.index()?;
                lec.index()?;
            }
            let cadence = lec.f32()?;
            // `<=` comme le Python d'avant (une cadence NaN passait).
            if cadence <= 0.0 || images < 0 {
                return erreur("séquence hors du format relevé");
            }
            sequences.push((nom, groupe, images, cadence));
        }
        if lec.p != fin {
            return erreur("fin d'animation inattendue");
        }
        if sequences.len() != en_tetes.len() {
            return erreur("séquences et mouvements ne se répondent pas");
        }
        let mouvements = en_tetes
            .into_iter()
            .zip(sequences)
            .map(|((os, pistes), (nom, groupe, images, cadence))| MouvementUe2 { nom, groupe, images, cadence, os, pistes })
            .collect();
        Ok(Self { os, mouvements })
    }
}

/// La position du `k`-ième élément de `taille` octets d'un tableau rangé à `debut` : les positions viennent
/// de Python, un décalage absurde est une erreur, jamais un débordement.
fn element(debut: usize, taille: usize, k: usize) -> Resultat<usize> {
    k.checked_mul(taille).and_then(|o| debut.checked_add(o)).ok_or_else(|| Erreur("clé hors du fichier".into()))
}

/// Les clés décodées d'une piste : rotations, positions, temps (secondes depuis le début).
pub type Cles = (Vec<Quat>, Vec<Point>, Vec<f64>);

/// `FAnimVec` : composante = sin(entier × π/2/32767) (le Python d'avant, à l'opération près).
const K_ANIM: f64 = std::f64::consts::PI / 2.0 / 32767.0;

/// Les clés des pistes d'un mouvement de HP1-HP2 : rotations en 3 × int16 (trois sinus, w ≥ 0),
/// positions en 3 × int16 × échelle/32767, temps en un octet d'images depuis la clé d'avant.
/// `rotations`, `positions` et `temps` : où commencent les tableaux plats du paquet.
pub fn cles_ue1(donnees: &[u8], rotations: usize, positions: usize, temps: usize, pistes: &[PisteUe1]) -> Resultat<Vec<Cles>> {
    let d = Octets(donnees);
    let entier = |p: usize, k: usize| -> Resultat<f64> { Ok(f64::from(d.u16(plus(p, 2 * k)?)? as i16)) };
    pistes
        .iter()
        .map(|piste| {
            let mut quats = Vec::new();
            for k in piste.iq..plus(piste.iq, piste.nq)? {
                let p = element(rotations, 6, k)?;
                let (x, y, z) = ((entier(p, 0)? * K_ANIM).sin(), (entier(p, 1)? * K_ANIM).sin(), (entier(p, 2)? * K_ANIM).sin());
                quats.push([x, y, z, (1.0 - x * x - y * y - z * z).max(0.0).sqrt()]);
            }
            let k_pos = f64::from(piste.echelle) / 32767.0;
            let mut pos = Vec::new();
            for k in piste.ip..plus(piste.ip, piste.npos)? {
                let p = element(positions, 6, k)?;
                pos.push([entier(p, 0)? * k_pos, entier(p, 1)? * k_pos, entier(p, 2)? * k_pos]);
            }
            let (mut instants, mut t) = (Vec::new(), 0.0);
            for k in piste.it..plus(piste.it, piste.nq)? {
                t += f64::from(d.u8(plus(temps, k)?)?) * f64::from(piste.pas);
                instants.push(t);
            }
            Ok((quats, pos, instants))
        })
        .collect()
}

/// Les clés des pistes d'un mouvement de HP3, en clair : rotations (`FQuat`), positions, temps en
/// images divisés par `cadence`. La piste de la racine (`racines`) reçoit le redressement du modèle,
/// les autres positions l'échelle.
pub fn cles_ue2(donnees: &[u8], pistes: &[PisteUe2], racines: &[bool], cadence: f64, repere: &Repere) -> Resultat<Vec<Cles>> {
    if racines.len() != pistes.len() {
        return erreur("pistes et racines ne se répondent pas");
    }
    let d = Octets(donnees);
    let reel = |p: usize, k: usize| -> Resultat<f64> { Ok(f64::from(d.f32(plus(p, 4 * k)?)?)) };
    let k = repere.echelle;
    pistes
        .iter()
        .zip(racines)
        .map(|(piste, &racine)| {
            let mut quats = Vec::new();
            for i in 0..piste.rotations.1 {
                let p = element(piste.rotations.0, 16, i)?;
                let q = [reel(p, 0)?, reel(p, 1)?, reel(p, 2)?, reel(p, 3)?];
                quats.push(if racine { repere.racine(q) } else { q });
            }
            let mut pos = Vec::new();
            for i in 0..piste.positions.1 {
                let p = element(piste.positions.0, 12, i)?;
                let v = [reel(p, 0)?, reel(p, 1)?, reel(p, 2)?];
                pos.push(if racine { repere.placer(v) } else { v.map(|x| x * k) });
            }
            let temps = (0..piste.temps.1).map(|i| Ok(reel(element(piste.temps.0, 4, i)?, 0)? / cadence)).collect::<Resultat<_>>()?;
            Ok((quats, pos, temps))
        })
        .collect()
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;

    /// L'entier compact d'Unreal, comme le fichier le range.
    pub(crate) fn index(v: i64) -> Vec<u8> {
        let (negatif, mut v) = (v < 0, v.unsigned_abs());
        let mut b = (v & 0x3F) as u8 | if negatif { 0x80 } else { 0 };
        v >>= 6;
        let mut octets = Vec::new();
        if v > 0 {
            b |= 0x40;
        }
        octets.push(b);
        while v > 0 {
            let mut b = (v & 0x7F) as u8;
            v >>= 7;
            if v > 0 {
                b |= 0x80;
            }
            octets.push(b);
        }
        octets
    }

    /// Une animation UE1 : deux os, un mouvement, deux pistes (3 clés, puis 2 clés à position fixe).
    fn ue1() -> Vec<u8> {
        let mut d = Vec::new();
        d.extend(index(2));
        for nom in [5, 7] {
            d.extend(index(nom));
            d.extend([0u8; 8]);
        }
        d.extend(index(1)); // Moves
        d.extend([0u8; 12]);
        d.extend(1.5f32.to_le_bytes());
        d.extend([0u8; 8]);
        d.extend(index(0)); // sans table d'os
        d.extend(index(2));
        for (nq, npos) in [(3, 3), (2, 1)] {
            d.extend([0u8; 4]);
            d.extend(index(nq));
            d.extend(index(npos));
            d.extend(index(nq));
            d.extend(2.0f32.to_le_bytes());
            d.extend((1.0f32 / 30.0).to_le_bytes());
        }
        d.extend(index(1)); // AnimSeqs
        d.extend(index(9));
        d.extend(index(11));
        d.extend([0u8; 4]);
        d.extend(45i32.to_le_bytes());
        d.extend(index(1));
        d.extend([0u8; 4]);
        d.extend(index(3));
        d.extend([0u8; 4]);
        d.extend(index(5));
        d.extend([1u8; 30]);
        d.extend(index(4));
        d.extend([2u8; 24]);
        d.extend(index(5));
        d.extend([3u8; 5]);
        d
    }

    #[test]
    fn les_composantes_sont_des_sinus() {
        // Deux clés : 16 384 pas = π/4 (sin = √2/2), puis 32 767 = un demi-tour (w nul, jamais négatif).
        let mut d = Vec::new();
        for v in [16384i16, 0, 0, 32767, 0, 0] {
            d.extend(v.to_le_bytes());
        }
        d.extend([7u8, 0, 3, 0, 0, 0]); // une position
        d.extend([2u8, 4]); // les temps, en images
        let piste = PisteUe1 { iq: 0, ip: 0, it: 0, nq: 2, npos: 1, echelle: 32767.0, pas: 0.5 };
        let (q, v, t) = cles_ue1(&d, 0, 12, 18, &[piste]).unwrap().remove(0);
        let r = std::f64::consts::FRAC_1_SQRT_2;
        assert!((q[0][0] - r).abs() < 1e-4 && (q[0][3] - r).abs() < 1e-4 && q[0][1] == 0.0);
        // Pas un zéro exact : la précision de `sin` n'est pas garantie, et Miri la fait varier exprès.
        assert!((0.0..1e-6).contains(&q[1][3]), "w = {}", q[1][3]);
        assert_eq!(v, vec![[7.0, 3.0, 0.0]]);
        assert_eq!(t, vec![1.0, 3.0]);
        assert!(cles_ue1(&d, 0, 12, 19, &[piste]).is_err()); // temps hors du tampon
    }

    #[test]
    fn index_compact() {
        for v in [0, 1, 63, 64, -64, 8191, 1 << 20, -(1 << 30)] {
            let d = index(v);
            let mut lec = lecteur(&d, 0, d.len(), 0);
            assert_eq!(lec.index().unwrap(), v);
            assert_eq!(lec.p, d.len());
        }
        let trop_long = [0x40, 0x80, 0x80, 0x80, 0x80, 0x01];
        assert!(lecteur(&trop_long, 0, 6, 0).index().is_err());
    }

    #[test]
    fn nom_dans_la_table_ou_depuis_sa_fin() {
        let d = ue1();
        assert!(AnimationUe1::lire(&d, 0, d.len(), 8).is_err()); // nom 9 de la séquence
        let mut negatif = index(-2);
        negatif.extend(index(-3));
        let mut lec = lecteur(&negatif, 0, negatif.len(), 2);
        assert_eq!(lec.nom().unwrap(), -2);
        assert!(lec.nom().is_err());
    }

    #[test]
    fn animation_ue1_lue_jusqu_au_bout() {
        let d = ue1();
        let a = AnimationUe1::lire(&d, 0, d.len(), 20).unwrap();
        assert_eq!(a.os, vec![5, 7]);
        let m = &a.mouvements[0];
        assert_eq!((m.nom, m.groupe, m.duree, m.images), (9, 11, 1.5, 45));
        assert_eq!(m.os, vec![0, 1]);
        assert_eq!(m.pistes[1].iq, 3);
        assert_eq!(m.pistes[1].ip, 3);
        assert_eq!((m.pistes[1].nq, m.pistes[1].npos), (2, 1));
        assert_eq!((a.rotations.1, a.positions.1, a.temps.1), (5, 4, 5));
        assert_eq!(d[a.temps.0], 3);
    }

    #[test]
    fn ue1_tronque_ou_abime_sans_panique() {
        let d = ue1();
        for n in 0..d.len() {
            assert!(AnimationUe1::lire(&d[..n], 0, n, 20).is_err(), "tronqué à {n}");
            assert!(AnimationUe1::lire(&d[..n], 0, d.len(), 20).is_err(), "fin au-delà du tampon à {n}");
        }
        for i in 0..d.len() {
            for octet in [0x00, 0x3F, 0x7F, 0xC0, 0xFF] {
                let mut abime = d.clone();
                abime[i] = octet;
                let _ = AnimationUe1::lire(&abime, 0, abime.len(), 20);
            }
        }
        assert!(AnimationUe1::lire(&d, 0, d.len() - 1, 20).is_err());
        assert!(AnimationUe1::lire(&d, d.len() + 10, d.len() + 20, 20).is_err());
    }

    /// Un MeshAnimation : un os, un mouvement d'une piste (2 clés), une séquence d'un groupe.
    fn ue2() -> Vec<u8> {
        let mut d = Vec::new();
        d.extend(4i32.to_le_bytes());
        d.extend(index(1));
        d.extend(index(3));
        d.extend([0u8; 8]);
        d.extend(index(1)); // Moves
        d.extend([0u8; 24]);
        d.extend(index(0));
        d.extend(index(1));
        for (nq, npos, nt) in [(2, 1, 2), (0, 0, 0)] {
            d.extend([0u8; 4]);
            d.extend(index(nq));
            d.extend(vec![0u8; 16 * nq as usize]);
            d.extend(index(npos));
            d.extend(vec![0u8; 12 * npos as usize]);
            d.extend(index(nt));
            d.extend(vec![0u8; 4 * nt as usize]);
        }
        d.extend(index(0));
        d.extend(index(1)); // AnimSeqs
        d.extend([0u8; 4]);
        d.extend(index(6));
        d.extend(index(1));
        d.extend(index(8));
        d.extend([0u8; 4]);
        d.extend(20i32.to_le_bytes());
        d.extend(index(0));
        d.extend(30.0f32.to_le_bytes());
        d
    }

    #[test]
    fn animation_ue2_lue_jusqu_au_bout() {
        let d = ue2();
        let a = AnimationUe2::lire(&d, 0, d.len(), 20).unwrap();
        assert_eq!(a.os, vec![3]);
        let m = &a.mouvements[0];
        assert_eq!((m.nom, m.groupe, m.images, m.cadence), (6, Some(8), 20, 30.0));
        assert_eq!(m.os, vec![0]);
        assert_eq!((m.pistes[0].rotations.1, m.pistes[0].positions.1, m.pistes[0].temps.1), (2, 1, 2));
    }

    #[test]
    fn ue2_tronque_ou_abime_sans_panique() {
        let d = ue2();
        for n in 0..d.len() {
            assert!(AnimationUe2::lire(&d[..n], 0, n, 20).is_err(), "tronqué à {n}");
        }
        for i in 0..d.len() {
            for octet in [0x00, 0x3F, 0x7F, 0xC0, 0xFF] {
                let mut abime = d.clone();
                abime[i] = octet;
                let _ = AnimationUe2::lire(&abime, 0, abime.len(), 20);
            }
        }
    }
}
