import asyncio
import datetime
import json
import logging
import os
import socket
import sys
import traceback
from pathlib import Path
from urllib.parse import urlsplit

import discord
from discord import Intents
from discord.ext import commands
from discord.ext.commands import Cog, when_mentioned
from tortoise.context import TortoiseContext
from tortoise.expressions import F

from miyu_bot.bot.bot import MiyuBot
from miyu_bot.bot.models import CommandUsageCount
from miyu_bot.bot.tortoise_config import TORTOISE_ORM
from miyu_bot.commands.common.argument_parsing import ArgumentError

COGS = ("info", "card", "event", "music", "other", "preferences", "audio", "gacha")


def read_config(path=Path("config.json")):
    config = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if not isinstance(config, dict):
        raise ValueError("Expected a JSON object in config.json")
    if "card_art_url" in config and config["card_art_url"] != "":
        base = config["card_art_url"]
        url = urlsplit(base if isinstance(base, str) else "")
        if (
            url.scheme not in ("http", "https")
            or not url.hostname
            or url.username is not None
            or "?" in base
            or "#" in base
            or any(char.isspace() for char in base)
        ):
            raise ValueError(
                "card_art_url must be an HTTP(S) directory URL or an empty string"
            )
    for key, env in (
        ("token", "MIYU_BOT_TOKEN"),
        ("deepl", "MIYU_DEEPL_KEY"),
        ("expected_bot_id", "MIYU_EXPECTED_BOT_ID"),
    ):
        if value := os.environ.get(env):
            config[key] = value

    # Older installations store these flags as strings.
    for key, default in (
        ("sync", False),
        ("leaderboard_loop", True),
        ("allow_owner_code", False),
    ):
        value = config.get(key, default)
        if isinstance(value, str):
            value = {
                "true": True,
                "false": False,
                "1": True,
                "0": False,
                "yes": True,
                "no": False,
                "": False,
            }.get(value.strip().lower())
        if not isinstance(value, bool):
            raise ValueError(f"{key} must be a boolean")
        config[key] = value
    for key in ("test_guild_id", "expected_bot_id"):
        if key in config:
            snowflake = str(config[key])
            if not snowflake.isdecimal() or int(snowflake) < 1:
                raise ValueError(f"{key} must be a positive Discord ID")
            config[key] = int(snowflake)
    if "owner_ids" in config:
        owners = config["owner_ids"]
        if (
            not isinstance(owners, list)
            or not owners
            or not all(str(owner).isdecimal() and int(owner) > 0 for owner in owners)
        ):
            raise ValueError("owner_ids must be a nonempty list of Discord user IDs")
        config["owner_ids"] = {int(owner) for owner in owners}
    return config


async def sync_commands(bot):
    if not bot.config.get("sync"):
        return
    if guild_id := bot.config.get("test_guild_id"):
        guild = discord.Object(id=guild_id)
        bot.tree.copy_global_to(guild=guild)
        await bot.tree.sync(guild=guild)
        return
    await bot.tree.sync()
    for gid in (790033228600705044, 821445433276629053):
        try:
            await bot.tree.sync(guild=await bot.fetch_guild(gid))
        except discord.errors.NotFound:
            pass


def notify_ready():
    """Let a Type=notify service finish starting after Discord connects."""
    address = os.environ.pop("NOTIFY_SOCKET", None)
    if address:
        if address.startswith("@"):
            address = "\0" + address[1:]
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.sendto(b"READY=1", address)


def create_bot(config):
    bot = MiyuBot(
        "assets",
        config=config,
        command_prefix=when_mentioned,
        case_insensitive=True,
        activity=discord.Game(name="https://miyu-docs.qwewqa.xyz/"),
        # An empty set lets discord.py identify this application's owners.
        owner_ids=config.get("owner_ids", set()),
        allowed_mentions=discord.AllowedMentions.none(),
        intents=Intents.default(),
    )

    @bot.event
    async def on_ready():
        logging.getLogger(__name__).info(f"Current server count: {len(bot.guilds)}")
        notify_ready()

    @bot.listen()
    async def on_command_error(context: commands.Context, exception):
        error = getattr(exception, "original", exception)
        if isinstance(error, ArgumentError):
            await context.send(str(error))
            return

        if hasattr(context.command, "on_error"):
            return

        cog = context.cog
        if cog:
            if Cog._get_overridden_method(cog.cog_command_error) is not None:
                return

        print(
            "Ignoring exception in command {}:".format(context.command), file=sys.stderr
        )
        traceback.print_exception(
            type(exception), exception, exception.__traceback__, file=sys.stderr
        )

    @bot.listen()
    async def on_command(ctx: commands.Context):
        if not ctx.guild:
            return
        cnt, _ = await CommandUsageCount.get_or_create(
            guild_id=ctx.guild.id,
            name=ctx.command.qualified_name,
            date=datetime.datetime.now(datetime.UTC).date(),
        )
        cnt.counter = F("counter") + 1
        await cnt.save()

    return bot


async def load_cogs(bot):
    for name in COGS:
        await bot.load_extension(f"miyu_bot.commands.cogs.{name}")
    bot.setup_tasks.append(lambda: sync_commands(bot))


async def main():
    config = read_config()
    token = config.pop("token", None)
    if not token:
        raise SystemExit("Set token in config.json or export MIYU_BOT_TOKEN.")

    # Tasks inherit the active database context when they are created.
    async with TortoiseContext() as db:
        await db.init(config=TORTOISE_ORM)
        # Fail before connecting to Discord if the schema was never initialized.
        await CommandUsageCount.exists()
        async with create_bot(config) as bot:
            scripts_path = Path("scripts.yaml")
            if scripts_path.is_file():
                bot.scripts_path = scripts_path.resolve()
            await load_cogs(bot)
            await bot.start(token)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
