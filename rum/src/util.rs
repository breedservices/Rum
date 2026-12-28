//! Helpers shared by the native cache classes.

use pyo3::exceptions::{PyKeyError, PyTypeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyTuple};
use pyo3::IntoPyObjectExt;

use crate::key::Key;
use crate::trim::trim_fields_impl;

pub(crate) fn key_error(py: Python<'_>, key: &Key) -> PyErr {
    let key = key.to_py(py).unwrap_or_else(|_| py.None());
    // A one-tuple keeps a tuple key from being unpacked as the exception args.
    PyKeyError::new_err((key,))
}

pub(crate) fn unpack_pair(pair: &Bound<'_, PyAny>) -> PyResult<(Py<PyAny>, Py<PyAny>)> {
    let mut iter = pair.try_iter()?;
    let first = match iter.next() {
        Some(item) => item?,
        None => {
            return Err(PyValueError::new_err(
                "not enough values to unpack (expected 2, got 0)",
            ))
        }
    };
    let second = match iter.next() {
        Some(item) => item?,
        None => {
            return Err(PyValueError::new_err(
                "not enough values to unpack (expected 2, got 1)",
            ))
        }
    };
    if iter.next().is_some() {
        return Err(PyValueError::new_err(
            "too many values to unpack (expected 2)",
        ));
    }
    Ok((first.unbind(), second.unbind()))
}

/// Applies the field rule to a cached value.
pub(crate) fn trim_value(py: Python<'_>, value: &Py<PyAny>, fields: &Py<PyAny>) -> PyResult<()> {
    trim_fields_impl(py, value, fields)
}

/// Compares the items of a cache with another mapping, like
/// `collections.abc.Mapping.__eq__`.
pub(crate) fn items_equal(
    py: Python<'_>,
    items: Vec<(Py<PyAny>, Py<PyAny>)>,
    other: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let abc = py.import("collections.abc")?;
    let mapping = abc.getattr("Mapping")?;
    if !other.is_instance(&mapping)? {
        return Ok(py.NotImplemented());
    }
    let left = PyDict::new(py);
    for (key, value) in items {
        left.set_item(key, value)?;
    }
    let right = PyDict::new(py);
    for pair in other.call_method0("items")?.try_iter()? {
        let pair = pair?;
        let key = pair.get_item(0)?;
        let value = pair.get_item(1)?;
        right.set_item(key, value)?;
    }
    left.eq(&right)?.into_py_any(py)
}

/// Iterates the entries of an `update` call and passes each pair to `set`.
pub(crate) fn update_entries(
    py: Python<'_>,
    args: &Bound<'_, PyTuple>,
    kwargs: Option<&Bound<'_, PyDict>>,
    mut set: impl FnMut(&Bound<'_, PyAny>, Py<PyAny>) -> PyResult<()>,
) -> PyResult<()> {
    if args.len() > 1 {
        return Err(PyTypeError::new_err(format!(
            "update expected at most 1 argument, got {}",
            args.len()
        )));
    }
    if args.len() == 1 {
        let other = args.get_item(0)?;
        if other.hasattr("keys")? {
            for key in other.call_method0("keys")?.try_iter()? {
                let key = key?;
                let value = other.get_item(&key)?;
                set(&key, value.unbind())?;
            }
        } else {
            for pair in other.try_iter()? {
                let pair = pair?;
                let (key, value) = unpack_pair(&pair)?;
                set(key.bind(py), value)?;
            }
        }
    }
    if let Some(kwargs) = kwargs {
        for (key, value) in kwargs.iter() {
            set(&key, value.unbind())?;
        }
    }
    Ok(())
}

