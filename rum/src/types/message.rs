//! Typed native message payload used by the payload representation experiment.

use eetf::{DecodeError, Term};
use serde::Deserialize;
use serde_json::Value;

use pyo3::exceptions::{PyKeyError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList, PyString};
use pyo3::IntoPyObjectExt;

use super::member::NativeMemberPayload;

const FIELD_COUNT: usize = 35;

#[derive(Deserialize)]
struct MessagePayload {
    id: String,
    channel_id: String,
    author: Value,
    content: String,
    timestamp: String,
    edited_timestamp: Value,
    tts: bool,
    mention_everyone: bool,
    mentions: Value,
    mention_roles: Value,
    attachments: Value,
    embeds: Value,
    pinned: bool,
    #[serde(rename = "type")]
    message_type: i64,
    #[serde(default)]
    guild_id: Option<Value>,
    #[serde(default)]
    member: Option<Value>,
    #[serde(default)]
    webhook_id: Option<Value>,
    #[serde(default)]
    nonce: Option<Value>,
    #[serde(default)]
    application: Option<Value>,
    #[serde(default)]
    activity: Option<Value>,
    #[serde(default)]
    application_id: Option<Value>,
    #[serde(default)]
    message_reference: Option<Value>,
    #[serde(default)]
    flags: Option<Value>,
    #[serde(default)]
    sticker_items: Option<Value>,
    #[serde(default)]
    referenced_message: Option<Value>,
    #[serde(default)]
    interaction: Option<Value>,
    #[serde(default)]
    interaction_metadata: Option<Value>,
    #[serde(default)]
    components: Option<Value>,
    #[serde(default)]
    thread: Option<Value>,
    #[serde(default)]
    poll: Option<Value>,
    #[serde(default)]
    call: Option<Value>,
    #[serde(default)]
    message_snapshots: Option<Value>,
    #[serde(default)]
    shared_client_theme: Option<Value>,
    #[serde(default)]
    reactions: Option<Value>,
    #[serde(default)]
    mention_channels: Option<Value>,
}

fn field_index(key: &str) -> Option<usize> {
    Some(match key {
        "id" => 0,
        "channel_id" => 1,
        "guild_id" => 2,
        "author" => 3,
        "member" => 4,
        "content" => 5,
        "timestamp" => 6,
        "edited_timestamp" => 7,
        "tts" => 8,
        "mention_everyone" => 9,
        "mentions" => 10,
        "mention_roles" => 11,
        "mention_channels" => 12,
        "attachments" => 13,
        "embeds" => 14,
        "pinned" => 15,
        "type" => 16,
        "flags" => 17,
        "webhook_id" => 18,
        "nonce" => 19,
        "application" => 20,
        "activity" => 21,
        "application_id" => 22,
        "message_reference" => 23,
        "sticker_items" => 24,
        "referenced_message" => 25,
        "interaction" => 26,
        "interaction_metadata" => 27,
        "components" => 28,
        "thread" => 29,
        "poll" => 30,
        "call" => 31,
        "message_snapshots" => 32,
        "shared_client_theme" => 33,
        "reactions" => 34,
        _ => return None,
    })
}

fn value_to_py(py: Python<'_>, value: &Value) -> PyResult<Py<PyAny>> {
    match value {
        Value::Null => Ok(py.None()),
        Value::Bool(value) => value.into_py_any(py),
        Value::Number(value) => {
            if let Some(value) = value.as_i64() {
                value.into_py_any(py)
            } else if let Some(value) = value.as_u64() {
                value.into_py_any(py)
            } else {
                value.as_f64().unwrap_or_default().into_py_any(py)
            }
        }
        Value::String(value) => PyString::new(py, value).into_py_any(py),
        Value::Array(items) => {
            let converted = items
                .iter()
                .map(|item| value_to_py(py, item))
                .collect::<PyResult<Vec<_>>>()?;
            PyList::new(py, converted)?.into_py_any(py)
        }
        Value::Object(items) => {
            let dict = PyDict::new(py);
            for (key, value) in items {
                dict.set_item(key, value_to_py(py, value)?)?;
            }
            dict.into_py_any(py)
        }
    }
}

fn put_str(py: Python<'_>, fields: &mut [Option<Py<PyAny>>], index: usize, value: &str) -> PyResult<()> {
    fields[index] = Some(PyString::new(py, value).into_py_any(py)?);
    Ok(())
}

fn put_value(py: Python<'_>, fields: &mut [Option<Py<PyAny>>], index: usize, value: &Value) -> PyResult<()> {
    fields[index] = Some(value_to_py(py, value)?);
    Ok(())
}

fn put_opt(py: Python<'_>, fields: &mut [Option<Py<PyAny>>], index: usize, value: &Option<Value>) -> PyResult<()> {
    if let Some(value) = value {
        put_value(py, fields, index, value)?;
    }
    Ok(())
}

#[pyclass(module = "rum._native", frozen)]
pub(crate) struct NativeMessagePayload {
    fields: Vec<Option<Py<PyAny>>>,
}

impl NativeMessagePayload {
    fn from_payload(py: Python<'_>, payload: MessagePayload) -> PyResult<Self> {
        let mut fields: Vec<Option<Py<PyAny>>> = (0..FIELD_COUNT).map(|_| None).collect();
        put_str(py, &mut fields, 0, &payload.id)?;
        put_str(py, &mut fields, 1, &payload.channel_id)?;
        put_opt(py, &mut fields, 2, &payload.guild_id)?;
        put_value(py, &mut fields, 3, &payload.author)?;
        put_opt(py, &mut fields, 4, &payload.member)?;
        put_str(py, &mut fields, 5, &payload.content)?;
        put_str(py, &mut fields, 6, &payload.timestamp)?;
        put_value(py, &mut fields, 7, &payload.edited_timestamp)?;
        fields[8] = Some(payload.tts.into_py_any(py)?);
        fields[9] = Some(payload.mention_everyone.into_py_any(py)?);
        put_value(py, &mut fields, 10, &payload.mentions)?;
        put_value(py, &mut fields, 11, &payload.mention_roles)?;
        put_opt(py, &mut fields, 12, &payload.mention_channels)?;
        put_value(py, &mut fields, 13, &payload.attachments)?;
        put_value(py, &mut fields, 14, &payload.embeds)?;
        fields[15] = Some(payload.pinned.into_py_any(py)?);
        fields[16] = Some(payload.message_type.into_py_any(py)?);
        put_opt(py, &mut fields, 17, &payload.flags)?;
        put_opt(py, &mut fields, 18, &payload.webhook_id)?;
        put_opt(py, &mut fields, 19, &payload.nonce)?;
        put_opt(py, &mut fields, 20, &payload.application)?;
        put_opt(py, &mut fields, 21, &payload.activity)?;
        put_opt(py, &mut fields, 22, &payload.application_id)?;
        put_opt(py, &mut fields, 23, &payload.message_reference)?;
        put_opt(py, &mut fields, 24, &payload.sticker_items)?;
        put_opt(py, &mut fields, 25, &payload.referenced_message)?;
        put_opt(py, &mut fields, 26, &payload.interaction)?;
        put_opt(py, &mut fields, 27, &payload.interaction_metadata)?;
        put_opt(py, &mut fields, 28, &payload.components)?;
        put_opt(py, &mut fields, 29, &payload.thread)?;
        put_opt(py, &mut fields, 30, &payload.poll)?;
        put_opt(py, &mut fields, 31, &payload.call)?;
        put_opt(py, &mut fields, 32, &payload.message_snapshots)?;
        put_opt(py, &mut fields, 33, &payload.shared_client_theme)?;
        put_opt(py, &mut fields, 34, &payload.reactions)?;
        Ok(Self { fields })
    }

    fn from_term(py: Python<'_>, term: &Term) -> PyResult<Self> {
        let Term::Map(map) = term else {
            return Err(PyValueError::new_err("ETF message payload is not a map"));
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
impl NativeMessagePayload {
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
pub(crate) fn decode_message_json(
    py: Python<'_>,
    data: &[u8],
) -> PyResult<NativeMessagePayload> {
    let payload: MessagePayload =
        serde_json::from_slice(data).map_err(|err| PyValueError::new_err(err.to_string()))?;
    NativeMessagePayload::from_payload(py, payload)
}

pub(super) fn term_key(term: &Term) -> Option<&str> {
    match term {
        Term::Binary(value) => std::str::from_utf8(&value.bytes).ok(),
        Term::Atom(value) => Some(value.name.as_str()),
        _ => None,
    }
}

#[pyfunction]
pub(crate) fn decode_message_etf(
    py: Python<'_>,
    data: &[u8],
) -> PyResult<NativeMessagePayload> {
    let (term, consumed) = crate::etf::decode_term(data)
        .map_err(|err| PyValueError::new_err(format!("invalid ETF: {err}")))?;
    if consumed != data.len() {
        return Err(PyValueError::new_err(format!(
            "trailing ETF data after {consumed} of {} bytes",
            data.len()
        )));
    }
    NativeMessagePayload::from_term(py, &term)
}

#[pyfunction]
pub(crate) fn etf_unpack_gateway_prefix(
    py: Python<'_>,
    data: &Bound<'_, PyAny>,
) -> PyResult<Option<(Py<PyAny>, usize)>> {
    let bytes = data.extract::<Vec<u8>>()?;
    if bytes.is_empty() {
        return Ok(None);
    }
    let (term, consumed) = match crate::etf::decode_term(&bytes) {
        Ok(result) => result,
        Err(DecodeError::Io(err)) if err.kind() == std::io::ErrorKind::UnexpectedEof => {
            return Ok(None)
        }
        Err(err) => {
            return Err(PyValueError::new_err(format!("invalid ETF: {err}")))
        }
    };
    if let Term::Map(map) = &term {
        let mut event = None;
        let mut data_term = None;
        for (key, value) in &map.map {
            match term_key(key) {
                Some("t") => event = term_key(value),
                Some("d") => data_term = Some(value),
                _ => {}
            }
        }
        let payload: Option<Py<PyAny>> = match event {
            Some("MESSAGE_CREATE") | Some("MESSAGE_UPDATE") => data_term
                .and_then(|data_term| NativeMessagePayload::from_term(py, data_term).ok())
                .and_then(|payload| Py::new(py, payload).ok().map(|value| value.into_any())),
            Some("GUILD_MEMBER_ADD") | Some("GUILD_MEMBER_UPDATE") => data_term
                .and_then(|data_term| NativeMemberPayload::from_term(py, data_term).ok())
                .and_then(|payload| Py::new(py, payload).ok().map(|value| value.into_any())),
            _ => None,
        };
        if let Some(payload) = payload {
            let envelope = PyDict::new(py);
            for (key, value) in &map.map {
                let Some(key_text) = term_key(key) else {
                    continue;
                };
                if key_text == "d" {
                    envelope.set_item(key_text, &payload)?;
                } else {
                    envelope.set_item(key_text, crate::etf::term_to_py(py, value, 0)?)?;
                }
            }
            return Ok(Some((envelope.into_py_any(py)?, consumed)));
        }
    }
    let value = crate::etf::term_to_py(py, &term, 0)?;
    Ok(Some((value, consumed)))
}
