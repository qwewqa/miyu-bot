"""The offline renderer and the bot share only a file index and MP4 files."""

import json
import logging
import os
import re
import stat
from pathlib import Path

from miyu_bot.bot.servers import Server

ART_DIRECTORY = Path("card-art")
MAX_BYTES = 8 * 1024 * 1024
REGIONS = tuple(server.name.lower() for server in Server)
logger = logging.getLogger(__name__)


def card_key(region: str, card_id: int) -> str:
    return f"{region}/{card_id:09d}"


def read_index(directory: Path) -> dict[str, str]:
    try:
        index = json.loads((directory / "index.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(index, dict) or not all(
        key.partition("/")[0] in REGIONS
        and re.fullmatch(r"[a-z]+/[0-9]{9}", key)
        and isinstance(digest, str)
        and re.fullmatch(r"[0-9a-f]{64}", digest)
        for key, digest in index.items()
    ):
        raise ValueError("Invalid card animation index")
    return index


def usable_clip(path: Path) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return False
    return (
        stat.S_ISREG(info.st_mode)
        and 0 < info.st_size <= MAX_BYTES
        and os.access(path, os.R_OK)
    )


def available_animations(directory: Path = ART_DIRECTORY) -> dict[str, Path]:
    try:
        index = read_index(directory)
    except OSError, ValueError:
        logger.exception("Could not load card animations")
        return {}
    files = {digest: directory / f"{digest}.mp4" for digest in set(index.values())}
    usable = {digest: path for digest, path in files.items() if usable_clip(path)}
    if len(usable) < len(files):
        logger.warning("Skipping %d unavailable card videos", len(files) - len(usable))
    return {key: usable[digest] for key, digest in index.items() if digest in usable}
