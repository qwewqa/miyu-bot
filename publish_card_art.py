"""Publish one region's animated cards after the Kotlin asset update."""

import argparse
import base64
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from miyu_bot.commands.common.card_art import PUBLISHED_INDEX, REGIONS, card_key
from render_card_art import (
    file_hash,
    file_jobs,
    plan,
    regional_sources,
    render_jobs,
    write_index,
)

PREFIX = "card-art/"


def object_sizes(bucket: str) -> dict[str, int]:
    # The AWS CLI paginates the listing. One listing covers both regions.
    # fmt: off
    result = subprocess.check_output(
        [
            "aws", "s3api", "list-objects-v2",
            "--bucket", bucket,
            "--prefix", PREFIX,
            "--query", "Contents[].[Key,Size]",
            "--output", "json", "--no-cli-pager",
        ]
    )
    # fmt: on
    return {key.removeprefix(PREFIX): size for key, size in json.loads(result) or []}


def upload(bucket: str, path: Path):
    mime = "text/html; charset=utf-8" if path.suffix == ".html" else "video/mp4"
    # fmt: off
    subprocess.run(
        [
            "aws", "s3api", "put-object",
            "--bucket", bucket,
            "--key", PREFIX + path.name,
            "--body", str(path),
            "--if-none-match", "*",
            "--checksum-sha256", base64.b64encode(file_hash(path)).decode("ascii"),
            "--content-type", mime,
            "--cache-control", "public, max-age=31536000, immutable",
            "--no-cli-pager",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    # fmt: on


def publish(data: Path, region: str, bucket: str, *, dry_run=False):
    sources = {
        card_key(region, card_id): source
        for card_id, source in regional_sources(data, region).items()
    }
    if not sources:
        raise ValueError(f"No eligible cards under {data / region}")
    for source in sources.values():
        if not source.bundle.is_file():
            raise FileNotFoundError(f"Missing card bundle {source.bundle}")

    with TemporaryDirectory() as tmp:
        sizes = object_sizes(bucket)
        groups = plan(sources, Path(tmp))
        index = {key: art for art, keys in groups.items() for key in keys}
        if index.keys() != sources.keys():
            raise ValueError("Incomplete render plan. Check the bundle errors above.")

        jobs = file_jobs(groups, sources)
        pending = []
        for path, job in jobs.items():
            if path.name not in sizes:
                pending.append(job)
            elif sizes[path.name] == 0:
                raise ValueError(f"Empty object in S3: {path.name}")
        print(
            f"{region}: {len(index)} cards, {len(jobs)} files, "
            f"{len(pending)} to render and upload",
            flush=True,
        )
        if dry_run:
            return

        for i, (path, error) in enumerate(render_jobs(pending, jobs=1), 1):
            if error:
                raise RuntimeError(error)
            upload(bucket, path)
            sizes[path.name] = path.stat().st_size
            path.unlink()
            job = jobs[path]
            print(
                f"Uploaded {i}/{len(pending)} {job.source.bundle.name} ({job.variant})",
                flush=True,
            )

        # A failed run leaves the last published index intact. The next run
        # reuses any immutable objects that made it to S3.
        if pending:
            verified = object_sizes(bucket)
            for path in jobs:
                if verified.get(path.name) != sizes[path.name]:
                    raise ValueError(f"Missing or incomplete upload: {path.name}")
        write_index(data / region / PUBLISHED_INDEX, index)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path, help="directory containing jp/ and en/")
    parser.add_argument("region", choices=REGIONS)
    parser.add_argument(
        "--bucket", required=True, type=str.strip, help="S3 bucket for card-art/"
    )
    parser.add_argument("--dry-run", action="store_true", help="list and plan only")
    args = parser.parse_args()
    if not args.bucket:
        parser.error("--bucket must not be blank")
    try:
        publish(args.data, args.region, args.bucket, dry_run=args.dry_run)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"Card art publication failed: {error}") from error


if __name__ == "__main__":
    main()
