//! Shared key handling and the integer index table for the native caches.

use std::collections::HashMap;
use std::hash::{BuildHasherDefault, Hash, Hasher};

use pyo3::gc::PyVisit;
use pyo3::prelude::*;
use pyo3::PyTraverseError;
use pyo3::types::PyInt;
use pyo3::IntoPyObjectExt;

pub(crate) const NIL: u32 = u32::MAX;
/// Maps up to this many live entries use a linear scan instead of a table.
pub(crate) const SMALL_TABLE: usize = 16;
/// Marks a slot whose key is a Python object instead of an integer.
pub(crate) const OBJ_KEY: i64 = i64::MIN;
pub(crate) const FX_SEED: u64 = 0x517c_c1b7_2722_0a95;

/// A small, fast hasher. The default SipHash is not needed for internal
/// cache keys and costs more time on every lookup.
#[derive(Default)]
pub(crate) struct FxHasher {
    hash: u64,
}

impl FxHasher {
    #[inline]
    fn add(&mut self, word: u64) {
        self.hash = (self.hash.rotate_left(5) ^ word).wrapping_mul(FX_SEED);
    }
}

impl Hasher for FxHasher {
    #[inline]
    fn finish(&self) -> u64 {
        self.hash
    }

    fn write(&mut self, bytes: &[u8]) {
        let mut chunks = bytes.chunks_exact(8);
        for chunk in &mut chunks {
            let mut buf = [0u8; 8];
            buf.copy_from_slice(chunk);
            self.add(u64::from_ne_bytes(buf));
        }
        let rest = chunks.remainder();
        if !rest.is_empty() {
            let mut buf = [0u8; 8];
            buf[..rest.len()].copy_from_slice(rest);
            self.add(u64::from_ne_bytes(buf));
        }
    }

    #[inline]
    fn write_u8(&mut self, value: u8) {
        self.add(u64::from(value));
    }

    #[inline]
    fn write_u64(&mut self, value: u64) {
        self.add(value);
    }

    #[inline]
    fn write_i64(&mut self, value: i64) {
        self.add(value as u64);
    }

    #[inline]
    fn write_usize(&mut self, value: usize) {
        self.add(value as u64);
    }

    #[inline]
    fn write_isize(&mut self, value: isize) {
        self.add(value as u64);
    }
}

pub(crate) type FxMap<K, V> = HashMap<K, V, BuildHasherDefault<FxHasher>>;

/// Lookup structures for keys that are Python objects. They are allocated
/// only when a cache gets a key that is not an exact `int`.
#[derive(Default)]
pub(crate) struct ObjKeys {
    pub(crate) lookup: FxMap<Key, u32>,
    pub(crate) keys: FxMap<u32, Py<PyAny>>,
}

#[inline]
pub(crate) fn hash_int(key: i64) -> u64 {
    // Use the high bits of the product: the low bits of snowflake IDs are
    // often zero, so masking the low bits of the product would cluster them.
    ((key as u64).wrapping_mul(FX_SEED)) >> 32
}

/// A cache key.
///
/// Integer keys, the common case for rum's caches, stay in the cache as plain
/// integers. The cache then does not keep an extra Python `int` object per
/// entry. Any other hashable object is kept as a Python object.
pub(crate) enum Key {
    Int(i64),
    Obj(Py<PyAny>),
}

impl PartialEq for Key {
    fn eq(&self, other: &Self) -> bool {
        match (self, other) {
            (Key::Int(a), Key::Int(b)) => a == b,
            (Key::Obj(a), Key::Obj(b)) => {
                if a.is(b) {
                    return true;
                }
                Python::attach(|py| a.bind(py).eq(b.bind(py)).unwrap_or(false))
            }
            _ => false,
        }
    }
}

impl Eq for Key {}

impl Hash for Key {
    fn hash<H: Hasher>(&self, state: &mut H) {
        match self {
            Key::Int(value) => state.write_i64(*value),
            Key::Obj(obj) => {
                1u8.hash(state);
                let hash = Python::attach(|py| obj.bind(py).hash().unwrap_or(0));
                state.write_isize(hash);
            }
        }
    }
}

/// Returns the value of an exact `int` key, if it fits in the inline slot.
/// `bool` and `int` subclasses keep their Python object, like a dict key does.
#[inline]
pub(crate) fn int_key(key: &Bound<'_, PyAny>) -> Option<i64> {
    if !key.is_exact_instance_of::<PyInt>() {
        return None;
    }
    let mut overflow = 0;
    // SAFETY: `key` is an exact `int`, so the C API accepts it.
    let value = unsafe { pyo3::ffi::PyLong_AsLongLongAndOverflow(key.as_ptr(), &mut overflow) };
    if overflow != 0 || value == OBJ_KEY {
        None
    } else {
        Some(value)
    }
}

impl Key {
    #[inline]
    pub(crate) fn from_bound(key: &Bound<'_, PyAny>) -> PyResult<Self> {
        if let Some(value) = int_key(key) {
            return Ok(Key::Int(value));
        }
        // Let Python report unhashable keys with its usual TypeError.
        key.hash()?;
        Ok(Key::Obj(key.clone().unbind()))
    }

    pub(crate) fn to_py(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        match self {
            Key::Int(value) => (*value).into_py_any(py),
            Key::Obj(obj) => Ok(obj.clone_ref(py)),
        }
    }
}


pub(crate) fn hash_candidate(py: Python<'_>, obj: &Py<PyAny>) -> PyResult<Option<i64>> {
    let candidate = obj.bind(py).hash()? as i64;
    if candidate == OBJ_KEY {
        Ok(None)
    } else {
        Ok(Some(candidate))
    }
}

/// Checks whether a stored integer key equals a Python object key, like a
/// Python dict does for `1`, `1.0` and `True`.
pub(crate) fn int_equals_obj(py: Python<'_>, int_key: i64, obj: &Py<PyAny>) -> PyResult<bool> {
    let int_py = int_key.into_py_any(py)?;
    int_py.bind(py).eq(obj.bind(py))
}

/// Unpacks one `(key, value)` pair from an iterable, like Python does.

pub(crate) trait TableEntries {
    fn len(&self) -> usize;
    fn key_at(&self, idx: u32) -> i64;
    fn live_at(&self, idx: u32) -> bool;
}

/// One entry of the LRU cache. The slot is free when `value` is `None`.
pub(crate) struct Slot {
    pub(crate) key: i64,
    pub(crate) value: Option<Py<PyAny>>,
    pub(crate) prev: u32,
    pub(crate) next: u32,
}

impl TableEntries for [Slot] {
    #[inline]
    fn len(&self) -> usize {
        <[Slot]>::len(self)
    }

    #[inline]
    fn key_at(&self, idx: u32) -> i64 {
        // SAFETY: the index table only stores indices of slots in this slice.
        unsafe { self.get_unchecked(idx as usize).key }
    }

    #[inline]
    fn live_at(&self, idx: u32) -> bool {
        // SAFETY: the index table only stores indices of slots in this slice.
        let slot = unsafe { self.get_unchecked(idx as usize) };
        slot.value.is_some() && slot.key != OBJ_KEY
    }
}

/// Open-addressing index table shared by `LRUCache` and `RuledCache`.
///
/// A slot is 0 when empty, `NIL` when it is a tombstone, and the entry index
/// plus one otherwise. Deletes only mark a tombstone, so they stay O(1);
/// tombstones are reused by inserts and cleared when the table is rebuilt.
#[derive(Default)]
pub(crate) struct IndexTable {
    pub(crate) table: Vec<u32>,
    pub(crate) live: u32,
    pub(crate) tombstones: u32,
}

impl IndexTable {
    pub(crate) fn reset(&mut self) {
        self.table = Vec::new();
        self.live = 0;
        self.tombstones = 0;
    }

    #[inline]
    pub(crate) fn find_small<K: TableEntries + ?Sized>(entries: &K, key: i64) -> Option<u32> {
        for idx in 0..entries.len() as u32 {
            if entries.live_at(idx) && entries.key_at(idx) == key {
                return Some(idx);
            }
        }
        None
    }

    #[inline]
    pub(crate) fn lookup<K: TableEntries + ?Sized>(
        &self,
        key: i64,
        entries: &K,
    ) -> Option<(u32, usize)> {
        if self.table.is_empty() {
            return Self::find_small(entries, key).map(|idx| (idx, usize::MAX));
        }
        let mask = self.table.len() - 1;
        let mut pos = (hash_int(key) as usize) & mask;
        loop {
            let entry = unsafe { *self.table.get_unchecked(pos) };
            if entry == 0 {
                return None;
            }
            if entry != NIL {
                let idx = entry - 1;
                if entries.key_at(idx) == key {
                    return Some((idx, pos));
                }
            }
            pos = (pos + 1) & mask;
        }
    }

    #[inline]
    pub(crate) fn find<K: TableEntries + ?Sized>(&self, key: i64, entries: &K) -> Option<u32> {
        if self.table.is_empty() {
            return Self::find_small(entries, key);
        }
        let mask = self.table.len() - 1;
        let mut pos = (hash_int(key) as usize) & mask;
        loop {
            let entry = unsafe { *self.table.get_unchecked(pos) };
            if entry == 0 {
                return None;
            }
            if entry != NIL {
                let idx = entry - 1;
                if entries.key_at(idx) == key {
                    return Some(idx);
                }
            }
            pos = (pos + 1) & mask;
        }
    }

    /// Returns the entry index when the key is present, or the table slot to
    /// write for a new key. `usize::MAX` means the table must grow first.
    #[inline]
    pub(crate) fn locate<K: TableEntries + ?Sized>(&self, key: i64, entries: &K) -> Result<u32, usize> {
        if self.table.is_empty() {
            return Self::find_small(entries, key).ok_or(usize::MAX);
        }
        let mask = self.table.len() - 1;
        let mut pos = (hash_int(key) as usize) & mask;
        let mut first_tombstone = usize::MAX;
        loop {
            let entry = unsafe { *self.table.get_unchecked(pos) };
            if entry == 0 {
                return Err(if first_tombstone == usize::MAX {
                    pos
                } else {
                    first_tombstone
                });
            }
            if entry == NIL {
                if first_tombstone == usize::MAX {
                    first_tombstone = pos;
                }
            } else {
                let idx = entry - 1;
                if entries.key_at(idx) == key {
                    return Ok(idx);
                }
            }
            pos = (pos + 1) & mask;
        }
    }

    #[inline]
    pub(crate) fn write(&mut self, pos: usize, idx: u32) {
        if pos == usize::MAX {
            self.live += 1;
            return;
        }
        let slot = unsafe { self.table.get_unchecked_mut(pos) };
        if *slot == NIL {
            self.tombstones -= 1;
        }
        *slot = idx + 1;
        self.live += 1;
    }

    #[inline]
    pub(crate) fn remove_at(&mut self, pos: usize) {
        if pos != usize::MAX {
            unsafe { *self.table.get_unchecked_mut(pos) = NIL };
        }
        self.live -= 1;
        self.tombstones += 1;
    }

    #[inline]
    pub(crate) fn remove<K: TableEntries + ?Sized>(&mut self, key: i64, entries: &K) {
        if let Some((_, pos)) = self.lookup(key, entries) {
            self.remove_at(pos);
        }
    }

    #[inline]
    pub(crate) fn needs_grow(&self) -> bool {
        let used = self.live as usize + self.tombstones as usize;
        if self.table.is_empty() {
            used >= SMALL_TABLE
        } else {
            (used + 1) * 5 > self.table.len() * 4
        }
    }

    #[inline]
    pub(crate) fn needs_rebuild(&self) -> bool {
        self.tombstones > 64 && self.tombstones * 2 > self.live
    }

    pub(crate) fn grow<K: TableEntries + ?Sized>(&mut self, entries: &K) {
        let cap = if self.table.is_empty() {
            SMALL_TABLE * 2
        } else {
            self.table.len() * 2
        };
        self.rebuild_with(entries, cap);
    }

    pub(crate) fn rebuild<K: TableEntries + ?Sized>(&mut self, entries: &K) {
        let cap = if self.table.is_empty() {
            SMALL_TABLE * 2
        } else {
            self.table.len()
        };
        self.rebuild_with(entries, cap);
    }

    pub(crate) fn rebuild_with<K: TableEntries + ?Sized>(&mut self, entries: &K, mut cap: usize) {
        let len = entries.len() as u32;
        let count = self.live as usize;
        if count < SMALL_TABLE {
            self.table = Vec::new();
            self.live = count as u32;
            self.tombstones = 0;
            return;
        }
        while count * 5 > cap * 4 {
            cap *= 2;
        }
        let mask = cap - 1;
        let mut table = vec![0u32; cap];
        for idx in 0..len {
            if !entries.live_at(idx) {
                continue;
            }
            let key = entries.key_at(idx);
            let mut pos = (hash_int(key) as usize) & mask;
            while table[pos] != 0 {
                pos = (pos + 1) & mask;
            }
            table[pos] = idx + 1;
        }
        self.table = table;
        self.live = count as u32;
        self.tombstones = 0;
    }
}

/// Integer index plus the lookup structures for Python object keys.
#[derive(Default)]
pub(crate) struct KeyIndex {
    pub(crate) table: IndexTable,
    pub(crate) obj: Option<Box<ObjKeys>>,
}

impl KeyIndex {
    pub(crate) fn reset(&mut self) {
        self.table.reset();
        self.obj = None;
    }

    #[inline]
    pub(crate) fn find_key<K: TableEntries + ?Sized>(
        &self,
        py: Python<'_>,
        key: &Key,
        entries: &K,
    ) -> PyResult<Option<u32>> {
        match key {
            Key::Int(value) => {
                if let Some(idx) = self.table.find(*value, entries) {
                    return Ok(Some(idx));
                }
                if let Some(obj) = &self.obj {
                    let temp = Key::Obj((*value).into_py_any(py)?);
                    return Ok(obj.lookup.get(&temp).copied());
                }
                Ok(None)
            }
            Key::Obj(obj_key) => {
                if let Some(obj) = &self.obj {
                    if let Some(idx) = obj.lookup.get(key) {
                        return Ok(Some(*idx));
                    }
                }
                if let Some(candidate) = hash_candidate(py, obj_key)? {
                    if let Some(idx) = self.table.find(candidate, entries) {
                        if int_equals_obj(py, candidate, obj_key)? {
                            return Ok(Some(idx));
                        }
                    }
                }
                Ok(None)
            }
        }
    }

    pub(crate) fn insert_obj(&mut self, py: Python<'_>, obj_key: Py<PyAny>, idx: u32) {
        let obj = self
            .obj
            .get_or_insert_with(|| Box::new(ObjKeys::default()));
        let lookup_key = Key::Obj(obj_key.clone_ref(py));
        obj.keys.insert(idx, obj_key);
        obj.lookup.insert(lookup_key, idx);
    }

    pub(crate) fn remove_obj(&mut self, idx: u32) {
        if let Some(obj) = &mut self.obj {
            if let Some(obj_key) = obj.keys.remove(&idx) {
                obj.lookup.remove(&Key::Obj(obj_key));
            }
        }
    }

    pub(crate) fn key_to_py(&self, py: Python<'_>, idx: u32, key: i64) -> PyResult<Py<PyAny>> {
        if key == OBJ_KEY {
            match self.obj.as_ref().and_then(|obj| obj.keys.get(&idx)) {
                Some(obj) => Ok(obj.clone_ref(py)),
                None => Ok(py.None()),
            }
        } else {
            key.into_py_any(py)
        }
    }

    pub(crate) fn visit_obj_keys(&self, visit: PyVisit<'_>) -> Result<(), PyTraverseError> {
        if let Some(obj) = &self.obj {
            for key in obj.lookup.keys() {
                if let Key::Obj(obj_key) = key {
                    visit.call(obj_key)?;
                }
            }
        }
        Ok(())
    }
}

