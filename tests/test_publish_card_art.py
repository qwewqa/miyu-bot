import base64
import hashlib
import json
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import publish_card_art as publisher
import render_card_art
from render_card_art import Source


@pytest.fixture
def region(tmp_path, monkeypatch, inline_workers):
    (tmp_path / "jp").mkdir()
    bundle = tmp_path / "jp/prefab"
    bundle.write_bytes(b"card")
    sources = {123: Source(bundle, birthday=630)}
    monkeypatch.setattr(publisher, "regional_sources", lambda *args: sources)
    renderer = SimpleNamespace(
        PAGE_VERSION=1, RENDER_VERSION=1, inspect_bundle=lambda path: ([], True)
    )
    monkeypatch.setitem(sys.modules, "d4dj_utils.card_art", renderer)

    def render(job, work):
        job.target.write_bytes(job.variant.encode())
        return job.target, None

    def upload(bucket, path):
        remote[path.name] = path.stat().st_size

    remote = {}
    monkeypatch.setattr(render_card_art, "render", render)
    monkeypatch.setattr(publisher, "object_sizes", lambda bucket: remote.copy())
    monkeypatch.setattr(publisher, "upload", upload)
    return remote, renderer


def test_publish_and_refresh_only_changed_page(region, tmp_path):
    remote, renderer = region
    manifest = tmp_path / "jp/card-art.json"
    publisher.publish(tmp_path, "jp", "bucket", dry_run=True)
    assert not remote and not manifest.exists()

    publisher.publish(tmp_path, "jp", "bucket")
    first = json.loads(manifest.read_text())["jp/000000123"]
    assert set(remote) == {
        first["page"] + ".html",
        first["video"] + ".mp4",
        first["birthday"] + ".mp4",
    }
    renderer.PAGE_VERSION += 1
    publisher.publish(tmp_path, "jp", "bucket")
    second = json.loads(manifest.read_text())["jp/000000123"]
    assert first["page"] != second["page"]
    assert second == {**first, "page": second["page"]}
    assert len(remote) == 4


def test_retry_uses_completed_objects_without_local_cache(
    region, tmp_path, monkeypatch
):
    remote, _ = region
    manifest = tmp_path / "jp/card-art.json"
    manifest.write_text("previous")
    seen = []
    put = publisher.upload
    render = Mock(wraps=render_card_art.render)
    monkeypatch.setattr(render_card_art, "render", render)

    def interrupt(bucket, path):
        assert path.name not in remote
        seen.append(path.name)
        if len(seen) == 2:
            raise OSError("upload failed")
        put(bucket, path)

    monkeypatch.setattr(publisher, "upload", interrupt)
    with pytest.raises(OSError, match="upload failed"):
        publisher.publish(tmp_path, "jp", "bucket")
    assert manifest.read_text() == "previous"
    assert set(remote) == {seen[0]}
    assert render.call_count == 2
    publisher.publish(tmp_path, "jp", "bucket")
    snapshot = manifest.read_bytes()
    assert len(remote) == 3 and len(seen) == 4
    publisher.publish(tmp_path, "jp", "bucket")
    assert manifest.read_bytes() == snapshot
    assert render.call_count == len(seen) == 4


def test_missing_upload_does_not_publish_index(region, tmp_path, monkeypatch):
    monkeypatch.setattr(publisher, "upload", lambda bucket, path: None)
    with pytest.raises(ValueError, match="incomplete upload"):
        publisher.publish(tmp_path, "jp", "bucket")
    assert not (tmp_path / "jp/card-art.json").exists()


def test_render_error_preserves_index(region, tmp_path, monkeypatch):
    remote, _ = region
    manifest = tmp_path / "jp/card-art.json"
    manifest.write_text("previous")
    monkeypatch.setattr(
        render_card_art, "render", lambda job, work: (job.target, "failed")
    )
    with pytest.raises(RuntimeError, match="failed"):
        publisher.publish(tmp_path, "jp", "bucket")
    assert not remote and manifest.read_text() == "previous"


def test_missing_bundle_preserves_index(region, tmp_path):
    manifest = tmp_path / "jp/card-art.json"
    manifest.write_text("previous")
    (tmp_path / "jp/prefab").unlink()
    with pytest.raises(FileNotFoundError):
        publisher.publish(tmp_path, "jp", "bucket")
    assert manifest.read_text() == "previous"


def test_invalid_bundle_stops_before_upload(region, tmp_path, monkeypatch):
    remote, renderer = region
    monkeypatch.setattr(renderer, "inspect_bundle", Mock(side_effect=ValueError))
    with pytest.raises(ValueError, match="Incomplete render plan"):
        publisher.publish(tmp_path, "jp", "bucket")
    assert not remote and not (tmp_path / "jp/card-art.json").exists()


def test_empty_object_blocks_publication(region, tmp_path):
    remote, _ = region
    manifest = tmp_path / "jp/card-art.json"
    publisher.publish(tmp_path, "jp", "bucket")
    remote[next(iter(remote))] = 0
    manifest.write_text("previous")
    with pytest.raises(ValueError, match="Empty object"):
        publisher.publish(tmp_path, "jp", "bucket")
    assert manifest.read_text() == "previous"


def test_blank_bucket_is_a_usage_error(monkeypatch):
    monkeypatch.setattr(
        sys, "argv", ["publish_card_art.py", ".", "jp", "--bucket", " "]
    )
    with pytest.raises(SystemExit) as error:
        publisher.main()
    assert error.value.code == 2


def test_list_published_objects(monkeypatch):
    listing = Mock(side_effect=[b"null", b'[["card-art/clip.mp4", 1234]]'])
    monkeypatch.setattr(subprocess, "check_output", listing)
    assert publisher.object_sizes("example") == {}
    assert publisher.object_sizes("example") == {"clip.mp4": 1234}


@pytest.mark.parametrize(
    "suffix, mime", [(".html", "text/html; charset=utf-8"), (".mp4", "video/mp4")]
)
def test_upload_is_immutable_and_checksummed(tmp_path, monkeypatch, suffix, mime):
    path = tmp_path / ("a" * 64 + suffix)
    path.write_bytes(b"file")
    run = Mock()
    monkeypatch.setattr(subprocess, "run", run)
    publisher.upload("example", path)
    args = run.call_args.args[0]
    assert run.call_args.kwargs["check"]
    assert args[:3] == ["aws", "s3api", "put-object"]
    assert args[args.index("--key") + 1] == "card-art/" + path.name
    assert args[args.index("--content-type") + 1] == mime
    assert args[args.index("--if-none-match") + 1] == "*"
    assert args[args.index("--checksum-sha256") + 1] == base64.b64encode(
        hashlib.sha256(b"file").digest()
    ).decode("ascii")
