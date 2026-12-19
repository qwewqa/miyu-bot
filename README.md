# Miyu Bot

A Discord utility bot for D4DJ Groovy Mix. See the [command guide](https://miyu-docs.qwewqa.xyz/) or [invite the public bot](https://discord.com/api/oauth2/authorize?client_id=789314370999287808&permissions=388160&scope=bot).

## Local development

Keep [d4dj-utils](https://github.com/qwewqa/d4dj-utils) beside this checkout. The bot installs the library in editable mode through `uv.lock`. Both repositories have their own `.venv`. Use [uv](https://docs.astral.sh/uv/) for the pinned Python 3.14 runtime and dependencies.

```sh
# From the directory containing both repositories
cd miyu-bot
uv sync --locked
uv run --locked pytest -q
uv run --locked ruff check .
```

Unit tests use disposable SQLite databases and require no Discord credentials or game files. Run the library tests from its own directory. After changing dependencies, update both affected locks and regenerate the compatibility exports with the commands at the top of each `requirements.txt`.

### Game data

The full bot requires authorized access to the private extension in `../d4dj-utils/d4dj_utils/extended` and prepared game assets. Follow [the library setup](https://github.com/qwewqa/d4dj-utils#development) for the submodule. Avoid recursive submodule updates, which also fetch a legacy archive. Run the bot from this directory so it can find `l10n`, `card_icon` and `assets`.

Link `assets` to the **parent** of the `jp` and `en` directories. Each region needs `Master/*.msgpack` and `plain/music/*.acb.json`. For scoring and rendering, include raw `ondemand/chart/chart_*` files. Card grids use `ondemand/card_icon`, songs use `music_jacket`, and stamp audio uses `plain/voice/stamp/*.wav`. The Python `update_assets.py` and `export_assets.py` scripts target an older layout. Keep them away from the two-region checkout.

```sh
ln -s ../game-data assets  # once, substitute the actual data directory
uv run --locked python index_assets.py
uv run --locked python check_bot.py
```

`index_assets.py` is optional for a full checkout. For a sparse Git checkout containing both regions and a published `docs/` tree in the same commit, it indexes exported image paths from Git metadata without downloading the image blobs. Regenerate `.asset-index.json` after changing revisions, then restart or reload the assets. Missing exports use the placeholder.

`check_bot.py` uses an in-memory database and blocks outbound connections. It loads all cogs, checks localized embeds and available card grids, scores the reference chart and renders it. It never reads `config.json`, loads owner scripts, or publishes commands.

For the full integration check, add `--commands --reload-assets --all-charts`. This exercises simulated mentions with the real command parser, verifies both prefix and application command bindings after a reload, and compares cached scores with direct reads of every regional chart. JP and EN charts can share an ID while having different note or timing data.

### Development database and credentials

Use Docker Compose for a persistent PostgreSQL 17 database on `127.0.0.1:55432`. The following creates local files only when absent. Keep both files private.

```sh
umask 077
if [ ! -e .env ]; then
  sed "s/^POSTGRES_PASSWORD=$/POSTGRES_PASSWORD=$(openssl rand -hex 24)/" .env.example > .env
fi
if [ ! -e config.json ]; then cp config.example.json config.json; fi
chmod 600 .env config.json
docker compose up -d --wait db
uv run --locked --env-file .env python init_db.py
```

Compose reads `.env` automatically. Pass `--env-file .env` to uv explicitly when starting the bot or using the PostgreSQL CLI below. Without `MIYU_DATABASE_URL`, the app uses a local `miyu.sqlite3` file. Run `python init_db.py` through uv with the same environment as the bot. The command applies pending migrations and can be repeated on a new-style database. For a database previously managed by Aerich, see [migration notes](#database-changes) **before** running it.

Use a separate Discord application and a private test server. Put the development token in `config.json` as `token`, or set `MIYU_BOT_TOKEN`. Set `MIYU_EXPECTED_BOT_ID` to the application's numeric ID to reject a mismatched login before scripts, synchronization or gateway traffic. Optional `deepl` or `MIYU_DEEPL_KEY` enables [DeepL Free translation](https://developers.deepl.com/docs/getting-started/auth). Nonempty environment values take precedence.

```sh
uv run --locked --env-file .env python main.py
```

Wait for `Current server count`, then mention the bot followed by `info` or `help`. Stop with Ctrl-C. `docker compose stop db` preserves the database volume. Voice playback also needs FFmpeg on PATH and a discoverable Opus library. Set `MIYU_OPUS_LIBRARY` to its full path if needed.

- The example leaves `sync` and `leaderboard_loop` off. Set `test_guild_id` to a private test server ID **before** enabling sync. With no test ID, enabling sync publishes global commands and targets the legacy guilds. Turn it back off after a successful sync.
- Existing installations omitting `leaderboard_loop` keep scheduled updates enabled. The optional `leaderboard_api_url` changes the leaderboard API base. Disabling scheduled posts still allows explicit leaderboard queries.
- By default discord.py resolves ownership from the application. A nonempty `owner_ids` list overrides it. Owner Python commands are disabled by default. Review all owner permissions before deploying. An optional `scripts.yaml` executes trusted Python at startup independently of those commands. Keep it out of source control.

## Database changes

Use [Tortoise migrations](https://tortoise.github.io/migration.html) under `miyu_bot/bot/migrations`. The old `migrations/models/*.sql` and `aerich.ini` are historical records. Some historical scripts drop tables.

```sh
uv run --locked --env-file .env python -m tortoise history
# After editing a model
uv run --locked --env-file .env python -m tortoise makemigrations models -n describe_change
uv run --locked --env-file .env python -m tortoise migrate --dry-run
# Inspect the generated migration and SQL before applying it
uv run --locked --env-file .env python -m tortoise migrate
```

`0001_initial` creates the seven application tables. An existing Aerich database must be backed up, restored in isolation and compared with the baseline first. Only a verified matching schema can record `0001_initial` as already applied. `0002_channel_loop_index` adds an index on `channel.loop`. Never reverse the initial migration against retained data.

## Documentation

```sh
# Optional, rewrites the generated command pages using local data
uv run --locked python gen_help_docs.py
uv run --locked --group docs mkdocs build --strict
uv run --locked --group docs mkdocs serve
```

Review generated page changes before publishing. The help site and the Discord process have separate release steps.

Questions are welcome in the [bot server](https://discord.gg/TThMwrAZTR).
