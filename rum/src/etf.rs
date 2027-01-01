//! Native Erlang External Term Format (ETF) support for the gateway.

use std::collections::HashMap;
use std::io::{Cursor, ErrorKind};

use eetf::{
    Atom, BigInteger, Binary, DecodeError, FixInteger, Float, List, Map, Term, Tuple,
};
use pyo3::exceptions::{PyOverflowError, PyTypeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{
    PyBool, PyByteArray, PyBytes, PyDict, PyFloat, PyInt, PyList, PyMemoryView, PyString, PyTuple,
};
use pyo3::IntoPyObjectExt;

const MAX_DEPTH: usize = 512;

pub(crate) fn term_to_py<'py>(py: Python<'py>, term: &Term, depth: usize) -> PyResult<Py<PyAny>> {
    if depth > MAX_DEPTH {
        return Err(PyValueError::new_err("ETF nesting is too deep"));
    }
    let value = match term {
        Term::Atom(atom) => match atom.name.as_str() {
            "true" => true.into_py_any(py)?,
            "false" => false.into_py_any(py)?,
            "nil" => py.None(),
            _ => PyString::new(py, &atom.name).into_py_any(py)?,
        },
        Term::FixInteger(value) => value.value.into_py_any(py)?,
        Term::BigInteger(value) => {
            let builtins = py.import("builtins")?;
            let int = builtins.getattr("int")?;
            int.call1((value.value.to_string(),))?.unbind()
        }
        Term::Float(value) => value.value.into_py_any(py)?,
        Term::Binary(value) => match std::str::from_utf8(&value.bytes) {
            Ok(text) => PyString::new(py, text).into_py_any(py)?,
            Err(_) => PyBytes::new(py, &value.bytes).into_py_any(py)?,
        },
        Term::BitBinary(value) => PyBytes::new(py, &value.bytes).into_py_any(py)?,
        Term::ByteList(value) => {
            let items = value
                .bytes
                .iter()
                .map(|byte| byte.into_py_any(py))
                .collect::<PyResult<Vec<_>>>()?;
            PyList::new(py, items)?.into_py_any(py)?
        }
        Term::List(value) => {
            let mut items = Vec::with_capacity(value.elements.len());
            for item in &value.elements {
                items.push(term_to_py(py, item, depth + 1)?);
            }
            PyList::new(py, items)?.into_py_any(py)?
        }
        Term::Tuple(value) => {
            let mut items = Vec::with_capacity(value.elements.len());
            for item in &value.elements {
                items.push(term_to_py(py, item, depth + 1)?);
            }
            PyTuple::new(py, items)?.into_py_any(py)?
        }
        Term::Map(value) => {
            let dict = PyDict::new(py);
            for (key, value) in &value.map {
                let key = term_to_py(py, key, depth + 1)?;
                let value = term_to_py(py, value, depth + 1)?;
                dict.set_item(key, value)?;
            }
            dict.into_py_any(py)?
        }
        Term::ImproperList(_) => {
            return Err(PyValueError::new_err(
                "improper ETF lists are not supported",
            ))
        }
        Term::Pid(_)
        | Term::Port(_)
        | Term::Reference(_)
        | Term::ExternalFun(_)
        | Term::InternalFun(_) => {
            return Err(PyValueError::new_err(
                "unsupported ETF term in gateway payload",
            ))
        }
    };
    Ok(value)
}

fn py_to_term(obj: &Bound<'_, PyAny>, depth: usize) -> PyResult<Term> {
    if depth > MAX_DEPTH {
        return Err(PyValueError::new_err("ETF nesting is too deep"));
    }
    if obj.is_none() {
        return Ok(Term::Atom(Atom::from("nil")));
    }
    if obj.is_instance_of::<PyBool>() {
        let value: bool = obj.extract()?;
        return Ok(Term::Atom(Atom::from(if value { "true" } else { "false" })));
    }
    if obj.is_instance_of::<PyInt>() {
        let value: i64 = obj.extract().map_err(|_| {
            PyOverflowError::new_err("integer is too large to encode as ETF")
        })?;
        if let Ok(value) = i32::try_from(value) {
            return Ok(Term::FixInteger(FixInteger { value }));
        }
        return Ok(Term::BigInteger(BigInteger::from(value)));
    }
    if obj.is_instance_of::<PyFloat>() {
        let value: f64 = obj.extract()?;
        if !value.is_finite() {
            return Err(PyValueError::new_err(
                "cannot encode a non-finite float as ETF",
            ));
        }
        return Ok(Term::Float(Float { value }));
    }
    if let Ok(value) = obj.cast::<PyString>() {
        let text = value.to_str()?;
        return Ok(Term::Binary(Binary::from(text.as_bytes())));
    }
    if obj.is_instance_of::<PyBytes>()
        || obj.is_instance_of::<PyByteArray>()
        || obj.is_instance_of::<PyMemoryView>()
    {
        let bytes = obj.extract::<Vec<u8>>()?;
        return Ok(Term::Binary(Binary::from(bytes)));
    }
    if let Ok(dict) = obj.cast::<PyDict>() {
        let mut map = HashMap::with_capacity(dict.len());
        for (key, value) in dict.iter() {
            map.insert(
                py_to_term(&key, depth + 1)?,
                py_to_term(&value, depth + 1)?,
            );
        }
        return Ok(Term::Map(Map::from(map)));
    }
    if let Ok(list) = obj.cast::<PyList>() {
        let mut items = Vec::with_capacity(list.len());
        for item in list.iter() {
            items.push(py_to_term(&item, depth + 1)?);
        }
        return Ok(Term::List(List::from(items)));
    }
    if let Ok(tuple) = obj.cast::<PyTuple>() {
        let mut items = Vec::with_capacity(tuple.len());
        for item in tuple.iter() {
            items.push(py_to_term(&item, depth + 1)?);
        }
        return Ok(Term::Tuple(Tuple::from(items)));
    }
    Err(PyTypeError::new_err(format!(
        "cannot encode {} as ETF",
        obj.get_type().name()?
    )))
}

pub(crate) fn decode_term(data: &[u8]) -> Result<(Term, usize), DecodeError> {
    let mut cursor = Cursor::new(data);
    let term = Term::decode(&mut cursor)?;
    Ok((term, cursor.position() as usize))
}

#[pyfunction]
pub(crate) fn etf_pack<'py>(
    py: Python<'py>,
    obj: &Bound<'py, PyAny>,
) -> PyResult<Bound<'py, PyBytes>> {
    let term = py_to_term(obj, 0)?;
    let mut buffer = Vec::new();
    term.encode(&mut buffer)
        .map_err(|err| PyValueError::new_err(format!("cannot encode ETF: {err}")))?;
    Ok(PyBytes::new(py, &buffer))
}

#[pyfunction]
pub(crate) fn etf_unpack<'py>(
    py: Python<'py>,
    data: &Bound<'py, PyAny>,
) -> PyResult<Py<PyAny>> {
    let bytes = data.extract::<Vec<u8>>()?;
    match decode_term(&bytes) {
        Ok((term, consumed)) if consumed == bytes.len() => term_to_py(py, &term, 0),
        Ok((_, consumed)) => Err(PyValueError::new_err(format!(
            "trailing ETF data after {consumed} of {} bytes",
            bytes.len()
        ))),
        Err(err) => Err(PyValueError::new_err(format!("invalid ETF: {err}"))),
    }
}

#[pyfunction]
pub(crate) fn etf_unpack_prefix(
    py: Python<'_>,
    data: &Bound<'_, PyAny>,
) -> PyResult<Option<(Py<PyAny>, usize)>> {
    let bytes = data.extract::<Vec<u8>>()?;
    if bytes.is_empty() {
        return Ok(None);
    }
    match decode_term(&bytes) {
        Ok((term, consumed)) => Ok(Some((term_to_py(py, &term, 0)?, consumed))),
        Err(DecodeError::Io(err)) if err.kind() == ErrorKind::UnexpectedEof => Ok(None),
        Err(err) => Err(PyValueError::new_err(format!("invalid ETF: {err}"))),
    }
}
