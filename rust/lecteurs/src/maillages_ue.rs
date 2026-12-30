//! Les modèles 3D (`SkeletalMesh`) de HP1 à HP3 : Unreal 1 (HP1, HP2) et Unreal 2 (HP3), lus dans
//! un paquet.
//!
//! Formats relevés et décrits en tête de `src/core/maillages_ue1.py` et `maillages_ue2.py`, qui
//! appellent ces lecteurs. Ils lisent tout l'objet, vérifient toutes les bornes et rendent le modèle
//! placé : points, faces, squelette, influences. Les noms restent des indices (dans la table des
//! noms, ou des objets pour les textures et l'animation) : Python les résout comme avant.
//!
//! Même discipline que les animations ([`crate::ue`]) : la lecture commence après les propriétés de
//! l'objet et doit finir pile sur sa fin ; tout écart au format relevé est une erreur.

use crate::peau::{conjugue, monde, qmul, qrot, verifier_os, Influence, Os, Point, Quat};
use crate::ue::{lecteur, Lecteur, COMPTE_MAX};
use crate::{erreur, Resultat};

/// Version attendue d'un `SkeletalMesh` de HP3.
const VERSION_UE2: i32 = 4;
/// Réglages de niveaux de détail, puis d'imposteur, entre les matériaux et le squelette (HP3).
const ENTRE_LOD_ET_OS: usize = 24 + 62;
/// Des os peuvent partager les mêmes poids : sans plafond, un petit objet remplirait la mémoire (2 110 au plus dans les jeux).
const INFLUENCES_MAX: usize = 1 << 18;
/// Octets nuls qui ferment un modèle de HP3.
const FIN_UE2: usize = 8;
/// Un `FRotator` compte un demi-tour en 32 768.
const PI_UNREAL: f64 = 32768.0;

/// Une face : trois points, leurs UV (de 0 à 1) et le rang de son matériau.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Face {
    pub sommets: [usize; 3],
    pub uv: [[f64; 2]; 3],
    pub materiau: usize,
}

/// Un os lu : l'indice de son nom dans la table des noms, puis l'os tel que la pose le prend.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct OsLu {
    pub nom: i64,
    pub os: Os,
}

/// Un modèle de HP1-HP2, en pose de référence : points placés (origine retirée, échelle appliquée),
/// squelette et influences tels qu'écrits.
#[derive(Debug, Clone, PartialEq)]
pub struct MaillageUe1 {
    /// Les textures, en références d'objets du paquet.
    pub textures: Vec<i64>,
    /// Drapeaux et rang dans `textures` de chaque matériau (le rang peut sortir de la liste).
    pub materiaux: Vec<(u32, i32)>,
    pub points: Vec<Point>,
    pub faces: Vec<Face>,
    pub os: Vec<OsLu>,
    /// Vides si les tableaux de poids ne répondent pas au squelette.
    pub influences: Vec<Influence>,
    pub origine: Point,
    pub echelle: Point,
    /// L'animation par défaut, en référence d'objet (0 : aucune).
    pub animation: i64,
}

/// Ce qui passe du fichier au modèle de HP3 : redressement, échelle, origine.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Repere {
    pub rotation: Quat,
    pub echelle: f64,
    pub origine: Point,
}

impl Repere {
    pub fn placer(&self, v: Point) -> Point {
        let (o, k) = (self.origine, self.echelle);
        qrot(self.rotation, [(v[0] - o[0]) * k, (v[1] - o[1]) * k, (v[2] - o[2]) * k])
    }

    /// La rotation écrite d'un os racine, redressée (rotations conjuguées).
    pub fn racine(&self, rotation: Quat) -> Quat {
        qmul(rotation, conjugue(self.rotation))
    }
}

/// Un modèle de HP3, debout, en pose de référence, l'origine nulle et l'échelle 1.
#[derive(Debug, Clone, PartialEq)]
pub struct MaillageUe2 {
    /// Les matériaux, en références d'objets (des imports : négatives).
    pub references: Vec<i64>,
    /// Drapeaux et rang dans `references` de chaque matériau (le rang peut sortir de la liste).
    pub materiaux: Vec<(u32, i32)>,
    pub points: Vec<Point>,
    pub faces: Vec<Face>,
    pub os: Vec<OsLu>,
    pub influences: Vec<Influence>,
    pub repere: Repere,
    /// L'animation par défaut, en référence d'objet (0 : aucune).
    pub animation: i64,
}

impl Lecteur<'_> {
    /// Passe un tableau dont chaque élément fait `taille` octets.
    fn passer(&mut self, taille: usize) -> Resultat<()> {
        self.tableau(taille, COMPTE_MAX).map(|_| ())
    }

    /// Un tableau « paresseux » : sa position de fin, puis le tableau ; rend (position, nombre).
    fn paresseux(&mut self, taille: usize) -> Resultat<(usize, usize)> {
        let apres = i64::from(self.i32()?);
        let lu = self.tableau(taille, COMPTE_MAX)?;
        if usize::try_from(apres).ok() != Some(self.p) {
            return erreur("tableau paresseux mal borné");
        }
        Ok(lu)
    }

    fn reels(&mut self) -> Resultat<Point> {
        Ok([f64::from(self.f32()?), f64::from(self.f32()?), f64::from(self.f32()?)])
    }

    /// Le nombre d'un tableau qui doit être vide.
    fn vide(&mut self, quoi: &str) -> Resultat<()> {
        if self.compte(0, COMPTE_MAX)? != 0 {
            return erreur(quoi);
        }
        Ok(())
    }

    /// Les matériaux : drapeaux et rang de leur texture.
    fn materiaux(&mut self) -> Resultat<Vec<(u32, i32)>> {
        let n = self.compte(8, COMPTE_MAX)?;
        let mut m = Vec::with_capacity(n);
        for _ in 0..n {
            m.push((self.i32()? as u32, self.i32()?));
        }
        Ok(m)
    }

    /// Le squelette de référence : nom, drapeaux, rotation, position, longueur, taille, enfants,
    /// parent (56 octets après le nom). Chaque parent doit être dans le squelette.
    fn squelette(&mut self) -> Resultat<Vec<OsLu>> {
        let n = self.compte(1, COMPTE_MAX)?;
        let mut os = Vec::with_capacity(n);
        for _ in 0..n {
            let nom = self.nom()?;
            let p = self.p;
            let f = |k: usize| self.d.f32(p + 4 * k).map(f64::from);
            let rotation = [f(1)?, f(2)?, f(3)?, f(4)?];
            let position = [f(5)?, f(6)?, f(7)?];
            let parent = usize::try_from(self.d.i32(p + 52)?).ok().filter(|&r| r < n);
            let parent = parent.ok_or_else(|| crate::Erreur("os sans parent".into()))?;
            self.sauter(56)?;
            os.push(OsLu { nom, os: Os { rotation, position, parent } });
        }
        Ok(os)
    }
}


/// Le lecteur d'un objet, qui doit tenir dans le tampon : la fin d'un modèle se saute sans être lue.
fn objet(donnees: &[u8], debut: usize, fin: usize, noms: usize) -> Resultat<Lecteur<'_>> {
    if debut > fin || fin > donnees.len() {
        return erreur("objet hors du fichier");
    }
    Ok(lecteur(donnees, debut, fin, noms))
}
/// Lit les `n` éléments d'un tableau rangé à `debut`, `taille` octets chacun.
fn elements<T>((debut, n): (usize, usize), taille: usize, lire: impl Fn(usize) -> Resultat<T>) -> Resultat<Vec<T>> {
    (0..n).map(|i| lire(debut + taille * i)).collect()
}

/// Les faces, vérifiées : coins dans le tableau, matériau connu, points dans le modèle.
fn faces(brutes: &[([usize; 3], usize)], coins: &[(usize, [f64; 2])], materiaux: usize, points: usize) -> Resultat<Vec<Face>> {
    brutes
        .iter()
        .map(|&(c, m)| {
            if c.iter().any(|&i| i >= coins.len()) || m >= materiaux {
                return erreur("face hors des tableaux");
            }
            let sommets = c.map(|i| coins[i].0);
            if sommets.iter().any(|&s| s >= points) {
                return erreur("coin hors des points");
            }
            Ok(Face { sommets, uv: c.map(|i| coins[i].1), materiau: m })
        })
        .collect()
}

impl MaillageUe1 {
    /// `noms` : la taille de la table des noms du paquet.
    pub fn lire(donnees: &[u8], debut: usize, fin: usize, noms: usize) -> Resultat<Self> {
        let mut lec = objet(donnees, debut, fin, noms)?;
        let d = crate::Octets(donnees);
        // UPrimitive puis UMesh.
        lec.sauter(25 + 16)?; // boîte (2 vecteurs + validité), sphère
        lec.paresseux(4)?; // Verts
        lec.paresseux(20)?; // Tris
        lec.vide("séquences d'animation inattendues")?; // AnimSeqs
        lec.paresseux(8)?; // Connects
        lec.sauter(25 + 16)?;
        lec.paresseux(4)?; // VertLinks
        let n = lec.compte(1, COMPTE_MAX)?;
        let textures = (0..n).map(|_| lec.index()).collect::<Resultat<Vec<_>>>()?;
        lec.passer(25)?; // BoundingBoxes
        lec.passer(16)?; // BoundingSpheres
        lec.sauter(4 * 4)?; // FrameVerts, AnimFrames, AndFlags, OrFlags
        let (echelle, origine) = (lec.reels()?, lec.reels()?);
        lec.sauter(12 + 8)?; // RotOrigin, CurPoly, CurVertex
        lec.passer(4)?; // TextureLOD
        // ULodMesh.
        lec.passer(2)?; // CollapsePointThus
        lec.passer(2)?; // FaceLevel
        let t_faces = lec.tableau(8, COMPTE_MAX)?;
        lec.passer(2)?; // CollapseWedgeThus
        let t_coins = lec.tableau(4, COMPTE_MAX)?;
        let materiaux = lec.materiaux()?;
        lec.passer(8)?; // SpecialFaces
        lec.sauter(4 * 8)?; // ModelVerts… LODZDisplace
        lec.passer(2)?; // ReMapAnimVerts
        lec.sauter(4)?; // OldFrameVerts
        // USkeletalMesh.
        lec.passer(12)?; // ExtWedges
        let t_points = lec.tableau(12, COMPTE_MAX)?;
        let os = lec.squelette()?;
        let t_paquets = lec.tableau(8, COMPTE_MAX)?; // BoneWeightIdx
        let t_poids = lec.tableau(4, COMPTE_MAX)?;
        let t_locaux = lec.tableau(12, COMPTE_MAX)?; // LocalPoints
        lec.sauter(4)?;
        let animation = lec.index()?; // DefaultAnimation
        lec.sauter(4 + 48)?; // WeaponBoneIndex, WeaponAdjust
        if lec.p != fin {
            return erreur("fin de modèle inattendue");
        }
        let f = |p: usize| d.f32(p).map(f64::from);
        let u = |p: usize| d.u16(p).map(usize::from);
        let points = elements(t_points, 12, |p| {
            Ok([(f(p)? - origine[0]) * echelle[0], (f(p + 4)? - origine[1]) * echelle[1], (f(p + 8)? - origine[2]) * echelle[2]])
        })?;
        let brutes = elements(t_faces, 8, |p| Ok(([u(p)?, u(p + 2)?, u(p + 4)?], u(p + 6)?)))?;
        let coins = elements(t_coins, 4, |p| {
            Ok((u(p)?, [f64::from(d.u8(p + 2)?) / 255.0, f64::from(d.u8(p + 3)?) / 255.0]))
        })?;
        let faces = faces(&brutes, &coins, materiaux.len(), points.len())?;
        let mut influences = Vec::new();
        if t_paquets.1 == os.len() && t_locaux.1 == t_poids.1 {
            let paquets = elements(t_paquets, 8, |p| Ok((u(p)?, u(p + 2)?)))?;
            for (rang_os, (debut, nombre)) in paquets.into_iter().enumerate() {
                if influences.len() + nombre > INFLUENCES_MAX {
                    return erreur("trop d'influences");
                }
                for k in debut..debut + nombre {
                    let point = if k < t_poids.1 { u(t_poids.0 + 4 * k)? } else { usize::MAX };
                    if point >= points.len() {
                        return erreur("poids hors des tableaux");
                    }
                    let poids = f64::from(d.u16(t_poids.0 + 4 * k + 2)?) / 65535.0;
                    let l = t_locaux.0 + 12 * k;
                    influences.push(Influence { point, os: rang_os, poids, local: [f(l)?, f(l + 4)?, f(l + 8)?] });
                }
            }
        }
        Ok(Self { textures, materiaux, points, faces, os, influences, origine, echelle, animation })
    }
}

/// Les trois lignes de la matrice d'un `FRotator` d'Unreal.
fn rotateur(pitch: i32, yaw: i32, roll: i32) -> [[f64; 3]; 3] {
    let angle = |a: i32| f64::from(a) * std::f64::consts::PI / PI_UNREAL;
    let (sp, cp) = (angle(pitch).sin(), angle(pitch).cos());
    let (sy, cy) = (angle(yaw).sin(), angle(yaw).cos());
    let (sr, cr) = (angle(roll).sin(), angle(roll).cos());
    [
        [cp * cy, cp * sy, sp],
        [sr * sp * cy - cr * sy, sr * sp * sy + cr * cy, -sr * cp],
        [-(cr * sp * cy + sr * sy), cy * sr - cr * sp * sy, cr * cp],
    ]
}

/// Le quaternion d'une matrice de rotation donnée par ses LIGNES `a[i][j]` (v' = a × v).
fn quat_de_colonnes(a: [[f64; 3]; 3]) -> Quat {
    let trace = a[0][0] + a[1][1] + a[2][2];
    if trace > 0.0 {
        let s = (trace + 1.0).sqrt() * 2.0;
        return [(a[2][1] - a[1][2]) / s, (a[0][2] - a[2][0]) / s, (a[1][0] - a[0][1]) / s, s / 4.0];
    }
    if a[0][0] > a[1][1] && a[0][0] > a[2][2] {
        let s = (1.0 + a[0][0] - a[1][1] - a[2][2]).sqrt() * 2.0;
        return [s / 4.0, (a[0][1] + a[1][0]) / s, (a[0][2] + a[2][0]) / s, (a[2][1] - a[1][2]) / s];
    }
    if a[1][1] > a[2][2] {
        let s = (1.0 + a[1][1] - a[0][0] - a[2][2]).sqrt() * 2.0;
        return [(a[0][1] + a[1][0]) / s, s / 4.0, (a[1][2] + a[2][1]) / s, (a[0][2] - a[2][0]) / s];
    }
    let s = (1.0 + a[2][2] - a[0][0] - a[1][1]).sqrt() * 2.0;
    [(a[0][2] + a[2][0]) / s, (a[1][2] + a[2][1]) / s, s / 4.0, (a[1][0] - a[0][1]) / s]
}

/// La rotation qui met un modèle de HP3 debout et face à la caméra : celle de `RotOrigin`,
/// appliquée comme le moteur (v' = v × M, donc a = Mᵀ).
pub fn redressement(pitch: i32, yaw: i32, roll: i32) -> Quat {
    let m = rotateur(pitch, yaw, roll);
    quat_de_colonnes([[m[0][0], m[1][0], m[2][0]], [m[0][1], m[1][1], m[2][1]], [m[0][2], m[1][2], m[2][2]]])
}

/// Un niveau de détail de HP3 : (position, nombre) des influences, des coins, des faces et des
/// points.
fn niveau(lec: &mut Lecteur<'_>) -> Resultat<[(usize, usize); 4]> {
    lec.passer(4)?; // SkinningData
    lec.passer(16)?; // SkinPoints
    lec.sauter(4)?; // NumDynWedges
    lec.passer(18)?; // SmoothSections
    lec.passer(18)?; // RigidSections
    for _ in 0..2 {
        lec.passer(2)?; // SmoothIndices, RigidIndices et leur révision
        lec.sauter(4)?;
    }
    lec.sauter(12)?;
    lec.passer(32)?; // VertexStream
    let lus = [lec.paresseux(8)?, lec.paresseux(10)?, lec.paresseux(8)?, lec.paresseux(12)?];
    lec.sauter(8 + 16)?; // distance, hystérésis, quatre entiers
    Ok(lus)
}

impl MaillageUe2 {
    /// `noms` : la taille de la table des noms du paquet.
    pub fn lire(donnees: &[u8], debut: usize, fin: usize, noms: usize) -> Resultat<Self> {
        let mut lec = objet(donnees, debut, fin, noms)?;
        let d = crate::Octets(donnees);
        lec.sauter(41)?; // boîte, sphère
        if lec.i32()? != VERSION_UE2 {
            return erreur("version de modèle inattendue");
        }
        lec.sauter(4)?; // VertexCount
        lec.passer(4)?; // Verts
        let n = lec.compte(1, COMPTE_MAX)?;
        let references = (0..n).map(|_| lec.index()).collect::<Resultat<Vec<_>>>()?;
        let (echelle, origine) = (lec.reels()?, lec.reels()?);
        let rot = (lec.i32()?, lec.i32()?, lec.i32()?);
        for taille in [2, 8, 2, 10] {
            lec.passer(taille)?; // FaceLevel, Faces, CollapseWedgeThus, Wedges
        }
        let materiaux = lec.materiaux()?;
        lec.sauter(ENTRE_LOD_ET_OS)?;
        let bruts = lec.squelette()?;
        if bruts.is_empty() {
            return erreur("os sans parent");
        }
        let animation = lec.index()?;
        lec.sauter(4)?; // SkeletalDepth
        for _ in 0..5 {
            lec.vide("attaches inattendues")?;
        }
        let niveaux = lec.compte(1, COMPTE_MAX)?;
        if niveaux < 1 {
            return erreur("aucun niveau de détail");
        }
        let [t_influences, t_coins, t_faces, t_points] = niveau(&mut lec)?;
        for _ in 1..niveaux {
            niveau(&mut lec)?;
        }
        lec.vide("tableau inattendu après les niveaux")?;
        for taille in [12, 10, 12, 8, 2, 2] {
            lec.paresseux(taille)?; // l'ancien format : points, coins, faces…
        }
        if lec.p.checked_add(FIN_UE2) != Some(fin) {
            return erreur("fin de modèle inattendue");
        }

        let k = (echelle[0] + echelle[1] + echelle[2]) / 3.0;
        let repere = Repere { rotation: redressement(rot.0, rot.1, rot.2), echelle: k, origine };
        let f = |p: usize| d.f32(p).map(f64::from);
        let u = |p: usize| d.u16(p).map(usize::from);
        let points = elements(t_points, 12, |p| Ok(repere.placer([f(p)?, f(p + 4)?, f(p + 8)?])))?;
        let coins = elements(t_coins, 10, |p| Ok((u(p)?, [f(p + 2)?, f(p + 6)?])))?;
        let brutes = elements(t_faces, 8, |p| Ok(([u(p)?, u(p + 2)?, u(p + 4)?], usize::from(d.u8(p + 6)?))))?;
        let faces = faces(&brutes, &coins, materiaux.len(), points.len())?;
        // La racine reçoit le redressement ; les positions des enfants suivent l'échelle.
        let os: Vec<OsLu> = bruts
            .iter()
            .enumerate()
            .map(|(rang, &OsLu { nom, os: o })| {
                let os = if rang == 0 {
                    Os { rotation: repere.racine(o.rotation), position: repere.placer(o.position), ..o }
                } else {
                    Os { position: o.position.map(|x| x * k), ..o }
                };
                OsLu { nom, os }
            })
            .collect();
        let squelette: Vec<Os> = os.iter().map(|o| o.os).collect();
        verifier_os(&squelette)?;
        let pose = monde(&squelette, |_| None, |_| None);
        let influences = elements(t_influences, 8, |p| {
            let (poids, point, rang_os) = (f(p)?, u(p + 4)?, u(p + 6)?);
            if point >= points.len() || rang_os >= os.len() {
                return erreur("influence hors des tableaux");
            }
            let (q, v) = pose[rang_os];
            let pt = points[point];
            let local = qrot(conjugue(q), [pt[0] - v[0], pt[1] - v[1], pt[2] - v[2]]);
            Ok(Influence { point, os: rang_os, poids, local })
        })?;
        Ok(Self { references, materiaux, points, faces, os, influences, repere, animation })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::ue::tests::index;

    fn paresseux(d: &mut Vec<u8>, debut: usize, n: usize, element: &[u8]) {
        let apres = debut + d.len() + 4 + index(n as i64).len() + n * element.len();
        d.extend((apres as i32).to_le_bytes());
        d.extend(index(n as i64));
        for _ in 0..n {
            d.extend(element);
        }
    }

    fn tableau(d: &mut Vec<u8>, n: usize, element: &[u8]) {
        d.extend(index(n as i64));
        for _ in 0..n {
            d.extend(element);
        }
    }

    fn reels(d: &mut Vec<u8>, v: [f32; 3]) {
        for x in v {
            d.extend(x.to_le_bytes());
        }
    }

    /// Un os : nom, drapeaux, rotation identité, position, longueur, taille, enfants, parent.
    fn os(d: &mut Vec<u8>, nom: i64, position: [f32; 3], parent: i32) {
        d.extend(index(nom));
        d.extend([0u8; 4]);
        reels(d, [0.0, 0.0, 0.0]);
        d.extend(1.0f32.to_le_bytes());
        reels(d, position);
        d.extend([0u8; 4 + 12 + 4]);
        d.extend(parent.to_le_bytes());
    }

    /// Un SkeletalMesh d'Unreal 1 : trois points, une face, deux os, chaque point porté par un os.
    /// `debut` : sa position dans le tampon (les tableaux paresseux en dépendent).
    fn ue1(debut: usize) -> Vec<u8> {
        ue1_aux_poids(debut, &[(0, 2), (2, 1)], &[0, 1, 2])
    }

    /// Le même, un os par paquet (premier poids, nombre) ; chaque poids vise son point.
    fn ue1_aux_poids(debut: usize, paquets: &[(u16, u16)], points: &[u16]) -> Vec<u8> {
        let mut d = vec![0u8; 41];
        paresseux(&mut d, debut, 0, &[]);
        paresseux(&mut d, debut, 0, &[]);
        d.extend(index(0));
        paresseux(&mut d, debut, 0, &[]);
        d.extend([0u8; 41]);
        paresseux(&mut d, debut, 0, &[]);
        d.extend(index(1));
        d.extend(index(-3)); // une texture importée
        tableau(&mut d, 0, &[]);
        tableau(&mut d, 0, &[]);
        d.extend([0u8; 16]);
        reels(&mut d, [2.0, 2.0, 2.0]);
        reels(&mut d, [1.0, 0.0, 0.0]);
        d.extend([0u8; 20]);
        for _ in 0..3 {
            tableau(&mut d, 0, &[]);
        }
        tableau(&mut d, 1, &[0, 0, 1, 0, 2, 0, 0, 0]); // face : coins 0, 1, 2, matériau 0
        tableau(&mut d, 0, &[]);
        d.extend(index(3));
        for (point, u) in [(0u8, 0u8), (1, 255), (2, 51)] {
            d.extend([point, 0, u, 0]);
        }
        tableau(&mut d, 1, &[2, 1, 0, 0, 0, 0, 0, 0]); // matériau : deux faces, texture 0
        tableau(&mut d, 0, &[]);
        d.extend([0u8; 32]);
        tableau(&mut d, 0, &[]);
        d.extend([0u8; 4]);
        tableau(&mut d, 0, &[]);
        d.extend(index(3));
        for x in [1.0f32, 2.0, 3.0] {
            reels(&mut d, [x, 0.0, 0.0]);
        }
        d.extend(index(paquets.len() as i64));
        for rang in 0..paquets.len() {
            os(&mut d, 4 + (rang.min(1) as i64), [rang.min(1) as f32, 0.0, 0.0], 0);
        }
        d.extend(index(paquets.len() as i64)); // BoneWeightIdx
        for (premier, nombre) in paquets {
            d.extend(premier.to_le_bytes());
            d.extend(nombre.to_le_bytes());
            d.extend([0u8; 4]);
        }
        d.extend(index(points.len() as i64));
        for point in points {
            d.extend(point.to_le_bytes());
            d.extend([0xFF, 0xFF]);
        }
        d.extend(index(points.len() as i64));
        for k in 0..points.len() {
            reels(&mut d, [k as f32 + 1.0, 0.0, 0.0]);
        }
        d.extend([0u8; 4]);
        d.extend(index(7));
        d.extend([0u8; 52]);
        d
    }

    #[test]
    fn ue1_lu_jusqu_au_bout() {
        let mut d = vec![0xAAu8; 10];
        d.extend(ue1(10));
        let m = MaillageUe1::lire(&d, 10, d.len(), 8).unwrap();
        assert_eq!(m.textures, vec![-3]);
        assert_eq!(m.materiaux, vec![(0x102, 0)]);
        assert_eq!(m.points, vec![[0.0, 0.0, 0.0], [2.0, 0.0, 0.0], [4.0, 0.0, 0.0]]);
        assert_eq!(m.faces[0].sommets, [0, 1, 2]);
        assert_eq!(m.faces[0].uv[1], [1.0, 0.0]);
        assert_eq!((m.os[1].nom, m.os[1].os.position, m.os[1].os.parent), (5, [1.0, 0.0, 0.0], 0));
        assert_eq!(m.influences.len(), 3);
        assert_eq!((m.influences[2].point, m.influences[2].os, m.influences[2].poids), (2, 1, 1.0));
        assert_eq!(m.animation, 7);
    }

    #[test]
    fn ue1_tronque_ou_abime_sans_panique() {
        let d = ue1(0);
        for n in 0..d.len() {
            assert!(MaillageUe1::lire(&d[..n], 0, n, 8).is_err(), "tronqué à {n}");
            assert!(MaillageUe1::lire(&d[..n], 0, d.len(), 8).is_err(), "fin au-delà du tampon à {n}");
        }
        for i in 0..d.len() {
            for octet in [0x00, 0x3F, 0x7F, 0xC0, 0xFF] {
                let mut abime = d.clone();
                abime[i] = octet;
                let _ = MaillageUe1::lire(&abime, 0, abime.len(), 8);
            }
        }
        assert!(MaillageUe1::lire(&d, 0, d.len(), 5).is_err()); // nom d'os hors de la table
    }

    /// Des os qui partagent les mêmes poids : quelques octets par os, 65 535 influences chacun.
    #[test]
    #[cfg_attr(miri, ignore = "des millions de lectures : trop long sous Miri")]
    fn ue1_poids_partages_refuses() {
        let lire = |os: usize| {
            let d = ue1_aux_poids(0, &vec![(0, u16::MAX); os], &vec![0; usize::from(u16::MAX)]);
            MaillageUe1::lire(&d, 0, d.len(), 8).map(|m| m.influences.len())
        };
        assert_eq!(lire(2).unwrap(), 2 * usize::from(u16::MAX));
        assert!(lire(5).is_err());
    }

    #[test]
    fn redressement_d_un_quart_de_tour() {
        // Un lacet de 16 384 (un quart de tour) : l'axe X du fichier part vers +Y.
        let q = redressement(0, 16384, 0);
        let v = qrot(q, [1.0, 0.0, 0.0]);
        assert!(v[0].abs() < 1e-12 && (v[1] - 1.0).abs() < 1e-12 && v[2].abs() < 1e-12, "{v:?}");
        assert_eq!(redressement(0, 0, 0), [0.0, 0.0, 0.0, 1.0]);
        // Celle des personnages de HP3 : -Y monte en +Z, le devant (+Z) va vers la caméra (+X).
        let q = redressement(0, -16384, 16384);
        for (de, vers) in [([0.0, -1.0, 0.0], [0.0, 0.0, 1.0]), ([0.0, 0.0, 1.0], [1.0, 0.0, 0.0])] {
            let v = qrot(q, de);
            assert!(v.iter().zip(vers).all(|(a, b)| (a - b).abs() < 1e-9), "{de:?} → {v:?}");
        }
    }
}
