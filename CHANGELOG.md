# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/), and
this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html) when
possible (see our [Version Guarantees](docs/version_guarantees.mdx) for more info).

## [Unreleased]

These changes are available on the `master` branch, but have not yet been released.

### Added

### Changed

### Fixed

## [0.5.3] - 2027-01-01

### Added

- Added `Client(platform=...)` and `ClientPlatform` to identify gateway sessions as `desktop`, `mobile`, or `vr`, along with the `Client.platform` property and local member platform status updates. Discord classifies the session from the IDENTIFY properties, which is undocumented and may change.

## [0.5.2] - 2027-01-01

### Added

- Added AVIF support to `Asset` via `with_format`, `replace`, and `with_static_format`, preserving existing query parameters and adding `animated=true` for animated AVIF assets.

### Changed

- Permission overwrites, guild/channel permission resolution, and member guild permissions now use the native Rust extension when available, keeping the pure-Python fallback unchanged.
- Native zstd stream decompression now creates decoders lazily and writes directly into the output buffer.

## [0.5.1] - 2027-01-01

### Added

- Added Python 3.15 support, including updated packaging metadata, lockfile wheels, and CI test coverage.
- Added optional ETF gateway encoding via `Client(gateway_encoding="etf")`, backed by the native Rust extension, and moved gateway zstd stream decompression to Rust with the existing pure-Python fallback.

## [0.4.0] - 2026-12-29

### Added

- Added Components V2 support for `Collapsible` (type `24`), `OverflowMenu` (type `25`), and `MenuActionItem` (type `26`), including `CollapsibleItem` and `OverflowMenuGroup` payload types, `MenuActionItemStyle`, and the matching `rum.ui` wrappers. Overflow Menus can be used in `ActionRow`s alongside Buttons or as a `Section` accessory, and Collapsibles can be used at the top level or inside a `Container`.
- Added the `ColorPicker` modal component (type `28`), `rum.ui.ColorPicker`, and `Label.set_color_picker`.
- Added `Thumbnail.size` and `ThumbnailSize` (`large_responsive`, `large`, `medium_responsive`, `medium`, `small`) for controlling how Thumbnails display.

### Fixed

- Fixed timed-out `View` objects remaining in `ViewStore` and `Paginator` pages leaking reopened file descriptors.
- Fixed async and sync webhook `send()` and `edit_message()` not closing uploaded `File` objects.
- Fixed failed music `NodePool.add_node()` and `Player.connect()` calls retaining nodes, sessions, and players.
- Fixed guild removal leaving pending chunk/channel-info requests and AutoSharded READY retaining stale guilds and messages.
- Fixed voice state waits and autocomplete timeouts leaving pending tasks behind.
- Fixed WebSocket handshake failures and gateway reconnects leaving old sockets open.
- Fixed voice receive retaining unbounded decoders for unknown SSRCs.
- Fixed guild rehydration retaining stale channels, threads, members, voice states, sounds, emojis, and stickers.

## [0.3.0] - 2026-12-28

### Added

- Added an optional native Rust extension (`rum._native`) with `LRUCache`, `RuledCache`, `NativeDict`, and `MessageCache` for the caches, plus native helpers for PCM volume scaling, Ogg page/packet parsing, RTP header parsing, `trim_fields`, and libopus encode/decode. Bounded or ruled caches use `LRUCache` or `RuledCache`, while unbounded caches use `NativeDict`, which behaves like a `dict` with inline integer keys and much lower memory use (`NativeMap` remains as an alias for `dict`). The extension is built automatically when `cargo` is available; without it the pure Python implementations are used. The crate lives in `rum/` (`rum/Cargo.toml`, `rum/src/*.rs`), uses Rust 2024, and the build uses `sccache` and `mold`/`lld` when they are installed.
- Added `PrimaryEntryPointCommand`, a type-4 `PRIMARY_ENTRY_POINT` Activity command, with `primary_entry_point_command` and `Bot.primary_entry_point_command`. It can request `handler` `APP_HANDLER` (`1`, respond with `InteractionResponse.launch_activity`) or `DISCORD_LAUNCH_ACTIVITY` (`2`).

### Changed

- `ConnectionState.store_user` now looks up cached users with `get` instead of catching `KeyError` on every new user.
- `LRUCache` and `RuledCache` now share an integer index table with tombstone deletes and an integer-key fast path, skip the clock when there is no TTL, and insert new integer keys with a single probe. `RuledCache` TTL stamps use an integer-key map.

### Fixed

- `LRUCache` and `RuledCache` now support `copy.copy`, `copy.deepcopy`, and `pickle` with the native extension, matching the pure Python fallback.
- Cached `Message` objects no longer keep the full raw gateway payload (`_raw_data`), which was unused and could hold a large part of the message cache memory.
- Fixed pooled HTTP connections being reused after a cancelled or timed-out response, which poisoned the connection and made every later request fail with `h11 LocalProtocolError: not in a reusable state`.
- Fixed webhook retries sending response headers as request headers, which could cause `conflicting Content-Length headers`.

## [0.2.5] - 2026-12-07

### Added

- Added embedded Activity support: `InteractionResponse.launch_activity` responds with `LAUNCH_ACTIVITY` (type `12`), and `InteractionCallback.activity_instance_id` exposes the launched Activity instance.
- Added `examples/activity_games_command.py`, a `/games` slash command that launches an Activity.

### Fixed

- Fixed a crash when parsing `GUILD_SCHEDULED_EVENT_USER_ADD` / `GUILD_SCHEDULED_EVENT_USER_REMOVE` for events without a subscriber count.
- Fixed `Guild.create_role` and `Role.edit` raising `AttributeError` when stripping gradient colours on guilds without enhanced role colours.
- Fixed music players dropping the port from Discord voice endpoints, which could prevent Lavalink and NodeLink from completing the voice handshake.

## [0.2.4] - 2026-11-27

### Added

- Added an offline benchmark harness (`benchmark/benchmark.py`) that compares stock memory, CPU and HTTP throughput across Rum, Pycord, disnake, discord.py, Nextcord and Shoal using synthetic gateway payloads and a local mock API.
- Added an animated benchmark comparison to the README, generated from `benchmark/results.json` by `benchmark/render_svg.py`.
- The benchmark harness now runs the libraries in parallel by default; `--sequential` restores isolated runs.
- Added an offline sharding bookkeeping benchmark (`benchmark/sharding.py`) that checks guild-to-shard routing and measures cache cost at 8, 16 and 64 shards.
- Added an animated sharding comparison to the README, generated by `benchmark/render_svg.py --shards`.
- Added separate music examples for Lavalink v4 and NodeLink v3
  (`examples/music_lavalink.py`, `examples/music_nodelink.py`).
- Added `docs/ext/music/index.mdx` guide and updated extension/docs layout references.
- Added display name style support: `Member.edit` now accepts `display_name_font`,
  `display_name_effect`, and `display_name_colors` for the bot's own member in a guild,
  and `ClientUser.edit` accepts the same fields for the current user globally.
- Added `DisplayNameFont` and `DisplayNameEffect` enums.
- Added `examples/display_name_styles.py` with default font, effect and colours for testing global and per-guild styles.
- Added a `disabled_events` client option to drop gateway events before parsing, avoiding
  object construction, cache writes, and callbacks for high-volume events. `READY` and
  `RESUMED` cannot be disabled.

### Changed

- Reused the HTTP transport now keeps a bounded pool of connections per host instead of a single one, and enables `TCP_NODELAY` on its sockets. Requests to different routes can run in parallel; per-bucket rate limits still apply.
- Caches without a TTL no longer keep a per-entry timestamp, and a cache rule that applies no limits, TTL or field trimming now uses a plain dict. This lowers memory and CPU use on bots with large caches without changing what is cached or when it expires.

### Fixed

- Fixed `rum.ext.music` track/search loading by passing identifiers as request params (previously over-encoded prefixes/URLs could cause searches and links to return empty).

### Deprecated

### Removed

## [0.2.1] - 2026-11-12

### Fixed

- Fixed webhook sends with Components V2/views (no files) producing an empty request body and Discord 400 `50109 Invalid JSON` by normalizing empty multipart payloads to JSON bodies.

## [0.2.0] - 2026-11-12

### Added

- Added per-kind cache rules (`CacheKind`, `CacheRule`, `RuledCache`,
  `DefaultCacheProvider.cache_for` / `rule_for`) so caches can be enabled, capped,
  given a TTL, or trimmed to selected fields per kind.
- Added `examples/cache_rules.py` demonstrating cache rules.
- Added support for `session_start_limit.max_concurrency`: `AutoShardedClient`
  identifies shards in batches of the allowed size, waiting five seconds between
  batches, and `HTTPClient.get_bot_gateway` now returns the concurrency limit.
- Added a generated API reference under `docs/api/` (one page per module) and
  `docs/generate_reference.py` to regenerate it from docstrings.
- Added a sharding section to the quickstart guide.
- Added `rum.ext.music`, a Lavalink v4 and NodeLink v3 client (node pool,
  `VoiceProtocol` player, track loading, queue, filters, events, and REST helpers).
  Select the server with `server_type="lavalink"` or `server_type="nodelink"` when
  creating a node. It uses rum's built-in HTTP/WebSocket transport (no `aiohttp`
  dependency), does not depend on the `voice` extra, and supports custom queue
  providers (e.g. disk/database-backed) instead of the default in-memory queue.

### Changed

- Replaced the Sphinx documentation with MDX pages that render directly on GitHub
  (`docs/*.mdx`, `docs/ext/**`); the guides and extension docs are now plain
  Markdown/MDX with links to the generated API reference and `CHANGELOG.md`.
- Switched the packaging backend from setuptools to Hatchling, with dependencies and
  extras declared in `pyproject.toml`.
- Made `msgspec` a required dependency (used for JSON encoding/decoding across the
  library) and removed the `[speed]` extra.
- Replaced the `zstandard` dependency (Python < 3.14) with `backports.zstd` and
  unified gateway zstd decompression on the stdlib-compatible API.
- Cleaned up the examples: fixed lint issues, renamed the duplicate
  `pagetest_target` prefix command to `pagetest_target_prefix`, and made the
  background/async examples read the bot token from `BOT_TOKEN`.

### Removed

- Removed the Sphinx build and its infrastructure (`docs/conf.py`,
  `docs/extensions/`, templates/static assets, `docs/build/`, `docs/locales/`,
  `docs/Makefile`, `make.bat`, and the `.rst` sources).
- Removed Read the Docs and Crowdin configuration and workflows
  (`.readthedocs.yml`, `crowdin.yml`, docs-check/localization/export workflows, and
  the related release scripts).
- Removed the `docs` optional-dependency/requirements set and the setuptools
  packaging files (`setup.py`, `MANIFEST.in`, `requirements/*.txt`) replaced by the
  Hatchling configuration.

[unreleased]: https://github.com/breedservices/Rum/compare/v0.5.3...HEAD
[0.5.3]: https://github.com/breedservices/Rum/releases/tag/v0.5.3
[0.5.2]: https://github.com/breedservices/Rum/releases/tag/v0.5.2
[0.5.1]: https://github.com/breedservices/Rum/releases/tag/v0.5.1
[0.4.0]: https://github.com/breedservices/Rum/releases/tag/v0.4.0
[0.3.0]: https://github.com/breedservices/Rum/releases/tag/v0.3.0
[0.2.5]: https://github.com/breedservices/Rum/releases/tag/v0.2.5
[0.2.4]: https://github.com/breedservices/Rum/releases/tag/v0.2.4
[0.2.1]: https://github.com/breedservices/Rum/releases/tag/v0.2.1
[0.2.0]: https://github.com/breedservices/Rum/releases/tag/v0.2.0
