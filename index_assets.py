"""Index already-published images without downloading their blobs."""

import json
import re
import subprocess

from miyu_bot.commands.common.asset_paths import ASSET_INDEX


def index_exports(tree: bytes) -> dict[str, str]:
    # Both regions can use the same path for different images. Match on
    # both the path and Git object ID to select the correct published hash.
    exports = {}
    sources = {}
    for entry in tree.split(b"\0"):
        if not entry.endswith((b".jpg", b".png")):
            continue
        header, name = entry.split(b"\t", 1)
        oid = header.split()[-1]
        path = name.decode("utf-8")
        region, _, relative = path.partition("/")
        if region == "docs":
            original = re.sub(r"\.[0-9a-f]{8}(?=\.(?:png|jpg)$)", "", relative)
            if original != relative:
                exports[original, oid] = relative
        elif region in ("jp", "en"):
            sources[path] = (relative, oid)
    return {path: exports[key] for path, key in sources.items() if key in exports}


def main():
    tree = subprocess.check_output(
        ["git", "-C", "assets", "ls-tree", "-rz", "HEAD", "--", "docs", "en", "jp"]
    )
    filenames = index_exports(tree)
    if not filenames:
        raise SystemExit("No matching exports. Check the repository linked at assets/.")
    temp = ASSET_INDEX.with_suffix(".json.tmp")
    temp.write_text(json.dumps(filenames, ensure_ascii=False), encoding="utf-8")
    temp.replace(ASSET_INDEX)
    print(f"Indexed {len(filenames)} published images in {ASSET_INDEX}")


if __name__ == "__main__":
    main()
