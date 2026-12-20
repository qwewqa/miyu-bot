# Deploying Miyu

**[Update JP or EN assets](#publishing)** · [Apply published data](#apply-published-data) · [Deploy code](#deploy-code) · [Host setup](#host-setup) · [Recovery](#recovery)

## Publishing

Run these commands from `miyu-next` after [publisher setup](#publisher-setup). Use the latest [asset hash](#asset-hash) for `ASSET_HASH`, `jp` or `en` for `REGION` and the bucket name without `s3://` for `BUCKET_NAME`.

### Update a region

Check that `assets/` (the `miyu-data` checkout) is clean on `master` with no unpushed commits, then pull. [Resume an interrupted update](#interrupted-runs-and-push-conflicts) without pulling.

```sh
git -C assets status --untracked-files=all
git -C assets pull --ff-only origin master
```

Gradle downloads and converts the game data, then uploads card animations.

```sh
sh gradlew updateAssets --args="ASSET_HASH REGION" -PcardArtBucket=BUCKET_NAME
```

Wait for `N to render and upload` and `BUILD SUCCESSFUL`. Zero is fine. If the count is missing, [check the publisher](#interrupted-runs-and-push-conflicts) before continuing.

### Static exports

Preview the upload of static images from `assets/docs/` to the bucket root.

```sh
aws s3 sync assets/docs/ s3://BUCKET_NAME/ --size-only --no-follow-symlinks --dryrun
```

If the preview lists uploads, check that they're all expected images under `music_jacket/` or `ondemand/`, then sync. Never add `--delete`. It could erase videos and older charts.

```sh
aws s3 sync assets/docs/ s3://BUCKET_NAME/ --size-only --no-follow-symlinks
```

### Push the data

```sh
git -C assets add -- REGION docs
git -C assets status --untracked-files=all
```

Check that all changes are staged under `REGION/` or `docs/`. Skip the commit and push if the checkout is clean and up to date.

```sh
git -C assets commit -m "ASSET_HASH REGION"
git -C assets push origin master
git -C assets rev-parse HEAD
```

Save the commit ID after the push succeeds. If both regions changed, [repeat the update](#update-a-region) with the other region and hash. Apply the final commit once.

If another maintainer deploys, send them the regions, the final commit ID and a card or song to check.

## Routine updates

These commands need a running release. For a new host or a switch from the old installation, see [First deployment](#first-deployment). If a data update requires [new code](#deploy-code), deploy the code first.

### Apply published data

Run this from `miyu-bot`, replacing `miyu-prod` with your [SSH alias](#local-setup). The host fetches the latest `master` and restarts the bot if the data changed.

```sh
python deploy.py miyu-prod data
```

Compare the ID after `Discord ready with data` with the published commit. If you see `Data is current`, use the ID on the first line. [Check the deployment](#wrong-commit-or-failed-restart) if the IDs differ or the bot fails to restart.

In Discord, check a changed card or song for each region you updated.

### Deploy code

With the [code checkouts](#code-checkouts) ready, run `check` from `miyu-bot`.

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

## Asset tools and retries

### Asset hash

Use the 40 hexadecimal characters from the latest `d4dj-version-checker` report for your region. Check recent updates with `git -C assets log -5 --oneline` from `miyu-next`. Gradle accepts older hashes, so confirm the report is current.

If you need a fresh report, build the checker in `d4dj-rpc` with the .NET 6 SDK and `dotnet build d4dj-version-checker -c Release`. **Every run prints credentials.** A missing config or token also creates a game account. Keep the output private and config files out of Git.

Run it beside the DLL and your existing `config_jp.msgpack` or `config_en.msgpack`. Pass only `jp` or `en` to avoid posting to a webhook.

```sh
dotnet d4dj-version-checker.dll REGION
```

Copy the value after `Version Hash` without the revision in parentheses.

### Interrupted runs and push conflicts

From `miyu-next`, retry the same region and hash without pulling again. If you stopped Gradle mid-update, remove only the `.update-*` files it left at the root of `assets/`.

| Problem | What to do |
| --- | --- |
| Download or conversion failed | Fix the error and rerun [`updateAssets`](#update-a-region). |
| `Skipped stamp audio` | Check `vgmstream-cli` and the WAV files under `assets/REGION/plain/voice/stamp/`. |
| No animation count or failed upload after `Asset update complete.` | Check the bucket setting and [retry the animations](#publish-animations-separately). A blank bucket skips publishing. |
| Most animations need uploading unexpectedly | Stop and check the bucket, renderer revisions and shared bundles. [Preview the upload](#publish-animations-separately) before retrying. |
| Unexpected files in the static preview | Compare with `git -C assets status --short --untracked-files=all -- docs`. Check for tracked files missing from S3 and remove stray files such as `.DS_Store` from `docs/`. |
| Static sync failed | Repeat the [sync](#static-exports) before pushing. |

A failed push can leave `master` ahead even with a clean checkout. Check `git -C assets log -1 --oneline` and retry `git -C assets push origin master`. If someone pushed first, inspect their changes. Never force-push.

```sh
git -C assets fetch origin master
git -C assets log --stat HEAD..FETCH_HEAD
```

For independent changes, run `git -C assets rebase FETCH_HEAD`, review the result and push again. Use the new commit ID. If the updates overlap, move `assets/` outside the repositories, [clone a fresh copy](#publisher-setup) and check the latest report before repeating the update.

### Wrong commit or failed restart

If the host reports a different commit ID, confirm the push reached `origin/master` and check for a newer push. For a failed restart, see [Recovery](#recovery).

### Publish animations separately

For a retry, keep the files Gradle wrote. For a first upload or a renderer change, [update the checkout](#update-a-region) through the pull step. Preview from `miyu-bot`.

```sh
uv run --locked --group render python publish_card_art.py ../miyu-next/assets REGION --bucket BUCKET_NAME --dry-run
```

Check the counts and rerun without `--dry-run`. The publisher reuses completed uploads and writes `REGION/card-art.json` only on success. Ask the bucket administrator to fix damaged objects.

After a retry, return to [Static exports](#static-exports). For a rebuild, run each affected region and stage only the changed indexes from `miyu-next`. On the first upload, publish both regions and sync the [static images](#static-exports) for a new bucket.

```sh
git -C assets add -- jp/card-art.json en/card-art.json
git -C assets status --untracked-files=all
```

If the indexes changed, commit them with a description of the rebuild, push `master` and [apply the data](#apply-published-data).

## Local setup

`deploy.py` uses OpenSSH and the Python 3.8+ standard library. Substitute `python3` or `py` for `python` if needed. Use the agreed `miyu-bot` revision. Check for local edits to `deploy_host.py` because `data` and `activate` send that file directly.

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

Keep `miyu-next`, `miyu-bot` and `d4dj-utils` side by side at the release revisions. Gradle uses the local renderer, so set aside unpublished code changes. Publishing needs no bot token, chart extension or SSH access to the host.

From `miyu-next`, clone the private `miyu-data` repository using its Git URL for `MIYU_DATA_URL`. You need push access to `master` and a full working tree with `jp/`, `en/` and `docs/`. A shallow clone works.

```sh
git clone -b master MIYU_DATA_URL assets
```

The first run downloads missing audio and video files that Git ignores. The bot's older `update_assets.py` and `export_assets.py` scripts use a different layout.

- Install JDK 17 and put `vgmstream-cli` and `pngquant` on `PATH`. On Windows use `.\gradlew.bat` in place of `sh gradlew`.
- Install `uv`, FFmpeg with `libx264` and OpenGL 3.3 or newer (EGL on Linux).
- Use AWS CLI v2 with `s3api put-object --if-none-match` support. Configure your AWS credentials and the bucket's region. Set `AWS_PROFILE` for a named profile.
- You need `s3:ListBucket` on the bucket and `s3:PutObject` on `card-art/*`, `music_jacket/*` and `ondemand/*`. For animations alone, both permissions can be limited to `card-art/`.

To test the converters, set `MIYU_TEST_CONVERTERS=1` and run `sh gradlew test --rerun-tasks`. If you set `ORG_GRADLE_PROJECT_cardArtBucket` to the bucket name, you can omit `-PcardArtBucket=BUCKET_NAME` from `updateAssets`.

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
