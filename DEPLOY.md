# Deploying Miyu

| Task | What you need |
| --- | --- |
| [Apply published game data](#apply-published-data) | `miyu-bot` and [SSH access](#local-setup) |
| [Deploy code](#deploy-code) | SSH and the [bot, library and chart extension](#code-checkouts) |
| [Publish JP or EN assets](#publishing) or [rebuild animations](#publish-animations-separately) | [Publisher setup](#publisher-setup), including write access to `miyu-data` and S3 |
| [Set up a host](#host-setup) and [start the first release](#first-deployment) | Host administrator and database access |
| [Apply migrations](#schema-changes) | Code deployment access and the database migration login |
| [Check the service](#service-status) or [recover a failed update](#recovery) | SSH and, for logs, access to the system journal |

## Routine updates

Run `deploy.py` from `miyu-bot` on your workstation. Substitute your SSH alias for `miyu-prod`. The `data`, `check` and `code` commands require an active release. For a new host or a switch from the old installation, start with [host setup](#host-setup).

### Apply published data

Wait for the publisher to send the region and `miyu-data` commit ID. If the new masters need a code change, deploy compatible code first.

```sh
python deploy.py miyu-prod data
```

The host fetches the latest `master` and checks that it can fast-forward. Both regions must have `Master/CardMaster.msgpack` and `card-art.json`. The bot stays online until the merge.

Compare the ID after `Discord ready with data` with the one you received. If you see `Data is current`, the bot kept running and the first line gives the ID. If the IDs differ, check with the publisher for a newer push. Try the changed cards or songs in Discord.

### Deploy code

```sh
python deploy.py miyu-prod check
```

`check` builds the archive locally and prints the three source commits, active release and data revision. It checks the unit, checkout and presence of configuration files without changing the host or testing credentials.

Compare the commits with the ones approved for deployment. `code` and `stage` upload local commits, including unpushed ones. Release names end in `-BOT_COMMIT-LIBRARY_COMMIT`, with 12 characters per ID. Substitute the active bot commit below. Run `git fetch origin` if it's missing locally.

```sh
git diff --stat OLD_BOT_COMMIT HEAD -- .python-version miyu_bot/bot/migrations
```

If the Python pin changed, [install it on the host](#python-on-the-host). For pending migrations, follow [Schema changes](#schema-changes). With no migrations due, deploy the code.

```sh
python deploy.py miyu-prod code
```

The host builds the release while the bot runs, then stops it to switch `/opt/miyu/current` and restart. Wait for `Discord ready on RELEASE_NAME`, [check the service](#service-status) and share the release name and data commit with the other maintainers.

### Service status

Read the service state, release path and data commit even when the bot is stopped.

```sh
ssh miyu-prod "systemctl is-active miyu.service; readlink /opt/miyu/current || echo 'No release selected'; git -C /opt/miyu/data rev-parse HEAD"
```

After a restart, mention the bot with `info` in a test server and check what changed. For the first switch or a major update, check the other features too.

- Run `getpref user` and `chart SONG_ID`.
- Open `cards $animated $jp` and `cards $animated $en`. Choose **Animated** on a card, open the viewer and try a birthday video where available.
- From a test voice channel, try `play stamp NAME` with a voiced stamp. If scheduled leaderboards are enabled, check the next update.

After editing `/etc/miyu/miyu.env` or `/etc/miyu/config.json`, restart with `python deploy.py miyu-prod activate RELEASE_NAME`. Use the last component of the path printed by `readlink`. Adding `/etc/miyu/scripts.yaml` for the first time requires a new build to create its symlink.

## Publishing

Run one region at a time. JP and EN share `docs/`, some media and the `master` branch. The examples update JP. For EN, use the EN hash and substitute `en` for `jp` throughout, including the Git commands.

### Asset hash

The latest `d4dj-version-checker` report gives the asset hash followed by the region (`ASSET_HASH jp` or `ASSET_HASH en`). Use those 40 hexadecimal characters for Gradle. The host uses the Git commit ID you get after publishing.

Only run the checker if you need a fresh report. **Every run prints credentials.** A missing config or token also creates a game account. Keep the output private and the config out of Git.

To build the checker from `d4dj-rpc`, use the .NET 6 SDK and `dotnet build d4dj-version-checker -c Release`. Run it in the directory containing the DLL and your existing `config_jp.msgpack` or `config_en.msgpack`. Pass only the region to avoid posting to a webhook.

```sh
dotnet d4dj-version-checker.dll jp
```

Copy the value after `Version Hash`. Leave out the revision in parentheses.

### Update a region

After [publisher setup](#publisher-setup), work in `miyu-next`. The data lives in its own Git checkout under `assets/`. Don't run the bot's older `update_assets.py` or `export_assets.py` here. They expect a different directory layout.

```sh
git -C assets status --untracked-files=all
```

For a fresh update, check that `master` is clean with no unpushed commits. If resuming your own update for the same hash, skip the pull, remove only the `.update-*` files your run left at the root of `assets/` and retry the failed step.

```sh
git -C assets pull --ff-only origin master
```

Replace `ASSET_HASH` and `BUCKET_NAME`. On Windows use `.\gradlew.bat` in place of `sh gradlew`. You can omit `-PcardArtBucket=BUCKET_NAME` if `ORG_GRADLE_PROJECT_cardArtBucket` already holds the bucket name.

```sh
sh gradlew updateAssets --args="ASSET_HASH jp" -PcardArtBucket=BUCKET_NAME
```

`updateAssets` writes to `assets/jp/` and `assets/docs/`. After `Asset update complete.`, look for `jp: N cards, N files, N to render and upload` and wait for `BUILD SUCCESSFUL`. A blank bucket setting skips publishing even when Gradle succeeds. Unchanged media can leave `card-art.json` identical.

If the download or conversion failed, fix the error and rerun `updateAssets`. If the publisher failed or the count never appeared after `Asset update complete.`, [run the publisher directly](#publish-animations-separately).

### Static exports

Gradle leaves the static images on disk. From `miyu-next`, preview the sync of **only `assets/docs/`** to the bucket root. The filenames include a content hash, so `--size-only` avoids uploading unchanged files after a fresh clone.

```sh
aws s3 sync assets/docs/ s3://BUCKET_NAME/ --size-only --no-follow-symlinks --dryrun
git -C assets status --short --untracked-files=all -- docs
```

Expect `music_jacket/` and `ondemand/` paths. The preview calls both new files and replacements `upload`. Check unexpected paths against Git. A tracked export may be missing from S3. The AWS CLI also picks up ignored files such as `.DS_Store`. Move stray files out of `docs/` and preview again.

If the preview lists uploads, rerun without `--dryrun`. Never add `--delete`. That could erase `card-art/` and older charts.

```sh
aws s3 sync assets/docs/ s3://BUCKET_NAME/ --size-only --no-follow-symlinks
```

### Push the data

From `miyu-next`, review the checkout once both uploads have finished. If a sync failed, rerun it before committing.

```sh
git -C assets status --untracked-files=all
git -C assets diff --stat
```

Stop if the checkout is clean. If most of `jp/card-art.json` changed unexpectedly, check the bot and library revisions and whether a shared bundle changed.

For a regional update, stage the region and its exports together.

```sh
git -C assets add -- jp docs
```

For an animation-only rebuild, stage the changed indexes instead. Include both on the first upload.

```sh
git -C assets add -- jp/card-art.json en/card-art.json
```

Check the staged paths before committing.

```sh
git -C assets diff --cached --name-status
```

Use the hash and region as the commit message, or describe the rebuild for an animation-only change.

```sh
git -C assets commit -m "ASSET_HASH jp"
git -C assets push origin master
git -C assets rev-parse HEAD
```

After a successful push, send the region and commit ID to whoever will [apply the data](#apply-published-data). For two consecutive updates send the final ID. On a new host, check that revision during [first deployment](#first-deployment).

If someone pushed first, run `git -C assets fetch origin master` and inspect `git -C assets log --stat HEAD..FETCH_HEAD`. Never force-push.

- For independent changes, rebase your unpublished commit with `git -C assets rebase FETCH_HEAD`, review it and push again. Send the new ID.
- For overlapping updates, move your `assets/` checkout outside the repositories to preserve your commit. [Clone a fresh copy](#publisher-setup) at `miyu-next/assets` and redo the update from the new tip.

### Publish animations separately

For the first upload or a renderer change, do just the `status` and `pull` steps in [Update a region](#update-a-region). For a retry, keep the files from the interrupted run. Run the preview from `miyu-bot`.

```sh
uv run --locked --group render python publish_card_art.py ../miyu-next/assets jp --bucket BUCKET_NAME --dry-run
```

Check the counts, then rerun without `--dry-run`. The counts print before rendering starts, so wait for the command to exit successfully.

The publisher reuses completed uploads in S3 under `card-art/`, renders missing files and verifies upload sizes. It replaces `jp/card-art.json` only on success. Report empty or damaged objects to the bucket administrator. Rerunning the publisher won't replace them.

- For a regional retry, return to [Static exports](#static-exports) in `miyu-next`.
- For a first upload, run both regions and sync the [static exports](#static-exports) if the bucket is new. Then [push both indexes](#push-the-data) together.
- For a renderer change, run each affected region and [push the changed indexes](#push-the-data).

## Local setup

`deploy.py` uses OpenSSH and the Python 3.8+ standard library. On macOS, Linux or Windows, substitute `python3` or `py` for `python` if needed. Use the agreed `miyu-bot` revision. Check for local edits to `deploy_host.py` because `data` and `activate` send that file directly.

Give the host administrator your SSH public key. Each maintainer uses a separate key. Ask for the hostname and host key fingerprint, then add an alias to `~/.ssh/config` with your own key path.

```sshconfig
Host miyu-prod
    HostName bot.example.com
    User deploy
    IdentityFile ~/.ssh/id_ed25519_miyu
    IdentitiesOnly yes
    ServerAliveInterval 30
```

Run `ssh miyu-prod "id -un"` and compare the fingerprint before accepting the key. Expect `deploy`. Load passphrase-protected keys into `ssh-agent`. The script disables prompts and agent forwarding. You can now run `data` and `activate` with just the bot checkout.

### Code checkouts

For `check`, `stage` and `code`, clone `d4dj-utils` beside `miyu-bot`. Check out the release commits and use Git credentials with access to the private `d4dj-extended` repository. From `miyu-bot`, fetch the pinned submodule each time you change library revisions. Leave off `--recursive` to skip the old asset archive.

```sh
git -C ../d4dj-utils submodule update --init -- d4dj_utils/extended
```

Commit or set aside changes in all three checkouts, including untracked files. You can leave top-level `.idea/` and `.vscode/` settings alone. The archive includes only `__init__.py` and `chart/` from the extension. Local credentials, assets and videos stay on your machine.

### Publisher setup

Keep `miyu-next`, `miyu-bot` and `d4dj-utils` side by side at the release revisions. Publishing needs no chart extension, bot token or SSH access to the bot host.

From `miyu-next`, clone the private `miyu-data` repository using its Git URL for `MIYU_DATA_URL`. You need push access to `master` and a full working tree with `jp/`, `en/` and `docs/`. A shallow clone works. The first run downloads missing audio and video files that Git ignores.

```sh
git clone -b master MIYU_DATA_URL assets
```

- Install JDK 17 and put `vgmstream-cli` and `pngquant` on `PATH`. To test the converters, set `MIYU_TEST_CONVERTERS=1` and run `sh gradlew test --rerun-tasks`.
- Install `uv`, FFmpeg with `libx264` and OpenGL 3.3 or newer (EGL on Linux).
- Use AWS CLI v2 with `s3api put-object --if-none-match` support. Get the bucket name and region, configure the region and set `AWS_PROFILE` if you use a named profile. You need `s3:ListBucket` on the bucket and `s3:PutObject` on `card-art/*`, `music_jacket/*` and `ondemand/*`. For animations alone, both permissions can be limited to the `card-art/` prefix.

### Python on the host

Use the version in `miyu-bot/.python-version` for `VERSION`. Run this from the workstation before the first build and whenever the pin changes.

```sh
ssh miyu-prod "umask 022 && UV_PYTHON_INSTALL_DIR=/opt/miyu/python uv python install VERSION"
```

## Host setup

On Linux, install systemd, sudo, Git, tar, Python 3.8 or later, uv, FFmpeg, Opus and the PostgreSQL client tools. Keep the existing bot and its unit in place while preparing a replacement.

### Accounts and data

1. Create the `deploy` login and a separate `miyu` service user and group. Set `/opt/miyu` and `/opt/miyu/releases` to `deploy:miyu`, mode `0750`.
2. Add each maintainer's public key on its own line in `~deploy/.ssh/authorized_keys`. Anyone with this login can deploy code that runs with the bot token.
3. Finish [local SSH setup](#local-setup). Check that `ssh miyu-prod "uv --version"` works in a non-interactive session, then [install Python](#python-on-the-host).
4. Register a separate SSH key for `deploy` as a read-only deploy key on `miyu-data`. Verify the Git host key. As `deploy`, clone `master` into `/opt/miyu/data` or link that path to the new checkout on the data volume. Include complete `jp/` and `en/` directories. You can omit `docs/`.
5. Give `miyu` read and directory traversal access to the releases, Python installation and data. New files use `umask 022`. Protect the data directory or its symlink target with `deploy:miyu`, mode `0750`. Keep the checkout's `.git` directory private to `deploy`, mode `0700`.

Check free space and inodes with `df -h /opt/miyu/data` and `df -i /opt/miyu/data` before large updates. If two checkouts share hard links, let Git replace files. Editing them in place or changing their permissions affects both copies.

When removing a maintainer's access, review the remaining SSH keys and rotate the repository key.

Use `visudo` to grant `deploy` these two commands. Match the path from `command -v systemctl`.

```sudoers
deploy ALL=(root) NOPASSWD: /usr/bin/systemctl start miyu.service, /usr/bin/systemctl stop miyu.service
```

### Configuration

Use PostgreSQL with a migration login that can create and alter the application tables. Create a separate non-superuser login for the bot. Apply the [application grants](#application-grants) after the tables exist.

Create `/etc/miyu` as root, mode `0711` so both accounts can traverse it. Prepare the files before staging and keep them out of Git.

- `miyu.env` belongs to root, mode `0600`. Set `MIYU_BOT_TOKEN`, `MIYU_EXPECTED_BOT_ID` (the numeric Discord application ID) and `MIYU_DATABASE_URL` for the bot login. Use one `NAME=value` per line. Optional settings include `MIYU_DEEPL_KEY` and the full library path in `MIYU_OPUS_LIBRARY`.
- Copy `miyu-bot/config.example.json` to `/etc/miyu/config.json` as `root:miyu`, mode `0640`. Leave the token empty. Set `sync` to `false` and omit `test_guild_id`. Enabling sync without a test guild publishes global commands. Review `owner_ids`. Set `leaderboard_loop` explicitly, since leaving it unset enables scheduled posts.
- Optional `scripts.yaml` runs Python at startup even when owner commands are disabled. Review it before installing it as `root:miyu`, mode `0640`.

In `config.json`, set `card_art_url` to the public directory, for example `https://miyu-data.qwewqa.xyz/card-art/`. Serve MP4s as `video/mp4` and pages as `text/html; charset=utf-8`. Allow the viewers' inline scripts and styles. Only the publisher needs AWS credentials. Keep `card-art.json` in the private data checkout.

### Systemd unit

Save `miyu.service` outside systemd's unit directories until [activation](#activate-the-release). Keep the runtime and data outside home directories. If `/opt/miyu/data` is a symlink to another volume, set `RequiresMountsFor` to the absolute path of the checkout on that volume.

```ini
[Unit]
Description=Miyu Discord Bot
After=network-online.target postgresql.service
Wants=network-online.target
RequiresMountsFor=/opt/miyu/data

[Service]
Type=notify
NotifyAccess=main
User=miyu
Group=miyu
WorkingDirectory=/opt/miyu/current/miyu-bot
EnvironmentFile=/etc/miyu/miyu.env
ExecStart=/opt/miyu/current/miyu-bot/.venv/bin/python -Bu main.py
TimeoutStartSec=240
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
UMask=0077
ProtectHome=yes

[Install]
WantedBy=multi-user.target
```

If the old data checkout stays on the same host, add `InaccessiblePaths=-/path/to/old/checkout` under `[Service]`. Substitute the old checkout's path. Leave the shared mount and the new checkout accessible.

### First deployment

After [host setup](#host-setup), confirm that `miyu-data` has `Master/CardMaster.msgpack` and `card-art.json` in both `jp/` and `en/`. If the indexes are missing, [publish both regions](#publish-animations-separately).

As `deploy`, check that `git -C /opt/miyu/data status -sb` shows a clean `master`. Update the **inactive** checkout and compare `HEAD` with the publisher's commit. The `data` command needs a running release.

```sh
git -C /opt/miyu/data pull --ff-only origin master
git -C /opt/miyu/data rev-parse HEAD
```

When replacing an existing bot, save the unit, drop-ins, launch script, source, configuration and game data for rollback. Never run two bots with the same production token.

[Stage and rehearse](#stage-and-rehearse) while the old bot runs. At cutover, [stop the bot](#stop-the-bot), [migrate the database](#migrate-the-database), [check the grants](#application-grants) and [activate the release](#activate-the-release). For a new bot with an empty database, stage the release and go straight to migration.

## Schema changes

`deploy.py` never runs migrations. Rehearse the change with the database administrator and confirm whether the previous release can use the new schema.

### Stage and rehearse

From `miyu-bot`, build the release without restarting the bot. Save the name after `Staged` as `RELEASE_NAME`.

```sh
python deploy.py miyu-prod stage
```

For an existing database, take a backup in a new private directory. Run these commands as a database operator. Use the actual database host, owner and name. Let the PostgreSQL tools prompt for credentials.

```sh
umask 077
pg_dump -Fc -h DB_HOST -U DB_OWNER -d DB_NAME -f miyu.dump
pg_restore --list miyu.dump
```

Restore into an empty database on an isolated test server. Check the destination before running the restore.

```sh
pg_restore --exit-on-error --no-owner --no-privileges -h TEST_HOST -U TEST_OWNER -d TEST_DB miyu.dump
```

This restore makes `TEST_OWNER` the table owner. Before downtime, check `\dt` in `psql` on the original database. The migration login needs to own the tables or be able to act as their owner. Resolve any mismatch with the database administrator while preserving the old bot's access.

Run the [migration](#migrate-the-database) and [grants](#application-grants) against the copy. Use the staged release or install the same commits on the test server with `uv sync --locked` from `miyu-bot`. Compare row counts per table before and after, and test the application login.

### Stop the bot

When replacing a legacy installation, have the administrator stop and disable the old unit, even if it also uses the name `miyu.service`. For later migrations, stop the current release from your workstation.

```sh
ssh miyu-prod "sudo -n systemctl stop miyu.service"
```

Confirm `systemctl is-active miyu.service` reports `inactive` on the host, substituting the old name if needed. With writes stopped, repeat the backup and listing in a new directory, record row counts and keep an encrypted copy off the host.

### Migrate the database

Use a private Bash session as `deploy` in `/opt/miyu/releases/RELEASE_NAME/miyu-bot`, or the matching test checkout for rehearsal. Enter the migration login's PostgreSQL URL at the hidden prompt. Keep it out of shell history, process arguments and the service environment. An unset URL makes the app use SQLite.

```sh
read -rs -p 'Migration URL ' MIYU_DATABASE_URL
```

```sh
export MIYU_DATABASE_URL
case "$MIYU_DATABASE_URL" in
  postgres://*|postgresql://*) .venv/bin/python -B -m tortoise history ;;
  *) echo 'Stop and set a PostgreSQL migration URL' ;;
esac
```

Continue only after `history` succeeds. In `psql` on the same database, check `\conninfo` and `\dt`. If the tables and migration history don't match one of these cases, stop.

- **Empty database.** Go straight to the dry run. Tortoise creates the application tables.
- **Tortoise already lists `0001_initial`.** Go to the dry run even if the old `aerich` table is still present. Expect only pending migrations, or `No migrations to apply` if the schema is current.
- **Aerich only.** Before recording the baseline, check `SELECT id, version FROM aerich ORDER BY id;` for 25 rows ending in `24_20210718115245_update.sql`. Compare the seven application tables in `\d public.*` with the following SQL.

```sh
.venv/bin/python -B -m tortoise sqlmigrate models 0001_initial
```

Compare types, defaults, nullability, keys and indexes. Aerich uses a unique index for `commandusagecount(guild_id, name, date)` where the new schema has a unique constraint. Stop on any unexplained difference or uncertain history. **Only for a matching Aerich database without a Tortoise baseline**, record the migration without creating tables.

```sh
.venv/bin/python -B -m tortoise migrate models 0001_initial --fake
```

For every installation, review the plan before applying it.

```sh
.venv/bin/python -B -m tortoise migrate --dry-run
```

On an empty database, expect `0001_initial` and `0002_channel_loop_index`. After the Aerich baseline, only `0002_channel_loop_index` remains. It adds an index on `channel.loop`. Inspect pending SQL with `.venv/bin/python -B -m tortoise sqlmigrate models MIGRATION_NAME` before applying the plan you rehearsed.

```sh
.venv/bin/python -B -m tortoise migrate &&
  .venv/bin/python -B -m tortoise history &&
  .venv/bin/python -B -m tortoise migrate --dry-run
unset MIYU_DATABASE_URL
```

Verify the expected history, index and row counts. The second dry run should report `No migrations to apply`. Never reverse `0001_initial` on a populated database or replay `migrations/models/*.sql`. Some of those scripts drop tables.

### Application grants

Have the database administrator run these grants in `psql` as the owner of each object or a role with grant privileges. Replace `DB_NAME` and `BOT_ROLE` with the database name and bot login. Review the grants when adding tables.

```sql
GRANT CONNECT ON DATABASE DB_NAME TO BOT_ROLE;
GRANT USAGE ON SCHEMA public TO BOT_ROLE;
GRANT SELECT, INSERT, UPDATE ON TABLE
    public.channel, public.guild, public."user", public.collectionentry,
    public.gachastate, public.commandusagecount, public.generalusagecount
    TO BOT_ROLE;
GRANT USAGE ON SEQUENCE
    public.channel_id_seq, public.guild_id_seq, public.user_id_seq,
    public.collectionentry_id_seq, public.gachastate_id_seq,
    public.commandusagecount_id_seq, public.generalusagecount_id_seq
    TO BOT_ROLE;
```

Reconnect as the bot login and run `SELECT 1 FROM public.commandusagecount LIMIT 1;`. An empty result is fine.

### Activate the release

On the first deployment only, have the administrator move any legacy `miyu.service.d` overrides aside, install the [prepared unit](#systemd-unit) as `/etc/systemd/system/miyu.service` and enable it without starting it.

```sh
sudo systemctl daemon-reload
sudo systemctl enable miyu.service
systemctl show miyu.service -p Type -p User -p WorkingDirectory -p DropInPaths
```

Check for `Type=notify`, user `miyu`, working directory `/opt/miyu/current/miyu-bot` and no unexpected overrides. From `miyu-bot` on the workstation, start the staged release.

```sh
python deploy.py miyu-prod activate RELEASE_NAME
```

Wait for `Discord ready on RELEASE_NAME` and [check the service](#service-status). If activation fails after a manual stop, the bot stays stopped. Check [recovery](#recovery) before restarting.

## Recovery

After a disconnect or Ctrl-C, [check the service](#service-status) before retrying. The host may finish the switch. If you see `Another deployment is in progress`, wait for that run to finish.

| Last message | What to check |
| --- | --- |
| Build failed before `Starting` | The running release stayed in place. A failed build can leave a directory in `/opt/miyu/releases`. |
| `Restored the previous state` | The script restored the old release or data. It only restarts a service that was running before the command. |
| `Rollback also failed` | Inspect the unit, release link and checkout before starting anything. A partial merge can block both rollback and activation. |

Ask a host administrator to check `systemctl status miyu.service` and `journalctl -u miyu.service -n 100 --no-pager`. As `deploy` on the host, inspect the checkout and releases.

```sh
git -C /opt/miyu/data status -sb
readlink /opt/miyu/current
ls /opt/miyu/releases
```

Stop a restart loop with `sudo -n systemctl stop miyu.service`. The script rolls data back with `git reset --keep` only on a clean checkout at the expected new commit. Investigate tracked changes before retrying.

- **Code.** [Activate](#activate-the-release) a known working release by name after confirming schema compatibility. Activation leaves the database and game data unchanged. Restore any faulty shared configuration separately.
- **Data.** Push a revert commit to `miyu-data` and [apply the data](#apply-published-data) again. If the bot can't start, confirm it's stopped. As `deploy`, [fast-forward the inactive checkout](#first-deployment) to the revert. Keep the code unchanged. Run `python deploy.py miyu-prod activate RELEASE_NAME` from your workstation using the last component of `readlink /opt/miyu/current`.
- **First switch.** Have the administrator stop and disable `miyu.service`, restore the original unit and drop-ins, reload systemd and re-enable the old unit. Verify the old installation, data and database compatibility before starting it. Account for newer writes before restoring a database backup.

When reclaiming space, keep the active release, a working fallback and the Python versions they use.
