//! Native markdown escaping and removal matching the Python helpers.

use pyo3::prelude::*;

fn is_delimiter(byte: u8) -> bool {
    matches!(byte, b'_' | b'\\' | b'~' | b'|' | b'*' | b'`')
}

fn is_as_needed_delimiter(byte: u8) -> bool {
    matches!(byte, b'*' | b'`' | b'_' | b'~' | b'|')
}

fn char_at(text: &str, index: usize) -> Option<char> {
    text.get(index..)?.chars().next()
}

fn match_url(text: &str, start: usize) -> Option<usize> {
    let bytes = text.as_bytes();
    if bytes.get(start) == Some(&b'<') {
        let mut pos = start + 1;
        let scheme_start = pos;
        while pos < bytes.len() {
            let ch = char_at(text, pos)?;
            if ch == ':' {
                break;
            }
            if ch == ' ' || ch == '>' {
                return None;
            }
            pos += ch.len_utf8();
        }
        if pos == scheme_start || !text[pos..].starts_with(":/") {
            return None;
        }
        pos += 2;
        let content_start = pos;
        while pos < bytes.len() {
            let ch = char_at(text, pos)?;
            if ch == '>' {
                if pos == content_start {
                    return None;
                }
                return Some(pos + 1);
            }
            if ch == ' ' {
                return None;
            }
            pos += ch.len_utf8();
        }
        return None;
    }

    let prefix = if text[start..].starts_with("https://") {
        "https://"
    } else if text[start..].starts_with("http://") {
        "http://"
    } else if text[start..].starts_with("steam://") {
        "steam://"
    } else {
        return None;
    };
    let pos = start + prefix.len();
    let content_start = pos;
    let mut end = pos;
    while end < bytes.len() {
        let ch = char_at(text, end)?;
        if ch.is_whitespace() || ch == '<' {
            break;
        }
        end += ch.len_utf8();
    }
    while end > content_start {
        let ch = text[content_start..end].chars().next_back()?;
        if matches!(ch, '.' | ',' | ':' | ';' | '"' | '\'' | ']') {
            end -= ch.len_utf8();
        } else {
            break;
        }
    }
    if text[content_start..end].chars().count() >= 2 {
        Some(end)
    } else {
        None
    }
}

fn match_common(text: &str, start: usize, include_links: bool) -> Option<usize> {
    let bytes = text.as_bytes();
    if bytes.get(start) == Some(&b'>')
        && (start == 0 || bytes.get(start - 1) == Some(&b'\n'))
    {
        let mut pos = start + 1;
        if bytes.get(pos) == Some(&b'>') && bytes.get(pos + 1) == Some(&b'>') {
            pos += 2;
        }
        if let Some(ch) = char_at(text, pos) {
            if ch.is_whitespace() {
                return Some(pos + ch.len_utf8());
            }
        }
    }

    if include_links && bytes.get(start) == Some(&b'[') {
        let mut pos = start + 1;
        while pos < bytes.len() {
            match bytes[pos] {
                b'[' => return None,
                b']' => break,
                _ => pos += 1,
            }
        }
        if bytes.get(pos) != Some(&b']') || bytes.get(pos + 1) != Some(&b'(') {
            return None;
        }
        pos += 2;
        let content_start = pos;
        while pos < bytes.len() {
            match bytes[pos] {
                b'(' => return None,
                b')' => {
                    if pos == content_start {
                        return None;
                    }
                    return Some(pos + 1);
                }
                _ => pos += 1,
            }
        }
    }
    None
}

fn has_later_delimiter(text: &str, start: usize, marker: u8) -> bool {
    let bytes = text.as_bytes();
    let mut pos = start;
    while pos < bytes.len() {
        if bytes[pos] == marker {
            if pos == 0 || bytes[pos - 1] != marker {
                return true;
            }
        }
        pos += 1;
    }
    false
}

fn scan(text: &str, ignore_links: bool, escape: bool, as_needed: bool) -> String {
    let mut output = String::with_capacity(text.len());
    let mut pos = 0;
    let bytes = text.as_bytes();
    while pos < bytes.len() {
        if ignore_links {
            if let Some(end) = match_url(text, pos) {
                output.push_str(&text[pos..end]);
                pos = end;
                continue;
            }
        }
        if let Some(end) = match_common(text, pos, escape) {
            if escape {
                output.push('\\');
                output.push_str(&text[pos..end]);
            }
            pos = end;
            continue;
        }
        let ch = char_at(text, pos).unwrap();
        let byte = bytes[pos];
        if as_needed {
            if is_as_needed_delimiter(byte) && has_later_delimiter(text, pos + 1, byte) {
                output.push('\\');
                output.push(ch);
            } else {
                output.push(ch);
            }
        } else if is_delimiter(byte) {
            if escape {
                output.push('\\');
            }
            if escape {
                output.push(ch);
            }
        } else {
            output.push(ch);
        }
        pos += ch.len_utf8();
    }
    output
}

#[pyfunction]
#[pyo3(signature = (text, ignore_links=true))]
pub(crate) fn remove_markdown(text: &str, ignore_links: bool) -> String {
    scan(text, ignore_links, false, false)
}

#[pyfunction]
#[pyo3(signature = (text, as_needed=false, ignore_links=true))]
pub(crate) fn escape_markdown(text: &str, as_needed: bool, ignore_links: bool) -> String {
    if as_needed {
        let mut doubled = String::with_capacity(text.len());
        for ch in text.chars() {
            if ch == '\\' {
                doubled.push('\\');
            }
            doubled.push(ch);
        }
        return scan(&doubled, false, true, true);
    }
    scan(text, ignore_links, true, false)
}
