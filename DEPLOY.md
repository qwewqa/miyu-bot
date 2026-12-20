# Deploying Miyu

If you're joining an existing deployment, start with [local setup](#local-setup). Only the host administrator needs the [one-time setup](#host-setup). `deploy.py` never runs [database migrations](#schema-changes).

## Routine updates

Run these commands from an up-to-date `miyu-bot` checkout on Windows, macOS or Linux. Use your SSH alias in place of `miyu-prod`. Substitute `python3` or `py` if needed. All three commands expect a running service.

| Task | Command | Local checkouts |
| --- | --- | --- |
| Apply published data | `python deploy.py miyu-prod data` | `miyu-bot` only |
| Check a code release | `python deploy.py miyu-prod check` | Bot, library and pinned extension |
| Deploy code | `python deploy.py miyu-prod code` | Same as `check` |

**Data** fetches the latest `master` using the host's read-only Git key. Wait for the person who [publishes the assets](README.md#publishing-with-regional-updates) to push the regional data and index together. Run `data` and compare the ID in `Discord ready with data` with the commit they shared. If it differs, check with the publisher for a newer update.

The script refuses a diverged history or a revision missing either region's `Master/CardMaster.msgpack` or `card-art.json`. It stops the bot for the merge and restarts it after checking the files on disk. `Data is current` means the host already had the revision shown on the first line. The bot keeps running.

**Check** builds the package in memory and reports the local commits, active release and data revision. It makes no changes on the host.

**Code** uploads the commits checked out locally, including any you haven't pushed. Compare the bot and library commits printed by `check` with the pair agreed for the release. If `.python-version` changed, [install the new interpreter](#python-on-the-host) first. For new migrations, follow [schema changes](#schema-changes).

For a routine release, `code` installs locked dependencies and checks imports while the bot runs. It then stops the bot, switches `/opt/miyu/current` to the new release and starts the service.

After a restart, the command waits for Discord to connect. Share the release name and data revision with the other maintainer. The name ends with the first 12 characters of the bot and library commit IDs, in that order.

## Local setup

`deploy.py` uses the Python standard library (3.8 or later) and OpenSSH. Give the host administrator your SSH **public** key and ask for the host name and host key fingerprint. Each maintainer uses a separate key. Deployment access allows replacing the code that runs with the bot's credentials.

Configure an alias in `~/.ssh/config` with your own key path.

```sshconfig
Host miyu-prod
    HostName bot.example.com
    User deploy
    IdentityFile ~/.ssh/id_ed25519_miyu
    IdentitiesOnly yes
    ServerAliveInterval 30
```

Run `ssh miyu-prod "id -un"` and compare the fingerprint before accepting the host key. The command should print `deploy`. Load passphrase-protected keys into `ssh-agent`. The script disables prompts and agent forwarding.

This is all you need to run `data` or `activate` from the bot checkout. The bot token stays on the host. Only [publishing media](README.md#publishing-with-regional-updates) requires bucket access.

### Service status

This read-only command shows the service state, release and data revision even if the bot is stopped.

```sh
ssh miyu-prod "systemctl is-active miyu.service; readlink /opt/miyu/current || echo 'No release selected'; git -C /opt/miyu/data rev-parse HEAD"
```

### Code checkouts

`code`, `stage` and `check` require Git, sibling `miyu-bot` and [d4dj-utils](https://github.com/qwewqa/d4dj-utils) checkouts and access to the [private extension](https://github.com/qwewqa/d4dj-utils#optional-extension). Check out the extension at the commit the library pins. Omit `--recursive` to skip its old asset archive.

```sh
git -C ../d4dj-utils submodule update --init -- d4dj_utils/extended
```

Commit or set aside local changes, including untracked files. The script ignores top-level `.idea/` and `.vscode/` settings. It packages the bot and library sources plus the extension's `__init__.py` and `chart/`. Local configuration, assets and cached videos stay on your computer.

### Python on the host

At setup and whenever `.python-version` changes, replace `VERSION` with the pin in the bot checkout. Run this from your workstation before staging or deploying code.

```sh
ssh miyu-prod "umask 022 && UV_PYTHON_INSTALL_DIR=/opt/miyu/python uv python install VERSION"
```

## Schema changes

For a release with new migrations, coordinate with the database administrator. Rehearse the [migration](README.md#database-changes) on a restored backup and check whether the previous release can run against the new schema.

1. Run `python deploy.py miyu-prod stage` and save the release name.
2. Stop the bot with `ssh miyu-prod "sudo -n systemctl stop miyu.service"`. Take a final database backup.
3. On the host, set `MIYU_DATABASE_URL` to use the migration role for that shell only. From `/opt/miyu/releases/RELEASE_NAME/miyu-bot`, run the rehearsed `.venv/bin/python -B -m tortoise migrate` command.
4. Verify the migration history and run `python deploy.py miyu-prod activate RELEASE_NAME` from your workstation. If activation fails, the bot stays stopped. Check schema compatibility before [restarting the previous release](#recovery).

## Host setup

These steps prepare a Linux host for its first deployment.

- Install systemd, sudo, Git, tar, uv, FFmpeg and Opus. The deployment helper needs system Python 3.8 or later. Check that `uv` is on the SSH session's PATH.
- Create a `deploy` login and a separate `miyu` service user and group. Set the owner, group and mode on `/opt/miyu` and `/opt/miyu/releases` to `deploy:miyu` and `0750`.
- Add each maintainer's public key on its own line in `~deploy/.ssh/authorized_keys`. Anyone with this login can edit the file and read the data repository key. When removing access, review the remaining keys and rotate the repository key.
- [Install the pinned Python](#python-on-the-host) as `deploy`.
- Place the private `miyu-data` checkout at `/opt/miyu/data` or symlink it there. Use a clean `master` with complete `jp/` and `en/` directories, including both `card-art.json` files. You can omit `docs/`. The host needs no AWS credentials.
- Make `deploy` the owner of the checkout. Put a read-only key for the remote in `~deploy/.ssh`, verify the host key and test `git ls-remote origin` as `deploy`.
- Give `miyu` read and directory traversal access to the releases, Python installation and game data. New files use `umask 022`, so keep the data directory or symlink target under the same access restrictions as `/opt/miyu`.
- Use a PostgreSQL login with access to the application tables and sequences. Keep migration credentials separate.

Use `visudo` to grant just the two service commands. Adjust the executable path to match `command -v systemctl` on the host.

```sudoers
deploy ALL=(root) NOPASSWD: /usr/bin/systemctl start miyu.service, /usr/bin/systemctl stop miyu.service
```

Prepare these files before staging. Allow both accounts to traverse `/etc/miyu`.

| File | Contents |
| --- | --- |
| `/etc/miyu/miyu.env` | Root-owned systemd environment file, mode `0600`. Set `MIYU_BOT_TOKEN`, `MIYU_EXPECTED_BOT_ID` and the application login's `MIYU_DATABASE_URL`. `MIYU_DEEPL_KEY` is optional. |
| `/etc/miyu/config.json` | Service-readable settings. Set `card_art_url` to the hosted directory. Set `sync` to `false`, omit `test_guild_id` and review `leaderboard_loop` and `owner_ids`. |
| `/etc/miyu/scripts.yaml` | Optional. Review as executable startup code before making it readable by the service. |

### Systemd unit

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

### First deployment

1. Back up the existing service, configuration, data and PostgreSQL database. Rehearse the restore and [database migration](README.md#database-changes) on an isolated copy.
2. Run `python deploy.py miyu-prod stage`. Save the printed release name. Staging leaves the running service alone.
3. Stop the old bot and take a final backup. From `/opt/miyu/releases/RELEASE_NAME/miyu-bot`, export `MIYU_DATABASE_URL` with the migration role's credentials for that shell only. Repeat the rehearsed migration. For an existing Aerich database, verify the schema again. Only if it matches the baseline, run `.venv/bin/python -B -m tortoise migrate models 0001_initial --fake` before applying later migrations.
4. As a host administrator, save the old unit and installation for rollback, install the unit above, then run `sudo systemctl daemon-reload && sudo systemctl enable miyu.service`.
5. Run `python deploy.py miyu-prod activate RELEASE_NAME` with the name from step 2. Check both regions in Discord.

## Recovery

On startup failure, the script tries to restore the previous release and restarts it only if it was running beforehand. On a failed data update, it runs `git reset --keep` only if the checkout is clean at the expected revision. Inspect any partial merge before restarting.

After an SSH disconnect or Ctrl-C, check the [service status](#service-status) before retrying. If the earlier run still holds the lock, wait for it to finish. When the service is down, run the first two commands on the host with an account that can read the journal and the rest as `deploy`.

```sh
systemctl status miyu.service
journalctl -u miyu.service -n 100 --no-pager
git -C /opt/miyu/data status -sb
readlink /opt/miyu/current
ls /opt/miyu/releases
```

If the service keeps restarting, stop it with `sudo systemctl stop miyu.service`. Verify that the release you want to start can use the current database schema.

To resume a stopped service or switch back, run `python deploy.py miyu-prod activate RELEASE_NAME` from your local checkout with the current or previous release name. This leaves the database and data revision unchanged. To undo a published data change, ask the publisher to push a revert commit and run `data` again.

If the first activation fails, the service stays stopped. Before restoring the old unit, verify that its code can use the migrated schema or follow the database recovery plan you rehearsed.

Release directories stay on disk, including failed builds. When removing old ones, keep the active release and one known working fallback.
