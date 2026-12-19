import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from tortoise.context import TortoiseContext
from tortoise.migrations.api import migrate
from tortoise.transactions import in_transaction

from miyu_bot.bot import models
from miyu_bot.bot.servers import Server
from miyu_bot.bot.tortoise_config import TORTOISE_ORM
from miyu_bot.commands.cogs.event import Event
from miyu_bot.commands.cogs.gacha import Gacha
from miyu_bot.commands.cogs.preferences import get_preferences


@pytest.fixture
async def db():
    async with TortoiseContext() as context:
        await context.init(
            db_url="sqlite://:memory:", modules={"models": ["miyu_bot.bot.models"]}
        )
        await context.generate_schemas()
        yield context


async def test_fresh_migrations_and_idempotent_upgrade(tmp_path):
    config = {
        **TORTOISE_ORM,
        "connections": {"default": f"sqlite://{tmp_path}/dev.sqlite3"},
    }
    for _ in range(2):
        async with TortoiseContext():
            await migrate(config=config, direction="forward")
    async with TortoiseContext() as ctx:
        await ctx.init(config=config)
        await models.Channel.create(id=1, loop=10)
        assert (await models.Channel.get(id=1)).loop == 10
        indexes = await ctx.db().execute_query_dict("PRAGMA index_list('channel')")
        assert any("loop" in i["name"] for i in indexes)
        # Check the legacy SQL defaults without the ORM supplying values.
        await ctx.db().execute_query(
            "INSERT INTO commandusagecount (guild_id, name) VALUES (42, 'smoke')"
        )
        usage = await models.CommandUsageCount.get(guild_id=42)
        assert usage.counter == 0 and usage.date.isoformat() == "2021-01-01"
        history = await ctx.db().execute_query_dict(
            "SELECT name FROM tortoise_migrations ORDER BY id"
        )
        assert [row["name"] for row in history][:2] == [
            "0001_initial",
            "0002_channel_loop_index",
        ]


async def test_preference_priority_and_task_context(db):
    ctx = SimpleNamespace(
        guild=SimpleNamespace(id=1),
        channel=SimpleNamespace(id=2),
        author=SimpleNamespace(id=3),
    )
    await models.Guild.create(id=1, server=Server.EN, language="en-US")
    await models.Channel.create(id=2, language="ja")
    await models.User.create(id=3, language="zh-TW")
    preferences = await asyncio.create_task(get_preferences(ctx))
    assert preferences["language"] == "zh-TW"
    assert preferences["server"] == Server.EN
    assert (await get_preferences(ctx, toggle_user_prefs=True))["language"] == "ja"


async def test_usage_and_gacha_transactions(db):
    await models.log_usage("test")
    await models.log_usage("test")
    assert (await models.GeneralUsageCount.get(name="test")).counter == 2

    async with in_transaction() as conn:
        for pull in (7, 8):
            await Gacha.register_card_pulled(None, 1, 0, 2, 3, 4, pull, 1, conn)
    record = await models.CollectionEntry.get(card_id=4)
    assert (record.first_pulled, record.counter) == (7, 2)
    with pytest.raises(RuntimeError, match="rollback"):
        async with in_transaction() as conn:
            await Gacha.register_card_pulled(None, 1, 0, 2, 3, 4, 9, 1, conn)
            raise RuntimeError("rollback")
    await record.refresh_from_db()
    assert record.counter == 2


def event_cog():
    bot = Mock(gen_doc=False, config={"leaderboard_loop": False})
    bot.last_leaderboard_loop_data = {Server.JP: {}, Server.EN: {}}
    bot.master_filters.events.get_latest_event.return_value = SimpleNamespace(
        name="Festival"
    )
    event = Event(bot)
    event.get_leaderboard_data = AsyncMock(
        side_effect=lambda server: [event.LBStatistic(1, 100, server.name)]
    )
    return event


@pytest.mark.parametrize("channel_server, expected", [(None, "EN"), (Server.JP, "JP")])
async def test_leaderboard_region_and_duplicate_filter(db, channel_server, expected):
    event = event_cog()
    channel = SimpleNamespace(send=AsyncMock(), guild=SimpleNamespace(id=1))
    event.bot.get_channel.return_value = channel
    await models.Guild.create(id=1, server=Server.EN)
    await models.Channel.create(id=2, loop=1, server=channel_server)
    await asyncio.create_task(event.leaderboard_loop())
    await event.leaderboard_loop()
    channel.send.assert_awaited_once()
    assert expected in channel.send.await_args.args[0]


async def test_missing_channel_retries_without_repeating_warnings(db, caplog):
    event = event_cog()
    await models.Channel.create(id=2, loop=1)
    event.bot.get_channel.return_value = None
    await event.leaderboard_loop()
    assert caplog.text.count("not in cache") == 1
    event.bot.last_leaderboard_loop_data = {Server.JP: {}, Server.EN: {}}
    channel = SimpleNamespace(send=AsyncMock(), guild=SimpleNamespace(id=1))
    event.bot.get_channel.return_value = channel
    await event.leaderboard_loop()
    channel.send.assert_awaited_once()
    assert not event._delivery_failures
    assert (await models.Channel.get(id=2)).loop == 1


async def test_cutoff_commands_keep_their_own_tiers():
    event = event_cog()
    event.cutoff = AsyncMock()
    ctx = object()
    commands = {
        call.args[0].name: call.args[0] for call in event.bot.add_command.call_args_list
    }
    for tier in ("t1", "t10", "t50k"):
        await commands[tier].callback(ctx)
        event.cutoff.assert_awaited_with(ctx, tier=tier)


def test_leaderboard_changes_use_rank_even_when_rows_disappear():
    cog = event_cog()
    old = [cog.LBStatistic(1, 50, "old"), cog.LBStatistic(2, 40, "other")]
    new = [cog.LBStatistic(2, 55, "current")]
    text = cog.get_leaderboard_text(SimpleNamespace(name="event"), 1, new, old)
    assert "+15" in text and "old" not in text
