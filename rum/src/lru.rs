//! Native LRU cache with optional TTL and field trimming.

use std::time::Instant;

use pyo3::exceptions::{PyKeyError, PyTypeError};
use pyo3::gc::PyVisit;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList, PyTuple};
use pyo3::{IntoPyObjectExt, PyTraverseError};

use crate::key::{Key, KeyIndex, Slot, NIL, OBJ_KEY};
use crate::util::{items_equal, key_error, trim_value, update_entries};

#[pyclass(module = "rum._native", name = "LRUCache", subclass)]
pub struct LRUCache {
    slots: Vec<Slot>,
    index: KeyIndex,
    len: usize,
    free_head: u32,
    head: u32,
    tail: u32,
    /// TTL stamps, one per slot, only when a TTL is set.
    stamps: Option<Vec<f64>>,
    max_entries: usize,
    ttl: Option<f64>,
    fields: Option<Py<PyAny>>,
    start: Instant,
}

impl LRUCache {
    #[inline]
    fn elapsed(&self) -> f64 {
        self.start.elapsed().as_secs_f64()
    }

    #[inline]
    fn expired(&self, idx: u32, now: f64) -> bool {
        match (self.ttl, &self.stamps) {
            (Some(ttl), Some(stamps)) => now - stamps[idx as usize] > ttl,
            _ => false,
        }
    }

    fn key_to_py(&self, py: Python<'_>, idx: u32) -> PyResult<Py<PyAny>> {
        self.index
            .key_to_py(py, idx, self.slots[idx as usize].key)
    }

    fn alloc_slot(&mut self) -> u32 {
        if self.free_head != NIL {
            let idx = self.free_head;
            self.free_head = self.slots[idx as usize].prev;
            idx
        } else {
            let idx = self.slots.len() as u32;
            self.slots.push(Slot {
                key: 0,
                value: None,
                prev: NIL,
                next: NIL,
            });
            if let Some(stamps) = &mut self.stamps {
                stamps.push(0.0);
            }
            idx
        }
    }

    fn move_to_tail(&mut self, idx: u32) {
        if self.tail == idx {
            return;
        }
        let prev = self.slots[idx as usize].prev;
        let next = self.slots[idx as usize].next;
        if prev == NIL {
            self.head = next;
        } else {
            self.slots[prev as usize].next = next;
        }
        if next != NIL {
            self.slots[next as usize].prev = prev;
        }
        let tail = self.tail;
        self.slots[idx as usize].prev = tail;
        self.slots[idx as usize].next = NIL;
        if tail == NIL {
            self.head = idx;
        } else {
            self.slots[tail as usize].next = idx;
        }
        self.tail = idx;
    }

    /// Unlinks the slot, removes its key from the lookup structures and
    /// returns its value.
    fn take_index(&mut self, idx: u32) -> Option<Py<PyAny>> {
        let prev = self.slots[idx as usize].prev;
        let next = self.slots[idx as usize].next;
        if prev == NIL {
            self.head = next;
        } else {
            self.slots[prev as usize].next = next;
        }
        if next == NIL {
            self.tail = prev;
        } else {
            self.slots[next as usize].prev = prev;
        }
        let key = self.slots[idx as usize].key;
        if key == OBJ_KEY {
            self.index.remove_obj(idx);
        } else {
            self.index.table.remove(key, &self.slots[..]);
        }
        let free_head = self.free_head;
        let slot = &mut self.slots[idx as usize];
        let value = slot.value.take();
        slot.key = 0;
        slot.prev = free_head;
        slot.next = NIL;
        self.free_head = idx;
        if let Some(stamps) = &mut self.stamps {
            stamps[idx as usize] = 0.0;
        }
        self.len -= 1;
        value
    }

    /// Finds a live entry, dropping it when it has expired. Promotes the
    /// entry to the most recently used when asked, like the Python class.
    fn find(&mut self, py: Python<'_>, key: &Key, promote: bool) -> PyResult<Option<u32>> {
        let Some(idx) = self.index.find_key(py, key, &self.slots[..])? else {
            return Ok(None);
        };
        if self.ttl.is_some() && self.expired(idx, self.elapsed()) {
            self.take_index(idx);
            return Ok(None);
        }
        if promote {
            self.move_to_tail(idx);
        }
        Ok(Some(idx))
    }

    fn insert(&mut self, py: Python<'_>, key: Key, value: Py<PyAny>) -> PyResult<()> {
        if let Some(fields) = &self.fields {
            let fields = fields.clone_ref(py);
            trim_value(py, &value, &fields)?;
        }
        let now = if self.ttl.is_some() {
            self.elapsed()
        } else {
            0.0
        };
        let (existing, mut new_pos) = match &key {
            Key::Int(value) => match self.index.table.locate(*value, &self.slots[..]) {
                Ok(idx) => (Some(idx), None),
                Err(pos) => {
                    let existing = match &self.index.obj {
                        Some(obj) => {
                            let temp = Key::Obj((*value).into_py_any(py)?);
                            obj.lookup.get(&temp).copied()
                        }
                        None => None,
                    };
                    (existing, Some(pos))
                }
            },
            Key::Obj(_) => (self.index.find_key(py, &key, &self.slots[..])?, None),
        };
        if let Some(idx) = existing {
            let slot = &mut self.slots[idx as usize];
            slot.value = Some(value);
            if let Some(stamps) = &mut self.stamps {
                stamps[idx as usize] = now;
            }
            self.move_to_tail(idx);
        } else {
            let idx = self.alloc_slot();
            let pos = match &key {
                Key::Int(value) => {
                    if self.index.table.needs_rebuild() {
                        self.index.table.rebuild(&self.slots[..]);
                        new_pos = match self.index.table.locate(*value, &self.slots[..]) {
                            Ok(_) => unreachable!("new key is already in the table"),
                            Err(pos) => Some(pos),
                        };
                    } else if self.index.table.needs_grow() {
                        self.index.table.grow(&self.slots[..]);
                        new_pos = match self.index.table.locate(*value, &self.slots[..]) {
                            Ok(_) => unreachable!("new key is already in the table"),
                            Err(pos) => Some(pos),
                        };
                    }
                    new_pos
                }
                Key::Obj(_) => None,
            };
            let tail = self.tail;
            {
                let slot = &mut self.slots[idx as usize];
                slot.key = match &key {
                    Key::Int(value) => *value,
                    Key::Obj(_) => OBJ_KEY,
                };
                slot.value = Some(value);
                slot.prev = tail;
                slot.next = NIL;
            }
            if let Some(stamps) = &mut self.stamps {
                stamps[idx as usize] = now;
            }
            if tail == NIL {
                self.head = idx;
            } else {
                self.slots[tail as usize].next = idx;
            }
            self.tail = idx;
            match key {
                Key::Int(_) => self.index.table.write(pos.unwrap(), idx),
                Key::Obj(obj_key) => self.index.insert_obj(py, obj_key, idx),
            }
            self.len += 1;
        }
        while self.len > self.max_entries {
            let oldest = self.head;
            if oldest == NIL {
                break;
            }
            self.take_index(oldest);
        }
        Ok(())
    }

    /// Returns the live slots from least to most recently used, dropping
    /// expired entries on the way.
    fn live_indices(&mut self) -> Vec<u32> {
        let mut live = Vec::with_capacity(self.len);
        let mut idx = self.head;
        let now = if self.ttl.is_some() {
            self.elapsed()
        } else {
            0.0
        };
        while idx != NIL {
            let next = self.slots[idx as usize].next;
            if self.expired(idx, now) {
                self.take_index(idx);
            } else {
                live.push(idx);
            }
            idx = next;
        }
        live
    }

    fn reset(&mut self) {
        self.slots = Vec::new();
        self.index.reset();
        self.len = 0;
        self.free_head = NIL;
        self.head = NIL;
        self.tail = NIL;
        if self.stamps.is_some() {
            self.stamps = Some(Vec::new());
        }
    }
}

#[pymethods]
impl LRUCache {
    #[new]
    #[pyo3(signature = (max_entries, *, ttl=None, fields=None))]
    fn new(max_entries: usize, ttl: Option<f64>, fields: Option<Py<PyAny>>) -> Self {
        LRUCache {
            slots: Vec::new(),
            index: KeyIndex::default(),
            len: 0,
            free_head: NIL,
            head: NIL,
            tail: NIL,
            stamps: if ttl.is_some() {
                Some(Vec::new())
            } else {
                None
            },
            max_entries,
            ttl,
            fields,
            start: Instant::now(),
        }
    }

    #[getter]
    fn max_entries(&self) -> usize {
        self.max_entries
    }

    #[setter]
    fn set_max_entries(&mut self, value: usize) {
        self.max_entries = value;
    }

    #[getter]
    fn ttl(&self) -> Option<f64> {
        self.ttl
    }

    #[setter]
    fn set_ttl(&mut self, value: Option<f64>) {
        self.ttl = value;
    }

    #[getter]
    fn fields(&self, py: Python<'_>) -> Py<PyAny> {
        match &self.fields {
            Some(fields) => fields.clone_ref(py),
            None => py.None(),
        }
    }

    #[setter]
    fn set_fields(&mut self, value: Option<Py<PyAny>>) {
        self.fields = value;
    }

    #[getter]
    fn _stamps(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let (Some(_), Some(stamps)) = (self.ttl, &self.stamps) else {
            return Ok(py.None());
        };
        let result = PyDict::new(py);
        let mut idx = self.head;
        while idx != NIL {
            let slot = &self.slots[idx as usize];
            if slot.value.is_some() {
                result.set_item(self.key_to_py(py, idx)?, stamps[idx as usize])?;
            }
            idx = slot.next;
        }
        Ok(result.into_any().unbind())
    }

    fn __len__(&self) -> usize {
        self.len as usize
    }

    fn __bool__(&self) -> bool {
        self.len > 0
    }

    fn __getitem__(&mut self, py: Python<'_>, key: &Bound<'_, PyAny>) -> PyResult<Py<PyAny>> {
        let key = Key::from_bound(key)?;
        let idx = self
            .find(py, &key, true)?
            .ok_or_else(|| key_error(py, &key))?;
        let slot = &self.slots[idx as usize];
        Ok(slot
            .value
            .as_ref()
            .expect("live slot has a value")
            .clone_ref(py))
    }

    fn __setitem__(
        &mut self,
        py: Python<'_>,
        key: &Bound<'_, PyAny>,
        value: &Bound<'_, PyAny>,
    ) -> PyResult<()> {
        let key = Key::from_bound(key)?;
        self.insert(py, key, value.clone().unbind())
    }

    fn __delitem__(&mut self, py: Python<'_>, key: &Bound<'_, PyAny>) -> PyResult<()> {
        let key = Key::from_bound(key)?;
        let idx = self
            .find(py, &key, false)?
            .ok_or_else(|| key_error(py, &key))?;
        self.take_index(idx);
        Ok(())
    }

    fn __contains__(&mut self, py: Python<'_>, key: &Bound<'_, PyAny>) -> PyResult<bool> {
        let key = Key::from_bound(key)?;
        Ok(self.find(py, &key, true)?.is_some())
    }

    #[pyo3(signature = (key, default=None, /))]
    fn get(
        &mut self,
        py: Python<'_>,
        key: &Bound<'_, PyAny>,
        default: Option<Py<PyAny>>,
    ) -> PyResult<Py<PyAny>> {
        let key = Key::from_bound(key)?;
        match self.find(py, &key, true)? {
            Some(idx) => Ok(self.slots[idx as usize]
                .value
                .as_ref()
                .expect("live slot has a value")
                .clone_ref(py)),
            None => Ok(default.unwrap_or_else(|| py.None())),
        }
    }

    fn keys(&mut self, py: Python<'_>) -> PyResult<Vec<Py<PyAny>>> {
        let live = self.live_indices();
        let mut result = Vec::with_capacity(live.len());
        for idx in live {
            result.push(self.key_to_py(py, idx)?);
        }
        Ok(result)
    }

    fn values(&mut self, py: Python<'_>) -> PyResult<Vec<Py<PyAny>>> {
        let live = self.live_indices();
        let mut result = Vec::with_capacity(live.len());
        for idx in live {
            let slot = &self.slots[idx as usize];
            result.push(
                slot.value
                    .as_ref()
                    .expect("live slot has a value")
                    .clone_ref(py),
            );
        }
        Ok(result)
    }

    fn items(&mut self, py: Python<'_>) -> PyResult<Vec<(Py<PyAny>, Py<PyAny>)>> {
        let live = self.live_indices();
        let mut result = Vec::with_capacity(live.len());
        for idx in live {
            let slot = &self.slots[idx as usize];
            result.push((
                self.key_to_py(py, idx)?,
                slot.value
                    .as_ref()
                    .expect("live slot has a value")
                    .clone_ref(py),
            ));
        }
        Ok(result)
    }

    fn __iter__(&mut self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let keys = self.keys(py)?;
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
        let key = Key::from_bound(key)?;
        if let Some(idx) = self.find(py, &key, false)? {
            return Ok(self.take_index(idx).unwrap_or_else(|| py.None()));
        }
        if args.len() == 1 {
            return Ok(args.get_item(0)?.unbind());
        }
        Err(key_error(py, &key))
    }

    fn popitem(&mut self, py: Python<'_>) -> PyResult<(Py<PyAny>, Py<PyAny>)> {
        let live = self.live_indices();
        let Some(&idx) = live.first() else {
            return Err(PyKeyError::new_err(()));
        };
        let key = self.key_to_py(py, idx)?;
        let value = self.take_index(idx).unwrap_or_else(|| py.None());
        Ok((key, value))
    }

    #[pyo3(signature = (key, default=None, /))]
    fn setdefault(
        &mut self,
        py: Python<'_>,
        key: &Bound<'_, PyAny>,
        default: Option<Py<PyAny>>,
    ) -> PyResult<Py<PyAny>> {
        let key_obj = Key::from_bound(key)?;
        if let Some(idx) = self.find(py, &key_obj, true)? {
            return Ok(self.slots[idx as usize]
                .value
                .as_ref()
                .expect("live slot has a value")
                .clone_ref(py));
        }
        let default = default.unwrap_or_else(|| py.None());
        let value = default.clone_ref(py);
        self.insert(py, key_obj, value)?;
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
            self.insert(py, Key::from_bound(key)?, value)
        })
    }

    fn clear(&mut self) {
        self.reset();
    }

    fn __eq__(&mut self, py: Python<'_>, other: &Bound<'_, PyAny>) -> PyResult<Py<PyAny>> {
        let items = self.items(py)?;
        items_equal(py, items, other)
    }

    fn __repr__(&self) -> String {
        format!(
            "<LRUCache max_entries={} entries={}>",
            self.max_entries, self.len
        )
    }

    fn _stamp_ages(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let Some(stamps) = &self.stamps else {
            return Ok(py.None());
        };
        let now = self.elapsed();
        let result = PyDict::new(py);
        let mut idx = self.head;
        while idx != NIL {
            let slot = &self.slots[idx as usize];
            if slot.value.is_some() {
                let key = self.key_to_py(py, idx)?;
                result.set_item(key, (now - stamps[idx as usize]).max(0.0))?;
            }
            idx = slot.next;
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
            let idx = self.index.find_key(py, &key, &self.slots[..])?;
            if let Some(idx) = idx {
                if let Some(stamps) = &mut self.stamps {
                    stamps[idx as usize] = now - age.max(0.0);
                }
            }
        }
        Ok(())
    }

    fn __traverse__(&self, visit: PyVisit<'_>) -> Result<(), PyTraverseError> {
        for (idx, slot) in self.slots.iter().enumerate() {
            if let Some(value) = &slot.value {
                visit.call(value)?;
                if slot.key == OBJ_KEY {
                    if let Some(obj) = &self.index.obj {
                        visit.call(obj.keys.get(&(idx as u32)))?;
                    }
                }
            }
        }
        self.index.visit_obj_keys(visit)?;
        visit.call(&self.fields)?;
        Ok(())
    }

    fn __clear__(&mut self) {
        self.reset();
        self.fields = None;
    }
}

