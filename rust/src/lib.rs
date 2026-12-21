//! Native cache containers for rum.
//!
//! `LRUCache` and `RuledCache` have the same API as the pure Python classes
//! in `rum/cache.py`. The containers keep integer keys inline as Rust `i64`
//! values and store the LRU links, TTL stamps and sizes in Rust memory.

use std::collections::HashMap;
use std::hash::{BuildHasherDefault, Hash, Hasher};
use std::time::Instant;

use pyo3::exceptions::{PyKeyError, PyRuntimeError, PyTypeError, PyValueError};
use pyo3::gc::PyVisit;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyInt, PyList, PyTuple};
use pyo3::{IntoPyObjectExt, PyTraverseError};

const NIL: u32 = u32::MAX;
/// Maps up to this many live entries use a linear scan instead of a table.
const SMALL_TABLE: usize = 16;
/// Marks a slot whose key is a Python object instead of an integer.
const OBJ_KEY: i64 = i64::MIN;
const FX_SEED: u64 = 0x517c_c1b7_2722_0a95;

/// A small, fast hasher. The default SipHash is not needed for internal
/// cache keys and costs more time on every lookup.
#[derive(Default)]
struct FxHasher {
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

type FxMap<K, V> = HashMap<K, V, BuildHasherDefault<FxHasher>>;

/// Lookup structures for keys that are Python objects. They are allocated
/// only when a cache gets a key that is not an exact `int`.
#[derive(Default)]
struct ObjKeys {
    lookup: FxMap<Key, u32>,
    keys: FxMap<u32, Py<PyAny>>,
}

#[inline]
fn hash_int(key: i64) -> u64 {
    // Use the high bits of the product: the low bits of snowflake IDs are
    // often zero, so masking the low bits of the product would cluster them.
    ((key as u64).wrapping_mul(FX_SEED)) >> 32
}

/// A cache key.
///
/// Integer keys, the common case for rum's caches, stay in the cache as plain
/// integers. The cache then does not keep an extra Python `int` object per
/// entry. Any other hashable object is kept as a Python object.
enum Key {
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
            Key::Int(value) => {
                0u8.hash(state);
                state.write_i64(*value);
            }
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
fn int_key(key: &Bound<'_, PyAny>) -> Option<i64> {
    if !key.is_exact_instance_of::<PyInt>() {
        return None;
    }
    match key.extract::<i64>() {
        Ok(value) if value != OBJ_KEY => Some(value),
        _ => None,
    }
}

impl Key {
    #[inline]
    fn from_bound(key: &Bound<'_, PyAny>) -> PyResult<Self> {
        if let Some(value) = int_key(key) {
            return Ok(Key::Int(value));
        }
        // Let Python report unhashable keys with its usual TypeError.
        key.hash()?;
        Ok(Key::Obj(key.clone().unbind()))
    }

    fn to_py(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        match self {
            Key::Int(value) => (*value).into_py_any(py),
            Key::Obj(obj) => Ok(obj.clone_ref(py)),
        }
    }
}

fn key_error(py: Python<'_>, key: &Key) -> PyErr {
    let key = key.to_py(py).unwrap_or_else(|_| py.None());
    // A one-tuple keeps a tuple key from being unpacked as the exception args.
    PyKeyError::new_err((key,))
}

/// Returns the Python hash as an integer key candidate, if it fits.
fn hash_candidate(py: Python<'_>, obj: &Py<PyAny>) -> PyResult<Option<i64>> {
    let candidate = obj.bind(py).hash()? as i64;
    if candidate == OBJ_KEY {
        Ok(None)
    } else {
        Ok(Some(candidate))
    }
}

/// Checks whether a stored integer key equals a Python object key, like a
/// Python dict does for `1`, `1.0` and `True`.
fn int_equals_obj(py: Python<'_>, int_key: i64, obj: &Py<PyAny>) -> PyResult<bool> {
    let int_py = int_key.into_py_any(py)?;
    int_py.bind(py).eq(obj.bind(py))
}

/// Unpacks one `(key, value)` pair from an iterable, like Python does.
fn unpack_pair(pair: &Bound<'_, PyAny>) -> PyResult<(Py<PyAny>, Py<PyAny>)> {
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

/// Applies the field rule through `rum.cache.trim_fields`, so both cache
/// implementations trim the same fields.
fn trim_value(py: Python<'_>, value: &Py<PyAny>, fields: &Py<PyAny>) -> PyResult<()> {
    let module = py.import("rum.cache")?;
    let trim = module.getattr("trim_fields")?;
    trim.call1((value.bind(py), fields.bind(py)))?;
    Ok(())
}

/// Compares the items of a cache with another mapping, like
/// `collections.abc.Mapping.__eq__`.
fn items_equal(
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
fn update_entries(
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

/// Entries that can be indexed by an integer key.
trait TableEntries {
    fn len(&self) -> usize;
    fn key_at(&self, idx: u32) -> i64;
    fn live_at(&self, idx: u32) -> bool;
}

/// One entry of the LRU cache. The slot is free when `value` is `None`.
struct Slot {
    key: i64,
    value: Option<Py<PyAny>>,
    prev: u32,
    next: u32,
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
struct IndexTable {
    table: Vec<u32>,
    live: u32,
    tombstones: u32,
}

impl IndexTable {
    fn reset(&mut self) {
        self.table = Vec::new();
        self.live = 0;
        self.tombstones = 0;
    }

    #[inline]
    fn find_small<K: TableEntries + ?Sized>(entries: &K, key: i64) -> Option<u32> {
        for idx in 0..entries.len() as u32 {
            if entries.live_at(idx) && entries.key_at(idx) == key {
                return Some(idx);
            }
        }
        None
    }

    #[inline]
    fn lookup<K: TableEntries + ?Sized>(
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
    fn find<K: TableEntries + ?Sized>(&self, key: i64, entries: &K) -> Option<u32> {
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
    fn locate<K: TableEntries + ?Sized>(&self, key: i64, entries: &K) -> Result<u32, usize> {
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
    fn write(&mut self, pos: usize, idx: u32) {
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
    fn remove_at(&mut self, pos: usize) {
        if pos != usize::MAX {
            unsafe { *self.table.get_unchecked_mut(pos) = NIL };
        }
        self.live -= 1;
        self.tombstones += 1;
    }

    #[inline]
    fn remove<K: TableEntries + ?Sized>(&mut self, key: i64, entries: &K) {
        if let Some((_, pos)) = self.lookup(key, entries) {
            self.remove_at(pos);
        }
    }

    #[inline]
    fn needs_grow(&self) -> bool {
        let used = self.live as usize + self.tombstones as usize;
        if self.table.is_empty() {
            used >= SMALL_TABLE
        } else {
            (used + 1) * 5 > self.table.len() * 4
        }
    }

    #[inline]
    fn needs_rebuild(&self) -> bool {
        self.tombstones > 64 && self.tombstones * 2 > self.live
    }

    fn grow<K: TableEntries + ?Sized>(&mut self, entries: &K) {
        let cap = if self.table.is_empty() {
            SMALL_TABLE * 2
        } else {
            self.table.len() * 2
        };
        self.rebuild_with(entries, cap);
    }

    fn rebuild<K: TableEntries + ?Sized>(&mut self, entries: &K) {
        let cap = if self.table.is_empty() {
            SMALL_TABLE * 2
        } else {
            self.table.len()
        };
        self.rebuild_with(entries, cap);
    }

    fn rebuild_with<K: TableEntries + ?Sized>(&mut self, entries: &K, mut cap: usize) {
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
struct KeyIndex {
    table: IndexTable,
    obj: Option<Box<ObjKeys>>,
}

impl KeyIndex {
    fn reset(&mut self) {
        self.table.reset();
        self.obj = None;
    }

    #[inline]
    fn find_key<K: TableEntries + ?Sized>(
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

    fn insert_obj(&mut self, py: Python<'_>, obj_key: Py<PyAny>, idx: u32) {
        let obj = self
            .obj
            .get_or_insert_with(|| Box::new(ObjKeys::default()));
        let lookup_key = Key::Obj(obj_key.clone_ref(py));
        obj.keys.insert(idx, obj_key);
        obj.lookup.insert(lookup_key, idx);
    }

    fn remove_obj(&mut self, idx: u32) {
        if let Some(obj) = &mut self.obj {
            if let Some(obj_key) = obj.keys.remove(&idx) {
                obj.lookup.remove(&Key::Obj(obj_key));
            }
        }
    }

    fn key_to_py(&self, py: Python<'_>, idx: u32, key: i64) -> PyResult<Py<PyAny>> {
        if key == OBJ_KEY {
            match self.obj.as_ref().and_then(|obj| obj.keys.get(&idx)) {
                Some(obj) => Ok(obj.clone_ref(py)),
                None => Ok(py.None()),
            }
        } else {
            key.into_py_any(py)
        }
    }

    fn visit_obj_keys(&self, visit: PyVisit<'_>) -> Result<(), PyTraverseError> {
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
        if self.expired(idx, self.elapsed()) {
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
        let now = self.elapsed();
        if let Some(idx) = self.index.find_key(py, &key, &self.slots[..])? {
            let slot = &mut self.slots[idx as usize];
            slot.value = Some(value);
            if let Some(stamps) = &mut self.stamps {
                stamps[idx as usize] = now;
            }
            self.move_to_tail(idx);
        } else {
            if matches!(key, Key::Int(_)) {
                if self.index.table.needs_rebuild() {
                    self.index.table.rebuild(&self.slots[..]);
                } else if self.index.table.needs_grow() {
                    self.index.table.grow(&self.slots[..]);
                }
            }
            let idx = self.alloc_slot();
            let pos = match &key {
                Key::Int(value) => match self.index.table.locate(*value, &self.slots[..]) {
                    Ok(_) => unreachable!("new key is already in the table"),
                    Err(pos) => Some(pos),
                },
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
        let now = self.elapsed();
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

#[pyclass(module = "rum._native", name = "RuledCache", subclass)]
pub struct RuledCache {
    container: Option<Py<PyAny>>,
    rule: Option<Py<PyAny>>,
    max_entries: Option<usize>,
    ttl: Option<f64>,
    fields: Option<Py<PyAny>>,
    stamps: Option<FxMap<Key, f64>>,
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
            Some(stamp) => now - *stamp > ttl,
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
        let now = self.elapsed();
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
            Some(FxMap::default())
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
        for (key, stamp) in stamps {
            result.set_item(key.to_py(py)?, (now - *stamp).max(0.0))?;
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
        for (key, stamp) in stamps {
            result.set_item(key.to_py(py)?, *stamp)?;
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
            for key in stamps.keys() {
                if let Key::Obj(obj) = key {
                    visit.call(obj)?;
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

#[pymodule]
fn _native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<LRUCache>()?;
    m.add_class::<RuledCache>()?;
    let py = m.py();
    // NativeMap was slower than dict for the small per-guild maps and is kept
    // as an alias so existing imports keep working.
    m.add("NativeMap", py.get_type::<PyDict>())?;
    let abc = py.import("collections.abc")?;
    let mutable_mapping = abc.getattr("MutableMapping")?;
    mutable_mapping.call_method1("register", (py.get_type::<LRUCache>(),))?;
    mutable_mapping.call_method1("register", (py.get_type::<RuledCache>(),))?;
    Ok(())
}
