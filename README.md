<!-- readme-metadata
description: rum - a Discord API wrapper for Python, forked from Pycord
keywords: discord, discord-bot, python, async, pycord, rum, bot, api-wrapper
homepage: https://github.com/breedservices/Rum
-->

# rum

This is the **rum** Discord library — a fork of [Pycord](https://github.com/Pycord-Development/pycord).

rum is an async Python API wrapper for the Discord API, based on Pycord. It keeps the familiar API style while evolving independently.

## Documentation

The documentation is live at **https://breed.mintlify.app** and also lives in
[`docs/`](./docs). It is configured for [Mintlify](./docs/docs.json)
(`docs/docs.json`), which hosts an MCP server for AI tools at
`https://breed.mintlify.app/mcp`. Run the site locally with `npx mint dev` from
`docs/`.

- [Guides](./docs/index.mdx) — installing, quickstart, intents, cogs, FAQ and the
  `ext` command framework
- [API reference](./docs/api/index.mdx) — one page per module, generated from the
  docstrings
- [`examples/`](./examples) — runnable bots, including cache providers and cache rules

The API reference is generated. After changing a docstring, regenerate it:

```sh
uv run --with pypandoc-binary python docs/generate_reference.py
```

[Pycord's documentation](https://docs.pycord.dev) is still useful for concepts that
carry over unchanged.

## Installation

rum is not published on PyPI. Install it directly from the repository URL:

```sh
# pip
pip install git+https://github.com/breedservices/Rum.git

# or with extras
pip install "rum[voice] @ git+https://github.com/breedservices/Rum.git"
pip install "rum[music] @ git+https://github.com/breedservices/Rum.git"
```

Python 3.11+ is required.

## Quick Example

```py
import rum

intents = rum.Intents.default()

bot = rum.Bot(intents=intents)

@bot.event
async def on_ready():
    print(f"Logged in as {bot.user}")

bot.run("TOKEN")
```

rum is the actual library. If you prefer compatibility-style imports, `import discord`
also works and resolves to the very same modules.

## Caching

Anything rum keeps in RAM can be swapped out through a **cache provider**. Pass one
to the client and it is used for every cache the library creates:

```py
import rum

bot = rum.Bot(cache_provider=MyProvider())
```

See the examples for working implementations:

- [`examples/custom_cache_msgspec.py`](./examples/custom_cache_msgspec.py) — an
  instrumented in-memory cache that encodes cache events with `msgspec`
- [`examples/custom_cache_json_file.py`](./examples/custom_cache_json_file.py) — a
  pure disk cache that stores every entry in its own JSON file
- [`examples/ram_usage.py`](./examples/ram_usage.py) — a bot that keeps its caches
  in a SQLite database and reports how much memory it is using
- [`examples/cache_rules.py`](./examples/cache_rules.py) — per-kind cache rules, so
  one guild's members can be cached while presences are not, with TTLs and size caps

## Benchmarks

![Animated comparison of Discord Python libraries](./docs/assets/library-benchmark.svg)

The chart comes from `benchmark/benchmark.py`: an offline harness that feeds synthetic
gateway payloads into each library's own connection state and points its real HTTP client
at a local mock API. All six libraries run with every intent and member-cache flag
enabled and with stock caches.

To regenerate the data and the chart:

```sh
uv run python benchmark/benchmark.py --repeat 3 --out benchmark/results.json
uv run python benchmark/render_svg.py
```

The workload, per-library notes and caveats are documented at the top of
`benchmark/benchmark.py`.

## Music (Lavalink / NodeLink)

`rum.ext.music` provides a low-RAM client for **Lavalink v4** and **NodeLink v3**
over rum's transport (no `aiohttp`). Choose the server protocol at node creation
with `server_type="lavalink"` or `server_type="nodelink"`.

```py
from rum.ext.music import NodePool, ServerType

await NodePool.create_node(
    bot=bot,
    host="localhost",
    port=2333,
    password="youshallnotpass",
    server_type=ServerType.LAVALINK,  # or ServerType.NODELINK
)
```

Examples:

- [`examples/music_lavalink.py`](./examples/music_lavalink.py) — Lavalink v4
- [`examples/music_nodelink.py`](./examples/music_nodelink.py) — NodeLink v3

All examples read the bot token from the `BOT_TOKEN` environment variable, or
from the `.env` file in the repository root:

```sh
export BOT_TOKEN=your-token          # or put it in .env
uv run examples/basic_bot.py
```

## Logging

rum uses the standard [`logging`](https://docs.python.org/3/library/logging.html)
module. The library loggers are named `rum` and its submodules, e.g. `rum.client`,
`rum.gateway` and `rum.http`.

The quickest way to see what the library is doing:

```py
import logging

import rum

rum.utils.setup_logging(level=logging.DEBUG)
```

Or configure it yourself:

```py
import logging

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
```

## Development

This project uses [uv](https://docs.astral.sh/uv/) for dependency management and builds.

```sh
# Create the environment and install the dev/test dependencies
uv sync --group dev --group test --extra voice

# Run the tests
uv run pytest

# Run the tests with the pure-Python cache fallback
uv run pytest --pure-cache

# Build the sdist and wheel
uv build

# Build the optional Rust cache extension into rum/_native.*.so
uv run python scripts/build_native.py
```

The Rust extension is optional. When it is built, bounded or ruled caches use
`LRUCache` or `RuledCache`; unbounded caches use `NativeDict`, which behaves like
a `dict` with inline integer keys and much lower memory use. The message cache
uses `MessageCache`, and the audio pipeline uses native PCM volume, Ogg, RTP,
and libopus helpers. Without the extension, the pure Python implementations are
used.
`uv build` and editable installs compile it when `cargo` is installed, and `rum`
falls back to the pure Python caches when it is missing or the build fails. The
crate lives in `rum/` (`rum/Cargo.toml`, `rum/src/lib.rs`). When `sccache` and
`mold` or `lld` are installed, the build uses them automatically. Set
`RUM_SKIP_NATIVE=1` to skip the build, or `RUM_NATIVE_REQUIRED=1` to make a failed
build an error. Set `RUM_PURE=1` (or pass `--pure-cache` to pytest) to force the
pure Python caches at runtime.

Extras are selected with `--extra`, e.g. `uv sync --extra voice`.

If you prefer pip, quote extras in `zsh` to avoid glob expansion, for example:

```sh
uv pip install -e ".[voice]"
```

The project metadata (summary and keywords) is derived from this file's
`readme-metadata` block by `scripts/readme_metadata.py`, so the README stays the
single source of truth. A CI job verifies the built package matches it.

## License

rum is licensed under the MIT License. See [`LICENSE`](./LICENSE) for the full text.

rum is a fork of [Pycord](https://github.com/Pycord-Development/pycord), which is
in turn a fork of [discord.py](https://github.com/Rapptz/discord.py). Code
inherited from those projects keeps its original copyright notice, and every
source file in this repository carries the notices of the authors it is derived
from.

Contributions are accepted under the same terms, see
[`CONTRIBUTING.md`](./CONTRIBUTING.md).

