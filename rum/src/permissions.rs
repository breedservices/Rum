//! Native permission overwrite masks and permission resolution.

use std::collections::HashSet;

use pyo3::exceptions::{PyKeyError, PyTypeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyBool, PyDict, PyList, PySet, PyTuple, PyType};

const KNOWN_MASK: u64 = 8822481301274623u64;
const ADMINISTRATOR: u64 = 1u64 << 3;
const VIEW_CHANNEL: u64 = 1u64 << 10;
const SEND_MESSAGES: u64 = 1u64 << 11;
const SEND_TTS_MESSAGES: u64 = 1u64 << 12;
const EMBED_LINKS: u64 = 1u64 << 14;
const ATTACH_FILES: u64 = 1u64 << 15;
const MENTION_EVERYONE: u64 = 1u64 << 17;
const SEND_IMPLIED_MASK: u64 =
    SEND_TTS_MESSAGES | EMBED_LINKS | ATTACH_FILES | MENTION_EVERYONE;

/// Every permission flag, including aliases, in the order they are declared.
const FLAG_TABLE: &[(&str, u64, bool)] = &[
    ("create_instant_invite", 1u64 << 0, false),
    ("kick_members", 1u64 << 1, false),
    ("ban_members", 1u64 << 2, false),
    ("administrator", 1u64 << 3, false),
    ("manage_channels", 1u64 << 4, false),
    ("manage_guild", 1u64 << 5, false),
    ("add_reactions", 1u64 << 6, false),
    ("view_audit_log", 1u64 << 7, false),
    ("priority_speaker", 1u64 << 8, false),
    ("stream", 1u64 << 9, false),
    ("view_channel", 1u64 << 10, false),
    ("read_messages", 1u64 << 10, true),
    ("send_messages", 1u64 << 11, false),
    ("send_tts_messages", 1u64 << 12, false),
    ("manage_messages", 1u64 << 13, false),
    ("embed_links", 1u64 << 14, false),
    ("attach_files", 1u64 << 15, false),
    ("read_message_history", 1u64 << 16, false),
    ("mention_everyone", 1u64 << 17, false),
    ("external_emojis", 1u64 << 18, false),
    ("use_external_emojis", 1u64 << 18, true),
    ("view_guild_insights", 1u64 << 19, false),
    ("connect", 1u64 << 20, false),
    ("speak", 1u64 << 21, false),
    ("mute_members", 1u64 << 22, false),
    ("deafen_members", 1u64 << 23, false),
    ("move_members", 1u64 << 24, false),
    ("use_voice_activation", 1u64 << 25, false),
    ("change_nickname", 1u64 << 26, false),
    ("manage_nicknames", 1u64 << 27, false),
    ("manage_roles", 1u64 << 28, false),
    ("manage_permissions", 1u64 << 28, true),
    ("manage_webhooks", 1u64 << 29, false),
    ("manage_emojis", 1u64 << 30, false),
    ("manage_emojis_and_stickers", 1u64 << 30, true),
    ("use_slash_commands", 1u64 << 31, false),
    ("use_application_commands", 1u64 << 31, true),
    ("request_to_speak", 1u64 << 32, false),
    ("manage_events", 1u64 << 33, false),
    ("manage_threads", 1u64 << 34, false),
    ("create_public_threads", 1u64 << 35, false),
    ("create_private_threads", 1u64 << 36, false),
    ("external_stickers", 1u64 << 37, false),
    ("use_external_stickers", 1u64 << 37, true),
    ("send_messages_in_threads", 1u64 << 38, false),
    ("start_embedded_activities", 1u64 << 39, false),
    ("moderate_members", 1u64 << 40, false),
    ("view_creator_monetization_analytics", 1u64 << 41, false),
    ("use_soundboard", 1u64 << 42, false),
    ("use_external_sounds", 1u64 << 44, false),
    ("send_voice_messages", 1u64 << 46, false),
    ("set_voice_channel_status", 1u64 << 48, false),
    ("send_polls", 1u64 << 49, false),
    ("use_external_apps", 1u64 << 50, false),
    ("pin_messages", 1u64 << 51, false),
    ("bypass_slowmode", 1u64 << 52, false),
];

fn flag_bit(name: &str) -> Option<u64> {
    FLAG_TABLE
        .iter()
        .find_map(|(flag_name, bit, _)| (*flag_name == name).then_some(*bit))
}

fn permission_mask(obj: &Bound<'_, PyAny>) -> PyResult<u64> {
    let value = match obj.getattr("value") {
        Ok(value) => value,
        Err(_) => obj.clone(),
    };
    let bits = if let Ok(value) = value.extract::<u128>() {
        value
    } else if let Ok(value) = value.extract::<i128>() {
        value as u128
    } else {
        return Err(PyTypeError::new_err("expected Permissions or int"));
    };
    Ok((bits & KNOWN_MASK as u128) as u64)
}

fn extract_u64(obj: &Bound<'_, PyAny>) -> PyResult<u64> {
    if let Ok(value) = obj.extract::<u64>() {
        return Ok(value);
    }
    if let Ok(value) = obj.extract::<i128>() {
        if value >= 0 {
            return Ok(value as u64);
        }
    }
    if let Ok(value) = obj.extract::<String>() {
        return value
            .parse::<u64>()
            .map_err(|_| PyValueError::new_err(format!("invalid integer: {value}")));
    }
    Err(PyTypeError::new_err("expected int or decimal string"))
}

#[pyclass(module = "rum._native", name = "PermissionOverwrite", subclass)]
pub struct PermissionOverwrite {
    allow: u64,
    deny: u64,
}

impl PermissionOverwrite {
    fn get_bit(&self, bit: u64) -> Option<bool> {
        if self.allow & bit != 0 {
            Some(true)
        } else if self.deny & bit != 0 {
            Some(false)
        } else {
            None
        }
    }

    fn set_bit(&mut self, bit: u64, value: Option<bool>) {
        match value {
            Some(true) => {
                self.allow |= bit;
                self.deny &= !bit;
            }
            Some(false) => {
                self.deny |= bit;
                self.allow &= !bit;
            }
            None => {
                self.allow &= !bit;
                self.deny &= !bit;
            }
        }
    }

    fn set_from_py(&mut self, bit: u64, value: &Bound<'_, PyAny>) -> PyResult<()> {
        if value.is_none() {
            self.set_bit(bit, None);
            return Ok(());
        }
        if let Ok(flag) = value.cast::<PyBool>() {
            self.set_bit(bit, Some(flag.is_true()));
            return Ok(());
        }
        let name = value.get_type().name()?;
        Err(PyTypeError::new_err(format!(
            "Expected bool or NoneType, received {name}"
        )))
    }

    fn set_named(&mut self, name: &str, value: &Bound<'_, PyAny>) -> PyResult<()> {
        let bit = flag_bit(name).ok_or_else(|| PyValueError::new_err(format!("no permission called {name}.")))?;
        self.set_from_py(bit, value)
    }
}

#[pymethods]
impl PermissionOverwrite {
    #[new]
    #[pyo3(signature = (**kwargs))]
    fn new(kwargs: Option<&Bound<'_, PyDict>>) -> PyResult<Self> {
        let mut result = Self { allow: 0, deny: 0 };
        if let Some(kwargs) = kwargs {
            for (key, value) in kwargs.iter() {
                let name = key.extract::<String>()?;
                result.set_named(&name, &value)?;
            }
        }
        Ok(result)
    }

    #[classmethod]
    fn from_pair(
        cls: &Bound<'_, PyType>,
        allow: &Bound<'_, PyAny>,
        deny: &Bound<'_, PyAny>,
    ) -> PyResult<Py<PyAny>> {
        let allow_mask = permission_mask(allow)?;
        let deny_mask = permission_mask(deny)?;
        let deny = deny_mask & KNOWN_MASK;
        let allow = allow_mask & KNOWN_MASK & !deny;
        let obj = cls.call0()?;
        {
            let mut this = obj.extract::<PyRefMut<'_, PermissionOverwrite>>()?;
            this.allow = allow;
            this.deny = deny;
        }
        Ok(obj.unbind())
    }

    fn pair(&self, py: Python<'_>) -> PyResult<(Py<PyAny>, Py<PyAny>)> {
        let permissions = py.import("rum.permissions")?.getattr("Permissions")?;
        let allow = permissions.call1((self.allow,))?.unbind();
        let deny = permissions.call1((self.deny,))?.unbind();
        Ok((allow, deny))
    }

    fn is_empty(&self) -> bool {
        self.allow == 0 && self.deny == 0
    }

    fn __reduce__(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let cls = py.get_type::<Self>();
        let args = PyTuple::new(py, Vec::<Py<PyAny>>::new())?;
        let state = PyTuple::new(py, [self.allow, self.deny])?;
        let tuple = PyTuple::new(py, [cls.into_any(), args.into_any(), state.into_any()])?;
        Ok(tuple.into_any().unbind())
    }

    fn __setstate__(&mut self, state: (u64, u64)) {
        self.allow = state.0;
        self.deny = state.1;
    }

    #[pyo3(signature = (**kwargs))]
    fn update(&mut self, kwargs: Option<&Bound<'_, PyDict>>) -> PyResult<()> {
        if let Some(kwargs) = kwargs {
            for (key, value) in kwargs.iter() {
                let name = key.extract::<String>()?;
                if let Some(bit) = flag_bit(&name) {
                    self.set_from_py(bit, &value)?;
                }
            }
        }
        Ok(())
    }

    fn _set(&mut self, key: &str, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_named(key, value)
    }

    fn __eq__(&self, other: &Bound<'_, PyAny>) -> bool {
        match other.extract::<PyRef<'_, PermissionOverwrite>>() {
            Ok(other) => self.allow == other.allow && self.deny == other.deny,
            Err(_) => false,
        }
    }

    fn __iter__(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let mut items: Vec<(&str, Option<bool>)> = Vec::with_capacity(50);
        for (name, bit, alias) in FLAG_TABLE {
            if !alias {
                items.push((name, self.get_bit(*bit)));
            }
        }
        let list = PyList::new(py, items)?;
        Ok(list.try_iter()?.into_any().unbind())
    }

    #[classattr]
    #[pyo3(name = "VALID_NAMES")]
    fn valid_names(py: Python<'_>) -> PyResult<Py<PyAny>> {
        let names = FLAG_TABLE.iter().map(|(name, _, _)| *name);
        let set = PySet::new(py, names)?;
        Ok(set.into_any().unbind())
    }

    #[classattr]
    #[pyo3(name = "PURE_FLAGS")]
    fn pure_flags(py: Python<'_>) -> PyResult<Py<PyAny>> {
        let names = FLAG_TABLE
            .iter()
            .filter(|(_, _, alias)| !alias)
            .map(|(name, _, _)| *name);
        let set = PySet::new(py, names)?;
        Ok(set.into_any().unbind())
    }

    #[getter]
    fn create_instant_invite(&self) -> Option<bool> {
        self.get_bit(1u64 << 0)
    }

    #[setter]
    fn set_create_instant_invite(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 0, value)
    }

    #[getter]
    fn kick_members(&self) -> Option<bool> {
        self.get_bit(1u64 << 1)
    }

    #[setter]
    fn set_kick_members(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 1, value)
    }

    #[getter]
    fn ban_members(&self) -> Option<bool> {
        self.get_bit(1u64 << 2)
    }

    #[setter]
    fn set_ban_members(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 2, value)
    }

    #[getter]
    fn administrator(&self) -> Option<bool> {
        self.get_bit(1u64 << 3)
    }

    #[setter]
    fn set_administrator(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 3, value)
    }

    #[getter]
    fn manage_channels(&self) -> Option<bool> {
        self.get_bit(1u64 << 4)
    }

    #[setter]
    fn set_manage_channels(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 4, value)
    }

    #[getter]
    fn manage_guild(&self) -> Option<bool> {
        self.get_bit(1u64 << 5)
    }

    #[setter]
    fn set_manage_guild(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 5, value)
    }

    #[getter]
    fn add_reactions(&self) -> Option<bool> {
        self.get_bit(1u64 << 6)
    }

    #[setter]
    fn set_add_reactions(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 6, value)
    }

    #[getter]
    fn view_audit_log(&self) -> Option<bool> {
        self.get_bit(1u64 << 7)
    }

    #[setter]
    fn set_view_audit_log(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 7, value)
    }

    #[getter]
    fn priority_speaker(&self) -> Option<bool> {
        self.get_bit(1u64 << 8)
    }

    #[setter]
    fn set_priority_speaker(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 8, value)
    }

    #[getter]
    fn stream(&self) -> Option<bool> {
        self.get_bit(1u64 << 9)
    }

    #[setter]
    fn set_stream(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 9, value)
    }

    #[getter]
    fn view_channel(&self) -> Option<bool> {
        self.get_bit(1u64 << 10)
    }

    #[setter]
    fn set_view_channel(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 10, value)
    }

    #[getter]
    fn read_messages(&self) -> Option<bool> {
        self.get_bit(1u64 << 10)
    }

    #[setter]
    fn set_read_messages(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 10, value)
    }

    #[getter]
    fn send_messages(&self) -> Option<bool> {
        self.get_bit(1u64 << 11)
    }

    #[setter]
    fn set_send_messages(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 11, value)
    }

    #[getter]
    fn send_tts_messages(&self) -> Option<bool> {
        self.get_bit(1u64 << 12)
    }

    #[setter]
    fn set_send_tts_messages(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 12, value)
    }

    #[getter]
    fn manage_messages(&self) -> Option<bool> {
        self.get_bit(1u64 << 13)
    }

    #[setter]
    fn set_manage_messages(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 13, value)
    }

    #[getter]
    fn embed_links(&self) -> Option<bool> {
        self.get_bit(1u64 << 14)
    }

    #[setter]
    fn set_embed_links(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 14, value)
    }

    #[getter]
    fn attach_files(&self) -> Option<bool> {
        self.get_bit(1u64 << 15)
    }

    #[setter]
    fn set_attach_files(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 15, value)
    }

    #[getter]
    fn read_message_history(&self) -> Option<bool> {
        self.get_bit(1u64 << 16)
    }

    #[setter]
    fn set_read_message_history(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 16, value)
    }

    #[getter]
    fn mention_everyone(&self) -> Option<bool> {
        self.get_bit(1u64 << 17)
    }

    #[setter]
    fn set_mention_everyone(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 17, value)
    }

    #[getter]
    fn external_emojis(&self) -> Option<bool> {
        self.get_bit(1u64 << 18)
    }

    #[setter]
    fn set_external_emojis(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 18, value)
    }

    #[getter]
    fn use_external_emojis(&self) -> Option<bool> {
        self.get_bit(1u64 << 18)
    }

    #[setter]
    fn set_use_external_emojis(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 18, value)
    }

    #[getter]
    fn view_guild_insights(&self) -> Option<bool> {
        self.get_bit(1u64 << 19)
    }

    #[setter]
    fn set_view_guild_insights(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 19, value)
    }

    #[getter]
    fn connect(&self) -> Option<bool> {
        self.get_bit(1u64 << 20)
    }

    #[setter]
    fn set_connect(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 20, value)
    }

    #[getter]
    fn speak(&self) -> Option<bool> {
        self.get_bit(1u64 << 21)
    }

    #[setter]
    fn set_speak(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 21, value)
    }

    #[getter]
    fn mute_members(&self) -> Option<bool> {
        self.get_bit(1u64 << 22)
    }

    #[setter]
    fn set_mute_members(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 22, value)
    }

    #[getter]
    fn deafen_members(&self) -> Option<bool> {
        self.get_bit(1u64 << 23)
    }

    #[setter]
    fn set_deafen_members(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 23, value)
    }

    #[getter]
    fn move_members(&self) -> Option<bool> {
        self.get_bit(1u64 << 24)
    }

    #[setter]
    fn set_move_members(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 24, value)
    }

    #[getter]
    fn use_voice_activation(&self) -> Option<bool> {
        self.get_bit(1u64 << 25)
    }

    #[setter]
    fn set_use_voice_activation(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 25, value)
    }

    #[getter]
    fn change_nickname(&self) -> Option<bool> {
        self.get_bit(1u64 << 26)
    }

    #[setter]
    fn set_change_nickname(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 26, value)
    }

    #[getter]
    fn manage_nicknames(&self) -> Option<bool> {
        self.get_bit(1u64 << 27)
    }

    #[setter]
    fn set_manage_nicknames(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 27, value)
    }

    #[getter]
    fn manage_roles(&self) -> Option<bool> {
        self.get_bit(1u64 << 28)
    }

    #[setter]
    fn set_manage_roles(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 28, value)
    }

    #[getter]
    fn manage_permissions(&self) -> Option<bool> {
        self.get_bit(1u64 << 28)
    }

    #[setter]
    fn set_manage_permissions(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 28, value)
    }

    #[getter]
    fn manage_webhooks(&self) -> Option<bool> {
        self.get_bit(1u64 << 29)
    }

    #[setter]
    fn set_manage_webhooks(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 29, value)
    }

    #[getter]
    fn manage_emojis(&self) -> Option<bool> {
        self.get_bit(1u64 << 30)
    }

    #[setter]
    fn set_manage_emojis(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 30, value)
    }

    #[getter]
    fn manage_emojis_and_stickers(&self) -> Option<bool> {
        self.get_bit(1u64 << 30)
    }

    #[setter]
    fn set_manage_emojis_and_stickers(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 30, value)
    }

    #[getter]
    fn use_slash_commands(&self) -> Option<bool> {
        self.get_bit(1u64 << 31)
    }

    #[setter]
    fn set_use_slash_commands(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 31, value)
    }

    #[getter]
    fn use_application_commands(&self) -> Option<bool> {
        self.get_bit(1u64 << 31)
    }

    #[setter]
    fn set_use_application_commands(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 31, value)
    }

    #[getter]
    fn request_to_speak(&self) -> Option<bool> {
        self.get_bit(1u64 << 32)
    }

    #[setter]
    fn set_request_to_speak(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 32, value)
    }

    #[getter]
    fn manage_events(&self) -> Option<bool> {
        self.get_bit(1u64 << 33)
    }

    #[setter]
    fn set_manage_events(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 33, value)
    }

    #[getter]
    fn manage_threads(&self) -> Option<bool> {
        self.get_bit(1u64 << 34)
    }

    #[setter]
    fn set_manage_threads(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 34, value)
    }

    #[getter]
    fn create_public_threads(&self) -> Option<bool> {
        self.get_bit(1u64 << 35)
    }

    #[setter]
    fn set_create_public_threads(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 35, value)
    }

    #[getter]
    fn create_private_threads(&self) -> Option<bool> {
        self.get_bit(1u64 << 36)
    }

    #[setter]
    fn set_create_private_threads(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 36, value)
    }

    #[getter]
    fn external_stickers(&self) -> Option<bool> {
        self.get_bit(1u64 << 37)
    }

    #[setter]
    fn set_external_stickers(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 37, value)
    }

    #[getter]
    fn use_external_stickers(&self) -> Option<bool> {
        self.get_bit(1u64 << 37)
    }

    #[setter]
    fn set_use_external_stickers(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 37, value)
    }

    #[getter]
    fn send_messages_in_threads(&self) -> Option<bool> {
        self.get_bit(1u64 << 38)
    }

    #[setter]
    fn set_send_messages_in_threads(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 38, value)
    }

    #[getter]
    fn start_embedded_activities(&self) -> Option<bool> {
        self.get_bit(1u64 << 39)
    }

    #[setter]
    fn set_start_embedded_activities(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 39, value)
    }

    #[getter]
    fn moderate_members(&self) -> Option<bool> {
        self.get_bit(1u64 << 40)
    }

    #[setter]
    fn set_moderate_members(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 40, value)
    }

    #[getter]
    fn view_creator_monetization_analytics(&self) -> Option<bool> {
        self.get_bit(1u64 << 41)
    }

    #[setter]
    fn set_view_creator_monetization_analytics(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 41, value)
    }

    #[getter]
    fn use_soundboard(&self) -> Option<bool> {
        self.get_bit(1u64 << 42)
    }

    #[setter]
    fn set_use_soundboard(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 42, value)
    }

    #[getter]
    fn use_external_sounds(&self) -> Option<bool> {
        self.get_bit(1u64 << 44)
    }

    #[setter]
    fn set_use_external_sounds(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 44, value)
    }

    #[getter]
    fn send_voice_messages(&self) -> Option<bool> {
        self.get_bit(1u64 << 46)
    }

    #[setter]
    fn set_send_voice_messages(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 46, value)
    }

    #[getter]
    fn set_voice_channel_status(&self) -> Option<bool> {
        self.get_bit(1u64 << 48)
    }

    #[setter]
    fn set_set_voice_channel_status(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 48, value)
    }

    #[getter]
    fn send_polls(&self) -> Option<bool> {
        self.get_bit(1u64 << 49)
    }

    #[setter]
    fn set_send_polls(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 49, value)
    }

    #[getter]
    fn use_external_apps(&self) -> Option<bool> {
        self.get_bit(1u64 << 50)
    }

    #[setter]
    fn set_use_external_apps(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 50, value)
    }

    #[getter]
    fn pin_messages(&self) -> Option<bool> {
        self.get_bit(1u64 << 51)
    }

    #[setter]
    fn set_pin_messages(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 51, value)
    }

    #[getter]
    fn bypass_slowmode(&self) -> Option<bool> {
        self.get_bit(1u64 << 52)
    }

    #[setter]
    fn set_bypass_slowmode(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.set_from_py(1u64 << 52, value)
    }
}

#[pyclass(module = "rum._native", name = "Overwrite", subclass)]
#[derive(Clone, Copy)]
pub struct Overwrite {
    pub id: u64,
    pub allow: u64,
    pub deny: u64,
    pub kind: u8,
}

impl Overwrite {
    fn from_dict(data: &Bound<'_, PyDict>) -> PyResult<Self> {
        let id_obj = data
            .get_item("id")?
            .ok_or_else(|| PyKeyError::new_err("id"))?;
        let kind_obj = data
            .get_item("type")?
            .ok_or_else(|| PyKeyError::new_err("type"))?;
        let id = extract_u64(&id_obj)?;
        let allow = match data.get_item("allow")? {
            Some(value) => extract_u64(&value)?,
            None => 0,
        };
        let deny = match data.get_item("deny")? {
            Some(value) => extract_u64(&value)?,
            None => 0,
        };
        let kind = kind_obj.extract::<u8>()?;
        Ok(Self {
            id,
            allow,
            deny,
            kind,
        })
    }
}

#[pymethods]
impl Overwrite {
    #[new]
    fn new(data: &Bound<'_, PyDict>) -> PyResult<Self> {
        Self::from_dict(data)
    }

    #[classattr]
    const ROLE: u8 = 0;

    #[classattr]
    const MEMBER: u8 = 1;

    #[getter]
    fn id(&self) -> u64 {
        self.id
    }

    #[setter]
    fn set_id(&mut self, value: u64) {
        self.id = value;
    }

    #[getter]
    fn allow(&self) -> u64 {
        self.allow
    }

    #[setter]
    fn set_allow(&mut self, value: u64) {
        self.allow = value;
    }

    #[getter]
    fn deny(&self) -> u64 {
        self.deny
    }

    #[setter]
    fn set_deny(&mut self, value: u64) {
        self.deny = value;
    }

    #[getter]
    #[pyo3(name = "type")]
    fn get_type(&self) -> u8 {
        self.kind
    }

    #[setter]
    #[pyo3(name = "type")]
    fn set_type(&mut self, value: u8) {
        self.kind = value;
    }

    fn is_role(&self) -> bool {
        self.kind == Self::ROLE
    }

    fn is_member(&self) -> bool {
        self.kind == Self::MEMBER
    }

    fn _asdict(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let data = PyDict::new(py);
        data.set_item("id", self.id)?;
        data.set_item("allow", self.allow.to_string())?;
        data.set_item("deny", self.deny.to_string())?;
        data.set_item("type", self.kind)?;
        Ok(data.into_any().unbind())
    }
}

fn overwrite_from_py(item: &Bound<'_, PyAny>) -> PyResult<Overwrite> {
    if let Ok(overwrite) = item.extract::<PyRef<'_, Overwrite>>() {
        return Ok(*overwrite);
    }
    Ok(Overwrite {
        id: extract_u64(&item.getattr("id")?)?,
        allow: extract_u64(&item.getattr("allow")?)?,
        deny: extract_u64(&item.getattr("deny")?)?,
        kind: item.getattr("type")?.extract::<u8>()?,
    })
}

fn collect_overwrites(overwrites: &Bound<'_, PyAny>) -> PyResult<Vec<Overwrite>> {
    let mut result = Vec::new();
    for item in overwrites.try_iter()? {
        result.push(overwrite_from_py(&item?)?);
    }
    Ok(result)
}

fn collect_role_ids(role_ids: &Bound<'_, PyAny>) -> PyResult<HashSet<u64>> {
    let mut result = HashSet::new();
    for item in role_ids.try_iter()? {
        result.insert(extract_u64(&item?)?);
    }
    Ok(result)
}

fn role_permissions(
    roles: &Bound<'_, PyAny>,
    role_ids: &HashSet<u64>,
) -> PyResult<u128> {
    let mut permissions = 0u128;
    for &role_id in role_ids {
        let role = roles.call_method1("get", (role_id,))?;
        if role.is_none() {
            continue;
        }
        permissions |= role.getattr("_permissions")?.extract::<u128>()?;
    }
    Ok(permissions)
}

#[pyfunction]
#[pyo3(signature = (
    owner_id,
    target_id,
    is_role,
    target_permissions,
    default_permissions,
    guild_id,
    overwrites,
    all_permissions,
    all_channel_permissions,
    roles=None,
    member_role_ids=None,
))]
pub(crate) fn resolve_permissions(
    owner_id: Option<u64>,
    target_id: u64,
    is_role: bool,
    target_permissions: u128,
    default_permissions: u128,
    guild_id: u64,
    overwrites: &Bound<'_, PyAny>,
    all_permissions: u128,
    all_channel_permissions: u128,
    roles: Option<&Bound<'_, PyAny>>,
    member_role_ids: Option<&Bound<'_, PyAny>>,
) -> PyResult<u128> {
    if owner_id == Some(target_id) {
        return Ok(all_permissions);
    }

    let overwrites = collect_overwrites(overwrites)?;

    if is_role {
        let mut base = default_permissions | target_permissions;
        if base & ADMINISTRATOR as u128 != 0 {
            return Ok(all_permissions);
        }
        if let Some(first) = overwrites.first() {
            if first.id == guild_id {
                base = (base & !(first.deny as u128)) | (first.allow as u128);
            }
        }
        if target_id == guild_id {
            return Ok(base);
        }
        if let Some(overwrite) = overwrites
            .iter()
            .find(|overwrite| overwrite.kind == Overwrite::ROLE && overwrite.id == target_id)
        {
            base = (base & !(overwrite.deny as u128)) | (overwrite.allow as u128);
        }
        return Ok(base);
    }

    let role_ids = match member_role_ids {
        Some(role_ids) => collect_role_ids(role_ids)?,
        None => HashSet::new(),
    };
    let mut base = default_permissions;
    if let Some(roles) = roles {
        base |= role_permissions(roles, &role_ids)?;
    }
    if base & ADMINISTRATOR as u128 != 0 {
        return Ok(all_permissions);
    }

    let remaining_start = match overwrites.first() {
        Some(first) if first.id == guild_id => {
            base = (base & !(first.deny as u128)) | (first.allow as u128);
            1
        }
        _ => 0,
    };
    let remaining = &overwrites[remaining_start..];

    let mut denies = 0u128;
    let mut allows = 0u128;
    for overwrite in remaining {
        if overwrite.kind == Overwrite::ROLE && role_ids.contains(&overwrite.id) {
            denies |= overwrite.deny as u128;
            allows |= overwrite.allow as u128;
        }
    }
    base = (base & !denies) | allows;

    for overwrite in remaining {
        if overwrite.kind == Overwrite::MEMBER && overwrite.id == target_id {
            base = (base & !(overwrite.deny as u128)) | (overwrite.allow as u128);
            break;
        }
    }

    if base & SEND_MESSAGES as u128 == 0 {
        base &= !(SEND_IMPLIED_MASK as u128);
    }
    if base & VIEW_CHANNEL as u128 == 0 {
        base &= !all_channel_permissions;
    }

    Ok(base)
}

#[pyfunction]
#[pyo3(signature = (
    owner_id,
    member_id,
    default_permissions,
    role_ids,
    roles,
    all_permissions,
))]
pub(crate) fn resolve_guild_permissions(
    owner_id: Option<u64>,
    member_id: u64,
    default_permissions: u128,
    role_ids: &Bound<'_, PyAny>,
    roles: &Bound<'_, PyAny>,
    all_permissions: u128,
) -> PyResult<u128> {
    if owner_id == Some(member_id) {
        return Ok(all_permissions);
    }
    let role_ids = collect_role_ids(role_ids)?;
    let base = default_permissions | role_permissions(roles, &role_ids)?;
    if base & ADMINISTRATOR as u128 != 0 {
        return Ok(all_permissions);
    }
    Ok(base)
}
