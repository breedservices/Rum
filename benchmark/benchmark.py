"""High-scale, offline comparison of six Discord libraries, using every intent and cache flag.

The workload models a large bot: 20,000 guilds, each with members, roles, channels and
presences, plus a full message cache. Synthetic GUILD_CREATE/MESSAGE_CREATE payloads
are fed into each library's own connection state, and its real HTTP client talks to a
local mock API. No bot token and no Discord traffic are involved.

All libraries run with every gateway intent enabled and every member-cache flag
enabled (``Intents.all()``, ``MemberCacheFlags.all()``). Everything else is stock:
no custom cache providers, no relaxed cache policies. Shoal keeps its stock 100k
user and 1000 message cache limits.

Usage:
    uv run python benchmark/benchmark.py --setup
    uv run python benchmark/benchmark.py
    uv run python benchmark/benchmark.py --guilds 5000 --members-per-guild 10
    uv run python benchmark/benchmark.py --repeat 3

Interpretation:
- ``total`` is resident memory above the interpreter's pre-import baseline;
  ``peak`` is the whole process high-water mark, so it includes the harness.
- All five libraries cap their message cache at 1000 entries by default. User
  counts differ: Shoal caps its user cache at 100k, the others keep what the
  member and message payloads give them.
- HTTP requests all use one route, so libraries with a per-bucket lock issue
  them serially. Shoal and Nextcord have a stock global limiter of 50 req/s.
- A single run is used by default; --repeat N reports the median of N runs.
- Memory sampling reads /proc, so the harness only runs on Linux.
"""

from __future__ import annotations

import argparse
import asyncio
import gc
import importlib
import json
import os
import resource
import socket
import statistics
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
VENV_DIR = HERE / ".venvs"
LIBS = ("rum", "pycord", "disnake", "discordpy", "nextcord", "shoal")
PACKAGES = {
    "rum": ("-e", str(ROOT)),
    "pycord": ("py-cord",),
    "disnake": ("disnake",),
    "discordpy": ("discord.py",),
    "nextcord": ("nextcord",),
    "shoal": ("git+https://github.com/relateful/shoal.git",),
}
ID_STRIDE = 1000
CHANNEL_BASE = 1 << 41
ROLE_BASE = 1 << 42
USER_BASE = 1 << 43
MESSAGE_BASE = 1 << 44


def human(num_bytes: float) -> str:
    value = float(num_bytes)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if abs(value) < 1024 or unit == "GiB":
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GiB"


# -- measurement --------------------------------------------------------


def memory() -> dict[str, int]:
    gc.collect()
    values: dict[str, int] = {}
    with open("/proc/self/status", encoding="utf-8") as fp:
        for line in fp:
            key, _, rest = line.partition(":")
            if key in ("VmRSS", "VmHWM"):
                values[key] = int(rest.split()[0]) * 1024
    return {"rss": values.get("VmRSS", 0), "peak": values.get("VmHWM", 0)}


def cpu_seconds() -> float:
    usage = resource.getrusage(resource.RUSAGE_SELF)
    return usage.ru_utime + usage.ru_stime


# -- synthetic gateway payloads -----------------------------------------


def guild_snowflake(index: int) -> str:
    return str((1 << 40) + index)


def channel_snowflake(guild: int, slot: int) -> str:
    return str(CHANNEL_BASE + guild * ID_STRIDE + slot)


def role_snowflake(guild: int, slot: int) -> str:
    return str(ROLE_BASE + guild * ID_STRIDE + slot)


def user_snowflake(guild: int, slot: int) -> str:
    return str(USER_BASE + guild * ID_STRIDE + slot)


def message_snowflake(index: int) -> str:
    return str(MESSAGE_BASE + index)


def user_payload(guild: int, slot: int) -> dict[str, Any]:
    return {
        "id": user_snowflake(guild, slot),
        "username": f"user{guild}_{slot}",
        "discriminator": "0",
        "global_name": None,
        "avatar": None,
        "bot": False,
        "public_flags": 0,
    }


def role_payload(guild: int, slot: int) -> dict[str, Any]:
    role_id = guild_snowflake(guild) if slot == 0 else role_snowflake(guild, slot)
    return {
        "id": role_id,
        "name": "@everyone" if slot == 0 else f"role-{slot}",
        "permissions": "0",
        "position": slot,
        "color": 0,
        "colors": {
            "primary_color": 0,
            "secondary_color": None,
            "tertiary_color": None,
        },
        "hoist": False,
        "icon": None,
        "unicode_emoji": None,
        "managed": False,
        "mentionable": False,
        "flags": 0,
    }


def channel_payload(guild: int, slot: int) -> dict[str, Any]:
    return {
        "id": channel_snowflake(guild, slot),
        "type": 0,
        "guild_id": guild_snowflake(guild),
        "name": "general" if slot == 0 else f"text-{slot}",
        "position": slot,
        "topic": None,
        "nsfw": False,
        "last_message_id": None,
        "rate_limit_per_user": 0,
        "bitrate": 64000,
        "user_limit": 0,
        "permission_overwrites": [],
    }


def member_payload(guild: int, slot: int, roles: int) -> dict[str, Any]:
    return {
        "user": user_payload(guild, slot),
        "nick": None,
        "roles": [role_snowflake(guild, 1)] if roles > 1 else [],
        "joined_at": "2024-01-01T00:00:00+00:00",
        "deaf": False,
        "mute": False,
        "pending": False,
        "flags": 0,
    }


def presence_payload(guild: int, slot: int) -> dict[str, Any]:
    return {
        "user": {"id": user_snowflake(guild, slot)},
        "status": "online",
        "activities": [],
        "client_status": {},
    }


def guild_payload(
    index: int, members: int, roles: int, channels: int
) -> dict[str, Any]:
    return {
        "id": guild_snowflake(index),
        "name": f"Guild {index}",
        "icon": None,
        "splash": None,
        "discovery_splash": None,
        "banner": None,
        "description": None,
        "features": [],
        "region": "us-east",
        "owner_id": user_snowflake(index, 0),
        "afk_channel_id": None,
        "afk_timeout": 300,
        "system_channel_id": None,
        "system_channel_flags": 0,
        "rules_channel_id": None,
        "public_updates_channel_id": None,
        "vanity_url_code": None,
        "safety_alerts_channel_id": None,
        "verification_level": 0,
        "default_message_notifications": 0,
        "explicit_content_filter": 0,
        "mfa_level": 0,
        "application_id": None,
        "nsfw_level": 0,
        "premium_tier": 0,
        "premium_subscription_count": 0,
        "premium_progress_bar_enabled": False,
        "preferred_locale": "en-US",
        "joined_at": "2024-01-01T00:00:00+00:00",
        "large": False,
        "unavailable": False,
        "roles": [role_payload(index, slot) for slot in range(roles)],
        "emojis": [],
        "members": [member_payload(index, slot, roles) for slot in range(members)],
        "channels": [channel_payload(index, slot) for slot in range(channels)],
        "threads": [],
        "presences": [presence_payload(index, slot) for slot in range(members)],
        "voice_states": [],
        "member_count": members,
    }


def message_payload(index: int, guild: int, members: int) -> dict[str, Any]:
    return {
        "id": message_snowflake(index),
        "channel_id": channel_snowflake(guild, 0),
        "guild_id": guild_snowflake(guild),
        "author": user_payload(guild, index % members),
        "content": "benchmark message " * 5,
        "timestamp": "2024-01-01T00:00:00+00:00",
        "edited_timestamp": None,
        "tts": False,
        "mention_everyone": False,
        "mentions": [],
        "mention_roles": [],
        "mention_channels": [],
        "attachments": [],
        "embeds": [],
        "reactions": [],
        "pinned": False,
        "type": 0,
        "flags": 0,
        "referenced_message": None,
    }


# -- per-library adapters ------------------------------------------------


class Adapter:
    def __init__(self, name: str) -> None:
        self.name = name

    def load(self) -> Any:
        module = {
            "rum": "rum",
            "pycord": "discord",
            "disnake": "disnake",
            "discordpy": "discord",
            "nextcord": "nextcord",
            "shoal": "shoal",
        }[self.name]
        return importlib.import_module(module)

    def make_client(self, module: Any) -> Any:
        return module.Client(
            intents=module.Intents.all(),
            member_cache_flags=module.MemberCacheFlags.all(),
        )

    def state(self, client: Any) -> Any:
        return client._connection

    async def parse_guild(self, state: Any, payload: dict[str, Any]) -> None:
        state.parse_guild_create(payload)

    async def parse_message(self, state: Any, payload: dict[str, Any]) -> None:
        state.parse_message_create(payload)

    async def counts(self, client: Any, state: Any) -> dict[str, int]:
        guilds = client.guilds
        return {
            "guilds": len(guilds),
            "users": len(client.users),
            "members": sum(len(guild.members) for guild in guilds),
            "roles": sum(len(guild.roles) for guild in guilds),
            "channels": sum(len(guild.channels) for guild in guilds),
            "messages": len(state._messages) if state._messages is not None else 0,
        }

    def http(self, module: Any, port: int) -> tuple[Any, Any, Any]:
        http_module = importlib.import_module(f"{module.__name__}.http")
        if self.name == "nextcord":
            client = http_module.HTTPClient(dispatch=lambda *args, **kwargs: None)
            client.set_default_auth("Bot benchmark")
        else:
            client = http_module.HTTPClient(loop=asyncio.get_running_loop())
            client.token = "benchmark"
        session = None
        if self.name in ("discordpy", "disnake", "pycord", "nextcord"):
            import aiohttp

            session = aiohttp.ClientSession()
            client._HTTPClient__session = session
        if self.name == "discordpy":
            client._global_over = asyncio.Event()
            client._global_over.set()
            http_module.Route.BASE = f"http://127.0.0.1:{port}/api/v10"
        elif self.name in ("disnake", "nextcord"):
            http_module.Route.BASE = f"http://127.0.0.1:{port}/api/v10"
        else:
            http_module.Route.API_BASE_URL = (
                f"http://127.0.0.1:{port}/api/v{{API_VERSION}}"
            )
        route = http_module.Route("GET", "/gateway")

        async def request() -> None:
            await client.request(route)

        async def close() -> None:
            if session is not None:
                await session.close()
            else:
                await client._close_session()

        return request, close, client


class ShoalAdapter(Adapter):
    def __init__(self) -> None:
        super().__init__("shoal")
        self.sequence = 0
        self.updater: Any = None
        self.cache: Any = None

    def make_client(self, module: Any) -> Any:
        return module.Client(intents=module.Intents.all())

    def state(self, client: Any) -> Any:
        self.updater = client._updater
        self.cache = client._cache
        return client

    async def dispatch(self, name: str, payload: dict[str, Any]) -> None:
        import msgspec
        from shoal.core.dispatch import DispatchEvent

        self.sequence += 1
        event = DispatchEvent(
            shard_id=0,
            name=name,
            sequence=self.sequence,
            data=msgspec.Raw(msgspec.json.encode(payload)),
        )
        await self.updater.apply(event)

    async def parse_guild(self, state: Any, payload: dict[str, Any]) -> None:
        await self.dispatch("GUILD_CREATE", payload)

    async def parse_message(self, state: Any, payload: dict[str, Any]) -> None:
        await self.dispatch("MESSAGE_CREATE", payload)

    async def counts(self, client: Any, state: Any) -> dict[str, int]:
        cache = self.cache
        return {
            "guilds": await cache.guilds.size(),
            "users": await cache.users.size(),
            "members": await cache.members.size(),
            "roles": await cache.roles.size(),
            "channels": await cache.channels.size(),
            "messages": await cache.messages.size(),
        }

    def http(self, module: Any, port: int) -> tuple[Any, Any, Any]:
        from shoal.rest import RestClient

        rest = RestClient(None, base_url=f"http://127.0.0.1:{port}")

        async def request() -> None:
            await rest.gateway.get()

        return request, rest.close, rest


ADAPTERS: dict[str, Adapter] = {
    name: ShoalAdapter() if name == "shoal" else Adapter(name) for name in LIBS
}


# -- worker --------------------------------------------------------------


async def worker(args: argparse.Namespace) -> dict[str, Any]:
    adapter = ADAPTERS[args.lib]
    result: dict[str, Any] = {"lib": args.lib}

    start_memory = memory()
    start_cpu = cpu_seconds()
    module = adapter.load()
    result["import_rss"] = memory()["rss"] - start_memory["rss"]
    result["import_cpu"] = cpu_seconds() - start_cpu

    client = adapter.make_client(module)
    state = adapter.state(client)
    result["client_rss"] = memory()["rss"] - start_memory["rss"]

    before = memory()
    before_cpu = cpu_seconds()
    before_wall = time.perf_counter()
    for index in range(1, args.guilds + 1):
        await adapter.parse_guild(
            state,
            guild_payload(
                index,
                args.members_per_guild,
                args.roles_per_guild,
                args.channels_per_guild,
            ),
        )
    for index in range(1, args.messages + 1):
        await adapter.parse_message(
            state,
            message_payload(
                index, (index - 1) % args.guilds + 1, args.members_per_guild
            ),
        )
    result["fill_wall"] = time.perf_counter() - before_wall
    result["fill_cpu"] = cpu_seconds() - before_cpu
    after = memory()
    result["fill_rss"] = after["rss"] - before["rss"]
    result["total_rss"] = after["rss"] - start_memory["rss"]
    result["peak_rss"] = after["peak"]
    result.update(await adapter.counts(client, state))

    request, close, _ = adapter.http(module, args.port)
    for _ in range(20):
        await request()
    semaphore = asyncio.Semaphore(args.concurrency)

    async def measured() -> None:
        async with semaphore:
            await request()

    http_start = time.perf_counter()
    await asyncio.gather(*(measured() for _ in range(args.requests)))
    result["http_wall"] = time.perf_counter() - http_start
    result["http_rps"] = args.requests / result["http_wall"]
    await close()
    return result


# -- runner --------------------------------------------------------------


class MockHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    counter = 0

    def do_GET(self) -> None:
        type(self).counter += 1
        body = b'{"url": "ws://127.0.0.1:1"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: Any) -> None:
        pass


class MockServer(ThreadingHTTPServer):
    request_queue_size = 128

    def get_request(self) -> tuple[Any, Any]:
        sock, address = super().get_request()
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        return sock, address


def setup() -> None:
    VENV_DIR.mkdir(parents=True, exist_ok=True)
    for name in LIBS:
        venv = VENV_DIR / name
        python = venv / "bin" / "python"
        if not python.exists():
            subprocess.run(
                ["uv", "venv", str(venv), "--python", "3.14", "-q"], check=True
            )
        print(f"installing {name}...", flush=True)
        subprocess.run(
            ["uv", "pip", "install", "--python", str(python), *PACKAGES[name]],
            check=True,
        )
    print("setup complete")


def aggregate(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(row["lib"], []).append(row)

    result = []
    for name, group in grouped.items():
        merged: dict[str, Any] = {"lib": name}
        for key, value in group[0].items():
            if key == "lib":
                continue
            if isinstance(value, (int, float)):
                merged[key] = statistics.median(row[key] for row in group)
            else:
                merged[key] = value
        result.append(merged)
    return result


def print_table(rows: list[dict[str, Any]]) -> None:
    headers = (
        "library",
        "total RAM",
        "peak",
        "CPU s",
        "guilds",
        "users",
        "members",
        "roles",
        "channels",
        "msgs",
        "req/s",
    )
    keys = (
        "lib",
        "total_rss",
        "peak_rss",
        "fill_cpu",
        "guilds",
        "users",
        "members",
        "roles",
        "channels",
        "messages",
        "http_rps",
    )
    cells = []
    for row in rows:
        formatted = []
        for key in keys:
            value = row[key]
            if key in ("total_rss", "peak_rss"):
                formatted.append(human(value))
            elif key == "lib":
                formatted.append(value)
            elif isinstance(value, float):
                formatted.append(
                    f"{value:.2f}" if key == "fill_cpu" else f"{value:.0f}"
                )
            else:
                formatted.append(str(value))
        cells.append(formatted)
    widths = [
        max(len(headers[i]), *(len(cell[i]) for cell in cells))
        for i in range(len(headers))
    ]
    print("  ".join(h.ljust(widths[i]) for i, h in enumerate(headers)))
    print("-" * sum(widths + [2 * (len(widths) - 1)]))
    for cell in cells:
        print("  ".join(value.ljust(widths[i]) for i, value in enumerate(cell)))


def run(args: argparse.Namespace) -> None:
    server = MockServer(("127.0.0.1", 0), MockHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        rows = [
            row
            for iteration in range(args.repeat)
            for row in run_once(args, server, iteration)
        ]
    finally:
        server.shutdown()
    if args.repeat > 1:
        rows = aggregate(rows)
    print()
    print_table(rows)
    if args.out:
        Path(args.out).write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")


def run_once(
    args: argparse.Namespace, server: ThreadingHTTPServer, iteration: int
) -> list[dict[str, Any]]:
    port = server.server_address[1]
    rows = []
    for name in args.libs:
        python = VENV_DIR / name / "bin" / "python"
        if not python.exists():
            raise SystemExit(f"missing venv for {name}; run with --setup first")
        env = os.environ | {
            "BENCH_LIB": name,
            "BENCH_PORT": str(port),
            "BENCH_GUILDS": str(args.guilds),
            "BENCH_MEMBERS": str(args.members_per_guild),
            "BENCH_ROLES": str(args.roles_per_guild),
            "BENCH_CHANNELS": str(args.channels_per_guild),
            "BENCH_MESSAGES": str(args.messages),
            "BENCH_REQUESTS": str(args.requests),
            "BENCH_CONCURRENCY": str(args.concurrency),
        }
        print(
            f"benchmarking {name} ({iteration + 1}/{args.repeat})...",
            file=sys.stderr,
            flush=True,
        )
        MockHandler.counter = 0
        proc = subprocess.run(
            [str(python), str(Path(__file__).resolve()), "--worker"],
            env=env,
            check=False,
            capture_output=True,
            text=True,
        )
        if proc.returncode:
            print(proc.stdout, file=sys.stderr)
            print(proc.stderr, file=sys.stderr)
            raise SystemExit(f"{name} worker failed")
        row = json.loads(proc.stdout)
        row["server_requests"] = MockHandler.counter
        rows.append(row)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--setup", action="store_true", help="create and fill the venvs"
    )
    parser.add_argument(
        "--libs", nargs="+", choices=LIBS, default=list(LIBS), help="libraries to run"
    )
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--guilds", type=int, default=20_000)
    parser.add_argument("--members-per-guild", type=int, default=25)
    parser.add_argument("--roles-per-guild", type=int, default=5)
    parser.add_argument("--channels-per-guild", type=int, default=6)
    parser.add_argument("--messages", type=int, default=1000)
    parser.add_argument("--requests", type=int, default=1000)
    parser.add_argument("--concurrency", type=int, default=16)
    parser.add_argument("--out", help="write raw results as JSON to this path")
    parser.add_argument(
        "--repeat", type=int, default=1, help="runs per library (median)"
    )
    args = parser.parse_args()

    if args.worker:
        config = argparse.Namespace(
            lib=os.environ["BENCH_LIB"],
            guilds=int(os.environ["BENCH_GUILDS"]),
            members_per_guild=int(os.environ["BENCH_MEMBERS"]),
            roles_per_guild=int(os.environ["BENCH_ROLES"]),
            channels_per_guild=int(os.environ["BENCH_CHANNELS"]),
            messages=int(os.environ["BENCH_MESSAGES"]),
            requests=int(os.environ["BENCH_REQUESTS"]),
            concurrency=int(os.environ["BENCH_CONCURRENCY"]),
            port=int(os.environ["BENCH_PORT"]),
        )
        json.dump(asyncio.run(worker(config)), sys.stdout)
        return
    if args.setup:
        setup()
        return
    if min(args.members_per_guild, args.roles_per_guild, args.channels_per_guild) < 1:
        raise SystemExit("members, roles and channels per guild must be at least 1")
    if not 1 <= args.messages or not 1 <= args.guilds:
        raise SystemExit("guilds and messages must be at least 1")
    run(args)


if __name__ == "__main__":
    main()
