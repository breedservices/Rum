//! Native bounded message cache keyed by message id.

use pyo3::exceptions::{PyTypeError, PyValueError};
use pyo3::gc::PyVisit;
use pyo3::prelude::*;
use pyo3::types::PyList;
use pyo3::PyTraverseError;

use crate::key::{KeyIndex, Slot, NIL, OBJ_KEY};

#[pyclass(module = "rum._native", name = "MessageCache", subclass)]
pub struct MessageCache {
    slots: Vec<Slot>,
    index: KeyIndex,
    len: usize,
    free_head: u32,
    head: u32,
    tail: u32,
    maxlen: usize,
}

impl MessageCache {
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

    fn message_id(message: &Bound<'_, PyAny>) -> PyResult<Option<i64>> {
        if message.is_none() {
            return Ok(None);
        }
        let id = message.getattr("id")?;
        if id.is_none() {
            return Ok(None);
        }
        let value = id.extract::<i64>()?;
        if value == OBJ_KEY {
            return Err(PyValueError::new_err("message id is out of range"));
        }
        Ok(Some(value))
    }

    fn find_id(&self, id: i64) -> Option<u32> {
        self.index.table.find(id, &self.slots[..])
    }

    fn append_id(&mut self, id: i64, message: Py<PyAny>) {
        if let Some(idx) = self.find_id(id) {
            self.take_index(idx);
        }
        let idx = self.alloc_slot();
        let pos = {
            if self.index.table.needs_rebuild() {
                self.index.table.rebuild(&self.slots[..]);
            } else if self.index.table.needs_grow() {
                self.index.table.grow(&self.slots[..]);
            }
            match self.index.table.locate(id, &self.slots[..]) {
                Ok(_) => unreachable!("new message id is already in the table"),
                Err(pos) => pos,
            }
        };
        let tail = self.tail;
        {
            let slot = &mut self.slots[idx as usize];
            slot.key = id;
            slot.value = Some(message);
            slot.prev = tail;
            slot.next = NIL;
        }
        if tail == NIL {
            self.head = idx;
        } else {
            self.slots[tail as usize].next = idx;
        }
        self.tail = idx;
        self.index.table.write(pos, idx);
        self.len += 1;
        while self.len > self.maxlen {
            let oldest = self.head;
            if oldest == NIL {
                break;
            }
            self.take_index(oldest);
        }
    }

    fn values_in_order(&self, py: Python<'_>, reverse: bool) -> Vec<Py<PyAny>> {
        let mut values = Vec::with_capacity(self.len);
        let mut idx = if reverse { self.tail } else { self.head };
        while idx != NIL {
            let slot = &self.slots[idx as usize];
            if let Some(value) = &slot.value {
                values.push(value.clone_ref(py));
            }
            idx = if reverse { slot.prev } else { slot.next };
        }
        values
    }
}

#[pymethods]
impl MessageCache {
    #[new]
    fn new(maxlen: usize) -> Self {
        MessageCache {
            slots: Vec::new(),
            index: KeyIndex::default(),
            len: 0,
            free_head: NIL,
            head: NIL,
            tail: NIL,
            maxlen,
        }
    }

    #[getter]
    fn maxlen(&self) -> usize {
        self.maxlen
    }

    fn append(&mut self, message: &Bound<'_, PyAny>) -> PyResult<()> {
        let Some(id) = Self::message_id(message)? else {
            return Err(PyTypeError::new_err(
                "MessageCache.append() expected a message, got None",
            ));
        };
        self.append_id(id, message.clone().unbind());
        Ok(())
    }

    fn remove(&mut self, py: Python<'_>, message: &Bound<'_, PyAny>) -> PyResult<()> {
        let Some(id) = Self::message_id(message)? else {
            return Err(PyValueError::new_err(
                "MessageCache.remove(x): x not in cache",
            ));
        };
        let Some(idx) = self.find_id(id) else {
            return Err(PyValueError::new_err(
                "MessageCache.remove(x): x not in cache",
            ));
        };
        let matches = match &self.slots[idx as usize].value {
            Some(stored) => {
                let stored = stored.bind(py);
                stored.is(message) || stored.eq(message)?
            }
            None => false,
        };
        if !matches {
            return Err(PyValueError::new_err(
                "MessageCache.remove(x): x not in cache",
            ));
        }
        self.take_index(idx);
        Ok(())
    }

    fn get(&self, py: Python<'_>, message_id: Option<i64>) -> PyResult<Option<Py<PyAny>>> {
        let Some(id) = message_id else {
            return Ok(None);
        };
        let Some(idx) = self.find_id(id) else {
            return Ok(None);
        };
        Ok(self.slots[idx as usize]
            .value
            .as_ref()
            .map(|value| value.clone_ref(py)))
    }

    fn clear(&mut self) {
        self.slots = Vec::new();
        self.index.reset();
        self.len = 0;
        self.free_head = NIL;
        self.head = NIL;
        self.tail = NIL;
    }

    fn copy(&self, py: Python<'_>) -> PyResult<Py<MessageCache>> {
        let mut copied = MessageCache::new(self.maxlen);
        for value in self.values_in_order(py, false) {
            let id = value.bind(py).getattr("id")?.extract::<i64>()?;
            copied.append_id(id, value);
        }
        Py::new(py, copied)
    }

    fn __len__(&self) -> usize {
        self.len
    }

    fn __bool__(&self) -> bool {
        self.len > 0
    }

    fn __contains__(&self, py: Python<'_>, message: &Bound<'_, PyAny>) -> PyResult<bool> {
        let Some(id) = Self::message_id(message)? else {
            return Ok(false);
        };
        let Some(idx) = self.find_id(id) else {
            return Ok(false);
        };
        match &self.slots[idx as usize].value {
            Some(stored) => {
                let stored = stored.bind(py);
                Ok(stored.is(message) || stored.eq(message)?)
            }
            None => Ok(false),
        }
    }

    fn __iter__(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let values = self.values_in_order(py, false);
        let list = PyList::new(py, values)?;
        Ok(list.try_iter()?.into_any().unbind())
    }

    fn __reversed__(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let values = self.values_in_order(py, true);
        let list = PyList::new(py, values)?;
        Ok(list.try_iter()?.into_any().unbind())
    }

    fn __repr__(&self) -> String {
        format!("<MessageCache maxlen={} entries={}>", self.maxlen, self.len)
    }

    fn __traverse__(&self, visit: PyVisit<'_>) -> Result<(), PyTraverseError> {
        for slot in &self.slots {
            if let Some(value) = &slot.value {
                visit.call(value)?;
            }
        }
        Ok(())
    }

    fn __clear__(&mut self) {
        self.slots = Vec::new();
        self.index.reset();
        self.len = 0;
        self.free_head = NIL;
        self.head = NIL;
        self.tail = NIL;
    }
}
