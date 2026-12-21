"""Pytest options for the test suite."""

from __future__ import annotations

import os


def pytest_addoption(parser):
    parser.addoption(
        "--pure-cache",
        action="store_true",
        default=False,
        help="use the pure-Python cache fallback instead of the native extension",
    )


def pytest_configure(config):
    if config.getoption("--pure-cache"):
        os.environ["RUM_PURE"] = "1"
