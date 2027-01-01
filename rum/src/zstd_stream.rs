//! Native streaming zstd decompression for the gateway.

use std::io;

use pyo3::exceptions::PyRuntimeError;
use pyo3::prelude::*;
use pyo3::types::PyBytes;
use zstd::stream::raw::{Decoder, InBuffer, Operation, OutBuffer};

const MIN_OUTPUT_CAPACITY: usize = 4096;

#[pyclass(module = "rum._native", name = "ZstdDecompressor", unsendable)]
pub(crate) struct ZstdDecompressor {
    decoder: Option<Decoder<'static>>,
}

impl ZstdDecompressor {
    fn decoder(&mut self) -> io::Result<&mut Decoder<'static>> {
        if self.decoder.is_none() {
            self.decoder = Some(Decoder::new()?);
        }
        Ok(self.decoder.as_mut().expect("decoder was just created"))
    }

    fn decompress_bytes(&mut self, data: &[u8]) -> io::Result<Vec<u8>> {
        let mut output = Vec::new();
        let mut remaining = data;
        loop {
            if output.len() == output.capacity() {
                let extra = MIN_OUTPUT_CAPACITY.max(output.capacity());
                output.reserve(extra);
            }
            let start = output.len();
            let capacity = output.capacity() - start;
            let mut input = InBuffer::around(remaining);
            let mut out = OutBuffer::around_pos(&mut output, start);
            let decoder = self.decoder()?;
            decoder.run(&mut input, &mut out)?;
            let read = input.pos();
            let written = out.pos() - start;
            remaining = &remaining[read..];
            if read == 0 && written == 0 {
                break;
            }
            if remaining.is_empty() && written < capacity {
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
        Ok(Self { decoder: None })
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
        if let Some(decoder) = &mut self.decoder {
            decoder
                .reinit()
                .map_err(|err| PyRuntimeError::new_err(format!("zstd reset failed: {err}")))?;
        }
        Ok(())
    }
}
