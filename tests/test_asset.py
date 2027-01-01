"""Tests for CDN asset format URLs."""

import pytest

from rum.asset import Asset
from rum.errors import InvalidArgument


def make_asset(url, animated=False):
    return Asset(None, url=url, key="key", animated=animated)


def test_static_asset_avif():
    asset = make_asset("https://cdn.discordapp.com/avatars/1/hash.png?size=1024")
    avif = asset.with_format("avif")
    assert avif.url == "https://cdn.discordapp.com/avatars/1/hash.avif?size=1024"
    assert avif.is_animated() is False

    replaced = asset.replace(format="avif", size=256)
    assert replaced.url == "https://cdn.discordapp.com/avatars/1/hash.avif?size=256"


def test_animated_asset_avif_sets_animated_query():
    asset = make_asset(
        "https://cdn.discordapp.com/avatars/1/a_hash.gif?size=1024", animated=True
    )
    avif = asset.with_format("avif")
    assert avif.url.startswith("https://cdn.discordapp.com/avatars/1/a_hash.avif?")
    assert "size=1024" in avif.url
    assert "animated=true" in avif.url
    assert avif.is_animated() is True

    resized = avif.with_size(256)
    assert "size=256" in resized.url
    assert "animated=true" in resized.url

    replaced = asset.replace(format="avif", size=512)
    assert "size=512" in replaced.url
    assert "animated=true" in replaced.url

    back_to_gif = avif.with_format("gif")
    assert "animated=true" not in back_to_gif.url


def test_static_format_and_validation():
    asset = make_asset("https://cdn.discordapp.com/avatars/1/hash.png?size=1024")
    assert "avif" in asset.with_static_format("avif").url
    assert asset.replace(static_format="avif").url.endswith(".avif?size=1024")

    with pytest.raises(InvalidArgument):
        asset.with_format("bmp")

    animated = make_asset(
        "https://cdn.discordapp.com/avatars/1/a_hash.gif?size=1024", animated=True
    )
    assert animated.with_static_format("avif") is animated
