//! Typed native member payload for hot guild member events.

use eetf::Term;
use pyo3::exceptions::PyKeyError;
use pyo3::prelude::*;

use super::message::term_key;

const FIELD_COUNT: usize = 12;

fn field_index(key: &str) -> Option<usize> {
    Some(match key {
        "guild_id" => 0,
        "user" => 1,
        "roles" => 2,
        "joined_at" => 3,
        "premium_since" => 4,
        "nick" => 5,
        "pending" => 6,
        "avatar" => 7,
        "banner" => 8,
        "communication_disabled_until" => 9,
        "flags" => 10,
        "avatar_decoration_data" => 11,
        _ => return None,
    })
}

#[pyclass(module = "rum._native", frozen)]
pub(crate) struct NativeMemberPayload {
    fields: Vec<Option<Py<PyAny>>>,
}

impl NativeMemberPayload {
    pub(crate) fn from_term(py: Python<'_>, term: &Term) -> PyResult<Self> {
        let Term::Map(map) = term else {
            return Err(pyo3::exceptions::PyValueError::new_err(
                "ETF member payload is not a map",
            ));
        };
        let mut fields: Vec<Option<Py<PyAny>>> = (0..FIELD_COUNT).map(|_| None).collect();
        for (key, value) in &map.map {
            if let Some(key) = term_key(key) {
                if let Some(index) = field_index(key) {
                    fields[index] = Some(crate::etf::term_to_py(py, value, 0)?);
                }
            }
        }
        Ok(Self { fields })
    }
}

#[pymethods]
impl NativeMemberPayload {
    fn __getitem__(&self, py: Python<'_>, key: &str) -> PyResult<Py<PyAny>> {
        let index = field_index(key).ok_or_else(|| PyKeyError::new_err(key.to_owned()))?;
        self.fields[index]
            .as_ref()
            .map(|value| value.clone_ref(py))
            .ok_or_else(|| PyKeyError::new_err(key.to_owned()))
    }

    #[pyo3(signature = (key, default=None))]
    fn get(&self, py: Python<'_>, key: &str, default: Option<Py<PyAny>>) -> PyResult<Py<PyAny>> {
        let Some(index) = field_index(key) else {
            return Ok(default.unwrap_or_else(|| py.None()));
        };
        match &self.fields[index] {
            Some(value) => Ok(value.clone_ref(py)),
            None => Ok(default.unwrap_or_else(|| py.None())),
        }
    }

    fn __contains__(&self, key: &str) -> bool {
        field_index(key)
            .and_then(|index| self.fields[index].as_ref())
            .is_some()
    }
}

#[pyfunction]
pub(crate) fn decode_member_etf(
    py: Python<'_>,
    data: &[u8],
) -> PyResult<NativeMemberPayload> {
    let (term, consumed) = crate::etf::decode_term(data)
        .map_err(|err| pyo3::exceptions::PyValueError::new_err(format!("invalid ETF: {err}")))?;
    if consumed != data.len() {
        return Err(pyo3::exceptions::PyValueError::new_err(format!(
            "trailing ETF data after {consumed} of {} bytes",
            data.len()
        )));
    }
    NativeMemberPayload::from_term(py, &term)
}
