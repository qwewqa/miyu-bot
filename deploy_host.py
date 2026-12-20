"""Linux side of deploy.py. Run as the deployment account, never as the bot."""

import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path("/opt/miyu")
CONFIG = Path("/etc/miyu")
UNIT = "miyu.service"
DATA_FILES = [
    f"{region}/{path}"
    for region in ("jp", "en")
    for path in ("Master/CardMaster.msgpack", "card-art.json")
]


def git(*args):
    return subprocess.check_output(
        ["git", "--no-optional-locks", "-C", ROOT / "data", *args], text=True
    ).strip()


def data_revision():
    if git("symbolic-ref", "--short", "HEAD") != "master":
        raise RuntimeError("The data checkout must be on master.")
    if git("status", "--porcelain", "--untracked-files=no"):
        raise RuntimeError("The data checkout has tracked changes.")
    return git("rev-parse", "HEAD")


def release(name):
    directory = ROOT / "releases" / name
    if name in ("", ".", "..") or directory.name != name or directory.is_symlink():
        raise RuntimeError("Invalid release name")
    return directory


def stage(directory):
    bot = directory / "miyu-bot"
    python = bot / ".venv/bin/python"
    print(f"Building {directory.name}", flush=True)
    subprocess.run(
        ["uv", "sync", "--locked", "--no-dev", "--no-python-downloads"],
        cwd=bot,
        check=True,
        env={**os.environ, "UV_PYTHON_INSTALL_DIR": str(ROOT / "python")},
    )
    subprocess.run(["uv", "pip", "check", "--python", python], cwd=bot, check=True)
    # Loading both regions here would compete for memory with the running bot.
    subprocess.run(
        [
            python,
            "-B",
            "-c",
            "import main; from d4dj_utils.extended.chart import chart_info, mix",
        ],
        cwd=bot,
        check=True,
    )
    (bot / "config.json").symlink_to(CONFIG / "config.json")
    if (CONFIG / "scripts.yaml").is_file():
        (bot / "scripts.yaml").symlink_to(CONFIG / "scripts.yaml")
    (bot / "assets").symlink_to(ROOT / "data")
    print(f"Staged {directory.name}", flush=True)


def current_release(activating):
    info = subprocess.check_output(
        [
            "systemctl",
            "show",
            UNIT,
            "-p",
            "Type",
            "-p",
            "WorkingDirectory",
            "-p",
            "ActiveState",
        ],
        text=True,
    )
    state = dict(line.split("=", 1) for line in info.splitlines())
    current = ROOT / "current"
    if state["Type"] != "notify" or state["WorkingDirectory"] != str(
        current / "miyu-bot"
    ):
        raise RuntimeError("Install the systemd unit described in DEPLOY.md first.")
    running = state["ActiveState"] == "active"
    if not running and not (
        activating and state["ActiveState"] in ("inactive", "failed")
    ):
        raise RuntimeError(
            f"{UNIT} is {state['ActiveState']}. See Recovery in DEPLOY.md."
        )
    if not current.is_symlink():
        if not running and not current.exists():
            return None, False
        raise RuntimeError(f"Expected a symlink at {current}")
    previous = current.resolve(strict=True)
    if previous.parent != ROOT / "releases":
        raise RuntimeError(f"Unexpected release path: {previous}")
    return previous, running


def point_to(directory):
    current = ROOT / "current"
    if directory is None:
        current.unlink(missing_ok=True)
        return
    with TemporaryDirectory(dir=ROOT) as tmp:
        link = Path(tmp) / "current"
        link.symlink_to(directory)
        link.replace(current)


def service(action):
    # Type=notify makes systemctl start wait for Discord's on_ready event.
    subprocess.run(["sudo", "-n", "systemctl", action, UNIT], check=True)
    if action == "start":
        subprocess.run(["systemctl", "is-active", "--quiet", UNIT], check=True)


def start():
    try:
        service("start")
    except (Exception, KeyboardInterrupt):
        # Cancel Restart=on-failure even if the rollback release fails too.
        service("stop")
        raise


def restart(change, undo, *, was_running=True):
    service("stop")
    try:
        change()
        start()
    except (Exception, KeyboardInterrupt) as failure:
        try:
            undo()
            if was_running:
                start()
        except (Exception, KeyboardInterrupt) as error:
            raise RuntimeError(f"{failure} Rollback also failed: {error}") from error
        raise RuntimeError(f"{failure} Restored the previous state.") from failure


def check_data_files():
    for path in DATA_FILES:
        if not (ROOT / "data" / path).is_file():
            raise RuntimeError(f"Missing {path} in the data checkout.")


def update_data(old):
    git("fetch", "--no-tags", "origin", "master")
    new = git("rev-parse", "FETCH_HEAD")
    if new == old:
        check_data_files()
        print("Data is current. No restart needed.")
        return
    try:
        git("merge-base", "--is-ancestor", old, new)
    except subprocess.CalledProcessError as error:
        if error.returncode == 1:
            raise RuntimeError(
                "Cannot fast-forward the data checkout to origin/master. "
                "Reconcile the host's local commits first."
            ) from error
        raise
    files = git("ls-tree", "-r", "--name-only", new, "--", *DATA_FILES).splitlines()
    for path in DATA_FILES:
        if path not in files:
            raise RuntimeError(f"Missing {path} in data revision {new}.")

    def merge():
        git("merge", "--ff-only", "--quiet", new)
        check_data_files()

    def restore():
        head = data_revision()
        if head == new:
            git("reset", "--keep", old)
        elif head != old:
            raise RuntimeError("Data HEAD moved during deployment.")

    print(f"Updating data from {old} to {new}", flush=True)
    restart(merge, restore)
    print(f"Discord ready with data {new}")


def deploy(action, name=None):
    if action == "stage":
        stage(release(name))
        return
    previous, running = current_release(activating=action == "activate")
    revision = data_revision()
    if previous:
        print(f"Current release {previous.name}, data {revision}", flush=True)
    if not (CONFIG / "miyu.env").is_file() or not (CONFIG / "config.json").is_file():
        raise RuntimeError(f"Missing host configuration in {CONFIG}")
    if action == "data":
        update_data(revision)
        return
    check_data_files()
    if action == "check":
        return
    directory = release(name)
    if action == "code":
        stage(directory)
    bot = directory / "miyu-bot"
    if not (bot / "assets").is_symlink() or not (bot / ".venv/bin/python").is_file():
        raise RuntimeError(f"Incomplete release: {directory}")
    print(f"Starting {directory.name}", flush=True)
    restart(
        lambda: point_to(directory), lambda: point_to(previous), was_running=running
    )
    print(f"Discord ready on {directory.name}")


if __name__ == "__main__":
    import fcntl

    os.environ["GIT_TERMINAL_PROMPT"] = "0"
    try:
        # Hold the directory lock until this process exits, including rollback.
        lock = os.open(ROOT, os.O_RDONLY)
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        deploy(*sys.argv[1:])
    except BlockingIOError:
        raise SystemExit("Another deployment is in progress.") from None
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"Deployment failed: {error}") from error
