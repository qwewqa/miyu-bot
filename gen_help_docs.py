import asyncio
import random
from pathlib import Path
from timeit import default_timer as timer

from discord import Intents

from main import COGS
from miyu_bot.bot.bot import MiyuBot
from miyu_bot.commands.docs.info_command_docs import generate_info_command_docs
from miyu_bot.commands.docs.utility_command_docs import generate_utility_command_docs


async def main(output=Path(__file__).parent / "docs/commands"):
    start = timer()

    async with MiyuBot(
        "assets", gen_doc=True, command_prefix="/", intents=Intents.default()
    ) as bot:
        for name in COGS:
            if name != "other":  # Owner utilities have no public docs.
                await bot.load_extension(f"miyu_bot.commands.cogs.{name}")

        random.seed(0)
        (output / "info").mkdir(parents=True, exist_ok=True)
        (output / "utility").mkdir(parents=True, exist_ok=True)
        generate_info_command_docs(
            bot, output / "info", bot.cogs["Info"].master_filters
        )
        generate_utility_command_docs(bot, output / "utility")

    print(f"Generated docs in {timer() - start}s.")


if __name__ == "__main__":
    asyncio.run(main())
