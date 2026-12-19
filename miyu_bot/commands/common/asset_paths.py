import hashlib
import json
from functools import cache
from pathlib import Path

ASSET_INDEX = Path(".asset-index.json")


@cache
def _published_images():
    if ASSET_INDEX.is_file():
        return json.loads(ASSET_INDEX.read_text(encoding="utf-8"))
    return {}


def clear_asset_filename_cache():
    _published_images.cache_clear()
    get_asset_filename.cache_clear()


@cache
def get_asset_filename(path):
    path = Path(path).resolve()
    relative = path.relative_to(Path("assets").resolve())
    if not path.exists():
        return _published_images().get(relative.as_posix(), "unknown.png")
    with path.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()[:8]
    name = f"{path.stem}.{digest}{path.suffix}"
    return relative.with_name(name).as_posix().split("/", 1)[-1]
