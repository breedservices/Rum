"""
The MIT License (MIT)

Copyright (c) 2015-2021 Rapptz
Copyright (c) 2021-2026 Pycord Development
Copyright (c) 2026-present The rum team

Permission is hereby granted, free of charge, to any person obtaining a
copy of this software and associated documentation files (the "Software"),
to deal in the Software without restriction, including without limitation
the rights to use, copy, modify, merge, publish, distribute, sublicense,
and/or sell copies of the Software, and to permit persons to whom the
Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS
OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER
DEALINGS IN THE SOFTWARE.
"""

from types import SimpleNamespace

import discord

ns = SimpleNamespace


def test_get_single_attr_match():
    items = [ns(name="foo"), ns(name="bar"), ns(name="baz")]
    result = discord.utils.get(items, name="bar")
    assert result is not None
    assert result.name == "bar"


def test_get_returns_first_match():
    items = [ns(name="foo", value=1), ns(name="foo", value=2)]
    result = discord.utils.get(items, name="foo")
    assert result is not None
    assert result.value == 1


def test_get_no_match_returns_none():
    items = [ns(name="foo"), ns(name="bar")]
    assert discord.utils.get(items, name="baz") is None


def test_get_empty_iterable_returns_none():
    assert discord.utils.get([], name="foo") is None


def test_get_multiple_attrs():
    items = [ns(name="foo", value=1), ns(name="foo", value=2), ns(name="bar", value=1)]
    result = discord.utils.get(items, name="foo", value=2)
    assert result is not None
    assert result.value == 2


def test_get_multiple_attrs_no_match_returns_none():
    items = [ns(name="foo", value=1), ns(name="bar", value=2)]
    assert discord.utils.get(items, name="foo", value=2) is None


def test_get_nested_attr():
    items = [
        ns(inner=ns(name="foo")),
        ns(inner=ns(name="bar")),
    ]
    result = discord.utils.get(items, inner__name="bar")
    assert result is not None
    assert result.inner.name == "bar"


def test_get_match_at_end():
    items = [ns(name="foo"), ns(name="bar"), ns(name="baz")]
    result = discord.utils.get(items, name="baz")
    assert result is not None
    assert result.name == "baz"


def test_remove_markdown_preserves_links_by_default():
    text = "**bold** __underline__ [link](url) https://x.y/a_b_c"
    assert discord.utils.remove_markdown(text) == (
        "bold underline [link](url) https://x.y/a_b_c"
    )
    assert discord.utils.remove_markdown(text, ignore_links=False) == (
        "bold underline [link](url) https://x.y/abc"
    )


def test_escape_markdown_variants():
    text = "**bold** [link](url) https://x.y/a_b"
    assert discord.utils.escape_markdown(text) == (
        "\\*\\*bold\\*\\* \\[link](url) https://x.y/a_b"
    )
    assert discord.utils.escape_markdown(text, as_needed=True) == (
        "\\*\\*bold** \\[link](url) https://x.y/a_b"
    )


def test_markdown_blockquotes():
    text = "> quote\n>>> block\n>not quote"
    assert discord.utils.remove_markdown(text) == "quote\nblock\n>not quote"
    assert discord.utils.escape_markdown(text) == (
        "\\> quote\n\\>>> block\n>not quote"
    )
