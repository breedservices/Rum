//! Native libopus bindings loaded at runtime.

use std::ffi::{CStr, CString};
use std::os::raw::{c_char, c_int, c_void};
use std::sync::{Mutex, OnceLock};

use pyo3::exceptions::{PyOSError, PyRuntimeError};
use pyo3::prelude::*;
use pyo3::types::PyBytes;

const SAMPLING_RATE: c_int = 48000;
const CHANNELS: c_int = 2;
const SAMPLES_PER_FRAME: c_int = 960;
const FRAME_SIZE: c_int = 3840;

const CTL_LAST_PACKET_DURATION: c_int = 4039;

type GetVersion = unsafe extern "C" fn() -> *const c_char;
type StrError = unsafe extern "C" fn(c_int) -> *const c_char;
type EncoderCreate =
    unsafe extern "C" fn(c_int, c_int, c_int, *mut c_int) -> *mut c_void;
type EncoderCtl = unsafe extern "C" fn(*mut c_void, c_int, ...) -> c_int;
type Encode = unsafe extern "C" fn(*mut c_void, *const i16, c_int, *mut u8, c_int) -> i32;
type Destroy = unsafe extern "C" fn(*mut c_void);
type DecoderCreate = unsafe extern "C" fn(c_int, c_int, *mut c_int) -> *mut c_void;
type DecoderCtl = unsafe extern "C" fn(*mut c_void, c_int, ...) -> c_int;
type Decode =
    unsafe extern "C" fn(*mut c_void, *const u8, c_int, *mut i16, c_int, c_int) -> c_int;
type PacketGetNbFrames = unsafe extern "C" fn(*const u8, c_int) -> c_int;
type PacketGetNbChannels = unsafe extern "C" fn(*const u8) -> c_int;
type PacketGetSamplesPerFrame = unsafe extern "C" fn(*const u8, c_int) -> c_int;

struct OpusLib {
    get_version: GetVersion,
    strerror: StrError,
    encoder_create: EncoderCreate,
    encoder_ctl: EncoderCtl,
    encode: Encode,
    encoder_destroy: Destroy,
    decoder_create: DecoderCreate,
    decoder_ctl: DecoderCtl,
    decode: Decode,
    decoder_destroy: Destroy,
    packet_get_nb_frames: PacketGetNbFrames,
    packet_get_nb_channels: PacketGetNbChannels,
    packet_get_samples_per_frame: PacketGetSamplesPerFrame,
}

unsafe impl Send for OpusLib {}
unsafe impl Sync for OpusLib {}

static OPUS: OnceLock<Mutex<Option<OpusLib>>> = OnceLock::new();

fn opus_lock() -> &'static Mutex<Option<OpusLib>> {
    OPUS.get_or_init(|| Mutex::new(None))
}

fn load_library(name: &str) -> Result<OpusLib, String> {
    let cname = CString::new(name).map_err(|_| "invalid library name".to_string())?;
    let handle = unsafe { libc::dlopen(cname.as_ptr(), libc::RTLD_NOW | libc::RTLD_LOCAL) };
    if handle.is_null() {
        let err = unsafe { libc::dlerror() };
        let msg = if err.is_null() {
            "could not load library".to_string()
        } else {
            unsafe { CStr::from_ptr(err) }.to_string_lossy().into_owned()
        };
        return Err(msg);
    }
    macro_rules! symbol {
        ($name:literal, $ty:ty) => {{
            let c = CString::new($name).unwrap();
            let ptr = unsafe { libc::dlsym(handle, c.as_ptr()) };
            if ptr.is_null() {
                unsafe { libc::dlclose(handle) };
                return Err(format!("missing symbol {}", $name));
            }
            unsafe { std::mem::transmute::<*mut c_void, $ty>(ptr) }
        }};
    }
    Ok(OpusLib {
        get_version: symbol!("opus_get_version_string", GetVersion),
        strerror: symbol!("opus_strerror", StrError),
        encoder_create: symbol!("opus_encoder_create", EncoderCreate),
        encoder_ctl: symbol!("opus_encoder_ctl", EncoderCtl),
        encode: symbol!("opus_encode", Encode),
        encoder_destroy: symbol!("opus_encoder_destroy", Destroy),
        decoder_create: symbol!("opus_decoder_create", DecoderCreate),
        decoder_ctl: symbol!("opus_decoder_ctl", DecoderCtl),
        decode: symbol!("opus_decode", Decode),
        decoder_destroy: symbol!("opus_decoder_destroy", Destroy),
        packet_get_nb_frames: symbol!("opus_packet_get_nb_frames", PacketGetNbFrames),
        packet_get_nb_channels: symbol!("opus_packet_get_nb_channels", PacketGetNbChannels),
        packet_get_samples_per_frame: symbol!(
            "opus_packet_get_samples_per_frame",
            PacketGetSamplesPerFrame
        ),
    })
}

fn with_lib<T>(f: impl FnOnce(&OpusLib) -> T) -> Option<T> {
    let guard = opus_lock().lock().ok()?;
    guard.as_ref().map(f)
}

fn opus_error(py: Python<'_>, code: i32) -> PyErr {
    let message = with_lib(|lib| unsafe {
        let ptr = (lib.strerror)(code as c_int);
        if ptr.is_null() {
            format!("libopus error {code}")
        } else {
            CStr::from_ptr(ptr).to_string_lossy().into_owned()
        }
    })
    .unwrap_or_else(|| format!("libopus error {code}"));
    let result = py
        .import("rum.opus")
        .and_then(|module| module.getattr("OpusError"))
        .and_then(|cls| cls.call1((code, message.clone())));
    match result {
        Ok(exc) => PyErr::from_value(exc),
        Err(_) => PyRuntimeError::new_err(message),
    }
}

fn opus_not_loaded(py: Python<'_>) -> PyErr {
    let result = py
        .import("rum.opus")
        .and_then(|module| module.getattr("OpusNotLoaded"))
        .and_then(|cls| cls.call0());
    match result {
        Ok(exc) => PyErr::from_value(exc),
        Err(_) => PyRuntimeError::new_err("libopus is not loaded"),
    }
}

fn ensure_loaded(py: Python<'_>) -> PyResult<()> {
    if with_lib(|_| ()).is_some() {
        return Ok(());
    }
    if load_default_inner() {
        return Ok(());
    }
    Err(opus_not_loaded(py))
}

fn load_default_inner() -> bool {
    let candidates: &[&str] = if cfg!(target_os = "windows") {
        &["opus.dll", "libopus-0.dll", "libopus.dll"]
    } else if cfg!(target_os = "macos") {
        &[
            "libopus.dylib",
            "libopus.0.dylib",
            "/opt/homebrew/lib/libopus.dylib",
            "/usr/local/lib/libopus.dylib",
        ]
    } else {
        &[
            "libopus.so.0",
            "libopus.so",
            "/usr/lib/libopus.so.0",
            "/usr/lib/x86_64-linux-gnu/libopus.so.0",
            "/usr/local/lib/libopus.so",
        ]
    };
    for name in candidates {
        if let Ok(lib) = load_library(name) {
            if let Ok(mut guard) = opus_lock().lock() {
                *guard = Some(lib);
                return true;
            }
        }
    }
    false
}

#[pyfunction]
pub(crate) fn load_opus(name: &str) -> PyResult<()> {
    match load_library(name) {
        Ok(lib) => {
            if let Ok(mut guard) = opus_lock().lock() {
                *guard = Some(lib);
            }
            Ok(())
        }
        Err(message) => Err(PyOSError::new_err(message)),
    }
}

#[pyfunction]
pub(crate) fn load_default() -> bool {
    if with_lib(|_| ()).is_some() {
        return true;
    }
    load_default_inner()
}

#[pyfunction]
pub(crate) fn is_loaded() -> bool {
    with_lib(|_| ()).is_some()
}

#[pyfunction]
pub(crate) fn get_opus_version(py: Python<'_>) -> PyResult<String> {
    ensure_loaded(py)?;
    with_lib(|lib| unsafe {
        let ptr = (lib.get_version)();
        if ptr.is_null() {
            String::new()
        } else {
            CStr::from_ptr(ptr).to_string_lossy().into_owned()
        }
    })
    .ok_or_else(|| opus_not_loaded(py))
}

#[pyfunction]
pub(crate) fn opus_strerror(code: i32) -> String {
    with_lib(|lib| unsafe {
        let ptr = (lib.strerror)(code as c_int);
        if ptr.is_null() {
            format!("libopus error {code}")
        } else {
            CStr::from_ptr(ptr).to_string_lossy().into_owned()
        }
    })
    .unwrap_or_else(|| format!("libopus error {code}"))
}

#[pyfunction]
pub(crate) fn packet_get_nb_frames(data: &Bound<'_, PyAny>) -> PyResult<i32> {
    let bytes = data.extract::<Vec<u8>>()?;
    with_lib(|lib| unsafe { (lib.packet_get_nb_frames)(bytes.as_ptr(), bytes.len() as c_int) })
        .ok_or_else(|| PyRuntimeError::new_err("libopus is not loaded"))
}

#[pyfunction]
pub(crate) fn packet_get_nb_channels(data: &Bound<'_, PyAny>) -> PyResult<i32> {
    let bytes = data.extract::<Vec<u8>>()?;
    with_lib(|lib| unsafe { (lib.packet_get_nb_channels)(bytes.as_ptr()) })
        .ok_or_else(|| PyRuntimeError::new_err("libopus is not loaded"))
}

#[pyfunction]
pub(crate) fn packet_get_samples_per_frame(
    data: &Bound<'_, PyAny>,
    fs: i32,
) -> PyResult<i32> {
    let bytes = data.extract::<Vec<u8>>()?;
    with_lib(|lib| unsafe {
        (lib.packet_get_samples_per_frame)(bytes.as_ptr(), fs as c_int)
    })
    .ok_or_else(|| PyRuntimeError::new_err("libopus is not loaded"))
}

#[pyclass(module = "rum._native", name = "OpusEncoder", subclass)]
pub struct OpusEncoder {
    state: usize,
    application: i32,
}

impl Drop for OpusEncoder {
    fn drop(&mut self) {
        if self.state != 0 {
            with_lib(|lib| unsafe { (lib.encoder_destroy)(self.state as *mut c_void) });
            self.state = 0;
        }
    }
}

#[pymethods]
impl OpusEncoder {
    #[new]
    fn new(py: Python<'_>, application: i32) -> PyResult<Self> {
        ensure_loaded(py)?;
        let mut error: c_int = 0;
        let state = with_lib(|lib| unsafe {
            (lib.encoder_create)(SAMPLING_RATE, CHANNELS, application as c_int, &mut error)
        })
        .ok_or_else(|| opus_not_loaded(py))?;
        if state.is_null() || error != 0 {
            return Err(opus_error(py, error));
        }
        Ok(OpusEncoder {
            state: state as usize,
            application,
        })
    }

    #[getter]
    fn application(&self) -> i32 {
        self.application
    }

    fn ctl(&self, py: Python<'_>, request: i32, value: i32) -> PyResult<i32> {
        let result = with_lib(|lib| unsafe {
            (lib.encoder_ctl)(self.state as *mut c_void, request as c_int, value as c_int)
        })
        .ok_or_else(|| opus_not_loaded(py))?;
        if result < 0 {
            return Err(opus_error(py, result));
        }
        Ok(result)
    }

    #[pyo3(signature = (pcm, frame_size=None))]
    fn encode<'py>(
        &self,
        py: Python<'py>,
        pcm: &Bound<'py, PyAny>,
        frame_size: Option<i32>,
    ) -> PyResult<Bound<'py, PyBytes>> {
        let bytes = pcm.extract::<Vec<u8>>()?;
        let frame_size = frame_size.unwrap_or(FRAME_SIZE);
        let needed = frame_size as usize * CHANNELS as usize * 2;
        if bytes.len() < needed {
            return Err(pyo3::exceptions::PyValueError::new_err(
                "PCM data is shorter than one frame",
            ));
        }
        let max_data_bytes = bytes.len() as c_int;
        let mut out = vec![0u8; bytes.len()];
        let result = with_lib(|lib| unsafe {
            (lib.encode)(
                self.state as *mut c_void,
                bytes.as_ptr() as *const i16,
                frame_size as c_int,
                out.as_mut_ptr(),
                max_data_bytes,
            )
        })
        .ok_or_else(|| opus_not_loaded(py))?;
        if result < 0 {
            return Err(opus_error(py, result));
        }
        out.truncate(result as usize);
        Ok(PyBytes::new(py, &out))
    }
}

#[pyclass(module = "rum._native", name = "OpusDecoder", subclass)]
pub struct OpusDecoder {
    state: usize,
}

impl Drop for OpusDecoder {
    fn drop(&mut self) {
        if self.state != 0 {
            with_lib(|lib| unsafe { (lib.decoder_destroy)(self.state as *mut c_void) });
            self.state = 0;
        }
    }
}

#[pymethods]
impl OpusDecoder {
    #[new]
    fn new(py: Python<'_>) -> PyResult<Self> {
        ensure_loaded(py)?;
        let mut error: c_int = 0;
        let state = with_lib(|lib| unsafe {
            (lib.decoder_create)(SAMPLING_RATE, CHANNELS, &mut error)
        })
        .ok_or_else(|| opus_not_loaded(py))?;
        if state.is_null() || error != 0 {
            return Err(opus_error(py, error));
        }
        Ok(OpusDecoder { state: state as usize })
    }

    fn ctl(&self, py: Python<'_>, request: i32, value: i32) -> PyResult<i32> {
        let result = with_lib(|lib| unsafe {
            (lib.decoder_ctl)(self.state as *mut c_void, request as c_int, value as c_int)
        })
        .ok_or_else(|| opus_not_loaded(py))?;
        if result < 0 {
            return Err(opus_error(py, result));
        }
        Ok(result)
    }

    fn get_last_packet_duration(&self, py: Python<'_>) -> PyResult<i32> {
        let mut value: c_int = 0;
        let result = with_lib(|lib| unsafe {
            (lib.decoder_ctl)(
                self.state as *mut c_void,
                CTL_LAST_PACKET_DURATION,
                &mut value as *mut c_int,
            )
        })
        .ok_or_else(|| opus_not_loaded(py))?;
        if result < 0 {
            return Err(opus_error(py, result));
        }
        Ok(value)
    }

    #[pyo3(signature = (data, fec=true))]
    fn decode<'py>(
        &self,
        py: Python<'py>,
        data: Option<&Bound<'py, PyAny>>,
        fec: bool,
    ) -> PyResult<Bound<'py, PyBytes>> {
        if data.is_none() && fec {
            let result = py
                .import("rum.opus")
                .and_then(|module| module.getattr("OpusError"))
                .and_then(|cls| {
                    cls.call1((0, "Invalid arguments: FEC cannot be used with null data"))
                });
            return match result {
                Ok(exc) => Err(PyErr::from_value(exc)),
                Err(err) => Err(err),
            };
        }
        let bytes = match data {
            Some(data) => Some(data.extract::<Vec<u8>>()?),
            None => None,
        };
        let frame_size = match &bytes {
            Some(bytes) => {
                let frames = with_lib(|lib| unsafe {
                    (lib.packet_get_nb_frames)(bytes.as_ptr(), bytes.len() as c_int)
                })
                .ok_or_else(|| opus_not_loaded(py))?;
                let samples = with_lib(|lib| unsafe {
                    (lib.packet_get_samples_per_frame)(bytes.as_ptr(), SAMPLING_RATE)
                })
                .ok_or_else(|| opus_not_loaded(py))?;
                frames * samples
            }
            None => {
                let mut value: c_int = 0;
                let _ = with_lib(|lib| unsafe {
                    (lib.decoder_ctl)(
                        self.state as *mut c_void,
                        CTL_LAST_PACKET_DURATION,
                        &mut value as *mut c_int,
                    )
                });
                if value > 0 { value } else { SAMPLES_PER_FRAME }
            }
        };
        let mut pcm = vec![0i16; frame_size as usize * CHANNELS as usize];
        let (ptr, len) = match &bytes {
            Some(bytes) => (bytes.as_ptr(), bytes.len() as c_int),
            None => (std::ptr::null(), 0),
        };
        let result = with_lib(|lib| unsafe {
            (lib.decode)(
                self.state as *mut c_void,
                ptr,
                len,
                pcm.as_mut_ptr(),
                frame_size as c_int,
                if fec { 1 } else { 0 },
            )
        })
        .ok_or_else(|| opus_not_loaded(py))?;
        if result < 0 {
            return Err(opus_error(py, result));
        }
        let samples = result as usize * CHANNELS as usize;
        let mut out = Vec::with_capacity(samples * 2);
        for sample in &pcm[..samples.min(pcm.len())] {
            out.extend_from_slice(&sample.to_ne_bytes());
        }
        Ok(PyBytes::new(py, &out))
    }
}

