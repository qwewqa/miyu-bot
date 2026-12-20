# Deploying Miyu

`deploy.py` never runs database migrations. For a [first deployment](#first-deployment) or a release that changes the schema, build with `stage`, migrate while the bot is stopped, then switch with `activate`.

For routine updates, run the appropriate command from `miyu-bot` on Windows, macOS or Linux. Replace `miyu-prod` with your SSH alias. These commands require a running service.

```sh
python deploy.py miyu-prod check
python deploy.py miyu-prod code
python deploy.py miyu-prod data
```

**Check** builds the package in memory and reports the active release and data revision. It makes no changes on the host.

**Code** uploads the commits checked out locally, including any you haven't pushed. The host installs locked dependencies and checks imports while the bot runs. It then stops the bot, switches `/opt/miyu/current` to the new release and starts the service.

**Data** fast-forwards the host's checkout to `origin/master`, so [publish the assets and push the prepared data](README.md#publishing-with-regional-updates) first. The script refuses a diverged history or a revision missing either region's `Master/CardMaster.msgpack` or `card-art.json`. It stops the bot for the merge and restarts it after checking the files on disk. An unchanged revision leaves the bot running.

After a restart, the command waits for Discord to connect.

## Local setup

Use Python 3.14 and OpenSSH. Configure an alias in `~/.ssh/config`.

```sshconfig
Host miyu-prod
    HostName bot.example.com
    User deploy
    IdentityFile ~/.ssh/id_ed25519_miyu
    IdentitiesOnly yes
    ServerAliveInterval 30
```

Verify the host key before adding it to `known_hosts`. Load passphrase-protected keys into `ssh-agent`. The script disables prompts and agent forwarding.

`code`, `stage` and `check` require Git, sibling `miyu-bot` and [d4dj-utils](https://github.com/qwewqa/d4dj-utils) checkouts and access to the [private extension](https://github.com/qwewqa/d4dj-utils#optional-extension). Check out the extension at the commit the library pins. Omit `--recursive` to skip its old asset archive.

```sh
git -C ../d4dj-utils submodule update --init -- d4dj_utils/extended
```

Commit or stash local changes first, including untracked files. The script ignores top-level `.idea/` and `.vscode/` settings. It packages the bot and library sources plus the extension's `__init__.py` and `chart/`. Local configuration, assets and cached videos stay on your computer.

`data` and `activate` need only the bot checkout, Python and SSH.

## Linux host

- Install systemd, sudo, Git, tar, uv, FFmpeg and Opus. The deployment helper needs system Python 3.8 or later. Check that `uv` is on the SSH session's PATH.
- Give the operator SSH access as `deploy`. Create a separate `miyu` service user and group. Set the owner, group and mode on `/opt/miyu` and `/opt/miyu/releases` to `deploy:miyu` and `0750`.
- Place the private `miyu-data` checkout at `/opt/miyu/data` or symlink it there. Use a clean `master` with complete `jp/` and `en/` directories, including both `card-art.json` files. You can omit `docs/`. The host needs no AWS credentials.
- Make `deploy` the owner of the checkout. Put a read-only key for the remote in `~deploy/.ssh`, verify the host key and test `git ls-remote origin` as `deploy`.
- Give `miyu` read and directory traversal access to the releases, Python installation and game data. New files use `umask 022`, so keep the data directory or symlink target under the same access restrictions as `/opt/miyu`.
- Use a PostgreSQL login with access to the application tables and sequences. Keep migration credentials separate.

Use `visudo` to grant just the two service commands. Adjust the executable path to match `command -v systemctl` on the host.

```sudoers
deploy ALL=(root) NOPASSWD: /usr/bin/systemctl start miyu.service, /usr/bin/systemctl stop miyu.service
```

As `deploy`, install the version pinned by `.python-version` (currently 3.14.11). Repeat this step whenever the pin changes.

```sh
(umask 022 && UV_PYTHON_INSTALL_DIR=/opt/miyu/python uv python install 3.14.11)
```

Prepare these files before staging. Allow both accounts to traverse `/etc/miyu`.

| File | Contents |
| --- | --- |
| `/etc/miyu/miyu.env` | Root-owned systemd environment file, mode `0600`. Set `MIYU_BOT_TOKEN`, `MIYU_EXPECTED_BOT_ID` and the application login's `MIYU_DATABASE_URL`. `MIYU_DEEPL_KEY` is optional. |
| `/etc/miyu/config.json` | Service-readable settings. Set `card_art_url` to the hosted directory. Set `sync` to `false`, omit `test_guild_id` and review `leaderboard_loop` and `owner_ids`. |
| `/etc/miyu/scripts.yaml` | Optional. Review as executable startup code before making it readable by the service. |

## Systemd unit

Use `/etc/systemd/system/miyu.service`. If the data directory is a symlink to a separate volume, set `RequiresMountsFor` to the mounted path.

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

[Install]
WantedBy=multi-user.target
```

## First deployment

1. Back up the existing service, configuration, data and PostgreSQL database. Rehearse the restore and [database migration](README.md#database-changes) on an isolated copy.
2. Run `python deploy.py miyu-prod stage`. Save the printed release name. Staging leaves the running service alone.
3. Stop the old bot and take a final backup. From `/opt/miyu/releases/RELEASE_NAME/miyu-bot`, export `MIYU_DATABASE_URL` with the migration role's credentials for that shell only. Repeat the rehearsed `.venv/bin/python -B -m tortoise` commands. For an existing Aerich database, verify the schema again before recording `0001_initial` as applied.
4. As a host administrator, save the old unit and installation for rollback, install the unit above, then run `sudo systemctl daemon-reload && sudo systemctl enable miyu.service`.
5. Run `python deploy.py miyu-prod activate RELEASE_NAME` with the name from step 2. Check both regions in Discord.

## Recovery

On startup failure, the script tries to restore the previous release and restarts it only if it was running beforehand. On a failed data update, it runs `git reset --keep` only if the checkout is clean at the expected revision. Inspect any partial merge before restarting.

After an SSH disconnect, run `check` before retrying. If the earlier run still holds the lock, wait for it to finish. When the service is down, run the first two commands on the host with an account that can read the journal and the rest as `deploy`.

```sh
systemctl status miyu.service
journalctl -u miyu.service -n 100 --no-pager
git -C /opt/miyu/data status -sb
readlink /opt/miyu/current
ls /opt/miyu/releases
```

If the service keeps restarting, stop it with `sudo systemctl stop miyu.service`. Verify that the release you want to start can use the current database schema.

To resume a stopped service or switch back, run `python deploy.py miyu-prod activate RELEASE_NAME` from your local checkout with the current or previous release name. This leaves the database and data revision unchanged.

If the first activation fails, the service stays stopped. Before restoring the old unit, verify that its code can use the migrated schema or follow the database recovery plan you rehearsed.

Release directories stay on disk, including failed builds. When removing old ones, keep the active release and one known working fallback.
