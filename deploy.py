"""Deploy Miyu from a local checkout using Git and OpenSSH."""

import argparse
import io
import re
import shlex
import subprocess
import tarfile
from datetime import datetime, timezone
from pathlib import Path

BOT = Path(__file__).resolve().parent
BOT_FILES = (
    ".python-version",
    "pyproject.toml",
    "uv.lock",
    "LICENSE",
    "README.md",
    "miyu_bot",
    "card_icon",
    "l10n",
    "main.py",
    "check_bot.py",
    "init_db.py",
    "index_assets.py",
    "deploy_host.py",
    "config.example.json",
)
LIBRARY_FILES = (
    "d4dj_utils",
    "pyproject.toml",
    "uv.lock",
    ".python-version",
    "README.md",
)
EXTENSION = "d4dj_utils/extended"


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args])


def revision(repo):
    if not (repo / ".git").exists():
        raise SystemExit(f"Missing checkout: {repo}")
    if git(
        repo,
        "status",
        "--porcelain",
        "--ignore-submodules=all",
        "--",
        ".",
        ":(top,exclude).idea",
        ":(top,exclude).vscode",
    ):
        raise SystemExit(f"Commit or set aside changes in {repo} first.")
    return git(repo, "rev-parse", "HEAD").decode().strip()


def package(bot):
    library = bot.parent / "d4dj-utils"
    extension = library / EXTENSION
    bot_rev = revision(bot)
    lib_rev = revision(library)
    pin = git(library, "rev-parse", f"{lib_rev}:{EXTENSION}").decode().strip()
    if revision(extension) != pin:
        raise SystemExit(
            f"Initialize {EXTENSION} at the library's pinned commit {pin}."
        )

    # git archive omits submodules. Include only the private chart code.
    content = io.BytesIO()
    with tarfile.open(fileobj=content, mode="w:gz") as bundle:
        for repo, rev, prefix, paths in (
            (bot, bot_rev, "miyu-bot", BOT_FILES),
            (library, lib_rev, "d4dj-utils", LIBRARY_FILES),
            (extension, pin, f"d4dj-utils/{EXTENSION}", ("__init__.py", "chart")),
        ):
            print(f"{prefix} {rev}", flush=True)
            raw = git(
                repo,
                "-c",
                "core.autocrlf=false",
                "-c",
                "core.eol=lf",
                "archive",
                f"--prefix={prefix}/",
                rev,
                "--",
                *paths,
            )
            with tarfile.open(fileobj=io.BytesIO(raw)) as tree:
                for member in tree:
                    if member.isdir():
                        continue
                    if not member.isfile():
                        raise SystemExit(
                            f"Unexpected file type in release: {member.name}"
                        )
                    bundle.addfile(member, tree.extractfile(member))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}-{bot_rev[:12]}-{lib_rev[:12]}", content.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", help="configured OpenSSH host alias")
    parser.add_argument(
        "action",
        choices=("check", "stage", "code", "data", "activate"),
        help="check prerequisites, stage without restarting, deploy code or data, or activate a staged release",
    )
    parser.add_argument("release", nargs="?", help="staged release name for activate")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", args.host):
        parser.error("Use an SSH alias from your SSH config.")
    if args.action == "activate" and not args.release:
        parser.error("activate requires a release name")
    if args.action != "activate" and args.release is not None:
        parser.error("only activate takes a release name")

    if args.action in ("code", "stage"):
        name, payload = package(BOT)
        # The remote shell receives only a generated name and a fixed action.
        command = (
            "set -eu; cd /opt/miyu/releases; "
            f"mkdir {name}; cd {name}; tar -xzf -; "
            f"exec python3 miyu-bot/deploy_host.py {args.action} {name}"
        )
    else:
        if args.action == "check":
            package(BOT)
        payload = (BOT / "deploy_host.py").read_bytes()
        remote = ["python3", "-", args.action]
        if args.release:
            remote.append(args.release)
        command = shlex.join(remote)
    # The service runs under a different account and needs to read new files.
    result = subprocess.run(
        [
            "ssh",
            "-T",
            "-o",
            "BatchMode=yes",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "ForwardAgent=no",
            args.host,
            f"umask 022; {command}",
        ],
        input=payload,
    )
    if result.returncode:
        raise SystemExit(result.returncode)


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"Deployment failed: {error}") from error
