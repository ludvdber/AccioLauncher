//! `accio_lecteurs` : le module Python natif du launcher (lecteurs de `lecteurs-ea`).
//!
//! Les signatures et les types rendus sont dans `accio_lecteurs.pyi` (mypy strict de `src/core`).
//! Toute erreur de lecture devient un `ValueError`, que les appelants attrapent déjà.

use lecteurs_ea::dxt;
use lecteurs_ea::fpm::Modele;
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

#[pymodule]
fn accio_lecteurs(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(lire_fpm, m)?)?;
    m.add_function(wrap_pyfunction!(decoder_dxt, m)?)?;
    m.add_function(wrap_pyfunction!(a_de_la_transparence, m)?)?;
    Ok(())
}
