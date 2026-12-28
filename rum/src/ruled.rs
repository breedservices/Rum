//! Native ruled cache: TTL, field trimming, and optional entry limit.

use std::time::Instant;

use pyo3::exceptions::{PyKeyError, PyRuntimeError, PyTypeError};
use pyo3::gc::PyVisit;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList, PyTuple};
use pyo3::PyTraverseError;

use crate::key::{FxMap, Key};
use crate::util::{items_equal, key_error, trim_value, update_entries};

/// TTL stamps for `RuledCache`, split so integer keys skip the `Key` enum.
#[derive(Default)]
struct StampMap {
    ints: FxMap<i64, f64>,
    objs: Option<FxMap<Key, f64>>,
}

impl StampMap {
    #[inline]
    fn insert(&mut self, key: Key, stamp: f64) {
        match key {
            Key::Int(value) => {
                self.ints.insert(value, stamp);
            }
            Key::Obj(_) => {
                self.objs
                    .get_or_insert_with(Default::default)
                    .insert(key, stamp);
            }
        }
    }

    #[inline]
    fn get(&self, key: &Key) -> Option<f64> {
        match key {
            Key::Int(value) => self.ints.get(value).copied(),
            Key::Obj(_) => self.objs.as_ref().and_then(|m| m.get(key).copied()),
        }
    }

    #[inline]
    fn remove(&mut self, key: &Key) {
        match key {
            Key::Int(value) => {
                self.ints.remove(value);
            }
            Key::Obj(_) => {
                if let Some(m) = &mut self.objs {
                    m.remove(key);
                }
            }
        }
    }

    fn clear(&mut self) {
        self.ints.clear();
        if let Some(m) = &mut self.objs {
            m.clear();
        }
    }
}

#[pyclass(module = "rum._native", name = "RuledCache", subclass)]
pub struct RuledCache {
    container: Option<Py<PyAny>>,
    rule: Option<Py<PyAny>>,
    max_entries: Option<usize>,
    ttl: Option<f64>,
    fields: Option<Py<PyAny>>,
    stamps: Option<StampMap>,
    start: Instant,
}

impl RuledCache {
    #[inline]
    fn elapsed(&self) -> f64 {
        self.start.elapsed().as_secs_f64()
    }

    fn container_obj(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        match &self.container {
            Some(container) => Ok(container.clone_ref(py)),
            None => Err(PyRuntimeError::new_err("cache was cleared")),
        }
    }

    fn expired(&self, key: &Key, now: f64) -> bool {
        let (Some(ttl), Some(stamps)) = (self.ttl, self.stamps.as_ref()) else {
            return false;
        };
        match stamps.get(key) {
            Some(stamp) => now - stamp > ttl,
            None => false,
        }
    }

    fn forget(&mut self, key: &Key) {
        if let Some(stamps) = &mut self.stamps {
            stamps.remove(key);
        }
    }

    /// Reads an entry, dropping it when it has expired. Returns `None` when
    /// the key is missing or expired.
    fn fetch_key(
        &mut self,
        py: Python<'_>,
        key: &Bound<'_, PyAny>,
        key_obj: &Key,
    ) -> PyResult<Option<Py<PyAny>>> {
        let container_obj = self.container_obj(py)?;
        let container = container_obj.bind(py);
        match container.get_item(key) {
            Ok(value) => {
                if self.ttl.is_some() && self.expired(key_obj, self.elapsed()) {
                    container.del_item(key)?;
                    self.forget(key_obj);
                    Ok(None)
                } else {
                    Ok(Some(value.unbind()))
                }
            }
            Err(err) => {
                if err.is_instance_of::<PyKeyError>(py) {
                    Ok(None)
                } else {
                    Err(err)
                }
            }
        }
    }

    fn set_entry(
        &mut self,
        py: Python<'_>,
        key: &Bound<'_, PyAny>,
        value: Py<PyAny>,
        key_obj: Key,
    ) -> PyResult<()> {
        let container_obj = self.container_obj(py)?;
        let container = container_obj.bind(py);
        if let Some(fields) = &self.fields {
            trim_value(py, &value, fields)?;
        }
        container.set_item(key, value.bind(py))?;
        if self.stamps.is_some() {
            let now = self.elapsed();
            if let Some(stamps) = &mut self.stamps {
                stamps.insert(key_obj, now);
            }
        }
        if let Some(max_entries) = self.max_entries {
            loop {
                let len = container.len()?;
                if len <= max_entries {
                    break;
                }
                let mut iter = container.try_iter()?;
                let Some(first) = iter.next() else {
                    break;
                };
                let first = first?;
                let oldest = Key::from_bound(&first)?;
                container.del_item(&first)?;
                self.forget(&oldest);
            }
        }
        Ok(())
    }

    /// Returns the live keys in container order, dropping expired entries.
    fn live_keys(&mut self, py: Python<'_>) -> PyResult<Vec<Py<PyAny>>> {
        let container_obj = self.container_obj(py)?;
        let container = container_obj.bind(py);
        let snapshot: Vec<Py<PyAny>> = container
            .try_iter()?
            .map(|item| item.map(|key| key.unbind()))
            .collect::<PyResult<_>>()?;
        let now = if self.ttl.is_some() {
            self.elapsed()
        } else {
            0.0
        };
        let mut result = Vec::with_capacity(snapshot.len());
        for key in snapshot {
            let key_obj = Key::from_bound(key.bind(py))?;
            if self.ttl.is_some() && self.expired(&key_obj, now) {
                container.del_item(key.bind(py))?;
                self.forget(&key_obj);
            } else {
                result.push(key);
            }
        }
        Ok(result)
    }
}

#[pymethods]
impl RuledCache {
    #[new]
    #[pyo3(signature = (container, rule=None))]
    fn new(py: Python<'_>, container: Py<PyAny>, rule: Option<Py<PyAny>>) -> PyResult<Self> {
        let rule = match rule {
            Some(rule) => Some(rule),
            None => py
                .import("rum.cache")
                .ok()
                .and_then(|module| module.getattr("CacheRule").ok())
                .and_then(|cls| cls.call0().ok())
                .map(|rule| rule.unbind()),
        };
        let mut max_entries = None;
        let mut ttl = None;
        let mut fields = None;
        if let Some(rule_obj) = &rule {
            let rule_ref = rule_obj.bind(py);
            max_entries = rule_ref.getattr("max_entries")?.extract::<Option<usize>>()?;
            ttl = rule_ref.getattr("ttl")?.extract::<Option<f64>>()?;
            let fields_obj = rule_ref.getattr("fields")?;
            if !fields_obj.is_none() {
                fields = Some(fields_obj.unbind());
            }
        }
        let stamps = if ttl.is_some() {
            Some(StampMap::default())
        } else {
            None
        };
        Ok(RuledCache {
            container: Some(container),
            rule,
            max_entries,
            ttl,
            fields,
            stamps,
            start: Instant::now(),
        })
    }

    #[getter]
    fn _container(&self, py: Python<'_>) -> Py<PyAny> {
        match &self.container {
            Some(container) => container.clone_ref(py),
            None => py.None(),
        }
    }

    #[getter]
    fn _rule(&self, py: Python<'_>) -> Py<PyAny> {
        match &self.rule {
            Some(rule) => rule.clone_ref(py),
            None => py.None(),
        }
    }

    fn _restore_state(&mut self, container: Py<PyAny>) {
        self.container = Some(container);
    }

    fn _stamp_ages(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let Some(stamps) = &self.stamps else {
            return Ok(py.None());
        };
        let now = self.elapsed();
        let result = PyDict::new(py);
        for (value, stamp) in &stamps.ints {
            result.set_item(*value, (now - *stamp).max(0.0))?;
        }
        if let Some(objs) = &stamps.objs {
            for (key, stamp) in objs {
                result.set_item(key.to_py(py)?, (now - *stamp).max(0.0))?;
            }
        }
        Ok(result.into_any().unbind())
    }

    fn _restore_stamp_ages(
        &mut self,
        py: Python<'_>,
        ages: Vec<(Py<PyAny>, f64)>,
    ) -> PyResult<()> {
        if self.stamps.is_none() {
            return Ok(());
        }
        let now = self.elapsed();
        for (key, age) in ages {
            let key = Key::from_bound(key.bind(py))?;
            if let Some(stamps) = &mut self.stamps {
                stamps.insert(key, now - age.max(0.0));
            }
        }
        Ok(())
    }

    #[getter]
    fn _stamps(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let Some(stamps) = &self.stamps else {
            return Ok(py.None());
        };
        let result = PyDict::new(py);
        for (value, stamp) in &stamps.ints {
            result.set_item(*value, *stamp)?;
        }
        if let Some(objs) = &stamps.objs {
            for (key, stamp) in objs {
                result.set_item(key.to_py(py)?, *stamp)?;
            }
        }
        Ok(result.into_any().unbind())
    }

    fn __len__(&self, py: Python<'_>) -> PyResult<usize> {
        let container_obj = self.container_obj(py)?;
        container_obj.bind(py).len()
    }

    fn __bool__(&self, py: Python<'_>) -> PyResult<bool> {
        Ok(self.__len__(py)? > 0)
    }

    fn __getitem__(&mut self, py: Python<'_>, key: &Bound<'_, PyAny>) -> PyResult<Py<PyAny>> {
        let key_obj = Key::from_bound(key)?;
        match self.fetch_key(py, key, &key_obj)? {
            Some(value) => Ok(value),
            None => Err(key_error(py, &key_obj)),
        }
    }

    fn __setitem__(
        &mut self,
        py: Python<'_>,
        key: &Bound<'_, PyAny>,
        value: &Bound<'_, PyAny>,
    ) -> PyResult<()> {
        let key_obj = Key::from_bound(key)?;
        self.set_entry(py, key, value.clone().unbind(), key_obj)
    }

    fn __delitem__(&mut self, py: Python<'_>, key: &Bound<'_, PyAny>) -> PyResult<()> {
        let key_obj = Key::from_bound(key)?;
        let container_obj = self.container_obj(py)?;
        container_obj.bind(py).del_item(key)?;
        self.forget(&key_obj);
        Ok(())
    }

    fn __contains__(&mut self, py: Python<'_>, key: &Bound<'_, PyAny>) -> PyResult<bool> {
        let key_obj = Key::from_bound(key)?;
        Ok(self.fetch_key(py, key, &key_obj)?.is_some())
    }

    #[pyo3(signature = (key, default=None, /))]
    fn get(
        &mut self,
        py: Python<'_>,
        key: &Bound<'_, PyAny>,
        default: Option<Py<PyAny>>,
    ) -> PyResult<Py<PyAny>> {
        let key_obj = Key::from_bound(key)?;
        match self.fetch_key(py, key, &key_obj)? {
            Some(value) => Ok(value),
            None => Ok(default.unwrap_or_else(|| py.None())),
        }
    }

    fn keys(&mut self, py: Python<'_>) -> PyResult<Vec<Py<PyAny>>> {
        self.live_keys(py)
    }

    fn values(&mut self, py: Python<'_>) -> PyResult<Vec<Py<PyAny>>> {
        let keys = self.live_keys(py)?;
        let container_obj = self.container_obj(py)?;
        let container = container_obj.bind(py);
        let mut result = Vec::with_capacity(keys.len());
        for key in keys {
            result.push(container.get_item(key.bind(py))?.unbind());
        }
        Ok(result)
    }

    fn items(&mut self, py: Python<'_>) -> PyResult<Vec<(Py<PyAny>, Py<PyAny>)>> {
        let keys = self.live_keys(py)?;
        let container_obj = self.container_obj(py)?;
        let container = container_obj.bind(py);
        let mut result = Vec::with_capacity(keys.len());
        for key in keys {
            let value = container.get_item(key.bind(py))?.unbind();
            result.push((key, value));
        }
        Ok(result)
    }

    fn __iter__(&mut self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let keys = self.live_keys(py)?;
        let list = PyList::new(py, keys)?;
        Ok(list.try_iter()?.into_any().unbind())
    }

    #[pyo3(signature = (key, /, *args))]
    fn pop(
        &mut self,
        py: Python<'_>,
        key: &Bound<'_, PyAny>,
        args: &Bound<'_, PyTuple>,
    ) -> PyResult<Py<PyAny>> {
        if args.len() > 1 {
            return Err(PyTypeError::new_err(format!(
                "pop expected at most 2 arguments, got {}",
                args.len() + 1
            )));
        }
        let key_obj = Key::from_bound(key)?;
        if let Some(value) = self.fetch_key(py, key, &key_obj)? {
            let container_obj = self.container_obj(py)?;
            container_obj.bind(py).del_item(key)?;
            self.forget(&key_obj);
            return Ok(value);
        }
        if args.len() == 1 {
            return Ok(args.get_item(0)?.unbind());
        }
        Err(key_error(py, &key_obj))
    }

    fn popitem(&mut self, py: Python<'_>) -> PyResult<(Py<PyAny>, Py<PyAny>)> {
        let keys = self.live_keys(py)?;
        let Some(first) = keys.into_iter().next() else {
            return Err(PyKeyError::new_err(()));
        };
        let container_obj = self.container_obj(py)?;
        let container = container_obj.bind(py);
        let value = container.get_item(first.bind(py))?.unbind();
        let key_obj = Key::from_bound(first.bind(py))?;
        container.del_item(first.bind(py))?;
        self.forget(&key_obj);
        Ok((first, value))
    }

    #[pyo3(signature = (key, default=None, /))]
    fn setdefault(
        &mut self,
        py: Python<'_>,
        key: &Bound<'_, PyAny>,
        default: Option<Py<PyAny>>,
    ) -> PyResult<Py<PyAny>> {
        let key_obj = Key::from_bound(key)?;
        if let Some(value) = self.fetch_key(py, key, &key_obj)? {
            return Ok(value);
        }
        let default = default.unwrap_or_else(|| py.None());
        let value = default.clone_ref(py);
        self.set_entry(py, key, value, key_obj)?;
        Ok(default)
    }

    #[pyo3(signature = (*args, **kwargs))]
    fn update(
        &mut self,
        py: Python<'_>,
        args: &Bound<'_, PyTuple>,
        kwargs: Option<&Bound<'_, PyDict>>,
    ) -> PyResult<()> {
        update_entries(py, args, kwargs, |key, value| {
            let key_obj = Key::from_bound(key)?;
            self.set_entry(py, key, value, key_obj)
        })
    }

    fn clear(&mut self, py: Python<'_>) -> PyResult<()> {
        let container_obj = self.container_obj(py)?;
        let container = container_obj.bind(py);
        loop {
            let mut iter = container.try_iter()?;
            let Some(first) = iter.next() else {
                break;
            };
            let first = first?;
            let key_obj = Key::from_bound(&first)?;
            container.del_item(&first)?;
            self.forget(&key_obj);
        }
        if let Some(stamps) = &mut self.stamps {
            stamps.clear();
        }
        Ok(())
    }

    fn __eq__(&mut self, py: Python<'_>, other: &Bound<'_, PyAny>) -> PyResult<Py<PyAny>> {
        let items = self.items(py)?;
        items_equal(py, items, other)
    }

    fn __repr__(&self, py: Python<'_>) -> PyResult<String> {
        let entries = match &self.container {
            Some(container) => container.bind(py).len()?,
            None => 0,
        };
        Ok(format!("<RuledCache entries={entries}>"))
    }

    fn __traverse__(&self, visit: PyVisit<'_>) -> Result<(), PyTraverseError> {
        visit.call(&self.container)?;
        visit.call(&self.rule)?;
        visit.call(&self.fields)?;
        if let Some(stamps) = &self.stamps {
            if let Some(objs) = &stamps.objs {
                for key in objs.keys() {
                    if let Key::Obj(obj) = key {
                        visit.call(obj)?;
                    }
                }
            }
        }
        Ok(())
    }

    fn __clear__(&mut self) {
        self.container = None;
        self.rule = None;
        self.fields = None;
        if let Some(stamps) = &mut self.stamps {
            stamps.clear();
        }
    }
}

