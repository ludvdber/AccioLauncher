//! `accio_lecteurs` : le module Python natif du launcher (lecteurs de `lecteurs-ea`).
//!
//! Les signatures et les types rendus sont dans `accio_lecteurs.pyi` (mypy strict de `src/core`).
//! Toute erreur de lecture devient un `ValueError`, que les appelants attrapent déjà.

use lecteurs_ea::dxt;
use lecteurs_ea::fpm::Modele;
use lecteurs_ea::ue::{AnimationUe1, AnimationUe2};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyString};

type Point = (f64, f64, f64);
type Uv = (f64, f64);
type Face = ((usize, usize, usize), (Uv, Uv, Uv), Py<PyString>);

/// Les points et les triangles du niveau de détail 0 d'un FPM4 ou FPM8, comme
/// `maillages_fpm.lire` les rendait, prêts à s'ajouter à un modèle :
///
/// - les sommets des triangles sont décalés de `decalage` (les points déjà posés) ;
/// - `hausse` s'ajoute à la hauteur (troisième coordonnée) de chaque point ;
/// - les triangles dont la texture contient `exclure` (casse ignorée ; "" : aucun) sont écartés.
///
/// Un triangle sans texture porte "". Les chaînes d'une même texture sont un seul objet Python.
#[pyfunction]
#[pyo3(signature = (donnees, decalage = 0, hausse = 0.0, exclure = ""))]
fn lire_fpm(
    py: Python<'_>,
    donnees: &[u8],
    decalage: usize,
    hausse: f64,
    exclure: &str,
) -> PyResult<(Vec<Point>, Vec<Face>)> {
    let m = Modele::lire(donnees).map_err(|e| PyValueError::new_err(e.0))?;
    let exclure = exclure.to_lowercase();
    let ecartee: Vec<bool> =
        m.textures.iter().map(|t| !exclure.is_empty() && t.to_lowercase().contains(&exclure)).collect();
    let noms: Vec<Py<PyString>> = m.textures.iter().map(|t| PyString::new(py, t).unbind()).collect();
    let sans_nom = PyString::new(py, "").unbind();
    let points = m.points.iter().map(|&[a, b, c]| (f64::from(a), f64::from(b), f64::from(c) + hausse)).collect();
    let uv = |[u, v]: [f32; 2]| (f64::from(u), f64::from(v));
    let faces = m
        .triangles
        .iter()
        .filter(|t| !t.texture.is_some_and(|i| ecartee[i]))
        .map(|t| {
            let [a, b, c] = t.sommets.map(|s| s + decalage);
            let nom = t.texture.map_or(&sans_nom, |i| &noms[i]).clone_ref(py);
            ((a, b, c), (uv(t.uv[0]), uv(t.uv[1]), uv(t.uv[2])), nom)
        })
        .collect();
    Ok((points, faces))
}

/// Pixels B V R A d'une image DXT1 (`dxt1=True`) ou DXT5, côtés multiples de 4 ; ValueError si
/// les données sont trop courtes. Le décodage se fait sans tenir le GIL : l'interface continue.
#[pyfunction]
fn decoder_dxt<'py>(
    py: Python<'py>,
    donnees: &[u8],
    largeur: usize,
    hauteur: usize,
    dxt1: bool,
) -> PyResult<Bound<'py, PyBytes>> {
    let pixels = py.detach(|| dxt::decoder(donnees, largeur, hauteur, dxt1)).map_err(|e| PyValueError::new_err(e.0))?;
    Ok(PyBytes::new(py, &pixels))
}

/// Vrai si un pixel B V R A au moins a un alpha sous 128.
#[pyfunction]
fn a_de_la_transparence(pixels: &[u8]) -> bool {
    dxt::a_de_la_transparence(pixels)
}

type Tableau = (usize, usize);
type PisteUe1 = (usize, usize, usize, usize, usize, f64, f64);
type MouvementUe1 = (i64, i64, f64, i32, Vec<usize>, Vec<PisteUe1>);
/// Os, mouvements, puis les tableaux des rotations, des positions et des temps.
type AnimUe1 = (Vec<i64>, Vec<MouvementUe1>, Tableau, Tableau, Tableau);
type PisteUe2 = (usize, usize, usize, usize, usize, usize);
type MouvementUe2 = (i64, Option<i64>, i32, f64, Vec<usize>, Vec<PisteUe2>);

/// Position dans le paquet : négative, elle ne désigne rien.
fn position(v: i64) -> PyResult<usize> {
    usize::try_from(v).map_err(|_| PyValueError::new_err("position hors du paquet"))
}

/// Les en-têtes d'un objet `Animation` d'Unreal 1 (HP1, HP2), de `debut` (après ses propriétés)
/// à `fin`, bornes vérifiées : `(os, mouvements, rotations, positions, temps)`.
///
/// - `os` : l'indice du nom de chaque os dans la table des noms (`noms` entrées) ;
/// - un mouvement : `(nom, groupe, durée, images, rangs des os, pistes)`, une piste
///   `(iq, ip, it, nq, npos, échelle, pas)` ;
/// - les trois tableaux plats de clés : `(position, nombre)`.
#[pyfunction]
fn animation_ue1(
    donnees: &[u8],
    debut: i64,
    fin: i64,
    noms: usize,
) -> PyResult<AnimUe1> {
    let a = AnimationUe1::lire(donnees, position(debut)?, position(fin)?, noms).map_err(|e| PyValueError::new_err(e.0))?;
    let mouvements = a
        .mouvements
        .into_iter()
        .map(|m| {
            let pistes = m
                .pistes
                .iter()
                .map(|p| (p.iq, p.ip, p.it, p.nq, p.npos, f64::from(p.echelle), f64::from(p.pas)))
                .collect();
            (m.nom, m.groupe, f64::from(m.duree), m.images, m.os, pistes)
        })
        .collect();
    Ok((a.os, mouvements, a.rotations, a.positions, a.temps))
}

/// Les en-têtes d'un `MeshAnimation` d'Unreal 2 (HP3) : `(os, mouvements)`. Un mouvement :
/// `(nom, groupe ou None, images, cadence, rangs des os, pistes)`, une piste : position et
/// nombre de ses rotations, de ses positions et de ses temps, à plat (6 entiers, la forme que
/// `maillages_ue2._pistes` décode).
#[pyfunction]
fn animation_ue2(donnees: &[u8], debut: i64, fin: i64, noms: usize) -> PyResult<(Vec<i64>, Vec<MouvementUe2>)> {
    let a = AnimationUe2::lire(donnees, position(debut)?, position(fin)?, noms).map_err(|e| PyValueError::new_err(e.0))?;
    let mouvements = a
        .mouvements
        .into_iter()
        .map(|m| {
            let pistes = m
                .pistes
                .iter()
                .map(|p| (p.rotations.0, p.rotations.1, p.positions.0, p.positions.1, p.temps.0, p.temps.1))
                .collect();
            (m.nom, m.groupe, m.images, f64::from(m.cadence), m.os, pistes)
        })
        .collect();
    Ok((a.os, mouvements))
}

#[pymodule]
fn accio_lecteurs(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(lire_fpm, m)?)?;
    m.add_function(wrap_pyfunction!(decoder_dxt, m)?)?;
    m.add_function(wrap_pyfunction!(a_de_la_transparence, m)?)?;
    m.add_function(wrap_pyfunction!(animation_ue1, m)?)?;
    m.add_function(wrap_pyfunction!(animation_ue2, m)?)?;
    Ok(())
}
