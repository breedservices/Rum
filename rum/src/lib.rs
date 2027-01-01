//! Native extension for rum.
//!
//! The cache containers keep integer keys inline as Rust `i64` values and
//! store the LRU links, TTL stamps and sizes in Rust memory. The audio
//! helpers cover PCM volume, Ogg parsing, RTP headers, and libopus bindings.

mod etf;
mod key;
mod lru;
mod native_dict;
mod ruled;
mod markdown;
mod mentions;
mod message_cache;
mod ogg;
mod opus;
mod pcm;
mod permissions;
mod rtp;
mod trim;
mod types;
mod util;
mod zstd_stream;

use pyo3::prelude::*;
use pyo3::types::PyDict;

use crate::lru::LRUCache;
use crate::native_dict::NativeDict;
use crate::ruled::RuledCache;

#[pymodule]
fn _native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<LRUCache>()?;
    m.add_class::<NativeDict>()?;
    m.add_class::<RuledCache>()?;
    m.add_class::<message_cache::MessageCache>()?;
    m.add_class::<permissions::PermissionOverwrite>()?;
    m.add_class::<permissions::Overwrite>()?;
    m.add_class::<ogg::OggPage>()?;
    m.add_class::<ogg::OggStream>()?;
    m.add_class::<opus::OpusEncoder>()?;
    m.add_class::<opus::OpusDecoder>()?;
    m.add_class::<zstd_stream::ZstdDecompressor>()?;
    m.add_class::<types::message::NativeMessagePayload>()?;
    m.add_class::<types::member::NativeMemberPayload>()?;
    m.add_function(wrap_pyfunction!(etf::etf_pack, m)?)?;
    m.add_function(wrap_pyfunction!(etf::etf_unpack, m)?)?;
    m.add_function(wrap_pyfunction!(etf::etf_unpack_prefix, m)?)?;
    m.add_function(wrap_pyfunction!(pcm::pcm_volume, m)?)?;
    m.add_function(wrap_pyfunction!(permissions::resolve_permissions, m)?)?;
    m.add_function(wrap_pyfunction!(permissions::resolve_guild_permissions, m)?)?;
    m.add_function(wrap_pyfunction!(trim::trim_fields, m)?)?;
    m.add_function(wrap_pyfunction!(markdown::escape_markdown, m)?)?;
    m.add_function(wrap_pyfunction!(types::message::decode_message_json, m)?)?;
    m.add_function(wrap_pyfunction!(types::message::decode_message_etf, m)?)?;
    m.add_function(wrap_pyfunction!(types::message::etf_unpack_gateway_prefix, m)?)?;
    m.add_function(wrap_pyfunction!(types::member::decode_member_etf, m)?)?;
    m.add_function(wrap_pyfunction!(markdown::remove_markdown, m)?)?;
    m.add_function(wrap_pyfunction!(mentions::raw_mentions, m)?)?;
    m.add_function(wrap_pyfunction!(mentions::raw_channel_mentions, m)?)?;
    m.add_function(wrap_pyfunction!(mentions::raw_role_mentions, m)?)?;
    m.add_function(wrap_pyfunction!(mentions::escape_mentions, m)?)?;
    m.add_function(wrap_pyfunction!(rtp::parse_rtp, m)?)?;
    m.add_function(wrap_pyfunction!(rtp::parse_rtp_raw, m)?)?;
    m.add_function(wrap_pyfunction!(rtp::adjust_rtpsize, m)?)?;
    m.add_function(wrap_pyfunction!(rtp::update_extended_header, m)?)?;
    m.add_function(wrap_pyfunction!(rtp::is_rtcp, m)?)?;
    m.add_function(wrap_pyfunction!(opus::load_opus, m)?)?;
    m.add_function(wrap_pyfunction!(opus::load_default, m)?)?;
    m.add_function(wrap_pyfunction!(opus::is_loaded, m)?)?;
    m.add_function(wrap_pyfunction!(opus::get_opus_version, m)?)?;
    m.add_function(wrap_pyfunction!(opus::opus_strerror, m)?)?;
    m.add_function(wrap_pyfunction!(opus::packet_get_nb_frames, m)?)?;
    m.add_function(wrap_pyfunction!(opus::packet_get_nb_channels, m)?)?;
    m.add_function(wrap_pyfunction!(opus::packet_get_samples_per_frame, m)?)?;
    let py = m.py();
    // NativeMap was slower than dict for the small per-guild maps and is kept
    // as an alias so existing imports keep working.
    m.add("NativeMap", py.get_type::<PyDict>())?;
    let abc = py.import("collections.abc")?;
    let mutable_mapping = abc.getattr("MutableMapping")?;
    mutable_mapping.call_method1("register", (py.get_type::<LRUCache>(),))?;
    mutable_mapping.call_method1("register", (py.get_type::<NativeDict>(),))?;
    mutable_mapping.call_method1("register", (py.get_type::<RuledCache>(),))?;
    Ok(())
}
