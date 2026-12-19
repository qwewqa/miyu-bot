"""Local files shared by the offline renderer and the Discord bot."""

import json
import logging
import os
import re
import stat
from pathlib import Path
from typing import NamedTuple

from miyu_bot.bot.servers import Server

ART_DIRECTORY = Path("card-art")
MAX_BYTES = 48 * 1024 * 1024
REGIONS = tuple(server.name.lower() for server in Server)
logger = logging.getLogger(__name__)


def card_key(region: str, card_id: int) -> str:
    return f"{region}/{card_id:09d}"


class CardArt(NamedTuple):
    video: Path
    page: Path | None = None
    birthday: Path | None = None


def read_index(directory: Path) -> dict[str, CardArt]:
    try:
        entries = json.loads((directory / "index.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(entries, dict):
        raise ValueError("Invalid card animation index")
    index = {}
    for key, files in entries.items():
        # Keep old video-only entries usable during a partial rebuild.
        if isinstance(files, str):
            files = {"video": files}
        if not (
            key.partition("/")[0] in REGIONS
            and re.fullmatch(r"[a-z]+/[0-9]{9}", key)
            and isinstance(files, dict)
            and "video" in files
            and files.keys() <= set(CardArt._fields)
            and all(
                isinstance(d, str) and re.fullmatch(r"[0-9a-f]{64}", d)
                for d in files.values()
            )
        ):
            raise ValueError("Invalid card animation index")
        index[key] = CardArt(
            **{
                kind: directory / (digest + (".html" if kind == "page" else ".mp4"))
                for kind, digest in files.items()
            }
        )
    return index


def usable(path: Path) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return False
    return (
        stat.S_ISREG(info.st_mode)
        and info.st_size > 0
        and (path.suffix == ".html" or info.st_size <= MAX_BYTES)
        and os.access(path, os.R_OK)
    )


def available_animations(directory: Path = ART_DIRECTORY) -> dict[str, CardArt]:
    try:
        index = read_index(directory)
    except (OSError, ValueError):
        logger.exception("Could not load card animations")
        return {}
    files = {path for entry in index.values() for path in entry if path}
    ready = {path for path in files if usable(path)}
    if len(ready) < len(files):
        logger.warning(
            "Skipping %d unavailable card art files", len(files) - len(ready)
        )
    return {
        key: CardArt(
            video,
            page if page in ready else None,
            birthday if birthday in ready else None,
        )
        for key, (video, page, birthday) in index.items()
        if video in ready
    }
