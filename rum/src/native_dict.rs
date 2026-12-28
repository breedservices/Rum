//! Native unbounded mapping with inline integer keys.

use pyo3::exceptions::{PyKeyError, PyTypeError};
use pyo3::gc::PyVisit;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList, PyTuple};
use pyo3::{IntoPyObjectExt, PyTraverseError};

use crate::key::{Key, KeyIndex, Slot, NIL, OBJ_KEY};
use crate::util::{items_equal, key_error, update_entries};

#[pyclass(module = "rum._native", name = "NativeDict", subclass)]
pub struct NativeDict {
    slots: Vec<Slot>,
    index: KeyIndex,
    len: usize,
    free_head: u32,
    head: u32,
    tail: u32,
}

impl NativeDict {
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
            idx
        }
    }

    #[inline]
    fn find(&self, py: Python<'_>, key: &Key) -> PyResult<Option<u32>> {
        self.index.find_key(py, key, &self.slots[..])
    }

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
        self.len -= 1;
        value
    }

    fn insert(&mut self, py: Python<'_>, key: Key, value: Py<PyAny>) -> PyResult<()> {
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
            Key::Obj(_) => (self.find(py, &key)?, None),
        };
        if let Some(idx) = existing {
            self.slots[idx as usize].value = Some(value);
            return Ok(());
        }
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
        Ok(())
    }

    fn live_indices(&self) -> Vec<u32> {
        let mut live = Vec::with_capacity(self.len);
        let mut idx = self.head;
        while idx != NIL {
            let slot = &self.slots[idx as usize];
            live.push(idx);
            idx = slot.next;
        }
        live
    }

    fn key_to_py(&self, py: Python<'_>, idx: u32) -> PyResult<Py<PyAny>> {
        self.index
            .key_to_py(py, idx, self.slots[idx as usize].key)
    }

    fn reset(&mut self) {
        self.slots = Vec::new();
        self.index.reset();
        self.len = 0;
        self.free_head = NIL;
        self.head = NIL;
        self.tail = NIL;
    }
}

#[pymethods]
impl NativeDict {
    #[new]
    fn new() -> Self {
        NativeDict {
            slots: Vec::new(),
            index: KeyIndex::default(),
            len: 0,
            free_head: NIL,
            head: NIL,
            tail: NIL,
        }
    }

    fn __len__(&self) -> usize {
        self.len
    }

    fn __bool__(&self) -> bool {
        self.len > 0
    }

    fn __getitem__(&self, py: Python<'_>, key: &Bound<'_, PyAny>) -> PyResult<Py<PyAny>> {
        let key = Key::from_bound(key)?;
        let idx = self.find(py, &key)?.ok_or_else(|| key_error(py, &key))?;
        Ok(self.slots[idx as usize]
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
        let idx = self.find(py, &key)?.ok_or_else(|| key_error(py, &key))?;
        self.take_index(idx);
        Ok(())
    }

    fn __contains__(&self, py: Python<'_>, key: &Bound<'_, PyAny>) -> PyResult<bool> {
        let key = Key::from_bound(key)?;
        Ok(self.find(py, &key)?.is_some())
    }

    #[pyo3(signature = (key, default=None, /))]
    fn get(
        &self,
        py: Python<'_>,
        key: &Bound<'_, PyAny>,
        default: Option<Py<PyAny>>,
    ) -> PyResult<Py<PyAny>> {
        let key = Key::from_bound(key)?;
        match self.find(py, &key)? {
            Some(idx) => Ok(self.slots[idx as usize]
                .value
                .as_ref()
                .expect("live slot has a value")
                .clone_ref(py)),
            None => Ok(default.unwrap_or_else(|| py.None())),
        }
    }

    fn keys(&self, py: Python<'_>) -> PyResult<Vec<Py<PyAny>>> {
        let live = self.live_indices();
        let mut result = Vec::with_capacity(live.len());
        for idx in live {
            result.push(self.key_to_py(py, idx)?);
        }
        Ok(result)
    }

    fn values(&self, py: Python<'_>) -> PyResult<Vec<Py<PyAny>>> {
        let live = self.live_indices();
        let mut result = Vec::with_capacity(live.len());
        for idx in live {
            result.push(
                self.slots[idx as usize]
                    .value
                    .as_ref()
                    .expect("live slot has a value")
                    .clone_ref(py),
            );
        }
        Ok(result)
    }

    fn items(&self, py: Python<'_>) -> PyResult<Vec<(Py<PyAny>, Py<PyAny>)>> {
        let live = self.live_indices();
        let mut result = Vec::with_capacity(live.len());
        for idx in live {
            result.push((
                self.key_to_py(py, idx)?,
                self.slots[idx as usize]
                    .value
                    .as_ref()
                    .expect("live slot has a value")
                    .clone_ref(py),
            ));
        }
        Ok(result)
    }

    fn __iter__(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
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
        if let Some(idx) = self.find(py, &key)? {
            return Ok(self.take_index(idx).unwrap_or_else(|| py.None()));
        }
        if args.len() == 1 {
            return Ok(args.get_item(0)?.unbind());
        }
        Err(key_error(py, &key))
    }

    fn popitem(&mut self, py: Python<'_>) -> PyResult<(Py<PyAny>, Py<PyAny>)> {
        let idx = self.tail;
        if idx == NIL {
            return Err(PyKeyError::new_err("popitem(): dictionary is empty"));
        }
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
        if let Some(idx) = self.find(py, &key_obj)? {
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

    fn copy(&self, py: Python<'_>) -> PyResult<Py<NativeDict>> {
        let mut copied = NativeDict::new();
        let mut idx = self.head;
        while idx != NIL {
            let slot = &self.slots[idx as usize];
            if let Some(value) = &slot.value {
                let key = self.key_to_py(py, idx)?;
                let key_obj = Key::from_bound(key.bind(py))?;
                copied.insert(py, key_obj, value.clone_ref(py))?;
            }
            idx = slot.next;
        }
        Py::new(py, copied)
    }

    fn clear(&mut self) {
        self.reset();
    }

    fn __eq__(&self, py: Python<'_>, other: &Bound<'_, PyAny>) -> PyResult<Py<PyAny>> {
        let items = self.items(py)?;
        items_equal(py, items, other)
    }

    fn __repr__(&self) -> String {
        format!("<NativeDict entries={}>", self.len)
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
        Ok(())
    }

    fn __clear__(&mut self) {
        self.reset();
    }
}

