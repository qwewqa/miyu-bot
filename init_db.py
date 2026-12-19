"""Apply pending migrations to a development database."""

import asyncio

from tortoise.context import TortoiseContext
from tortoise.migrations.api import migrate

from miyu_bot.bot.tortoise_config import TORTOISE_ORM


async def init():
    async with TortoiseContext():
        await migrate(config=TORTOISE_ORM, direction="forward")


if __name__ == "__main__":
    asyncio.run(init())
