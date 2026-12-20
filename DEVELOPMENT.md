# Developing Miyu Bot

Run these commands from `miyu-bot` with [d4dj-utils](https://github.com/qwewqa/d4dj-utils)
checked out beside it. For production, see [Deploying Miyu](DEPLOY.md).

## Tests

The unit tests use temporary SQLite databases. You can run them without
game data, a Discord token or the private extension.

```sh
uv run --locked pytest -q
uv run --locked ruff check .
```

If you change a shared dependency, update both `uv.lock` files.
Each `requirements.txt` starts with the command to regenerate it.

## Game data

Miyu reads `assets/jp` and `assets/en`. You can link `assets` to the
directory containing both regions. The old `update_assets.py` and
`export_assets.py` scripts use a different layout.

| Files in each region | Used for |
| --- | --- |
| `Master/*.msgpack` | Game data |
| `plain/music/*.acb.json` | Audio metadata |
| `ondemand/chart/chart_*` | Chart rendering and scoring |
| `ondemand/card_icon/` and `music_jacket/` | Card grids and song covers |
| `plain/voice/stamp/*.wav` | Voiced stamps |
| `card-art.json` | Hosted card animations |

In a sparse checkout, keep both regional `card-art.json` files.
If the data repository also tracks published images under `docs/`, run
`uv run --locked python index_assets.py` after each update. This builds
`.asset-index.json` from Git metadata so Miyu can link to images you
haven't downloaded. Restart the bot or reload its assets.

### Checking commands offline

With game data and the [private extension](https://github.com/qwewqa/d4dj-utils#private-extension)
in place, run `uv run --locked python check_bot.py`. It loads the bot,
checks localized cards and renders a reference chart. It uses an in-memory
database and blocks network access.

The full check also tries commands in both regions, verifies command
bindings after a reload and compares cached scores with scores calculated
directly from each chart.

```sh
uv run --locked python check_bot.py --commands --reload-assets --all-charts
```

## Testing in Discord

Use a separate Discord application and a private server.
Follow the [setup instructions](README.md#running-your-own-copy).
You can set `MIYU_BOT_TOKEN` instead of putting a token in `config.json`.
Set `MIYU_EXPECTED_BOT_ID` to the application ID to catch a token for
the wrong bot.

- Set `test_guild_id` to your test server's ID **before** enabling `sync`.
  Without it, the bot publishes commands globally and to the legacy servers.
  Turn `sync` off after registering the commands.
- Keep `leaderboard_loop` set to `false` to disable scheduled posts.
  Removing the setting turns them on. `leaderboard_api_url` changes the API
  used for both scheduled posts and manual queries.
- For DeepL Free, set `MIYU_DEEPL_KEY` or put the key in `config.json` under `deepl`.
- For voice playback, install FFmpeg and Opus. If the bot can't find Opus,
  set `MIYU_OPUS_LIBRARY` to its full path.

By default discord.py looks up the application owners. A nonempty
`owner_ids` list overrides them. Miyu runs Python from `scripts.yaml`
at startup even when owner commands are disabled. Only use scripts you
trust. Keep `scripts.yaml`, `config.json` and `.env` out of Git.

## Local PostgreSQL

Miyu uses `miyu.sqlite3` by default. For PostgreSQL 17, copy
[.env.example](.env.example) to `.env` and set `POSTGRES_PASSWORD` to a random
alphanumeric password. Docker Compose exposes the database on `127.0.0.1:55432`.

```sh
docker compose up -d --wait db
uv run --locked --env-file .env python init_db.py
uv run --locked --env-file .env python main.py
```

Compose reads `.env` automatically. Pass `--env-file .env` to `uv run` so
Miyu and the migration commands use the same `MIYU_DATABASE_URL`.
`docker compose stop db` stops PostgreSQL and preserves the data.

### Changing a model

For production or an existing Aerich database, follow
[Schema changes](DEPLOY.md#schema-changes).

After editing a model, generate a Tortoise migration locally.
Omit `--env-file .env` for SQLite.

```sh
uv run --locked --env-file .env python -m tortoise makemigrations models -n describe_change
uv run --locked --env-file .env python -m tortoise migrate --dry-run
```

Review the plan and the new file in `miyu_bot/bot/migrations/` before running
`uv run --locked --env-file .env python -m tortoise migrate`.
Never replay the old Aerich SQL in `migrations/models/` or reverse
`0001_initial` on a populated database. Both can drop tables.

## Animated cards

The example `card_art_url` points to the hosted videos and viewers.
Each region's `card-art.json` takes precedence over `card-art/index.json`.
Miyu can attach a matching local MP4 when Discord allows it.
Set `card_art_url` to `""` and restart to use only the local cache.

### Rendering a card

The [renderer](https://github.com/qwewqa/d4dj-utils/blob/master/docs/card-art.md)
needs OpenGL 3.3 or newer (EGL on Linux) and FFmpeg with `libx264`.
For JP, put the card bundle, `premium_card_shared`, `live_notes_shared` and
any referenced effects in `assets/jp/AssetBundles/Android/`.

```sh
uv run --locked --group render python render_card_art.py --region jp 040110001
```

Look in `card-art/` for the 30-second video and standalone viewer.
Cards with a birthday frame get a second video. Restart the bot or reload
its assets, then try `cards $animated $jp`.

### Sparse checkouts

Set `--bundle-root` to the directory containing the `jp/` and `en/` bundles.
Masters still come from `assets/`. This example extracts the JP bundles
for one card without changing the checkout. A partial clone may download
the files.

```sh
bundles=$(mktemp -d)
git -C assets ls-files -z -- \
  'jp/AssetBundles/Android/ondemand_premium_card_040110001' \
  'jp/AssetBundles/Android/premium_card_shared' \
  'jp/AssetBundles/Android/live_notes_shared' |
  git -C assets checkout-index --ignore-skip-worktree-bits --prefix="$bundles/" -z --stdin
uv run --locked --group render python render_card_art.py --bundle-root "$bundles" --region jp 040110001
```

You can remove the temporary directory after rendering.

### Rebuilding the cache

Use `--all` in place of card IDs after a master update. It removes
ineligible cards from the index. Each worker uses one graphics context
and four encoder threads. Increase `--jobs` to run more than one worker
per batch. Run one batch at a time in each output directory.

Rerun a failed batch to reuse completed files. A failed render keeps the
previous entry. Use `--force` to replace a damaged file. After a successful
rebuild and reload, `uv run --locked python render_card_art.py --prune`
removes unused videos and pages from the local cache.

Bump `ENCODER_VERSION` when changing the encoding settings. With FFmpeg
and ffprobe installed, run
`MIYU_TEST_FFMPEG=1 uv run --locked pytest -q tests/test_card_art.py`.

## Help site

```sh
uv run --locked --group docs mkdocs build --strict
uv run --locked --group docs mkdocs serve
```

To regenerate command pages from game data, run
`uv run --locked python gen_help_docs.py` and review the changes before
publishing.
