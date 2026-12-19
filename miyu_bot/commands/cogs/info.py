from discord.ext import commands


class Info(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.master_filters = bot.master_filters.filters
        for master_filter in self.master_filters:
            self.load_commands_from_filter(master_filter)

    def load_commands_from_filter(self, master_filter):
        for cmd in master_filter.get_commands(True):
            cmd.master_filter = master_filter
            self.register_command(cmd)

    def register_command(self, command):
        command.cog = self
        self.__cog_commands__ = self.__cog_commands__ + (command,)


async def setup(bot):
    # Startup and asset refresh already constructed the complete filter set.
    # An explicit extension reload still needs to pick up Python edits.
    if bot.is_ready():
        bot.master_filters.reload()
    await bot.add_cog(Info(bot))
