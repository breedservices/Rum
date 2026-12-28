//! PCM helpers for the audio pipeline.

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyBytes;

/// Scales 16-bit signed PCM samples by `volume`, matching
/// `PCMVolumeTransformer.read` in Python.
#[pyfunction]
pub(crate) fn pcm_volume<'py>(
    py: Python<'py>,
    data: &Bound<'py, PyAny>,
    volume: f64,
) -> PyResult<Bound<'py, PyBytes>> {
    let bytes = data.extract::<&[u8]>()?;
    if bytes.len() % 2 != 0 {
        return Err(PyValueError::new_err(
            "bytes length not a multiple of item size",
        ));
    }
    let volume = volume.min(2.0);
    let mut out = Vec::with_capacity(bytes.len());
    for chunk in bytes.chunks_exact(2) {
        let sample = i16::from_ne_bytes([chunk[0], chunk[1]]) as f64;
        let scaled = (sample * volume).clamp(-32768.0, 32767.0).floor() as i16;
        out.extend_from_slice(&scaled.to_ne_bytes());
    }
    Ok(PyBytes::new(py, &out))
}
