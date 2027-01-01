"""Compare dict payloads with a narrow msgspec.Struct payload for MESSAGE_CREATE."""

from __future__ import annotations

import gc
import json
import sys
import time
import tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'benchmark'))

import benchmark as b
import msgspec
import rum
from rum.cache import _native

NATIVE = _native is not None and hasattr(_native, 'decode_message_json')


class MessagePayload(msgspec.Struct):
    id: str
    channel_id: str
    author: dict
    content: str
    timestamp: str
    edited_timestamp: str | None
    tts: bool
    mention_everyone: bool
    mentions: list
    mention_roles: list
    attachments: list
    embeds: list
    pinned: bool
    type: int
    guild_id: str | None = msgspec.UNSET
    member: dict | None = msgspec.UNSET
    webhook_id: str | None = msgspec.UNSET
    nonce: int | str | None = msgspec.UNSET
    application: dict | None = msgspec.UNSET
    activity: dict | None = msgspec.UNSET
    application_id: str | None = msgspec.UNSET
    message_reference: dict | None = msgspec.UNSET
    flags: int = 0
    sticker_items: list = msgspec.UNSET
    referenced_message: dict | None = msgspec.UNSET
    interaction: dict | None = msgspec.UNSET
    interaction_metadata: dict | None = msgspec.UNSET
    components: list = msgspec.UNSET
    thread: dict | None = msgspec.UNSET
    poll: dict | None = msgspec.UNSET
    call: dict | None = msgspec.UNSET
    message_snapshots: list = msgspec.UNSET
    shared_client_theme: dict | None = msgspec.UNSET
    reactions: list = msgspec.UNSET
    mention_channels: list = msgspec.UNSET

    def __getitem__(self, key: str):
        value = getattr(self, key, msgspec.UNSET)
        if value is msgspec.UNSET:
            raise KeyError(key)
        return value

    def get(self, key: str, default=None):
        value = getattr(self, key, msgspec.UNSET)
        return default if value is msgspec.UNSET else value

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and getattr(self, key, msgspec.UNSET) is not msgspec.UNSET


def make_client():
    return rum.Client(
        intents=rum.Intents.all(),
        member_cache_flags=rum.MemberCacheFlags.all(),
        max_messages=None,
    )


def make_state(client):
    state = client._connection
    state.parse_guild_create(b.guild_payload(1, 25, 3, 6))
    return state


def main() -> None:
    client = make_client()
    state = make_state(client)
    raw = msgspec.json.encode(b.message_payload(123456, 1, 25))

    dict_payload = msgspec.json.decode(raw)
    struct_payload = msgspec.json.decode(raw, type=MessagePayload)

    dmsg = rum.Message(state=state, channel=state.get_channel(int(dict_payload['channel_id'])), data=dict_payload)
    smsg = rum.Message(state=state, channel=state.get_channel(int(struct_payload['channel_id'])), data=struct_payload)
    print('same_message', (dmsg.id, dmsg.content, dmsg.author.id, dmsg.flags) == (smsg.id, smsg.content, smsg.author.id, smsg.flags))
    if NATIVE:
        native_payload = _native.decode_message_json(raw)
        nmsg = rum.Message(state=state, channel=state.get_channel(int(native_payload['channel_id'])), data=native_payload)
        print('same_native_message', (dmsg.id, dmsg.content, dmsg.author.id, dmsg.flags) == (nmsg.id, nmsg.content, nmsg.author.id, nmsg.flags))

    paths = [('dict', lambda data: msgspec.json.decode(data)), ('struct', lambda data: msgspec.json.decode(data, type=MessagePayload))]
    if NATIVE:
        paths.append(('native_rust', _native.decode_message_json))

    iterations = 20000
    for name, decode in paths:
        t0 = time.perf_counter()
        for _ in range(iterations):
            state.parse_message_create(decode(raw))
        elapsed = time.perf_counter() - t0
        print(f'{name}_us={elapsed / iterations * 1e6:.2f}')

    if NATIVE and hasattr(_native, 'decode_message_etf'):
        etf_raw = _native.etf_pack(dict_payload)
        etf_paths = [
            ('dict_etf', _native.etf_unpack),
            ('native_rust_etf', _native.decode_message_etf),
        ]
        for name, decode in etf_paths:
            t0 = time.perf_counter()
            for _ in range(iterations):
                state.parse_message_create(decode(etf_raw))
            elapsed = time.perf_counter() - t0
            print(f'{name}_us={elapsed / iterations * 1e6:.2f}')

    raw_payloads = []
    for i in range(5000):
        payload = b.message_payload(i, 1, 25)
        raw_payloads.append(msgspec.json.encode(payload))
    for name, decode in paths[:-1] if NATIVE else paths:
        gc.collect()
        tracemalloc.start()
        if name == 'dict':
            kept = [msgspec.json.decode(raw) for raw in raw_payloads]
        else:
            kept = [msgspec.json.decode(raw, type=MessagePayload) for raw in raw_payloads]
        current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        print(f'{name}_payload_bytes_per_item={current / len(kept):.1f}')
        del kept
    if NATIVE:
        gc.collect()
        tracemalloc.start()
        kept = [_native.decode_message_json(raw) for raw in raw_payloads]
        current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        print(f'native_rust_payload_bytes_per_item={current / len(kept):.1f} (python-visible only)')
        del kept


if __name__ == '__main__':
    main()
