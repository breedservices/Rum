//! Native RTP header parsing and extension handling.

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyDict, PyTuple};
use pyo3::IntoPyObjectExt;

fn bytes_of(data: &Bound<'_, PyAny>) -> PyResult<Vec<u8>> {
    data.extract::<Vec<u8>>()
}

fn make_tuple<'py>(py: Python<'py>, items: Vec<Py<PyAny>>) -> PyResult<Bound<'py, PyTuple>> {
    PyTuple::new(py, items)
}

#[pyfunction]
pub(crate) fn parse_rtp<'py>(
    py: Python<'py>,
    data: &Bound<'py, PyAny>,
) -> PyResult<Bound<'py, PyTuple>> {
    let bytes = bytes_of(data)?;
    if bytes.len() < 12 {
        return Err(PyValueError::new_err("RTP packet is too short"));
    }
    let version = bytes[0] >> 6;
    let padding = bytes[0] & 0b0010_0000 != 0;
    let extended = bytes[0] & 0b0001_0000 != 0;
    let cc = bytes[0] & 0b0000_1111;
    let marker = bytes[1] & 0b1000_0000 != 0;
    let payload_type = bytes[1] & 0b0111_1111;
    let sequence = u16::from_be_bytes([bytes[2], bytes[3]]);
    let timestamp = u32::from_be_bytes(bytes[4..8].try_into().unwrap());
    let ssrc = u32::from_be_bytes(bytes[8..12].try_into().unwrap());
    let header = &bytes[..12];
    let mut offset = 12;
    let mut csrcs = Vec::new();
    if cc > 0 {
        let end = 12 + cc as usize * 4;
        if bytes.len() < end {
            return Err(PyValueError::new_err("RTP packet is too short for CSRCs"));
        }
        for chunk in bytes[12..end].chunks_exact(4) {
            csrcs.push(u32::from_be_bytes(chunk.try_into().unwrap()));
        }
        offset = end;
    }
    let csrcs = PyTuple::new(py, csrcs)?;
    let payload = &bytes[offset..];
    make_tuple(
        py,
        vec![
            version.into_py_any(py)?,
            padding.into_py_any(py)?,
            extended.into_py_any(py)?,
            cc.into_py_any(py)?,
            marker.into_py_any(py)?,
            payload_type.into_py_any(py)?,
            sequence.into_py_any(py)?,
            timestamp.into_py_any(py)?,
            ssrc.into_py_any(py)?,
            csrcs.into_py_any(py)?,
            PyBytes::new(py, header).into_py_any(py)?,
            PyBytes::new(py, payload).into_py_any(py)?,
        ],
    )
}

#[pyfunction]
pub(crate) fn parse_rtp_raw<'py>(
    py: Python<'py>,
    data: &Bound<'py, PyAny>,
    rtpsize: bool,
) -> PyResult<Bound<'py, PyTuple>> {
    let bytes = bytes_of(data)?;
    if bytes.len() < 12 {
        return Err(PyValueError::new_err("RTP packet is too short"));
    }
    let sequence = u16::from_be_bytes([bytes[2], bytes[3]]);
    let timestamp = u32::from_be_bytes(bytes[4..8].try_into().unwrap());
    let ssrc = u32::from_be_bytes(bytes[8..12].try_into().unwrap());
    let mut cutoff = 12;
    if rtpsize {
        cutoff += (bytes[0] & 0b0000_1111) as usize * 4;
        if bytes[0] & 0b0001_0000 != 0 {
            cutoff += 4;
        }
    }
    let cutoff = cutoff.min(bytes.len());
    make_tuple(
        py,
        vec![
            sequence.into_py_any(py)?,
            timestamp.into_py_any(py)?,
            ssrc.into_py_any(py)?,
            PyBytes::new(py, &bytes[..cutoff]).into_py_any(py)?,
            PyBytes::new(py, &bytes[cutoff..]).into_py_any(py)?,
        ],
    )
}

#[pyfunction]
pub(crate) fn adjust_rtpsize<'py>(
    py: Python<'py>,
    data: &Bound<'py, PyAny>,
    extended: bool,
) -> PyResult<Bound<'py, PyTuple>> {
    let bytes = bytes_of(data)?;
    let len = bytes.len();
    let nonce = if len >= 4 { &bytes[len - 4..] } else { &bytes[..] };
    let (header_extra, new_data): (&[u8], &[u8]) = if !extended {
        (&[], if len >= 4 { &bytes[..len - 4] } else { &[] })
    } else {
        let extra = if len >= 4 { &bytes[..4] } else { &bytes[..] };
        let rest = if len >= 8 { &bytes[4..len - 4] } else { &[] };
        (extra, rest)
    };
    make_tuple(
        py,
        vec![
            PyBytes::new(py, nonce).into_py_any(py)?,
            PyBytes::new(py, header_extra).into_py_any(py)?,
            PyBytes::new(py, new_data).into_py_any(py)?,
        ],
    )
}

fn parse_bede_header(data: &[u8], length: usize, result: &Bound<'_, PyDict>) -> PyResult<()> {
    let mut offset = 4usize;
    let mut n = 0usize;
    let max_bytes = length * 4 + 4;
    while n < length {
        if offset >= data.len() || offset >= max_bytes {
            break;
        }
        let next_byte = data[offset];
        if next_byte == 0 {
            offset += 1;
            continue;
        }
        let el_id = next_byte >> 4;
        let el_len = 1 + (next_byte & 0b0000_1111) as usize;
        let start = (offset + 1).min(data.len());
        let end = (offset + 1 + el_len).min(data.len());
        result.set_item(el_id, PyBytes::new(result.py(), &data[start..end]))?;
        offset += 1 + el_len;
        n += 1;
    }
    Ok(())
}

#[pyfunction]
#[pyo3(signature = (data, header, rtpsize, extended))]
pub(crate) fn update_extended_header<'py>(
    py: Python<'py>,
    data: &Bound<'py, PyAny>,
    header: &Bound<'py, PyAny>,
    rtpsize: bool,
    extended: bool,
) -> PyResult<Bound<'py, PyTuple>> {
    let extension_data = PyDict::new(py);
    if !extended {
        return make_tuple(
            py,
            vec![
                0usize.into_py_any(py)?,
                py.None().into_py_any(py)?,
                extension_data.into_py_any(py)?,
            ],
        );
    }
    let mut bytes = bytes_of(data)?;
    if rtpsize {
        let header_bytes = bytes_of(header)?;
        let prefix = if header_bytes.len() >= 4 {
            &header_bytes[header_bytes.len() - 4..]
        } else {
            &header_bytes[..]
        };
        let mut combined = Vec::with_capacity(prefix.len() + bytes.len());
        combined.extend_from_slice(prefix);
        combined.extend_from_slice(&bytes);
        bytes = combined;
    }
    if bytes.len() < 4 {
        return make_tuple(
            py,
            vec![
                0usize.into_py_any(py)?,
                py.None().into_py_any(py)?,
                extension_data.into_py_any(py)?,
            ],
        );
    }
    let profile = &bytes[..2];
    let length = u16::from_be_bytes([bytes[2], bytes[3]]) as usize;
    let total_ext_length = length * 4;
    if profile == b"\xbe\xde" {
        parse_bede_header(&bytes, length, &extension_data)?;
    }
    let mut extension = py.None();
    if bytes.len() >= 4 + total_ext_length {
        let mut values = Vec::with_capacity(length);
        for chunk in bytes[4..4 + total_ext_length].chunks_exact(4) {
            values.push(u32::from_be_bytes(chunk.try_into().unwrap()));
        }
        let values = PyTuple::new(py, values)?;
        let ext = make_tuple(
            py,
            vec![
                PyBytes::new(py, profile).into_py_any(py)?,
                length.into_py_any(py)?,
                values.into_py_any(py)?,
            ],
        )?;
        extension = ext.into_any().unbind();
    }
    let mut offset = 4 + total_ext_length;
    if rtpsize {
        offset = offset.saturating_sub(4);
    }
    let offset = offset.min(bytes.len());
    make_tuple(
        py,
        vec![
            offset.into_py_any(py)?,
            extension.into_py_any(py)?,
            extension_data.into_py_any(py)?,
        ],
    )
}

#[pyfunction]
pub(crate) fn is_rtcp(data: &Bound<'_, PyAny>) -> PyResult<bool> {
    let bytes = bytes_of(data)?;
    Ok(bytes.len() > 1 && (200..=204).contains(&bytes[1]))
}
