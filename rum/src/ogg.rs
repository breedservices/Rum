//! Native Ogg page and packet parsing.

use std::collections::VecDeque;

use pyo3::exceptions::PyRuntimeError;
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyList};

fn ogg_error(py: Python<'_>, message: &str) -> PyErr {
    let result = py
        .import("rum.oggparse")
        .and_then(|module| module.getattr("OggError"))
        .and_then(|cls| cls.call1((message,)));
    match result {
        Ok(exc) => PyErr::from_value(exc),
        Err(_) => PyRuntimeError::new_err(message.to_string()),
    }
}

fn read_bytes(stream: &Bound<'_, PyAny>, size: usize) -> PyResult<Vec<u8>> {
    let data = stream.call_method1("read", (size,))?;
    if data.is_none() {
        return Ok(Vec::new());
    }
    data.extract::<Vec<u8>>()
}

#[pyclass(module = "rum._native", name = "OggPage", subclass)]
pub struct OggPage {
    #[pyo3(get)]
    flag: u8,
    #[pyo3(get)]
    gran_pos: u64,
    #[pyo3(get)]
    serial: u32,
    #[pyo3(get)]
    pagenum: u32,
    #[pyo3(get)]
    crc: u32,
    #[pyo3(get)]
    segnum: u8,
    segtable: Vec<u8>,
    data: Vec<u8>,
}

impl OggPage {
    fn read(py: Python<'_>, stream: &Bound<'_, PyAny>) -> PyResult<Self> {
        let header = read_bytes(stream, 23).map_err(|_| ogg_error(py, "bad data stream"))?;
        if header.len() < 23 {
            return Err(ogg_error(py, "bad data stream"));
        }
        let flag = header[1];
        let gran_pos = u64::from_le_bytes(header[2..10].try_into().unwrap());
        let serial = u32::from_le_bytes(header[10..14].try_into().unwrap());
        let pagenum = u32::from_le_bytes(header[14..18].try_into().unwrap());
        let crc = u32::from_le_bytes(header[18..22].try_into().unwrap());
        let segnum = header[22];
        let segtable = read_bytes(stream, segnum as usize)
            .map_err(|_| ogg_error(py, "bad data stream"))?;
        if segtable.len() < segnum as usize {
            return Err(ogg_error(py, "bad data stream"));
        }
        let bodylen: usize = segtable.iter().map(|&b| b as usize).sum();
        let data = read_bytes(stream, bodylen).map_err(|_| ogg_error(py, "bad data stream"))?;
        Ok(OggPage {
            flag,
            gran_pos,
            serial,
            pagenum,
            crc,
            segnum,
            segtable,
            data,
        })
    }

    fn packets(&self) -> Vec<(Vec<u8>, bool)> {
        let mut packets = Vec::new();
        let mut packetlen = 0usize;
        let mut offset = 0usize;
        let mut partial = true;
        for &seg in &self.segtable {
            if seg == 255 {
                packetlen += 255;
                partial = true;
            } else {
                packetlen += seg as usize;
                let end = (offset + packetlen).min(self.data.len());
                let start = offset.min(self.data.len());
                packets.push((self.data[start..end].to_vec(), true));
                offset += packetlen;
                packetlen = 0;
                partial = false;
            }
        }
        if partial {
            let start = offset.min(self.data.len());
            packets.push((self.data[start..].to_vec(), false));
        }
        packets
    }
}

#[pymethods]
impl OggPage {
    #[new]
    fn new(py: Python<'_>, stream: &Bound<'_, PyAny>) -> PyResult<Self> {
        Self::read(py, stream)
    }

    #[getter]
    fn segtable<'py>(&self, py: Python<'py>) -> Bound<'py, PyBytes> {
        PyBytes::new(py, &self.segtable)
    }

    #[getter]
    fn data<'py>(&self, py: Python<'py>) -> Bound<'py, PyBytes> {
        PyBytes::new(py, &self.data)
    }

    fn iter_packets<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        let packets = self.packets();
        let items: Vec<(Bound<'py, PyBytes>, bool)> = packets
            .into_iter()
            .map(|(data, complete)| (PyBytes::new(py, &data), complete))
            .collect();
        let list = PyList::new(py, items)?;
        Ok(list.try_iter()?.into_any())
    }
}

#[pyclass(module = "rum._native", name = "OggStream", subclass)]
pub struct OggStream {
    stream: Py<PyAny>,
}

#[pymethods]
impl OggStream {
    #[new]
    fn new(stream: Py<PyAny>) -> Self {
        OggStream { stream }
    }

    fn iter_packets(&self, py: Python<'_>) -> PyResult<Py<OggPacketIterator>> {
        Py::new(
            py,
            OggPacketIterator {
                stream: self.stream.clone_ref(py),
                partial: Vec::new(),
                pending: VecDeque::new(),
                done: false,
            },
        )
    }
}

#[pyclass(module = "rum._native", name = "OggPacketIterator")]
pub struct OggPacketIterator {
    stream: Py<PyAny>,
    partial: Vec<u8>,
    pending: VecDeque<(Vec<u8>, bool)>,
    done: bool,
}

impl OggPacketIterator {
    fn next_page(&mut self, py: Python<'_>) -> PyResult<bool> {
        let stream = self.stream.bind(py);
        let head = read_bytes(stream, 4)?;
        if head.is_empty() {
            return Ok(false);
        }
        if head != b"OggS" {
            return Err(ogg_error(py, "invalid header magic"));
        }
        let page = OggPage::read(py, stream)?;
        for packet in page.packets() {
            self.pending.push_back(packet);
        }
        Ok(true)
    }
}

#[pymethods]
impl OggPacketIterator {
    fn __iter__(slf: PyRef<'_, Self>) -> PyRef<'_, Self> {
        slf
    }

    fn __next__<'py>(&mut self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyBytes>>> {
        if self.done {
            return Ok(None);
        }
        loop {
            if let Some((data, complete)) = self.pending.pop_front() {
                self.partial.extend_from_slice(&data);
                if complete {
                    let packet = std::mem::take(&mut self.partial);
                    return Ok(Some(PyBytes::new(py, &packet)));
                }
                continue;
            }
            if !self.next_page(py)? {
                self.done = true;
                return Ok(None);
            }
        }
    }
}
