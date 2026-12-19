import datetime
import logging
from concurrent.futures.thread import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Optional, Union, Dict

import aiohttp
import discord.ext.commands
import pytz
from d4dj_utils.master.asset_manager import AssetManager
from discord.ext import commands
from discord.ext.commands import Context
from fluent.runtime import AbstractResourceLoader, FluentResource
from pytz import BaseTzInfo
from pytz.tzinfo import StaticTzInfo, DstTzInfo

from miyu_bot.bot.chart_scorer import ChartScorer
from miyu_bot.bot.common_aliases import CommonAliases
from miyu_bot.bot.servers import Server
from miyu_bot.commands.cogs.preferences import get_preferences
from miyu_bot.commands.common.asset_paths import clear_asset_filename_cache
from miyu_bot.commands.master_filter.master_filter_manager import MasterFilterManager


class LocalResourceLoader(AbstractResourceLoader):
    """Close each translation file immediately, including during fallback."""

    def resources(self, locale, resource_ids):
        paths = (Path("l10n", locale, name) for name in resource_ids)
        resources = [FluentResource(p.read_text(encoding="utf-8")) for p in paths if p.is_file()]
        if resources:
            yield resources


class MiyuBot(commands.Bot):
    assets: Dict[Server, AssetManager]
    master_filters: MasterFilterManager
    aliases: CommonAliases
    thread_pool: ThreadPoolExecutor

    asset_path: Path
    asset_url = "https://miyu-data.qwewqa.xyz/"

    config: dict
    scripts_path: Optional[Path]

    def __init__(self, asset_path, gen_doc: bool = False, *args, config=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.config = {} if config is None else config
        self.setup_tasks = []
        self.gen_doc = gen_doc
        self.asset_path = Path(asset_path)
        self.assets = self._load_assets()
        self.fluent_loader = LocalResourceLoader()
        self.aliases = CommonAliases(self.assets)
        self.master_filters = MasterFilterManager(self)
        self.session = aiohttp.ClientSession()
        self.extension_names = set()
        self.thread_pool = ThreadPoolExecutor()
        self.scripts_path = None
        self.chart_scorer = self._make_chart_scorer(self.assets)
        self.help_command = MiyuHelp()

    async def setup_hook(self) -> None:
        # Discord has authenticated, but no scripts, syncs or gateway connection yet.
        expected = self.config.get("expected_bot_id")
        if expected and (self.user is None or self.user.id != expected):
            raise RuntimeError("The configured token belongs to a different Discord bot.")
        tasks, self.setup_tasks = self.setup_tasks, []
        for task in tasks:
            await task()

    def _load_assets(self) -> Dict[Server, AssetManager]:
        assets = {}
        try:
            for server, zone in ((Server.JP, "Asia/Tokyo"), (Server.EN, "UTC")):
                assets[server] = AssetManager(
                    self.asset_path / server.name.lower(),
                    timezone=pytz.timezone(zone),
                    drop_extra_fields=True,
                )
        except Exception:
            for region in assets.values():
                region.db.close()
            raise
        return assets

    @staticmethod
    def _make_chart_scorer(assets: Dict[Server, AssetManager]) -> ChartScorer:
        return ChartScorer(
            {
                **assets[Server.EN].chart_master,
                **assets[Server.JP].chart_master,
            }
        )

    async def try_reload_assets(self):
        old_assets, old_aliases = self.assets, self.aliases
        old_filters, old_scorer = self.master_filters, self.chart_scorer
        info = self.get_cog("Info")
        assets = {}
        try:
            assets = self._load_assets()
            # Filter construction reads both attributes on the bot.
            self.assets = assets
            self.aliases = CommonAliases(assets)
            self.master_filters = MasterFilterManager(self)
            self.chart_scorer = self._make_chart_scorer(assets)
            if info is not None:
                # The hybrid command callbacks close over the old filters.
                await self.add_cog(type(info)(self), override=True)
        except Exception:
            logging.getLogger(__name__).exception("Asset reload failed")
            self.assets, self.aliases = old_assets, old_aliases
            self.master_filters, self.chart_scorer = old_filters, old_scorer
            for region in assets.values():
                region.db.close()
            if info is not None and self.get_cog("Info") is None:
                await self.add_cog(info)
            return False
        for region in old_assets.values():
            region.db.close()
        clear_asset_filename_cache()
        return True

    async def close(self):
        try:
            await super().close()
        finally:
            await self.session.close()
            self.thread_pool.shutdown(wait=True, cancel_futures=True)
            for assets in self.assets.values():
                assets.db.close()

    async def load_extension(self, name):
        self.extension_names.add(name)
        await super(MiyuBot, self).load_extension(name)

    async def unload_extension(self, name):
        self.extension_names.remove(name)
        await super(MiyuBot, self).unload_extension(name)

    async def reload_all_extensions(self):
        for name in self.extension_names:
            await self.reload_extension(name)

    async def get_context(self, message, *, cls=None):
        ctx = await super().get_context(message, cls=PrefContext)
        if ctx.command and not getattr(ctx.command, "no_preferences", False):
            ctx.preferences = SimpleNamespace(**(await get_preferences(ctx)))
            ctx.assets = self.assets[ctx.preferences.server]
        else:
            ctx.preferences = None
            ctx.assets = None
        return ctx


class MiyuHelp(commands.DefaultHelpCommand):
    help_url = "https://miyu-docs.qwewqa.xyz/"
    context: "PrefContext"

    async def send_bot_help(self, mapping):
        channel = self.get_destination()
        language = {
            "en-US": "",
            "zh-TW": "zh_TW/",
            "ja": "ja/",
        }[self.context.preferences.language]
        url = f"{self.help_url}{language}"
        await channel.send(url)

    async def send_command_help(self, command: discord.ext.commands.Command):
        channel = self.get_destination()
        language = {
            "en-US": "",
            "zh-TW": "zh_TW/",
            "ja": "ja/",
        }[self.context.preferences.language]
        if command.hidden:
            return
        if command.cog_name == "Info" and hasattr(command, "master_filter"):
            master_filter = command.master_filter
            filter_name = master_filter.name.replace("_filter", "")
            url = f"{self.help_url}{language}commands/info/{filter_name}/#{command.name}".replace(
                " ", "-"
            )
            await channel.send(url)
        else:
            cog_name = command.cog.qualified_name.lower()
            url = f"{self.help_url}{language}commands/utility/{cog_name}/#{command.qualified_name}".replace(
                " ", "-"
            )
            await channel.send(url)

    async def send_group_help(self, group):
        await self.send_command_help(group)

    async def send_cog_help(self, cog):
        channel = self.get_destination()
        language = {
            "en-US": "",
            "zh-TW": "zh_TW/",
            "ja": "ja/",
        }[self.context.preferences.language]
        if cog.qualified_name == "Info":
            url = f"{self.help_url}{language}commands/general-usage/"
            await channel.send(url)
        else:
            url = f"{self.help_url}{language}commands/utility/{cog.qualified_name.lower()}/".replace(
                " ", "-"
            )
            await channel.send(url)


class Preferences(SimpleNamespace):
    leaks: bool
    loop: Optional[int]
    prefix: str
    timezone: Union[BaseTzInfo, StaticTzInfo, DstTzInfo]
    language: str
    server: Server


class PrefContext(Context):
    preferences: Optional[Preferences]
    assets: Optional[AssetManager]

    def __init__(self, **kwargs):
        self.preferences = None
        super(PrefContext, self).__init__(**kwargs)

    def convert_tz(self, dt: datetime.datetime) -> datetime.datetime:
        if self.preferences:
            return dt.astimezone(self.preferences.timezone)
        else:
            return dt

    def localize(self, dt: datetime.datetime) -> datetime.datetime:
        if self.preferences:
            return self.preferences.timezone.localize(dt)
        else:
            return dt
