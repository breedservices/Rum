//! Native field trimming for cache rules.

use pyo3::exceptions::PyAttributeError;
use pyo3::prelude::*;

const KEPT_FIELDS: [&str; 8] = [
    "id",
    "type",
    "guild_id",
    "channel_id",
    "user",
    "user_id",
    "guild",
    "owner_id",
];

pub(crate) fn trim_fields_impl(
    py: Python<'_>,
    value: &Py<PyAny>,
    fields: &Py<PyAny>,
) -> PyResult<()> {
    let value = value.bind(py);
    let ty = value.get_type();
    let Ok(slots) = ty.getattr("__slots__") else {
        return Ok(());
    };
    let fields = fields.bind(py);
    for name in slots.try_iter()? {
        let name = name?;
        let Ok(name_str) = name.extract::<&str>() else {
            continue;
        };
        if name_str.starts_with('_') || KEPT_FIELDS.contains(&name_str) {
            continue;
        }
        if fields.contains(name_str)? {
            continue;
        }
        match value.setattr(name_str, py.None()) {
            Ok(()) => {}
            Err(err) if err.is_instance_of::<PyAttributeError>(py) => {}
            Err(err) => return Err(err),
        }
    }
    Ok(())
}

#[pyfunction]
pub(crate) fn trim_fields(
    py: Python<'_>,
    value: &Bound<'_, PyAny>,
    fields: &Bound<'_, PyAny>,
) -> PyResult<()> {
    trim_fields_impl(py, &value.clone().unbind(), &fields.clone().unbind())
}
