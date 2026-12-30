//! `accio_lecteurs` : le module Python natif du launcher (lecteurs de `lecteurs-ea`).
//!
//! Les signatures et les types rendus sont dans `accio_lecteurs.pyi` (mypy strict de `src/core`).
//! Toute erreur de lecture devient un `ValueError`, que les appelants attrapent déjà.

#![deny(unsafe_code)]

use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::{Arc, Mutex};
use std::thread;

use lecteurs_ea::ccd;
use lecteurs_ea::dxt;
use lecteurs_ea::empreintes;
use lecteurs_ea::fpm::Modele;
use lecteurs_ea::maillages_ue;
use lecteurs_ea::partie_qwc::Partie as PartieQwc;
use lecteurs_ea::{palette, paquet_ue};
use lecteurs_ea::peau::{self, Influence};
use lecteurs_ea::ue::{self, AnimationUe1, AnimationUe2};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyString, PyTuple};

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


type Quat = (f64, f64, f64, f64);
type FaceUe = ((usize, usize, usize), (Uv, Uv, Uv), usize);
type OsUe = (i64, Quat, Point, usize);
type InfluenceUe = (usize, usize, f64, Point);
/// Textures, matériaux, points, faces, os, influences, origine, échelle, animation.
type MaillageUe1 =
    (Vec<i64>, Vec<(u32, i32)>, Vec<Point>, Vec<FaceUe>, Vec<OsUe>, Vec<InfluenceUe>, Point, Point, i64);
/// Références des matériaux, matériaux, points, faces, os, influences, repère, animation.
type MaillageUe2 =
    (Vec<i64>, Vec<(u32, i32)>, Vec<Point>, Vec<FaceUe>, Vec<OsUe>, Vec<InfluenceUe>, (Quat, f64, Point), i64);

fn point([x, y, z]: [f64; 3]) -> Point {
    (x, y, z)
}

fn quat([x, y, z, w]: [f64; 4]) -> Quat {
    (x, y, z, w)
}

fn faces_ue(faces: &[maillages_ue::Face]) -> Vec<FaceUe> {
    let uv = |[u, v]: [f64; 2]| (u, v);
    faces
        .iter()
        .map(|f| {
            let [a, b, c] = f.sommets;
            ((a, b, c), (uv(f.uv[0]), uv(f.uv[1]), uv(f.uv[2])), f.materiau)
        })
        .collect()
}

fn os_ue(os: &[maillages_ue::OsLu]) -> Vec<OsUe> {
    os.iter().map(|o| (o.nom, quat(o.os.rotation), point(o.os.position), o.os.parent)).collect()
}

fn influences_ue(influences: &[Influence]) -> Vec<InfluenceUe> {
    influences.iter().map(|i| (i.point, i.os, i.poids, point(i.local))).collect()
}

/// Un `SkeletalMesh` d'Unreal 1 (HP1, HP2), de `debut` (après ses propriétés) à `fin`, bornes
/// vérifiées, en pose de référence : `(textures, matériaux, points, faces, os, influences, origine,
/// échelle, animation)`. Textures et animation sont des références d'objets ; un matériau est
/// `(drapeaux, rang de sa texture)`, un os `(nom, rotation, position, parent)`, une influence
/// `(point, os, poids, point dans le repère de l'os)`.
#[pyfunction]
fn maillage_ue1(py: Python<'_>, donnees: &[u8], debut: i64, fin: i64, noms: usize) -> PyResult<MaillageUe1> {
    let (debut, fin) = (position(debut)?, position(fin)?);
    let m = py.detach(|| maillages_ue::MaillageUe1::lire(donnees, debut, fin, noms)).map_err(|e| PyValueError::new_err(e.0))?;
    Ok((
        m.textures,
        m.materiaux,
        m.points.into_iter().map(point).collect(),
        faces_ue(&m.faces),
        os_ue(&m.os),
        influences_ue(&m.influences),
        point(m.origine),
        point(m.echelle),
        m.animation,
    ))
}

/// Un `SkeletalMesh` d'Unreal 2 (HP3), debout, l'origine nulle et l'échelle 1 : comme
/// [`maillage_ue1`], avec les références des matériaux et le repère `(rotation, échelle, origine)`
/// qui a placé le modèle, au lieu des textures, de l'origine et de l'échelle.
#[pyfunction]
fn maillage_ue2(py: Python<'_>, donnees: &[u8], debut: i64, fin: i64, noms: usize) -> PyResult<MaillageUe2> {
    let (debut, fin) = (position(debut)?, position(fin)?);
    let m = py.detach(|| maillages_ue::MaillageUe2::lire(donnees, debut, fin, noms)).map_err(|e| PyValueError::new_err(e.0))?;
    let r = m.repere;
    Ok((
        m.references,
        m.materiaux,
        m.points.into_iter().map(point).collect(),
        faces_ue(&m.faces),
        os_ue(&m.os),
        influences_ue(&m.influences),
        (quat(r.rotation), r.echelle, point(r.origine)),
        m.animation,
    ))
}

/// Un import : `(objet qui le contient, indice de son nom)`.
type ImportUe = (i32, i64);
/// Un export : `(classe, parent, indice du nom, drapeaux, taille, position)`.
type ExportUe = (i64, i64, i64, u32, i64, i64);
/// Noms, imports, exports.
type TablesUe = (Vec<String>, Vec<ImportUe>, Vec<ExportUe>);

/// Les tables d'un paquet Unreal (HP1 à HP3) : `(noms, imports, exports)`, les noms des
/// imports et des exports en indices vérifiés dans `noms` ; ValueError si le paquet ne se lit pas.
#[pyfunction]
fn tables_ue(py: Python<'_>, donnees: &[u8]) -> PyResult<TablesUe> {
    let t = py.detach(|| paquet_ue::Tables::lire(donnees)).map_err(|e| PyValueError::new_err(e.0))?;
    let imports = t.imports.iter().map(|i| (i.dans, i.nom)).collect();
    let exports = t.exports.iter().map(|e| (e.classe, e.parent, e.nom, e.drapeaux, e.taille, e.position)).collect();
    Ok((t.noms, imports, exports))
}

/// Les pixels B V R A d'une image à palette (un octet par pixel) : un indice hors de la palette est
/// transparent, l'indice 0 aussi si `masquee` ; l'alpha de la palette ne sert pas.
#[pyfunction]
fn bgra_de_palette<'py>(
    py: Python<'py>,
    indices: &[u8],
    palette: Vec<(u8, u8, u8, u8)>,
    masquee: bool,
) -> Bound<'py, PyBytes> {
    let couleurs: Vec<palette::Couleur> = palette.iter().map(|&(r, v, b, _)| [r, v, b]).collect();
    let pixels = py.detach(|| palette::bgra(indices, &couleurs, masquee));
    PyBytes::new(py, &pixels)
}

/// Les clés décodées d'une piste, en tuples Python : rotations, positions, temps.
type ClesPy<'py> = (Bound<'py, PyTuple>, Bound<'py, PyTuple>, Bound<'py, PyTuple>);

fn cles_py<'py>(py: Python<'py>, cles: Vec<ue::Cles>) -> PyResult<Vec<ClesPy<'py>>> {
    cles.into_iter()
        .map(|(q, v, t)| {
            Ok((
                PyTuple::new(py, q.into_iter().map(quat))?,
                PyTuple::new(py, v.into_iter().map(point))?,
                PyTuple::new(py, t)?,
            ))
        })
        .collect()
}

/// Les clés des pistes d'un mouvement de HP1-HP2, décodées : `(rotations, positions, temps)` par
/// piste. `rotations`, `positions`, `temps` : où commencent les tableaux plats (ceux
/// d'`animation_ue1`) ; une piste : `(iq, ip, it, nq, npos, échelle, pas)` telle qu'il l'a rendue.
#[pyfunction]
fn cles_ue1<'py>(
    py: Python<'py>,
    donnees: &[u8],
    rotations: usize,
    positions: usize,
    temps: usize,
    pistes: Vec<PisteUe1>,
) -> PyResult<Vec<ClesPy<'py>>> {
    let pistes: Vec<ue::PisteUe1> = pistes
        .into_iter()
        // Échelle et pas sont des f32 du fichier, rendus en f64 par `animation_ue1` : retour exact.
        .map(|(iq, ip, it, nq, npos, echelle, pas)| ue::PisteUe1 { iq, ip, it, nq, npos, echelle: echelle as f32, pas: pas as f32 })
        .collect();
    let cles = py.detach(|| ue::cles_ue1(donnees, rotations, positions, temps, &pistes)).map_err(|e| PyValueError::new_err(e.0))?;
    cles_py(py, cles)
}

/// Les clés des pistes d'un mouvement de HP3, décodées : `(rotations, positions, temps)` par piste.
/// Une piste : les 6 entiers d'`animation_ue2` ; `racines` : la piste vise-t-elle l'os 0 ;
/// `repere` : `(rotation, échelle, origine)` rendu par `maillage_ue2`.
#[pyfunction]
fn cles_ue2<'py>(
    py: Python<'py>,
    donnees: &[u8],
    pistes: Vec<PisteUe2>,
    racines: Vec<bool>,
    cadence: f64,
    repere: (Quat, f64, Point),
) -> PyResult<Vec<ClesPy<'py>>> {
    let pistes: Vec<ue::PisteUe2> = pistes
        .into_iter()
        .map(|(dq, nq, dp, np, dt, nt)| ue::PisteUe2 { rotations: (dq, nq), positions: (dp, np), temps: (dt, nt) })
        .collect();
    let ((x, y, z, w), echelle, (a, b, c)) = repere;
    let repere = maillages_ue::Repere { rotation: [x, y, z, w], echelle, origine: [a, b, c] };
    let cles = py.detach(|| ue::cles_ue2(donnees, &pistes, &racines, cadence, &repere)).map_err(|e| PyValueError::new_err(e.0))?;
    cles_py(py, cles)
}

/// Les points tournés par `q` (q v q*).
#[pyfunction]
fn tourner<'py>(py: Python<'py>, q: Quat, points: Vec<Point>) -> PyResult<Bound<'py, PyTuple>> {
    let q = [q.0, q.1, q.2, q.3];
    PyTuple::new(py, points.into_iter().map(|(x, y, z)| point(peau::qrot(q, [x, y, z]))))
}

/// Les os et la peau d'un modèle, prêts à recalculer ses points à chaque image (`maillages_ue1`).
#[pyclass(frozen, module = "accio_lecteurs")]
struct Peau(peau::Peau);

/// Les rangs d'un dictionnaire qui désignent un os ; les autres ne désignent rien et s'ignorent.
fn par_rang<T: Copy>(n: usize, valeurs: Option<HashMap<i64, T>>) -> Vec<Option<T>> {
    let mut v = vec![None; n];
    for (rang, x) in valeurs.unwrap_or_default() {
        if let Some(case) = usize::try_from(rang).ok().and_then(|r| v.get_mut(r)) {
            *case = Some(x);
        }
    }
    v
}

impl Peau {
    fn pose(&self, retouches: Option<HashMap<i64, Quat>>, locaux: Option<HashMap<i64, (Quat, Point)>>) -> Vec<([f64; 4], [f64; 3])> {
        let n = self.0.os.len();
        let retouches = par_rang(n, retouches);
        let locaux = par_rang(n, locaux);
        peau::monde(
            &self.0.os,
            |r| retouches[r].map(|(x, y, z, w)| [x, y, z, w]),
            |r| locaux[r].map(|((x, y, z, w), (a, b, c))| ([x, y, z, w], [a, b, c])),
        )
    }
}

#[pymethods]
impl Peau {
    /// `os` : `(rotation, position, parent)` de chaque os, chaque parent avant son enfant ;
    /// `influences` : `(point, os, poids, point dans le repère de l'os)` ; `repos` : les points de la
    /// pose de référence ; `origine` et `echelle` : ce que la peau retire puis applique.
    /// ValueError si un rang sort de ses tableaux.
    #[new]
    fn new(
        os: Vec<(Quat, Point, usize)>,
        influences: Vec<InfluenceUe>,
        repos: Vec<Point>,
        origine: Point,
        echelle: Point,
    ) -> PyResult<Self> {
        let os = os
            .into_iter()
            .map(|((x, y, z, w), (a, b, c), parent)| peau::Os { rotation: [x, y, z, w], position: [a, b, c], parent })
            .collect();
        let influences = influences
            .into_iter()
            .map(|(point, os, poids, (a, b, c))| Influence { point, os, poids, local: [a, b, c] })
            .collect();
        let repos = repos.into_iter().map(|(x, y, z)| [x, y, z]).collect();
        let (o, e) = (origine, echelle);
        peau::Peau::new(os, influences, repos, [o.0, o.1, o.2], [e.0, e.1, e.2])
            .map(Peau)
            .map_err(|e| PyValueError::new_err(e.0))
    }

    /// (rotation, position) de chaque os dans le repère du modèle. Une retouche tourne l'os sur place,
    /// ses enfants avec lui ; `locaux` remplace sa rotation et sa position par rapport au parent.
    #[pyo3(signature = (retouches = None, locaux = None))]
    fn monde(&self, retouches: Option<HashMap<i64, Quat>>, locaux: Option<HashMap<i64, (Quat, Point)>>) -> Vec<(Quat, Point)> {
        self.pose(retouches, locaux).into_iter().map(|(q, v)| (quat(q), point(v))).collect()
    }

    /// Les points pondérés par les os ainsi posés, puis tournés par `tourner` s'il est donné.
    #[pyo3(signature = (retouches = None, locaux = None, tourner = None))]
    fn points<'py>(
        &self,
        py: Python<'py>,
        retouches: Option<HashMap<i64, Quat>>,
        locaux: Option<HashMap<i64, (Quat, Point)>>,
        tourner: Option<Quat>,
    ) -> PyResult<Bound<'py, PyTuple>> {
        let pose = self.pose(retouches, locaux);
        let tourner = tourner.map(|(x, y, z, w)| [x, y, z, w]);
        let points = py.detach(|| self.0.points(&pose, tourner));
        PyTuple::new(py, points.into_iter().map(point))
    }
}

/// Les empreintes SHA-256 d'une liste de fichiers, calculées en arrière-plan par plusieurs fils
/// (`lecteurs::empreintes`) : le constructeur part aussitôt, `avance` se lit pendant le travail,
/// `resultats` attend la fin sans tenir le GIL.
#[pyclass(frozen, module = "accio_lecteurs")]
struct Empreintes {
    suivi: Arc<empreintes::Suivi>,
    total: u64,
    fil: Mutex<Option<thread::JoinHandle<empreintes::Resultats>>>,
}

#[pymethods]
impl Empreintes {
    #[new]
    #[pyo3(signature = (chemins, fils = 0))]
    fn new(chemins: Vec<PathBuf>, fils: usize) -> Self {
        let total = chemins.iter().map(|c| std::fs::metadata(c).map_or(0, |m| m.len())).sum();
        let suivi = Arc::new(empreintes::Suivi::default());
        let partage = Arc::clone(&suivi);
        let fil = thread::spawn(move || empreintes::empreintes(&chemins, fils, &partage));
        Self { suivi, total, fil: Mutex::new(Some(fil)) }
    }

    /// La somme des tailles des fichiers au départ.
    #[getter]
    fn total(&self) -> u64 {
        self.total
    }

    /// (octets lus, dernier fichier commencé).
    fn avance(&self) -> (u64, String) {
        (self.suivi.fait(), self.suivi.courant())
    }

    /// Arrête les fils au prochain bloc ; les fichiers pas finis rendent l'erreur « annulé ».
    fn annuler(&self) {
        self.suivi.annuler();
    }

    fn fini(&self) -> bool {
        self.fil.lock().map_or(true, |f| f.as_ref().is_none_or(|f| f.is_finished()))
    }

    /// (sha256 en hexadécimal, taille, "") ou ("", 0, message d'erreur) pour chaque fichier, dans l'ordre
    /// donné. Attend la fin des fils sans tenir le GIL ; se demande une fois.
    fn resultats(&self, py: Python<'_>) -> PyResult<Vec<(String, u64, String)>> {
        let fil = self
            .fil
            .lock()
            .map_err(|_| PyValueError::new_err("empreintes : verrou empoisonné"))?
            .take()
            .ok_or_else(|| PyValueError::new_err("empreintes : résultats déjà rendus"))?;
        let r = py.detach(|| fil.join()).map_err(|_| PyValueError::new_err("empreintes : un fil a paniqué"))?;
        Ok(r.into_iter()
            .map(|e| match e {
                Ok(e) => (e.hex(), e.taille, String::new()),
                Err(message) => (String::new(), 0, message),
            })
            .collect())
    }
}

/// Ce qu'on sait lire d'une partie de Coupe du Monde de Quidditch : les cartes possédées `(groupe,
/// rang)`, le nombre de cartes gagnées et de records battus (None si la partie n'en a pas), et les
/// défis `(maison, rang, état, temps du joueur, (trois temps à battre))`.
#[pyfunction]
#[allow(clippy::type_complexity)]
fn partie_qwc(
    donnees: &[u8],
) -> PyResult<(Vec<(u8, u8)>, Option<u32>, Option<u32>, Vec<(u8, u8, u32, f32, (f32, f32, f32))>)> {
    let p = PartieQwc::lire(donnees).map_err(|e| PyValueError::new_err(e.0))?;
    let defis = p
        .defis()
        .into_iter()
        .map(|d| (d.maison, d.rang, d.etat, d.resultat, (d.temps[0], d.temps[1], d.temps[2])))
        .collect();
    Ok((p.cartes(), p.cartes_gagnees(), p.records_battus(), defis))
}

/// Les textes d'une langue de Coupe du Monde de Quidditch (`language/*.ccd`), par empreinte.
#[pyfunction]
fn textes_ccd(py: Python<'_>, donnees: &[u8], empreintes: Vec<u32>) -> PyResult<Vec<Option<String>>> {
    py.detach(|| ccd::textes(&ccd::ouvrir(donnees)?, &empreintes)).map_err(|e: lecteurs_ea::Erreur| PyValueError::new_err(e.0))
}

/// Les illustrations d'un groupe de cartes (`VCPC*.ccd`) : (nom, largeur, hauteur, B V R A), réduites `reduction` fois.
#[pyfunction]
#[allow(clippy::type_complexity)]
fn images_ccd<'py>(
    py: Python<'py>,
    donnees: &[u8],
    reduction: usize,
) -> PyResult<Vec<(String, usize, usize, Bound<'py, PyBytes>)>> {
    let images = py
        .detach(|| ccd::images(&ccd::ouvrir(donnees)?, reduction))
        .map_err(|e: lecteurs_ea::Erreur| PyValueError::new_err(e.0))?;
    Ok(images.into_iter().map(|i| (i.nom, i.largeur, i.hauteur, PyBytes::new(py, &i.bvra))).collect())
}

#[pymodule]
fn accio_lecteurs(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(lire_fpm, m)?)?;
    m.add_function(wrap_pyfunction!(decoder_dxt, m)?)?;
    m.add_function(wrap_pyfunction!(a_de_la_transparence, m)?)?;
    m.add_function(wrap_pyfunction!(animation_ue1, m)?)?;
    m.add_function(wrap_pyfunction!(animation_ue2, m)?)?;
    m.add_function(wrap_pyfunction!(maillage_ue1, m)?)?;
    m.add_function(wrap_pyfunction!(maillage_ue2, m)?)?;
    m.add_function(wrap_pyfunction!(tourner, m)?)?;
    m.add_function(wrap_pyfunction!(cles_ue1, m)?)?;
    m.add_function(wrap_pyfunction!(cles_ue2, m)?)?;
    m.add_function(wrap_pyfunction!(tables_ue, m)?)?;
    m.add_function(wrap_pyfunction!(bgra_de_palette, m)?)?;
    m.add_function(wrap_pyfunction!(partie_qwc, m)?)?;
    m.add_function(wrap_pyfunction!(textes_ccd, m)?)?;
    m.add_function(wrap_pyfunction!(images_ccd, m)?)?;
    m.add_class::<Peau>()?;
    m.add_class::<Empreintes>()?;
    Ok(())
}
