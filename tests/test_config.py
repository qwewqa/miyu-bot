import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

from main import read_config, sync_commands
from miyu_bot.bot.bot import MiyuBot
from miyu_bot.commands.cogs.audio import AudioQueue
from miyu_bot.commands.cogs.other import Other
from miyu_bot.commands.common.argument_parsing import ArgumentError


def test_legacy_config_and_env_override(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"token": "fixture", "sync": "false", "leaderboard_loop": "1"})
    )
    monkeypatch.setenv("MIYU_BOT_TOKEN", "override")
    cfg = read_config(path)
    assert cfg["token"] == "override"
    assert cfg["sync"] is False
    assert cfg["leaderboard_loop"] is True
    assert cfg["allow_owner_code"] is False


def test_owner_list_and_explicit_code_setting(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"owner_ids": ["42", 10], "allow_owner_code": "false"}))
    cfg = read_config(path)
    assert cfg["owner_ids"] == {42, 10}
    assert cfg["allow_owner_code"] is False


@pytest.mark.parametrize(
    "settings",
    [
        {"sync": "maybe"},
        {"test_guild_id": 0},
        {"test_guild_id": ""},
        {"owner_ids": "42"},
        {"owner_ids": []},
        {"owner_ids": [-1]},
        {"allow_owner_code": "maybe"},
        {"card_art_url": 3},
        {"card_art_url": "/card-art/"},
        {"card_art_url": "https://example.org/?test=1"},
        {"card_art_url": "https://example.org/art#"},
        {"card_art_url": "https://example.org/a b/"},
    ],
)
def test_bad_settings_fail_before_connecting(tmp_path, settings):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(settings))
    with pytest.raises(ValueError):
        read_config(path)


async def test_sync_is_opt_in_and_scoped():
    tree = SimpleNamespace(sync=AsyncMock(), copy_global_to=Mock())
    bot = SimpleNamespace(config={"test_guild_id": 123}, tree=tree)
    await sync_commands(bot)
    tree.sync.assert_not_awaited()
    bot.config["sync"] = True
    await sync_commands(bot)
    tree.sync.assert_awaited_once()
    guild = tree.sync.await_args.kwargs["guild"]
    assert guild.id == 123
    tree.copy_global_to.assert_called_once_with(guild=guild)


async def test_wrong_discord_identity_blocks_setup(tmp_path, monkeypatch):
    monkeypatch.setenv("MIYU_EXPECTED_BOT_ID", "42")
    task = AsyncMock()
    bot = SimpleNamespace(
        config=read_config(tmp_path / "absent.json"),
        user=SimpleNamespace(id=1),
        setup_tasks=[task],
    )
    with pytest.raises(RuntimeError, match="different Discord bot"):
        await MiyuBot.setup_hook(bot)
    task.assert_not_awaited()
    bot.user.id = 42
    await MiyuBot.setup_hook(bot)
    task.assert_awaited_once()


def test_audio_queues_do_not_share_tracks():
    first, second = AudioQueue(), AudioQueue()
    first.queue.put_nowait("one")
    assert second.queue.empty()


async def test_optional_translation_credentials():
    bot = SimpleNamespace(config={}, session=MagicMock())
    cog = SimpleNamespace(bot=bot)
    with pytest.raises(ArgumentError, match="not configured"):
        await Other.get_translation(cog, "Hello", "JA")
    bot.session.post.assert_not_called()
    bot.config["deepl"] = "fixture"
    response = bot.session.post.return_value.__aenter__.return_value
    response.status = 200
    response.json = AsyncMock(return_value={"translations": [{"text": "こんにちは"}]})
    assert await Other.get_translation(cog, "Hello", "JA") == "こんにちは"
    bot.session.post.assert_called_once_with(
        "https://api-free.deepl.com/v2/translate",
        headers={"Authorization": "DeepL-Auth-Key fixture"},
        json={"text": ["Hello"], "target_lang": "JA"},
        timeout=15,
    )
    response.status = 429
    with pytest.raises(ArgumentError, match="429"):
        await Other.get_translation(cog, "Hello", "JA")
