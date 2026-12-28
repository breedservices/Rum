"""Build hook for the optional native (Rust) cache extension.

The extension is optional: when a Rust toolchain is not available, the pure
Python cache in ``rum/cache.py`` is used instead.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path
from typing import Any

try:
    from hatchling.builders.hooks.plugin.interface import BuildHookInterface
except ImportError:  # pragma: no cover - only when run outside a build backend
    BuildHookInterface = object  # type: ignore[assignment,misc]

ROOT = Path(__file__).resolve().parent
CRATE_DIR = ROOT / "rum"
LIB_NAME = "rum_native"
EXT_NAME = "_native.pyd" if os.name == "nt" else "_native.abi3.so"


def _artifact(profile: str) -> Path:
    if os.name == "nt":
        name = f"{LIB_NAME}.dll"
    elif sys.platform == "darwin":
        name = f"lib{LIB_NAME}.dylib"
    else:
        name = f"lib{LIB_NAME}.so"
    return CRATE_DIR / "target" / profile / name


def _cargo_env() -> dict[str, str]:
    """Uses sccache and a fast linker when they are installed."""
    env = os.environ.copy()
    if "RUSTC_WRAPPER" not in env:
        sccache = shutil.which("sccache")
        if sccache:
            env["RUSTC_WRAPPER"] = sccache
    if sys.platform.startswith("linux"):
        flags = env.get("RUSTFLAGS", "")
        if "-fuse-ld=" not in flags and "-C linker" not in flags:
            for linker in ("mold", "lld"):
                if shutil.which(linker):
                    flag = f"-C link-arg=-fuse-ld={linker}"
                    env["RUSTFLAGS"] = f"{flags} {flag}".strip()
                    break
    return env


def build_native(*, release: bool = True) -> Path | None:
    """Builds the native cache next to ``cache.py``.

    Returns the path of the compiled extension, or ``None`` when cargo is
    not installed, the build fails, or ``RUM_SKIP_NATIVE`` is set. Set
    ``RUM_NATIVE_REQUIRED`` to make a failed build an error instead.
    """
    if os.environ.get("RUM_SKIP_NATIVE"):
        return None
    cargo = os.environ.get("CARGO", "cargo")
    profile = "release" if release else "debug"
    command = [cargo, "build", "--manifest-path", str(CRATE_DIR / "Cargo.toml")]
    if release:
        command.append("--release")
    try:
        result = subprocess.run(command, check=False, env=_cargo_env())
    except FileNotFoundError:
        print("rum: cargo was not found; skipping the native cache", file=sys.stderr)
        return None
    if result.returncode != 0:
        message = f"cargo build failed with exit code {result.returncode}"
        if os.environ.get("RUM_NATIVE_REQUIRED"):
            raise RuntimeError(message)
        print(f"rum: {message}; skipping the native cache", file=sys.stderr)
        return None
    source = _artifact(profile)
    destination = ROOT / "rum" / EXT_NAME
    shutil.copy2(source, destination)
    return destination


class BuildHook(BuildHookInterface):  # type: ignore[misc]
    """Compiles the Rust cache and adds it to the wheel when cargo is available."""

    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        if self.target_name == "sdist":  # type: ignore[attr-defined]
            return
        editable = version == "editable"
        extension = build_native(release=not editable)
        if extension is None or editable:
            return
        build_data["force_include"][str(extension)] = f"rum/{EXT_NAME}"
        # The wheel holds a native extension, so it is not pure Python.
        # The extension uses the stable ABI (abi3) for Python 3.11 and newer.
        platform_tag = sysconfig.get_platform().replace("-", "_").replace(".", "_")
        build_data["pure_python"] = False
        build_data["tag"] = f"cp311-abi3-{platform_tag}"
