import hashlib
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from index_assets import index_exports
from miyu_bot.bot import bot as bot_module
from miyu_bot.bot.servers import Server
from miyu_bot.commands.common.asset_paths import (
    ASSET_INDEX,
    clear_asset_filename_cache,
    get_asset_filename,
)


@pytest.fixture(autouse=True)
def clear_caches():
    clear_asset_filename_cache()
    yield
    clear_asset_filename_cache()


def test_export_matching_uses_region_content_and_path():
    tree = (
        b"100644 blob a\tjp/dir/card.jpg\0"
        b"100644 blob b\ten/dir/card.jpg\0"
        b"100644 blob c\ten/dir/new.jpg\0"
        b"100644 blob b\tdocs/dir/card.bbbbbbbb.jpg\0"
        b"100644 blob a\tdocs/dir/card.aaaaaaaa.jpg\0"
        b"100644 blob b\tdocs/dir/wrong.99999999.jpg\0"
        b"100644 blob d\tdocs/dir/new.dddddddd.jpg\0"
    )
    assert index_exports(tree) == {
        "jp/dir/card.jpg": "dir/card.aaaaaaaa.jpg",
        "en/dir/card.jpg": "dir/card.bbbbbbbb.jpg",
    }


def test_sparse_and_local_images(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    asset = tmp_path / "assets/jp/chart/one.mix.png"
    assert get_asset_filename(asset) == "unknown.png"
    ASSET_INDEX.write_text(
        json.dumps({"jp/chart/one.mix.png": "chart/one.mix.01234567.png"})
    )
    clear_asset_filename_cache()
    assert get_asset_filename(asset) == "chart/one.mix.01234567.png"
    asset.parent.mkdir(parents=True)
    asset.write_bytes(b"new image")
    clear_asset_filename_cache()
    digest = hashlib.sha256(asset.read_bytes()).hexdigest()[:8]
    assert get_asset_filename(asset) == f"chart/one.mix.{digest}.png"


async def test_failed_refresh_preserves_current_assets(monkeypatch):
    old = Mock()
    new = Mock()
    state = dict(
        assets={Server.JP: old},
        aliases=object(),
        master_filters=object(),
        chart_scorer=object(),
    )
    bot = SimpleNamespace(
        **state,
        get_cog=Mock(return_value=None),
        _load_assets=Mock(return_value={Server.JP: new}),
    )
    monkeypatch.setattr(
        bot_module, "MasterFilterManager", Mock(side_effect=ValueError("Bad data"))
    )
    assert not await bot_module.MiyuBot.try_reload_assets(bot)
    for name, original in state.items():
        assert getattr(bot, name) is original
    old.db.close.assert_not_called()
    new.db.close.assert_called_once()


def test_partial_region_load_closes_first_database(monkeypatch, tmp_path):
    jp = Mock()
    monkeypatch.setattr(
        bot_module, "AssetManager", Mock(side_effect=[jp, FileNotFoundError("EN")])
    )
    with pytest.raises(FileNotFoundError):
        bot_module.MiyuBot._load_assets(SimpleNamespace(asset_path=tmp_path))
    jp.db.close.assert_called_once()
