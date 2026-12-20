# Miyu Bot

A Discord bot for looking up cards, songs and events in D4DJ Groovy Mix.

[Add Miyu to your server](https://discord.com/api/oauth2/authorize?client_id=789314370999287808&permissions=379968&scope=bot+applications.commands)
and try `@Miyu help`. You can browse the [command guide](https://miyu-docs.qwewqa.xyz/)
or ask questions in the [bot server](https://discord.gg/TThMwrAZTR).

## Running your own copy

You'll need to supply [prepared game data for JP and EN](DEVELOPMENT.md#game-data).
The data and the [extension for chart scoring and mixes](https://github.com/qwewqa/d4dj-utils#private-extension)
aren't public.

Install [uv](https://docs.astral.sh/uv/) and clone
[d4dj-utils](https://github.com/qwewqa/d4dj-utils) alongside `miyu-bot`.
In `miyu-bot`, put the regional data in `assets/jp` and `assets/en`.
Copy [config.example.json](config.example.json) to `config.json` and set
`token` to your bot's token.

For a new installation, initialize the SQLite database and start Miyu.

```sh
uv run --locked python init_db.py
uv run --locked python main.py
```

You can [run the tests](DEVELOPMENT.md) without game data or a Discord token.
For asset updates and releases, see the [deployment guide](DEPLOY.md).
