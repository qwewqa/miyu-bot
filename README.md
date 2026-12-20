# Miyu Bot

A Discord utility bot for D4DJ Groovy Mix. See the [command guide](https://miyu-docs.qwewqa.xyz/) or [invite the public bot](https://discord.com/api/oauth2/authorize?client_id=789314370999287808&permissions=388160&scope=bot).

See [Deploying Miyu](DEPLOY.md) for the manual release command, host setup and rollback.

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

### Animated card art

Use `cards $animated` to list cards with a playable video in the selected region. **Animated** sends a 30-second MP4 in a separate message. The bot attaches a local copy when permissions and the upload limit allow it. Otherwise it links to the hosted video. The same message can link to the interactive viewer and a second video with the birthday frame.

#### Publishing with regional updates

For routine JP or EN updates, follow `miyu-next/README.md` for the Gradle task, static exports, and `miyu-data` commit. Publishing needs no SSH access to the bot host. A maintainer with host access can then [apply the data](DEPLOY.md#routine-updates).

For an initial upload, a retry, or a renderer change, run `publish_card_art.py` from `miyu-bot`. You need `uv`, the [rendering tools](#rendering-a-local-cache), and a current AWS CLI v2 with `s3api put-object --if-none-match` support.

Configure the bucket's region and set `AWS_PROFILE` for a named profile. Your AWS identity needs `s3:ListBucket` on the bucket and `s3:PutObject` on `card-art/*`. If you publish only animated cards, you can limit listing to the `card-art/` prefix.

For an initial upload or a renderer change, check that `../miyu-next/assets` is clean on `master` with no unpushed commits and run `git -C ../miyu-next/assets pull --ff-only origin master`. Skip the pull when retrying an interrupted update.

Run once per affected region, replacing `BUCKET_NAME` with the S3 bucket name and `jp` with `en` for EN. A shared bundle change can affect every card that uses it. Preview counts first with `--dry-run`.

```sh
uv run --locked --group render python publish_card_art.py ../miyu-next/assets jp --bucket BUCKET_NAME --dry-run
```

Run without `--dry-run` to publish. The count line prints before rendering starts, so wait for the command to exit cleanly.

```sh
uv run --locked --group render python publish_card_art.py ../miyu-next/assets jp --bucket BUCKET_NAME
```

The script compares the bundles, dependencies, and render settings against `card-art/`, renders missing files, verifies uploads, and writes `jp/card-art.json` or `en/card-art.json`. Existing Discord links keep working.

If publishing fails, the previous index stays intact. Rerun before committing `miyu-data`. Completed uploads are reused even with an empty local cache.

For an initial upload, publish both regions and commit both indexes together. For a renderer change, commit the affected indexes. Push `master` from `../miyu-next/assets` and send the commit ID from `git -C ../miyu-next/assets rev-parse HEAD` to the maintainer applying the data.

#### Serving hosted cards

Set `card_art_url` in the bot's `config.json` to the public directory, for example `https://miyu-data.qwewqa.xyz/card-art/`. Restart after changing configuration. For each regional update, [deploy the data](DEPLOY.md#routine-updates). On hosts without `deploy.py`, pull the masters and indexes together and reload the bot's assets. Include `/jp/card-art.json` and `/en/card-art.json` in sparse checkouts. The bot needs no AWS credentials, renderer or local media for hosted playback.

The published index takes precedence for its region. The bot can still attach matching MP4s from `card-art/`. With no published index for a region it uses the local `card-art/index.json` and available files. In that case, set the URL only if you have also hosted the local files. An empty or absent `card_art_url` enables local attachments only.

#### Rendering a local cache

Use a machine with OpenGL 3.3 or newer (EGL on Linux), FFmpeg with `libx264`, and the matching regional game data. Under each region's `AssetBundles/Android/`, include `ondemand_premium_card_*`, `premium_card_shared` and `live_notes_shared`. Keep any other referenced effect bundles alongside them. If the bot uses a sparse checkout, `--bundle-root /path/to/data` can point to another parent of `jp/` and `en/`. Masters always come from `assets/`.

```sh
uv run --locked --group render python render_card_art.py --region jp 040110001
uv run --locked --group render python render_card_art.py --all --jobs 2
uv run --locked python check_bot.py --commands --reload-assets
```

For a sparse Git checkout, use a POSIX shell to export the card bundles without changing checkout patterns. Use a clean index that matches the masters. A partial clone may download the selected files. For a single card, replace the nine question marks with its zero-padded ID and pass that ID instead of `--all`.

```sh
bundles=$(mktemp -d)
git -C assets ls-files -z -- \
  '*/AssetBundles/Android/ondemand_premium_card_?????????' \
  '*/AssetBundles/Android/premium_card_shared' \
  '*/AssetBundles/Android/live_notes_shared' |
  git -C assets checkout-index --ignore-skip-worktree-bits --prefix="$bundles/" -z --stdin
uv run --locked --group render python render_card_art.py --bundle-root "$bundles" --all
```

The temporary bundle directory can be removed after rendering. The bot only needs the generated files.

Start with one worker on a small machine. Each worker uses one graphics context and four encoder threads. Keep the inputs fixed during a run and use one producer per output directory. The producer shares files across regions when the bundle, dependencies and relevant settings match.

Missing optional effects produce warnings. A failed job leaves its previous entry in place, and the batch exits with an error. Rerun the command to reuse completed files. Use `--force` for damaged files. After a master update, run `--all` to remove ineligible entries from the index.

#### Videos and viewer

Both video variants are silent H.264 at 1528 × 1016 and 30 fps. They use Level 4.0, BT.709, 4:2:0 chroma, CRF 20, the animation tune and a 48 MiB ceiling. A clip can cut on replay because the animation tracks have independent clocks. The videos omit live widgets.

Each HTML file contains a standalone WebGL 2 player and the card's textures and motion. It plays continuously at the browser's refresh rate. Save it from the viewer to play offline. NV clocks use device time. Settings show the available overrides for the card, including the date, watch, birthday frame, weather and gauges. Unavailable account and weather data stay blank or show the card's unavailable indicator until set manually.

In one build, 2,380 JP and EN entries shared 1,297 standard videos, 36 birthday videos and 1,297 pages. The videos used 23.1 GiB and the pages used 4.5 GiB. Only 144 standard videos fit a 10 MiB upload limit. For most cards, Discord users need the hosted link.

For manual hosting, copy the MP4 and HTML files under their original names. Serve them as `video/mp4` and `text/html; charset=utf-8`. Allow inline scripts and styles and enable HTML compression. Keep the indexes private.

When moving a local cache, copy `index.json` last. After a successful local rebuild and reload, `uv run --locked python render_card_art.py --prune` removes files outside the local index. It never removes S3 objects.

Keep the generated directory out of Git. A rebuild with new settings needs space for both generations until pruning. Bump `ENCODER_VERSION` when changing the encoder recipe. With FFmpeg and ffprobe installed, run `MIYU_TEST_FFMPEG=1 uv run --locked pytest -q tests/test_card_art.py` to verify the output format.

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

`0001_initial` creates the seven application tables. Before marking it as applied on an existing Aerich database, restore a backup in isolation and verify that the schema matches the baseline. `0002_channel_loop_index` adds an index on `channel.loop`. Never reverse `0001_initial` against retained data.

## Documentation

```sh
# Optional, rewrites the generated command pages using local data
uv run --locked python gen_help_docs.py
uv run --locked --group docs mkdocs build --strict
uv run --locked --group docs mkdocs serve
```

Review generated page changes before publishing. The help site and the Discord process have separate release steps.

Questions are welcome in the [bot server](https://discord.gg/TThMwrAZTR).
