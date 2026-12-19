"""Exercise bot startup with real local assets, no credentials or network."""

import argparse
import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from d4dj_utils.master.skill_master import SkillMaster
from tortoise.context import TortoiseContext

from main import COGS, create_bot, load_cogs
from miyu_bot.bot.bot import PrefContext
from miyu_bot.bot.models import Channel
from miyu_bot.bot.servers import Server
from miyu_bot.commands.common.card_art import MAX_BYTES, usable


def block_network(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:
        raise RuntimeError(f"Unexpected network access during startup check ({event})")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def check_charts(scorer, assets, server):
    skills = [SkillMaster(assets, score_up_rate=40, max_seconds=9)] * 5
    for chart in assets.chart_master.values():
        direct = scorer.score(chart.load_chart_data(), 150_000, skills)
        cached = scorer.score(chart, 150_000, skills)
        require(
            direct == cached and cached > 0,
            f"{server.name} chart {chart.id} scored {cached}, expected {direct}",
        )
    print(f"{server.name} verified {len(assets.chart_master)} chart scores")


async def check_commands(bot):
    # Use real prefix parsing, preferences and converters with a local
    # identity and in-memory message destinations.
    bot._connection.user = SimpleNamespace(
        id=100, display_avatar=SimpleNamespace(url="https://example.com/avatar.png")
    )

    async def invoke(text):
        message = SimpleNamespace(
            _state=bot._connection,
            content=f"<@100> {text}",
            attachments=[],
            guild=SimpleNamespace(id=1),
            channel=SimpleNamespace(id=2, send=AsyncMock()),
            author=SimpleNamespace(id=3, bot=False),
            id=4,
        )
        ctx = await bot.get_context(message)
        ctx.send = AsyncMock()
        ctx.defer = AsyncMock()
        require(ctx.command, f"Unknown command {text}")
        await ctx.command.invoke(ctx)
        response = ctx.send.await_args or ctx.channel.send.await_args
        require(response, f"No response to {text}")
        if view := response.kwargs.get("view"):
            view.stop()
        return ctx, response

    await invoke("info")
    await invoke("help")
    cards = bot.master_filters.cards
    for server in (Server.JP, Server.EN):
        assets = bot.assets[server]
        card = next(
            c for c in assets.card_master.values() if c.rarity_id == 7 and c.is_released
        )
        song = assets.chart_master[3200094].music
        for command in (
            "cards",
            f"card {card.id}",
            f"song {song.id}",
            f"chart {song.id}",
        ):
            ctx, response = await invoke(f"{command} ${server.name.lower()}")
            require(ctx.assets is assets, f"Wrong region for {command}")
            require(
                response.kwargs.get("embed") and response.kwargs.get("view"),
                f"Missing result for {command}",
            )
        animated = next(
            (
                c
                for c in assets.card_master.values()
                if cards.is_released(c) and cards.animated(c)
            ),
            None,
        )
        if animated:
            await invoke(f"cards $animated ${server.name.lower()}")
            _, result = await invoke(f"card {animated.id} ${server.name.lower()}")
            view = result.kwargs["view"]
            button = next(
                b
                for b in view.shortcut_buttons
                if b.function is type(cards).animation_shortcut
            )
            require(not button.disabled, "Card with an animation has a disabled button")
            require(
                button.label == "Animated" and button.emoji is None,
                "Unexpected animation shortcut label or icon",
            )
            interaction = SimpleNamespace(
                message=SimpleNamespace(id=77),
                response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock()),
                edit_original_response=AsyncMock(),
                app_permissions=SimpleNamespace(attach_files=True),
                filesize_limit=MAX_BYTES,
            )
            await button.callback(interaction)
            art = cards.animated_art(animated)
            base = bot.config["card_art_url"].rstrip("/") + "/"
            if usable(art.video):
                reply = interaction.edit_original_response.await_args.kwargs
                (video,) = reply["attachments"]
                require(
                    Path(video.fp.name) == art.video and video.fp.closed,
                    "Wrong animation attachment or open file after send",
                )
            else:
                reply = interaction.response.send_message.await_args.kwargs
                require(
                    reply["content"].endswith(base + art.video.name),
                    "Wrong hosted video link",
                )
            if art.page or art.birthday:
                links = reply["view"].children
                require(
                    [link.url for link in links]
                    == [base + path.name for path in (art.page, art.birthday) if path],
                    "Wrong animation links",
                )
            print(f"{server.name} animated card shortcut passed")
        else:
            print(f"{server.name} animated card check skipped (no clips)")
        print(f"{server.name} message command checks passed")


async def check(*, all_charts=False, reload_assets=False, commands=False):
    for region in ("jp", "en"):
        path = Path("assets", region, "Master", "CardMaster.msgpack")
        require(path.is_file(), f"Missing master data at {path}")

    async with TortoiseContext() as db:
        await db.init(
            db_url="sqlite://:memory:", modules={"models": ["miyu_bot.bot.models"]}
        )
        await db.generate_schemas()
        await Channel.create(id=1, language="en-US")
        require(
            (await Channel.get(id=1)).language == "en-US",
            "Preference round trip failed",
        )
        config = {
            "sync": False,
            "leaderboard_loop": False,
            "card_art_url": "https://assets.example/card-art",
        }
        async with create_bot(config) as bot:
            await load_cogs(bot)
            await bot.setup_hook()
            require(len(bot.cogs) == len(COGS), "Incomplete extension set")
            for name in ("info", "card", "music", "daily", "meta"):
                require(bot.get_command(name), f"Missing command {name}")
            for name in ("eval", "exec"):
                require(
                    not bot.get_command(name).enabled, f"Unexpectedly enabled {name}"
                )
            print(
                f"Loaded {len(bot.cogs)} cogs and {len(bot.commands)} top-level commands"
            )
            require(
                not bot.get_cog("Event").leaderboard_loop.is_running(),
                "Unexpected poller",
            )
            if reload_assets:
                before = {command.name for command in bot.commands}
                old_card_filter = bot.master_filters.cards
                require(await bot.try_reload_assets(), "Asset reload failed")
                require(
                    {command.name for command in bot.commands} == before,
                    "Commands changed during reload",
                )
                require(
                    bot.get_command("card").master_filter is bot.master_filters.cards
                    and bot.master_filters.cards is not old_card_filter,
                    "Card command still using stale data",
                )
                require(
                    bot.tree.get_command("card").binding is bot.get_cog("Info"),
                    "Application command still using stale data",
                )
                print("Reloaded assets and verified both command bindings")
            if commands:
                await check_commands(bot)
            for server in (Server.JP, Server.EN):
                assets = bot.assets[server]
                counts = (
                    len(assets.card_master),
                    len(assets.music_master),
                    len(assets.chart_master),
                )
                require(all(counts), f"Empty {server.name} data")
                print(f"{server.name} cards, songs, charts = {counts}")
                if all_charts:
                    check_charts(bot.chart_scorer, assets, server)
                card = next(c for c in assets.card_master.values() if c.is_released)
                ctx = object.__new__(PrefContext)
                ctx.bot = bot
                ctx.assets = assets
                for lang in ("en-US", "ja", "zh-TW"):
                    ctx.preferences = SimpleNamespace(language=lang, server=server)
                    embed = bot.master_filters.cards.get_card_embed(
                        ctx, card, 0, server
                    )
                    require(embed.title and embed.fields, f"Empty {lang} card embed")
                    if Path(".asset-index.json").exists():
                        require(
                            not embed.image.url.endswith("/unknown.png"),
                            "Missing card art URL",
                        )
                # Sample every available rarity, including cards with trained art only.
                samples = {}
                for candidate in assets.card_master.values():
                    if candidate.rarity_id in samples:
                        continue
                    if (
                        candidate.icon_path(0).is_file()
                        or candidate.icon_path(1).is_file()
                    ):
                        samples[candidate.rarity_id] = candidate
                if samples:
                    icons = bot.get_cog("Gacha")
                    with await icons.create_card_image_grid_async(
                        list(samples.values()), row_size=len(samples)
                    ) as grid:
                        for pos, candidate in enumerate(samples.values()):
                            require(
                                grid.getpixel((259 * pos + 130, 130))[3] > 0,
                                f"Empty {server.name} icon for card {candidate.id}",
                            )
                    print(f"{server.name} card grid covers {len(samples)} rarities")

            chart = bot.master_filters.charts.reference_chart
            require(
                chart.chart_path.is_file(),
                f"Missing reference chart {chart.chart_path}",
            )
            score = bot.get_cog("Music").reference_chart_score()
            require(score > 0, "Invalid reference score")
            print(f"JP reference chart {chart.id} score = {score}")
            with chart.load_chart_data().render() as image:
                require(min(image.size) > 1, "Chart rendering failed")
                print(f"Rendered chart at {image.width} x {image.height}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--all-charts",
        action="store_true",
        help="Compare all regional scores with raw files.",
    )
    parser.add_argument(
        "--reload-assets",
        action="store_true",
        help="Reload both regions and verify commands.",
    )
    parser.add_argument(
        "--commands",
        action="store_true",
        help="Invoke representative commands offline.",
    )
    options = parser.parse_args()
    sys.addaudithook(block_network)
    asyncio.run(check(**vars(options)))
