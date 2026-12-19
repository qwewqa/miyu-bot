import json
import os
import subprocess
import sys
from concurrent.futures.process import BrokenProcessPool
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
import pytest

import render_card_art
from miyu_bot.bot.servers import Server
from miyu_bot.commands.common.card_art import (
    MAX_BYTES,
    available_animations,
    read_index,
)
from miyu_bot.commands.master_filter.card_filter import CardFilter


def test_index_only_advertises_usable_files(tmp_path):
    assert available_animations(tmp_path) == {}
    index = {f"jp/{n:09d}": str(n) * 64 for n in range(1, 6)}
    (tmp_path / "index.json").write_text(json.dumps(index))
    paths = [tmp_path / f"{digest}.mp4" for digest in index.values()]
    paths[0].write_bytes(b"video")
    paths[1].touch()
    paths[2].mkdir()
    with paths[3].open("wb") as file:
        file.truncate(MAX_BYTES + 1)
    assert available_animations(tmp_path) == {"jp/000000001": paths[0]}


@pytest.mark.parametrize(
    "index",
    [
        "{",
        "[]",
        '{"jp/000000001": "../video"}',
        '{"jp/000000001": 1}',
        json.dumps({"unknown/000000001": "a" * 64}),
    ],
)
def test_bad_index_does_not_break_card_commands(tmp_path, index):
    (tmp_path / "index.json").write_text(index)
    assert available_animations(tmp_path) == {}
    # The producer refuses to replace a damaged index with a partial one.
    with pytest.raises(ValueError):
        read_index(tmp_path)


@pytest.fixture
def shortcut(tmp_path):
    path = tmp_path / "clip.mp4"
    path.write_bytes(b"animation")
    cards = object.__new__(CardFilter)
    cards.uploading_messages = set()
    cards.animations = {"en/000000123": path}
    cards.l10n = {"ctx": SimpleNamespace(format_value=lambda name: name)}
    card = SimpleNamespace(
        id=123,
        assets=SimpleNamespace(path=Path("assets/en")),
        name="Card",
        rarity=SimpleNamespace(has_premium_illustration=True, rarity_name="SP"),
        character=SimpleNamespace(full_name_english="Example"),
    )
    interaction = SimpleNamespace(
        message=SimpleNamespace(id=456),
        response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock()),
        edit_original_response=AsyncMock(),
        app_permissions=discord.Permissions(attach_files=True),
        filesize_limit=MAX_BYTES,
    )
    return cards, card, interaction, path


def test_button_requires_eligible_rarity_and_matching_region(shortcut):
    cards, card, _, path = shortcut
    assert cards.check_animation_shortcut(card, None)
    card.assets.path = Path("assets/jp")
    assert not cards.animated(card)
    cards.animations["jp/000000123"] = path
    card.rarity.has_premium_illustration = False
    assert not cards.check_animation_shortcut(card, None)


async def test_button_sends_then_closes_attachment(shortcut):
    cards, card, interaction, _ = shortcut

    async def upload(*, content, attachments, allowed_mentions):
        interaction.response.defer.assert_awaited_once_with(thinking=True)
        assert content == "[EN] SP Card Example"
        (video,) = attachments
        assert video.filename == "card_en_000000123.mp4"
        assert video.fp.read() == b"animation"
        assert allowed_mentions.to_dict() == {"parse": []}

        # A second click during the upload must not post a duplicate.
        await cards.animation_shortcut("ctx", card, Server.EN, interaction)
        interaction.response.defer.assert_awaited_with()

    interaction.edit_original_response.side_effect = upload
    await cards.animation_shortcut("ctx", card, Server.EN, interaction)
    interaction.edit_original_response.assert_awaited_once()
    assert interaction.edit_original_response.await_args.kwargs["attachments"][
        0
    ].fp.closed
    assert not cards.uploading_messages


@pytest.mark.parametrize("case", ["no clip", "deleted", "empty", "oversized", "denied"])
async def test_unavailable_animation_leaves_card_alone(shortcut, case):
    cards, card, interaction, path = shortcut
    if case == "no clip":
        cards.animations.clear()
    elif case == "deleted":
        path.unlink()
    elif case == "empty":
        path.write_bytes(b"")
    elif case == "oversized":
        interaction.filesize_limit = 3
    elif case == "denied":
        interaction.app_permissions.attach_files = False
    await cards.animation_shortcut("ctx", card, Server.EN, interaction)
    interaction.response.defer.assert_not_awaited()
    interaction.response.send_message.assert_awaited_once_with(
        "animation-unavailable", ephemeral=True
    )


@pytest.mark.parametrize("status, code", [(403, 0), (413, 0), (400, 40005), (500, 0)])
async def test_upload_failure_releases_file_and_message(shortcut, status, code):
    cards, card, interaction, _ = shortcut
    send = interaction.edit_original_response
    send.side_effect = [
        discord.HTTPException(Mock(status=status), {"code": code}),
        None,
    ]
    if status == 500:
        with pytest.raises(discord.HTTPException):
            await cards.animation_shortcut("ctx", card, Server.EN, interaction)
    else:
        await cards.animation_shortcut("ctx", card, Server.EN, interaction)
    send.assert_awaited_with(content="animation-unavailable", attachments=[])
    assert send.await_args_list[0].kwargs["attachments"][0].fp.closed
    assert not cards.uploading_messages


async def test_upload_timeout_replaces_deferred_response(shortcut):
    cards, card, interaction, _ = shortcut
    send = interaction.edit_original_response
    send.side_effect = [TimeoutError(), None]
    with pytest.raises(TimeoutError):
        await cards.animation_shortcut("ctx", card, Server.EN, interaction)
    send.assert_awaited_with(content="animation-unavailable", attachments=[])
    assert not cards.uploading_messages


@pytest.fixture
def inline_workers(monkeypatch):
    # Keep the real staging directory and retry logic, but use synthetic encodes.
    monkeypatch.setattr(
        render_card_art,
        "ProcessPoolExecutor",
        lambda **kwargs: nullcontext(SimpleNamespace(map=map)),
    )


def test_render_failure_preserves_last_complete_clip(
    tmp_path, monkeypatch, inline_workers
):
    target = tmp_path / "clip.mp4"
    target.write_bytes(b"previous")

    def broken_encode(bundle, path):
        path.write_bytes(b"partial")
        raise RuntimeError("encoder failed")

    monkeypatch.setattr(render_card_art, "encode", broken_encode)
    ((digest, error),) = render_card_art.render_jobs([(Path("bundle"), target)], 1)
    assert digest == "clip" and "encoder failed" in error
    assert target.read_bytes() == b"previous"
    assert list(tmp_path.iterdir()) == [target]


def test_completed_files_resume_without_workers(tmp_path, monkeypatch):
    keys = ["jp/000000123", "en/000000123"]
    digest = "a" * 64
    (tmp_path / f"{digest}.mp4").write_bytes(b"video")
    (tmp_path / "index.json").write_text(json.dumps({"jp/000000222": "b" * 64}))
    monkeypatch.setattr(render_card_art, "plan", lambda bundles: {digest: keys})
    assert (
        render_card_art.build(dict.fromkeys(keys, Path("unused")), tmp_path, 1, False)
        == 0
    )
    assert read_index(tmp_path) == {
        "jp/000000123": digest,
        "en/000000123": digest,
        "jp/000000222": "b" * 64,
    }


def test_cache_tracks_regional_bundle_dependencies(tmp_path, monkeypatch):
    art = SimpleNamespace(
        RENDER_VERSION=1, dependencies=lambda p: [p.with_name("shared")]
    )
    monkeypatch.setitem(sys.modules, "d4dj_utils.card_art", art)
    bundles = {}
    for region in ("jp", "en"):
        bundle = tmp_path / region / "bundle"
        bundle.parent.mkdir()
        bundle.write_bytes(b"same")
        bundle.with_name("shared").write_bytes(b"same")
        bundles[f"{region}/000000123"] = bundle
    assert list(render_card_art.plan(bundles).values()) == [list(bundles)]
    (tmp_path / "en/shared").write_bytes(b"different")
    assert len(render_card_art.plan(bundles)) == 2
    (tmp_path / "jp/shared").write_bytes(b"different")
    (tmp_path / "jp/bundle").write_bytes(b"changed")
    assert len(render_card_art.plan(bundles)) == 2


@pytest.mark.parametrize("size", [0, MAX_BYTES + 1])
def test_invalid_output_never_becomes_a_cache_hit(
    tmp_path, monkeypatch, size, inline_workers
):
    def encode(bundle, path):
        with path.open("wb") as f:
            f.truncate(size)

    monkeypatch.setattr(render_card_art, "encode", encode)
    job = (Path("bundle"), tmp_path / "clip.mp4")
    ((_, error),) = render_card_art.render_jobs([job], 1)
    assert error
    assert not list(tmp_path.iterdir())


def test_batch_isolates_missing_inputs_and_failed_encodes(
    tmp_path, monkeypatch, inline_workers
):
    def dependencies(path):
        if path.name == "corrupt":
            raise ValueError("invalid bundle")
        return [path.with_name("missing-effect")]

    art = SimpleNamespace(RENDER_VERSION=1, dependencies=dependencies)
    monkeypatch.setitem(sys.modules, "d4dj_utils.card_art", art)
    paths = {
        f"jp/{i:09d}": tmp_path / name
        for i, name in enumerate(["missing", "corrupt", "broken", "good"])
    }
    for path in list(paths.values())[1:]:
        path.write_bytes(path.name.encode())
    previous = {
        "jp/000000002": "a" * 64,
        "jp/000000100": "b" * 64,
        "en/000000100": "c" * 64,
    }
    (tmp_path / "index.json").write_text(json.dumps(previous))

    def encode(bundle, path):
        if bundle.name == "broken":
            raise RuntimeError("unplayable scene")
        path.write_bytes(b"complete")

    monkeypatch.setattr(render_card_art, "encode", encode)
    failures = render_card_art.build(
        paths, tmp_path, 1, False, complete_regions=("jp",)
    )
    assert failures == 3
    index = read_index(tmp_path)
    assert set(index) == {"jp/000000002", "jp/000000003", "en/000000100"}
    assert index["jp/000000002"] == previous["jp/000000002"]
    assert available_animations(tmp_path)["jp/000000003"].read_bytes() == b"complete"


def test_worker_crash_only_skips_broken_card(tmp_path, monkeypatch, inline_workers):
    calls = []

    def worker(job, work_dir):
        bundle, target = job
        calls.append(bundle.name)
        if bundle.name == "bad":
            (work_dir / target.name).write_bytes(b"unfinished")
            raise BrokenProcessPool("worker exited")
        return target.stem, None

    monkeypatch.setattr(render_card_art, "render", worker)
    jobs = [(Path(name), tmp_path / f"{name}.mp4") for name in ("first", "bad", "last")]
    first, bad, last = render_card_art.render_jobs(jobs, 2)
    assert calls == ["first", "bad", "bad", "last"]
    assert first == ("first", None) and last == ("last", None)
    assert bad[0] == "bad" and "worker exited" in bad[1]
    assert not list(tmp_path.iterdir())


def test_prune_requires_index_and_only_removes_old_digests(tmp_path):
    current = tmp_path / ("a" * 64 + ".mp4")
    old = tmp_path / ("b" * 64 + ".mp4")
    other = tmp_path / "sample.mp4"
    for path in current, old, other:
        path.touch()
    with pytest.raises(SystemExit):
        render_card_art.prune(tmp_path)
    assert old.exists()
    (tmp_path / "index.json").write_text(json.dumps({"jp/000000123": current.stem}))
    render_card_art.prune(tmp_path)
    assert not old.exists()
    assert current.exists() and other.exists()


def test_encoder_reports_early_exit_without_losing_diagnostics():
    command = [sys.executable, "-c", "import sys; sys.exit('encoder error')"]
    with pytest.raises(RuntimeError, match="status 1: encoder error"):
        render_card_art.write_video([bytes(1024 * 1024)], command)


def test_frame_error_survives_encoder_cleanup():
    def frames():
        yield b"frame"
        raise ValueError("broken frame")

    command = [sys.executable, "-c", "import sys; sys.stdin.buffer.read()"]
    with pytest.raises(ValueError, match="broken frame"):
        render_card_art.write_video(frames(), command)


@pytest.mark.skipif(
    not os.getenv("MIYU_TEST_FFMPEG"), reason="requires FFmpeg with libx264 and ffprobe"
)
def test_mp4_playback_format(tmp_path, monkeypatch):
    size = 1528, 1016
    rgba = bytes([255, 128, 0, 255]) * (size[0] * size[1])
    art = SimpleNamespace(
        NATIVE_SIZE=size,
        Scene=lambda path: SimpleNamespace(duration=0.2),
        render_frames=lambda scene, times: nullcontext((rgba for _ in times)),
    )
    monkeypatch.setitem(sys.modules, "d4dj_utils.card_art", art)
    clip = tmp_path / "sample.mp4"
    render_card_art.encode(Path("bundle"), clip)
    info = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_streams", "-of", "json", clip]
    )
    (stream,) = json.loads(info)["streams"]
    assert stream["codec_name"] == "h264" and stream["level"] <= 40
    assert stream["pix_fmt"] == "yuv420p"
    assert (
        stream["color_space"]
        == stream["color_primaries"]
        == stream["color_transfer"]
        == "bt709"
    )
    assert (stream["width"], stream["height"]) == size
    assert stream["avg_frame_rate"] == "30/1" and stream["nb_frames"] == "6"
    data = clip.read_bytes()
    assert data.index(b"moov") < data.index(b"mdat")
