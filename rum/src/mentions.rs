//! Native mention scanning and escaping for message content.

use pyo3::prelude::*;
use pyo3::IntoPyObjectExt;

fn push_id(py: Python<'_>, digits: &str, out: &mut Vec<Py<PyAny>>) -> PyResult<()> {
    if let Ok(value) = digits.parse::<u64>() {
        out.push(value.into_py_any(py)?);
    } else {
        let value = py
            .import("builtins")?
            .getattr("int")?
            .call1((digits,))?
            .unbind();
        out.push(value);
    }
    Ok(())
}

fn scan_ids(
    py: Python<'_>,
    text: &str,
    prefix: &str,
    allow_bang: bool,
) -> PyResult<Vec<Py<PyAny>>> {
    let bytes = text.as_bytes();
    let mut result = Vec::new();
    let mut cursor = 0;
    while let Some(relative) = text[cursor..].find(prefix) {
        let start = cursor + relative;
        let mut pos = start + prefix.len();
        if allow_bang && bytes.get(pos) == Some(&b'!') {
            pos += 1;
        }
        let digits_start = pos;
        while pos < bytes.len() && bytes[pos].is_ascii_digit() {
            pos += 1;
        }
        if pos > digits_start && bytes.get(pos) == Some(&b'>') {
            push_id(py, &text[digits_start..pos], &mut result)?;
            cursor = pos + 1;
        } else {
            cursor = start + prefix.len();
        }
    }
    Ok(result)
}

#[pyfunction]
pub(crate) fn raw_mentions(py: Python<'_>, text: &str) -> PyResult<Vec<Py<PyAny>>> {
    scan_ids(py, text, "<@", true)
}

#[pyfunction]
pub(crate) fn raw_channel_mentions(
    py: Python<'_>,
    text: &str,
) -> PyResult<Vec<Py<PyAny>>> {
    scan_ids(py, text, "<#", false)
}

#[pyfunction]
pub(crate) fn raw_role_mentions(py: Python<'_>, text: &str) -> PyResult<Vec<Py<PyAny>>> {
    scan_ids(py, text, "<@&", false)
}

#[pyfunction]
pub(crate) fn escape_mentions(text: &str) -> String {
    let bytes = text.as_bytes();
    let mut output = String::with_capacity(text.len());
    let mut pos = 0;
    while pos < bytes.len() {
        if bytes[pos] == b'@' {
            let rest = &text[pos + 1..];
            if rest.starts_with("everyone") {
                output.push_str("@\u{200b}everyone");
                pos += 1 + "everyone".len();
                continue;
            }
            if rest.starts_with("here") {
                output.push_str("@\u{200b}here");
                pos += 1 + "here".len();
                continue;
            }
            let mut digits_pos = pos + 1;
            if bytes.get(digits_pos) == Some(&b'!')
                || bytes.get(digits_pos) == Some(&b'&')
            {
                digits_pos += 1;
            }
            let digits_start = digits_pos;
            while digits_pos < bytes.len()
                && bytes[digits_pos].is_ascii_digit()
                && digits_pos - digits_start < 20
            {
                digits_pos += 1;
            }
            if digits_pos - digits_start >= 17 {
                output.push_str("@\u{200b}");
                output.push_str(&text[pos + 1..digits_pos]);
                pos = digits_pos;
                continue;
            }
        }
        let ch = text[pos..].chars().next().unwrap();
        output.push(ch);
        pos += ch.len_utf8();
    }
    output
}
