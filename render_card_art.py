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
from typing import NamedTuple

from d4dj_utils.master.asset_manager import AssetManager

from miyu_bot.commands.common.card_art import (
    ART_DIRECTORY,
    MAX_BYTES,
    REGIONS,
    CardArt,
    card_key,
    read_index,
    usable,
)

FPS = 30
DURATION_SECONDS = 30
ENCODER_VERSION = 4


class Source(NamedTuple):
    bundle: Path
    birthday: int = 0


class Job(NamedTuple):
    source: Source
    target: Path
    variant: str


def regional_sources(
    data: Path, region: str, *, bundle_root: Path | None = None
) -> dict[int, Source]:
    """Pair each eligible card's prefab with its character's birthday (MMDD)."""
    root = (bundle_root or data) / region / "AssetBundles" / "Android"
    assets = AssetManager(data / region, drop_extra_fields=True)
    try:
        return {
            card.id: Source(
                root / f"ondemand_premium_card_{card.id:09d}", card.character.birthday
            )
            for card in assets.card_master.values()
            if card.rarity.has_premium_illustration
        }
    finally:
        assets.db.close()


def file_hash(path: Path) -> bytes:
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").digest()


def plan(sources: dict[str, Source], directory: Path) -> dict[CardArt, list[str]]:
    """Hash the source files once and invalidate pages and videos independently."""
    from d4dj_utils.card_art import PAGE_VERSION, RENDER_VERSION, inspect_bundle

    recipe = f"{RENDER_VERSION}/{ENCODER_VERSION}/{FPS}/{DURATION_SECONDS}/{MAX_BYTES}".encode()
    groups = defaultdict(list)
    shared = {}
    for key, (path, birthday) in sources.items():
        try:
            dependencies, has_frame = inspect_bundle(path)
            content = file_hash(path)
            for dep in dependencies:
                if dep not in shared:
                    if dep.is_file():
                        shared[dep] = file_hash(dep)
                    else:
                        print(
                            f"Optional bundle not found: {dep}",
                            file=sys.stderr,
                        )
                        shared[dep] = bytes(32)
                content += shared[dep]
            page_recipe = f"{RENDER_VERSION}/html/{PAGE_VERSION}/{birthday if has_frame else 0}".encode()
            video = hashlib.sha256(recipe + content).hexdigest()
            page = hashlib.sha256(page_recipe + content).hexdigest()
            frame = (
                hashlib.sha256(recipe + b"/birthday" + content).hexdigest()
                if has_frame
                else None
            )
            art = CardArt(
                directory / f"{video}.mp4",
                directory / f"{page}.html",
                directory / f"{frame}.mp4" if frame else None,
            )
            groups[art].append(key)
        except Exception as error:
            print(f"Skipping {key}: {error}", file=sys.stderr)
    return groups


def file_jobs(groups, sources) -> dict[Path, Job]:
    """Different cards and regions can share an output file."""
    return {
        target: Job(sources[keys[0]], target, kind)
        for art, keys in groups.items()
        for kind, target in art._asdict().items()
        if target
    }


def write_index(path: Path, index: dict[str, CardArt]):
    entries = {
        key: {kind: file.stem for kind, file in art._asdict().items() if file}
        for key, art in index.items()
    }
    with TemporaryDirectory(dir=path.parent, prefix=".render-") as tmp:
        staged = Path(tmp) / path.name
        staged.write_text(
            json.dumps(entries, sort_keys=True, indent=2) + "\n", encoding="utf-8"
        )
        staged.replace(path)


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


def encode(bundle: Path, output: Path, *, birthday=False):
    from d4dj_utils.card_art import NATIVE_SIZE, Scene, render_frames

    scene = Scene(bundle)
    if birthday:
        from d4dj_utils.card_art import add_birthday_frame

        if not add_birthday_frame(scene):
            raise ValueError("Missing birthday frame")
    count = DURATION_SECONDS * FPS
    # Reserve one second for the rate control buffer and 2% for the container.
    bitrate = int(MAX_BYTES * 8 * 0.98 / (DURATION_SECONDS + 1))
    width, height = NATIVE_SIZE
    # Tag the converted frames. FFmpeg can discard output-only color flags
    # when it negotiates the raw RGB input format.
    filters = (
        "scale=out_color_matrix=bt709,format=yuv420p,"
        "setparams=colorspace=bt709:range=limited:color_primaries=bt709:color_trc=bt709"
    )
    # At this frame size Level 4.0 allows five references. The animation
    # tune would otherwise double the medium preset's three references.
    # fmt: off
    command = [
        "ffmpeg", "-nostdin", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{width}x{height}",
        "-r", str(FPS), "-i", "pipe:0",
        "-vf", filters, "-an", "-c:v", "libx264", "-threads", "4",
        "-tune", "animation", "-refs", "5", "-level:v", "4.0", "-crf", "20",
        "-maxrate", str(bitrate), "-bufsize", str(bitrate),
        "-movflags", "+faststart", str(output),
    ]
    # fmt: on
    with render_frames(scene, [i / FPS for i in range(count)]) as frames:
        write_video(frames, command)


def render(job: Job, work_dir: Path) -> tuple[Path, str | None]:
    source, target, variant = job
    try:
        path = work_dir / target.name
        if variant == "page":
            from d4dj_utils.card_art import render_page

            html = render_page(source.bundle, birthday=source.birthday)
            path.write_text(html, encoding="utf-8")
        else:
            encode(source.bundle, path, birthday=variant == "birthday")
        if not usable(path):
            raise ValueError(f"Missing, empty or oversized {variant}")
        path.replace(target)
    except Exception as error:
        return target, f"{source.bundle} ({variant}): {error}"
    return target, None


def render_batch(batch, jobs):
    # The parent owns the scratch directory so a driver crash leaves no partial files.
    directory = batch[0].target.parent
    with (
        TemporaryDirectory(dir=directory, prefix=".render-") as tmp,
        ProcessPoolExecutor(
            max_workers=min(jobs, len(batch)),
            mp_context=multiprocessing.get_context("spawn"),
        ) as pool,
    ):
        work = Path(tmp)
        if jobs == 1:
            # The publisher uploads each file before requesting the next one.
            for job in batch:
                yield pool.submit(render, job, work).result()
        else:
            yield from pool.map(render, batch, repeat(work))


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
            for job in batch[done:]:
                try:
                    yield from render_batch([job], 1)
                except BrokenProcessPool as error:
                    yield job.target, f"{job.source.bundle} ({job.variant}): {error}"


def build(
    bundles: dict[str, Source],
    directory: Path,
    jobs: int,
    force: bool,
    *,
    complete_regions=(),
) -> int:
    directory.mkdir(exist_ok=True, parents=True)
    index = read_index(directory)
    print(f"Checking {len(bundles)} card bundles", flush=True)
    groups = plan(bundles, directory)
    failures = len(bundles) - sum(map(len, groups.values()))
    if not groups:
        return failures
    pending = [
        job
        for path, job in file_jobs(groups, bundles).items()
        if force or not usable(path)
    ]
    print(f"{len(groups)} distinct cards, {len(pending)} files to render", flush=True)
    failed = set()
    for i, (target, error) in enumerate(render_jobs(pending, jobs), 1):
        if error:
            failed.add(target)
            print(error, file=sys.stderr, flush=True)
        if i % 25 == 0 or i == len(pending):
            print(f"Processed {i}/{len(pending)} files", flush=True)

    for art, keys in groups.items():
        if failed.intersection(art):
            failures += len(keys)
        else:
            index.update(dict.fromkeys(keys, art))

    # Leave other regions and the last good version of failed renders intact.
    for key in list(index):
        if key.partition("/")[0] in complete_regions and key not in bundles:
            del index[key]
    write_index(directory / "index.json", index)
    print("Restart the bot or reload its assets to pick up the updated index.")
    return failures


def prune(directory: Path):
    index = read_index(directory)
    if not index:
        raise SystemExit("Cannot prune without a populated index")
    used = {file for art in index.values() for file in art if file}
    for path in directory.iterdir():
        if (
            path not in used
            and re.fullmatch(r"[0-9a-f]{64}\.(mp4|html)", path.name)
            and path.is_file()
        ):
            path.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cards", nargs="*", type=int, help="card IDs to render")
    parser.add_argument("--all", action="store_true", help="render every eligible card")
    parser.add_argument("--region", choices=REGIONS, help="default: both regions")
    parser.add_argument(
        "--prune",
        action="store_true",
        help="remove unreferenced files after a completed build and bot reload",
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
    parser.add_argument("--force", action="store_true", help="rebuild existing files")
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
        eligible = regional_sources(
            Path("assets"), region, bundle_root=args.bundle_root
        )
        if not eligible:
            parser.error(f"Missing or empty masters for {region}")
        if args.all and not root.is_dir():
            parser.error(f"Missing {root}. Check --bundle-root")
        for card_id in sorted(eligible if args.all else eligible.keys() & requested):
            path = eligible[card_id].bundle
            if not args.all and not path.is_file():
                parser.error(
                    f"Missing {path}. Check your bundle checkout or --bundle-root"
                )
            bundles[card_key(region, card_id)] = eligible[card_id]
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
