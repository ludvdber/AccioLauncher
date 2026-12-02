//! Les os et la peau des modèles de HP1 à HP3 : la pose du squelette dans le repère du modèle, puis
//! les points pondérés par leurs os. Le calcul de chaque image de la visionneuse (`maillages_ue1`).
//!
//! Les conventions sont celles du Python d'avant, à l'opération près (mêmes valeurs à l'arrondi
//! près) : toutes les rotations écrites se prennent CONJUGUÉES, racine comprise, et un point
//! qu'aucun os ne porte garde sa place de repos.

use crate::{erreur, Resultat};

/// Un quaternion (x, y, z, w).
pub type Quat = [f64; 4];
/// Un point ou un vecteur.
pub type Point = [f64; 3];

/// Le produit de deux rotations : `a` après `b`.
pub fn qmul(a: Quat, b: Quat) -> Quat {
    let [ax, ay, az, aw] = a;
    let [bx, by, bz, bw] = b;
    [
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    ]
}

/// Le conjugué : la rotation inverse d'un quaternion unitaire.
pub fn conjugue([x, y, z, w]: Quat) -> Quat {
    [-x, -y, -z, w]
}

/// `v` tourné par `q` (q v q*).
pub fn qrot(q: Quat, v: Point) -> Point {
    let r = qmul(qmul(q, [v[0], v[1], v[2], 0.0]), conjugue(q));
    [r[0], r[1], r[2]]
}

/// Un os du squelette de référence : rotation et position par rapport à son parent.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Os {
    pub rotation: Quat,
    pub position: Point,
    /// Le rang du parent, toujours AVANT l'os (sauf pour la racine, l'os 0, qui n'en a pas).
    pub parent: usize,
}

/// Le poids d'un os sur un point, et le point dans le repère de l'os.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Influence {
    pub point: usize,
    pub os: usize,
    pub poids: f64,
    pub local: Point,
}

/// Vérifie que chaque os vient après son parent : la pose se calcule en un seul passage.
pub fn verifier_os(os: &[Os]) -> Resultat<()> {
    if os.iter().enumerate().skip(1).any(|(rang, o)| o.parent >= rang) {
        return erreur("os rangé avant son parent");
    }
    Ok(())
}

/// (rotation, position) de chaque os dans le repère du modèle. `retouche(rang)` tourne un os sur
/// place, ses enfants avec lui ; `local(rang)` remplace sa rotation et sa position par rapport au
/// parent (les clés d'un mouvement). `os` doit avoir passé [`verifier_os`].
pub fn monde(
    os: &[Os],
    retouche: impl Fn(usize) -> Option<Quat>,
    local: impl Fn(usize) -> Option<(Quat, Point)>,
) -> Vec<(Quat, Point)> {
    let mut m: Vec<(Quat, Point)> = Vec::with_capacity(os.len());
    for (rang, o) in os.iter().enumerate() {
        let (rotation, position) = local(rang).unwrap_or((o.rotation, o.position));
        let (mut q, v) = if rang == 0 {
            (conjugue(rotation), position)
        } else {
            let (pq, pv) = m[o.parent];
            let t = qrot(pq, position);
            (qmul(pq, conjugue(rotation)), [pv[0] + t[0], pv[1] + t[1], pv[2] + t[2]])
        };
        if let Some(r) = retouche(rang) {
            q = qmul(r, q);
        }
        m.push((q, v));
    }
    m
}

/// Ce qu'il faut pour recalculer les points d'un modèle à chaque image.
#[derive(Debug, Clone)]
pub struct Peau {
    pub os: Vec<Os>,
    pub influences: Vec<Influence>,
    /// La pose de référence, déjà placée : la place d'un point qu'aucun os ne porte.
    pub repos: Vec<Point>,
    pub origine: Point,
    pub echelle: Point,
}

impl Peau {
    /// Vérifie les os et les rangs des influences.
    pub fn new(os: Vec<Os>, influences: Vec<Influence>, repos: Vec<Point>, origine: Point, echelle: Point) -> Resultat<Self> {
        verifier_os(&os)?;
        if influences.iter().any(|i| i.point >= repos.len() || i.os >= os.len()) {
            return erreur("influence hors des tableaux");
        }
        Ok(Self { os, influences, repos, origine, echelle })
    }

    /// Les points pondérés par les os posés (`monde`), dans le repère des points de repos, puis
    /// tournés par `tourner` s'il est donné.
    pub fn points(&self, monde: &[(Quat, Point)], tourner: Option<Quat>) -> Vec<Point> {
        let mut somme = vec![[0.0f64; 3]; self.repos.len()];
        let mut porte = vec![false; self.repos.len()];
        for inf in &self.influences {
            let (q, v) = monde[inf.os];
            let r = qrot(q, inf.local);
            let s = &mut somme[inf.point];
            s[0] += (r[0] + v[0]) * inf.poids;
            s[1] += (r[1] + v[1]) * inf.poids;
            s[2] += (r[2] + v[2]) * inf.poids;
            porte[inf.point] = true;
        }
        let ([ox, oy, oz], [ex, ey, ez]) = (self.origine, self.echelle);
        somme
            .iter()
            .zip(&porte)
            .zip(&self.repos)
            .map(|((&[x, y, z], &p), &repos)| if p { [(x - ox) * ex, (y - oy) * ey, (z - oz) * ez] } else { repos })
            .map(|p| tourner.map_or(p, |q| qrot(q, p)))
            .collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const ID: Quat = [0.0, 0.0, 0.0, 1.0];

    fn proche(a: Point, b: Point) -> bool {
        a.iter().zip(b).all(|(x, y)| (x - y).abs() < 1e-12)
    }

    /// Un quart de tour autour de Z, tel qu'écrit dans le fichier (conjugué à la lecture).
    fn quart_z() -> Quat {
        let s = std::f64::consts::FRAC_1_SQRT_2;
        [0.0, 0.0, -s, s]
    }

    #[test]
    fn enfant_suit_son_parent() {
        let os = [
            Os { rotation: quart_z(), position: [0.0, 0.0, 0.0], parent: 0 },
            Os { rotation: ID, position: [1.0, 0.0, 0.0], parent: 0 },
        ];
        let m = monde(&os, |_| None, |_| None);
        assert!(proche(m[1].1, [0.0, 1.0, 0.0]));
        // Une retouche de la racine tourne l'enfant avec elle.
        let m = monde(&os, |r| (r == 0).then(|| conjugue(quart_z())), |_| None);
        assert!(proche(m[1].1, [-1.0, 0.0, 0.0]));
        assert!(proche(qrot(m[0].0, [1.0, 0.0, 0.0]), [-1.0, 0.0, 0.0]));
        // Une clé locale remplace la position de l'enfant.
        let m = monde(&os, |_| None, |r| (r == 1).then_some((ID, [2.0, 0.0, 0.0])));
        assert!(proche(m[1].1, [0.0, 2.0, 0.0]));
    }

    #[test]
    fn point_sans_os_reste_au_repos() {
        let os = vec![Os { rotation: ID, position: [1.0, 2.0, 3.0], parent: 0 }];
        let inf = vec![Influence { point: 0, os: 0, poids: 1.0, local: [1.0, 0.0, 0.0] }];
        let peau = Peau::new(os, inf, vec![[9.0; 3], [7.0; 3]], [1.0, 0.0, 0.0], [2.0, 2.0, 2.0]).unwrap();
        let m = monde(&peau.os, |_| None, |_| None);
        let p = peau.points(&m, None);
        assert!(proche(p[0], [2.0, 4.0, 6.0]));
        assert_eq!(p[1], [7.0; 3]);
        let tourne = peau.points(&m, Some(conjugue(quart_z())));
        assert!(proche(tourne[1], [-7.0, 7.0, 7.0]));
    }

    #[test]
    fn rangs_verifies() {
        let os = vec![Os { rotation: ID, position: [0.0; 3], parent: 0 }, Os { rotation: ID, position: [0.0; 3], parent: 1 }];
        assert!(verifier_os(&os).is_err());
        let bon = vec![Os { rotation: ID, position: [0.0; 3], parent: 3 }];
        assert!(verifier_os(&bon).is_ok()); // la racine n'a pas de parent
        let inf = vec![Influence { point: 1, os: 0, poids: 1.0, local: [0.0; 3] }];
        assert!(Peau::new(bon.clone(), inf, vec![[0.0; 3]], [0.0; 3], [1.0; 3]).is_err());
        let inf = vec![Influence { point: 0, os: 1, poids: 1.0, local: [0.0; 3] }];
        assert!(Peau::new(bon, inf, vec![[0.0; 3]], [0.0; 3], [1.0; 3]).is_err());
    }
}
