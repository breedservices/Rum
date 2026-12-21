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

Tests for the optional native cache build helper.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

import hatch_build


def test_build_native_can_be_skipped(monkeypatch):
    monkeypatch.setenv("RUM_SKIP_NATIVE", "1")
    assert hatch_build.build_native() is None


def test_build_native_without_cargo(monkeypatch, tmp_path):
    monkeypatch.delenv("RUM_SKIP_NATIVE", raising=False)
    monkeypatch.setenv("CARGO", str(tmp_path / "missing-cargo"))
    assert hatch_build.build_native() is None


def test_build_native_falls_back_on_cargo_error(monkeypatch):
    monkeypatch.delenv("RUM_SKIP_NATIVE", raising=False)
    monkeypatch.delenv("RUM_NATIVE_REQUIRED", raising=False)
    # Running Python with cargo's arguments exits with an error.
    monkeypatch.setenv("CARGO", sys.executable)
    assert hatch_build.build_native() is None


def test_build_native_can_require_cargo(monkeypatch):
    monkeypatch.delenv("RUM_SKIP_NATIVE", raising=False)
    monkeypatch.setenv("RUM_NATIVE_REQUIRED", "1")
    monkeypatch.setenv("CARGO", sys.executable)
    with pytest.raises(RuntimeError):
        hatch_build.build_native()


def test_pure_cache_env_forces_fallback():
    script = (
        "import rum.cache as cache; "
        "assert cache._native is None; "
        "assert issubclass(cache.LRUCache, cache._PureLRUCache); "
        "assert issubclass(cache.RuledCache, cache._PureRuledCache)"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parents[1],
        env={**os.environ, "RUM_PURE": "1"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
