# Deploying Miyu

Run one of these commands from `miyu-bot` on Windows, macOS or Linux. Replace `miyu-prod` with your SSH alias.

```sh
python deploy.py miyu-prod code
python deploy.py miyu-prod data
```

**Code** ships the commits checked out locally. The host installs the locked dependencies and checks imports while the current bot runs. It then stops the bot, switches `/opt/miyu/current` to the new release and starts the service. You can deploy reviewed local commits before pushing them.

**Data** fetches `origin/master` on the host. If there's a new revision, the script checks for both regional masters and card art indexes, stops the bot, fast-forwards the checkout and starts the bot again. An unchanged checkout skips the restart. [Publish the assets and push the prepared data](README.md#publishing-with-regional-updates) before running this command.

After a restart, the command waits for Discord to connect. Once the new service is running, use `python deploy.py miyu-prod check` for a read-only check of the local package and host.

For a [first deployment](#first-deployment) or a schema change, use `stage` to build the release while the old bot runs. Stop the service for the reviewed migration, then use `activate` to switch releases.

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

For `code`, `stage` and `check`, install Git and keep clean `miyu-bot` and [d4dj-utils](https://github.com/qwewqa/d4dj-utils) checkouts side by side. With access to the [private extension](https://github.com/qwewqa/d4dj-utils#development), check out its pinned commit without fetching the nested archive.

```sh
git -C ../d4dj-utils submodule update --init -- d4dj_utils/extended
```

The archive includes the runtime sources and private chart code. Local configuration, tokens, assets and cached videos stay on your computer. `data` and `activate` need only the bot checkout, Python and SSH.

## Linux host

- Install systemd, sudo, Python 3.8 or later for the deployment helper, Git, tar, uv, FFmpeg and Opus. Make `uv` available in noninteractive SSH sessions. The bot needs access to PostgreSQL.
- Create a trusted `deploy` account and a separate `miyu` service user and group. Create `/opt/miyu` and `/opt/miyu/releases` with owner `deploy`, group `miyu` and mode `0750`.
- Place a full private `miyu-data` checkout at `/opt/miyu/data` or symlink it there. Use a clean `master` with `jp/card-art.json` and `en/card-art.json`. The deploy account needs write access to this checkout and read credentials for its Git remote. The host needs no code repository or AWS credentials.
- Give `miyu` read and directory traversal access to the releases, Python installation and game data. Deployments use `umask 022`, so the permissions on `/opt/miyu` keep private files out of reach of other users. If `data` is a symlink, restrict its target directory to the same accounts.

Use `visudo` to grant just the two service commands. Adjust the executable path to match `command -v systemctl` on the host.

```sudoers
deploy ALL=(root) NOPASSWD: /usr/bin/systemctl start miyu.service, /usr/bin/systemctl stop miyu.service
```

As `deploy`, install the version pinned by `.python-version`. Repeat this step whenever the pin changes.

```sh
(umask 022 && UV_PYTHON_INSTALL_DIR=/opt/miyu/python uv python install 3.14.11)
```

Prepare these files before staging. Allow `deploy` to traverse `/etc/miyu`.

| File | Contents |
| --- | --- |
| `/etc/miyu/miyu.env` | Root-only systemd environment file with `MIYU_BOT_TOKEN`, `MIYU_EXPECTED_BOT_ID`, the production PostgreSQL `MIYU_DATABASE_URL` and optional `MIYU_DEEPL_KEY`. |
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
3. Stop the old bot on the host. Take a final backup and apply the reviewed migrations from the staged bot directory with the production database URL set. The script never runs migrations.
4. Save the old unit and installation for rollback before installing the unit above. Run `sudo systemctl daemon-reload` and `sudo systemctl enable miyu.service`.
5. Run `python deploy.py miyu-prod activate RELEASE_NAME` with the name from step 2. Check both regions in Discord.

## Recovery

If startup fails, the script tries to restore the previous release. It restarts that release only if it was running before the deploy. For a failed data update it uses `git reset --keep` only if the checkout is still clean at the expected revision. If a merge left partial changes, inspect the checkout before restarting.

If SSH disconnects, the host may still be working. Run `check` before retrying. On the host, use an account with journal access to run `journalctl -u miyu.service -n 100 --no-pager`. If the service keeps restarting, stop it with `sudo systemctl stop miyu.service`.

On the host, `readlink /opt/miyu/current` shows the selected release and `ls /opt/miyu/releases` lists available names. Keep the selected release and a known working one when removing old releases.

To resume a stopped service or switch back, run `python deploy.py miyu-prod activate RELEASE_NAME` from your local checkout with the current or previous release name. This leaves the database and data revision unchanged.

If the first activation fails, the service stays stopped. Before restoring the old unit, verify that its code can use the migrated schema or follow the database recovery plan you rehearsed.
