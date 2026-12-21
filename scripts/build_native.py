#!/usr/bin/env python3
"""Builds the optional Rust cache extension into ``rum/_native.*.so``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hatch_build import build_native  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dev", action="store_true", help="build the faster debug profile"
    )
    args = parser.parse_args()
    path = build_native(release=not args.dev)
    if path is None:
        print("native cache was not built")
        return 1
    print(f"built {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
