//! Native streaming zstd decompression for the gateway.

use std::io;

use pyo3::exceptions::PyRuntimeError;
use pyo3::prelude::*;
use pyo3::types::PyBytes;
use zstd::stream::raw::{Decoder, InBuffer, Operation, OutBuffer};

#[pyclass(module = "rum._native", name = "ZstdDecompressor", unsendable)]
pub(crate) struct ZstdDecompressor {
    decoder: Decoder<'static>,
    buffer: Vec<u8>,
}

impl ZstdDecompressor {
    fn decompress_bytes(&mut self, data: &[u8]) -> io::Result<Vec<u8>> {
        let mut output = Vec::new();
        let mut remaining = data;
        loop {
            let mut input = InBuffer::around(remaining);
            let mut out = OutBuffer::around(&mut self.buffer);
            self.decoder.run(&mut input, &mut out)?;
            let read = input.pos();
            let written = out.pos();
            if written > 0 {
                output.extend_from_slice(&self.buffer[..written]);
            }
            remaining = &remaining[read..];
            if read == 0 && written == 0 {
                break;
            }
            if remaining.is_empty() && written < self.buffer.len() {
                break;
            }
        }
        Ok(output)
    }
}

#[pymethods]
impl ZstdDecompressor {
    #[new]
    fn new() -> PyResult<Self> {
        let decoder = Decoder::new()
            .map_err(|err| PyRuntimeError::new_err(format!("zstd init failed: {err}")))?;
        Ok(Self {
            decoder,
            buffer: vec![0; 64 * 1024],
        })
    }

    fn decompress<'py>(
        &mut self,
        py: Python<'py>,
        data: &Bound<'py, PyAny>,
    ) -> PyResult<Bound<'py, PyBytes>> {
        let input = data.extract::<Vec<u8>>()?;
        let output = self
            .decompress_bytes(&input)
            .map_err(|err| PyRuntimeError::new_err(format!("zstd decompress failed: {err}")))?;
        Ok(PyBytes::new(py, &output))
    }

    fn reset(&mut self) -> PyResult<()> {
        self.decoder
            .reinit()
            .map_err(|err| PyRuntimeError::new_err(format!("zstd reset failed: {err}")))?;
        Ok(())
    }
}
