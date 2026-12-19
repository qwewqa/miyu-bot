"""Render local premium card bundles for the bot. Run with uv --group render."""

import argparse
import hashlib
import json
import multiprocessing
import re
import shutil
import subprocess
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from itertools import batched, repeat
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile

from d4dj_utils.master.asset_manager import AssetManager

from miyu_bot.commands.common.card_art import (
    ART_DIRECTORY,
    MAX_BYTES,
    REGIONS,
    card_key,
    read_index,
    usable_clip,
)

FPS = 30
ENCODER_VERSION = 2


def eligible_cards(region: str) -> set[int]:
    assets = AssetManager(Path("assets", region), drop_extra_fields=True)
    try:
        return {
            card.id
            for card in assets.card_master.values()
            if card.rarity.has_premium_illustration
        }
    finally:
        assets.db.close()


def file_hash(path: Path) -> bytes:
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").digest()


def plan(bundles: dict[str, Path]) -> dict[str, list[str]]:
    """Group regions by bundle content, including their own shared materials."""
    from d4dj_utils.card_art import RENDER_VERSION, dependencies

    recipe = f"{RENDER_VERSION}/{ENCODER_VERSION}/{FPS}/{MAX_BYTES}".encode()
    groups = defaultdict(list)
    shared = {}
    for key, path in bundles.items():
        try:
            digest = hashlib.sha256(recipe + file_hash(path))
            for dep in dependencies(path):
                if dep not in shared:
                    if dep.is_file():
                        shared[dep] = file_hash(dep)
                    else:
                        print(
                            f"Missing {dep}. Some effects will be absent.",
                            file=sys.stderr,
                        )
                        shared[dep] = bytes(32)
                digest.update(shared[dep])
            groups[digest.hexdigest()].append(key)
        except Exception as error:
            print(f"Skipping {key}: {error}", file=sys.stderr)
    return groups


def write_video(frames, command: list[str]):
    # FFmpeg can fail before consuming even one frame. Use a file for stderr
    # so the pipe cannot deadlock and parallel encodes keep their own errors.
    with (
        TemporaryFile() as log,
        subprocess.Popen(command, stdin=subprocess.PIPE, stderr=log) as process,
    ):
        broken_pipe = False
        try:
            with process.stdin:
                for frame in frames:
                    process.stdin.write(frame)
        except BrokenPipeError:
            broken_pipe = True
        except BaseException:
            process.kill()
            raise
        if process.wait() or broken_pipe:
            log.seek(0)
            detail = log.read().decode(errors="replace").strip()
            raise RuntimeError(
                f"FFmpeg exited with status {process.returncode}: {detail}"
            )


def encode(bundle: Path, output: Path):
    from d4dj_utils.card_art import NATIVE_SIZE, Scene, render_frames

    scene = Scene(bundle)
    count = round(scene.duration * FPS)
    if count <= 0:
        raise ValueError("Empty animation")
    # Reserve one second for the rate control buffer and 5% for the container.
    bitrate = int(MAX_BYTES * 8 * 0.95 / (count / FPS + 1))
    width, height = NATIVE_SIZE
    # Tag the converted frames. FFmpeg can discard output-only color flags
    # when it negotiates the raw RGB input format.
    filters = (
        "scale=out_color_matrix=bt709,format=yuv420p,"
        "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709"
    )
    # fmt: off
    command = [
        "ffmpeg", "-nostdin", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{width}x{height}",
        "-r", str(FPS), "-i", "pipe:0",
        "-vf", filters, "-an", "-c:v", "libx264", "-threads", "4",
        "-tune", "animation", "-level:v", "4.0", "-crf", "24",
        "-maxrate", str(bitrate), "-bufsize", str(bitrate),
        "-movflags", "+faststart", str(output),
    ]
    # fmt: on
    with render_frames(scene, [i / FPS for i in range(count)]) as frames:
        write_video(frames, command)


def render(job: tuple[Path, Path], work_dir: Path) -> tuple[str, str | None]:
    bundle, target = job
    try:
        path = work_dir / target.name
        encode(bundle, path)
        if not usable_clip(path):
            raise ValueError("Missing, empty or oversized clip")
        path.replace(target)
    except Exception as error:
        return target.stem, f"{bundle}: {error}"
    return target.stem, None


def render_batch(batch, jobs):
    # The parent owns the scratch directory so a driver crash leaves no partial files.
    directory = batch[0][1].parent
    with (
        TemporaryDirectory(dir=directory, prefix=".render-") as tmp,
        ProcessPoolExecutor(
            max_workers=min(jobs, len(batch)),
            mp_context=multiprocessing.get_context("spawn"),
        ) as pool,
    ):
        yield from pool.map(render, batch, repeat(Path(tmp)))


def render_jobs(pending, jobs):
    # Recycle workers in batches to bound graphics driver and asset caches.
    for batch in batched(pending, 32 * jobs):
        done = 0
        try:
            for result in render_batch(batch, jobs):
                done += 1
                yield result
        except BrokenProcessPool:
            # Retry the unfinished jobs in isolation. One bad card must not
            # prevent the rest of the index from being published.
            print(
                "Worker crashed. Retrying remaining batch one card at a time.",
                file=sys.stderr,
            )
            for bundle, target in batch[done:]:
                try:
                    yield from render_batch([(bundle, target)], 1)
                except BrokenProcessPool as error:
                    yield target.stem, f"{bundle}: {error}"


def build(
    bundles: dict[str, Path],
    directory: Path,
    jobs: int,
    force: bool,
    *,
    complete_regions=(),
) -> int:
    directory.mkdir(exist_ok=True, parents=True)
    index = read_index(directory)
    print(f"Checking {len(bundles)} card bundles", flush=True)
    groups = plan(bundles)
    failures = len(bundles) - sum(map(len, groups.values()))
    if not groups:
        return failures
    pending = []
    for digest, keys in groups.items():
        clip = directory / f"{digest}.mp4"
        if not force and usable_clip(clip):
            index.update(dict.fromkeys(keys, digest))
        else:
            pending.append((bundles[keys[0]], clip))

    print(f"{len(groups)} distinct clips, {len(pending)} to render", flush=True)
    for i, (digest, error) in enumerate(render_jobs(pending, jobs), 1):
        if error:
            failures += len(groups[digest])
            print(error, file=sys.stderr, flush=True)
        else:
            index.update(dict.fromkeys(groups[digest], digest))
        if i % 25 == 0 or i == len(pending):
            print(f"Processed {i}/{len(pending)} clips", flush=True)

    # Leave other regions and the last good version of failed renders intact.
    for key in list(index):
        if key.partition("/")[0] in complete_regions and key not in bundles:
            del index[key]
    with TemporaryDirectory(dir=directory, prefix=".render-") as tmp:
        path = Path(tmp) / "index.json"
        path.write_text(
            json.dumps(index, sort_keys=True, indent=2) + "\n", encoding="utf-8"
        )
        path.replace(directory / "index.json")
    print("Restart the bot or reload its assets to pick up the updated index.")
    return failures


def prune(directory: Path):
    index = read_index(directory)
    if not index:
        raise SystemExit("Cannot prune without a populated index")
    used = set(index.values())
    for path in directory.glob("*.mp4"):
        if re.fullmatch("[0-9a-f]{64}", path.stem) and path.stem not in used:
            path.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cards", nargs="*", type=int, help="card IDs to render")
    parser.add_argument("--all", action="store_true", help="render every eligible card")
    parser.add_argument("--region", choices=REGIONS, help="default: both regions")
    parser.add_argument(
        "--prune", action="store_true", help="remove clips outside the current index"
    )
    parser.add_argument(
        "--bundle-root",
        type=Path,
        default=Path("assets"),
        help="parent of jp/ and en/ containing AssetBundles/Android/",
    )
    parser.add_argument(
        "--jobs", type=int, default=1, help="concurrent renders (default: 1)"
    )
    parser.add_argument("--force", action="store_true", help="rebuild existing clips")
    args = parser.parse_args()
    if sum((bool(args.cards), args.all, args.prune)) != 1:
        parser.error("Specify one or more card IDs, --all or --prune")
    if args.prune:
        if args.region or args.force:
            parser.error("--prune applies to the entire local cache")
        return prune(ART_DIRECTORY)
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    if not shutil.which("ffmpeg"):
        parser.error("Install FFmpeg with libx264 support")
    bundles = {}
    requested = set(args.cards)
    found = set()
    regions = (args.region,) if args.region else REGIONS
    for region in regions:
        root = args.bundle_root / region / "AssetBundles" / "Android"
        eligible = eligible_cards(region)
        if not eligible:
            parser.error(f"Missing or empty masters for {region}")
        if args.all and not root.is_dir():
            parser.error(f"Missing {root}. Check --bundle-root")
        for card_id in sorted(eligible if args.all else eligible & requested):
            path = root / f"ondemand_premium_card_{card_id:09d}"
            if not args.all and not path.is_file():
                parser.error(
                    f"Missing {path}. Check your bundle checkout or --bundle-root"
                )
            bundles[card_key(region, card_id)] = path
            found.add(card_id)
    if missing := requested - found:
        parser.error(f"Unknown or ineligible card IDs: {sorted(missing)}")
    if not bundles:
        parser.error("No eligible cards. Check the regional masters under assets/")
    failures = build(
        bundles,
        ART_DIRECTORY,
        args.jobs,
        args.force,
        complete_regions=regions if args.all else (),
    )
    if failures:
        raise SystemExit(f"Failed to render {failures} card entries")


if __name__ == "__main__":
    main()
