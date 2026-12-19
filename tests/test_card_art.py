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
from render_card_art import Job, Source
from miyu_bot.bot.servers import Server
from miyu_bot.commands.common.card_art import (
    MAX_BYTES,
    CardArt,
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
    assert available_animations(tmp_path) == {"jp/000000001": CardArt(paths[0])}


def test_published_region_supersedes_local_cache(tmp_path):
    root = tmp_path / "data"
    (root / "jp").mkdir(parents=True)
    old = "a" * 64
    (tmp_path / (old + ".mp4")).write_bytes(b"clip")
    (tmp_path / "index.json").write_text(
        json.dumps({"jp/000000111": old, "en/000000111": old})
    )
    manifest = root / "jp/card-art.json"
    manifest.write_text(
        json.dumps(
            {
                "jp/000000222": {
                    "video": "b" * 64,
                    "page": "c" * 64,
                    "birthday": "d" * 64,
                },
                "en/000000222": old,
            }
        )
    )
    local = available_animations(tmp_path)
    assert set(local) == {"jp/000000111", "en/000000111"}
    assert available_animations(tmp_path, published_root=root) == {
        "en/000000111": local["en/000000111"],
        "jp/000000222": CardArt(
            tmp_path / ("b" * 64 + ".mp4"),
            tmp_path / ("c" * 64 + ".html"),
            tmp_path / ("d" * 64 + ".mp4"),
        ),
    }
    manifest.write_text("{")
    assert available_animations(tmp_path, published_root=root) == {
        "en/000000111": local["en/000000111"]
    }


@pytest.mark.parametrize(
    "index",
    [
        "{",
        "[]",
        '{"jp/000000001": "../video"}',
        '{"jp/000000001": 1}',
        json.dumps({"unknown/000000001": "a" * 64}),
        json.dumps({"jp/000000001": {"page": "a" * 64}}),
        json.dumps({"jp/000000001": {"video": "a" * 64, "page": "../escape"}}),
        json.dumps({"jp/000000001": {"video": "a" * 64, "extra": "b" * 64}}),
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
    cards.bot = SimpleNamespace(config={}, asset_url="https://assets.example/")
    cards.uploading_messages = set()
    cards.animations = {"en/000000123": CardArt(path)}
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
    cards.animations["jp/000000123"] = CardArt(path)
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


@pytest.mark.parametrize("birthday", [True, False])
async def test_video_links_to_viewer_and_optional_birthday(shortcut, birthday):
    cards, card, interaction, path = shortcut
    cards.bot.config["card_art_url"] = "https://cdn.example/art"
    cards.animations["en/000000123"] = CardArt(
        path,
        path.with_suffix(".html"),
        path.with_name("frame.mp4") if birthday else None,
    )
    await cards.animation_shortcut("ctx", card, Server.EN, interaction)
    reply = interaction.edit_original_response.await_args.kwargs
    (video,) = reply["attachments"]
    assert video.fp.closed
    links = reply["view"].children
    expected = [("animation-viewer", "https://cdn.example/art/clip.html")]
    if birthday:
        expected.append(("birthday-video", "https://cdn.example/art/frame.mp4"))
    assert [(button.label, button.url) for button in links] == expected


@pytest.mark.parametrize("case", ["hosted", "oversized", "denied", "413", "40005"])
async def test_full_quality_link_if_upload_not_possible(shortcut, case):
    cards, card, interaction, path = shortcut
    cards.bot.config["card_art_url"] = "https://assets.example/card-art/"
    cards.animations["en/000000123"] = CardArt(
        path, path.with_suffix(".html"), path.with_name("frame.mp4")
    )
    if case == "hosted":
        path.unlink()
    elif case == "oversized":
        interaction.filesize_limit = 3
    elif case == "denied":
        interaction.app_permissions.attach_files = False
    else:
        error = discord.HTTPException(
            Mock(status=413 if case == "413" else 400),
            {"code": 40005 if case == "40005" else 0},
        )
        interaction.edit_original_response.side_effect = [error, None]
    await cards.animation_shortcut("ctx", card, Server.EN, interaction)
    if case in {"hosted", "oversized", "denied"}:
        interaction.response.defer.assert_not_awaited()
        reply = interaction.response.send_message.await_args.kwargs
    else:
        reply = interaction.edit_original_response.await_args.kwargs
        assert reply["attachments"] == []
        assert (
            interaction.edit_original_response.await_args_list[0]
            .kwargs["attachments"][0]
            .fp.closed
        )
    assert reply["content"].endswith("\nhttps://assets.example/card-art/clip.mp4")
    assert [btn.url for btn in reply["view"].children] == [
        "https://assets.example/card-art/clip.html",
        "https://assets.example/card-art/frame.mp4",
    ]
    assert reply["allowed_mentions"].to_dict() == {"parse": []}
    assert not cards.uploading_messages


@pytest.mark.parametrize("birthday", [False, True])
async def test_full_quality_link_does_not_require_a_page(shortcut, birthday):
    cards, card, interaction, path = shortcut
    cards.bot.config["card_art_url"] = "https://assets.example/card-art"
    frame = path.with_name("frame.mp4") if birthday else None
    cards.animations["en/000000123"] = CardArt(path, birthday=frame)
    interaction.filesize_limit = 3
    await cards.animation_shortcut("ctx", card, Server.EN, interaction)
    reply = interaction.response.send_message.await_args.kwargs
    assert reply["content"].endswith("\nhttps://assets.example/card-art/clip.mp4")
    if birthday:
        (link,) = reply["view"].children
        assert link.url == "https://assets.example/card-art/frame.mp4"
    else:
        assert "view" not in reply


@pytest.mark.parametrize("config", [{}, {"card_art_url": ""}])
async def test_local_only_installation_never_posts_links(shortcut, config):
    cards, card, interaction, path = shortcut
    cards.bot.config = config
    cards.animations["en/000000123"] = CardArt(path, path.with_suffix(".html"))
    interaction.filesize_limit = 1
    await cards.animation_shortcut("ctx", card, Server.EN, interaction)
    interaction.response.send_message.assert_awaited_once_with(
        "animation-unavailable", ephemeral=True
    )


@pytest.mark.parametrize("case", ["no clip", "deleted", "empty", "oversized", "denied"])
async def test_unavailable_animation_leaves_card_alone(shortcut, case):
    cards, card, interaction, path = shortcut
    cards.bot.config["card_art_url"] = ""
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
    cards.bot.config["card_art_url"] = ""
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


async def test_upload_timeout_keeps_the_hosted_link(shortcut):
    cards, card, interaction, _ = shortcut
    cards.bot.config["card_art_url"] = "https://assets.example/card-art/"
    send = interaction.edit_original_response
    send.side_effect = [TimeoutError(), None]
    with pytest.raises(TimeoutError):
        await cards.animation_shortcut("ctx", card, Server.EN, interaction)
    reply = send.await_args.kwargs
    assert reply["attachments"] == []
    assert reply["content"].endswith("/card-art/clip.mp4")
    assert not cards.uploading_messages


def test_render_failure_preserves_last_complete_clip(
    tmp_path, monkeypatch, inline_workers
):
    target = tmp_path / "clip.mp4"
    target.write_bytes(b"previous")

    def broken_encode(bundle, path, *, birthday):
        path.write_bytes(b"partial")
        raise RuntimeError("encoder failed")

    monkeypatch.setattr(render_card_art, "encode", broken_encode)
    ((digest, error),) = render_card_art.render_jobs(
        [Job(Source(Path("bundle")), target, "video")], 1
    )
    assert digest == target and "encoder failed" in error
    assert target.read_bytes() == b"previous"
    assert list(tmp_path.iterdir()) == [target]


def test_completed_files_resume_without_workers(tmp_path, monkeypatch):
    keys = ["jp/000000123", "en/000000123"]
    digest = "a" * 64
    (tmp_path / f"{digest}.mp4").write_bytes(b"video")
    (tmp_path / "index.json").write_text(json.dumps({"jp/000000222": "b" * 64}))
    art = CardArt(tmp_path / f"{digest}.mp4")
    monkeypatch.setattr(render_card_art, "plan", lambda bundles, directory: {art: keys})
    assert (
        render_card_art.build(
            dict.fromkeys(keys, Source(Path("unused"))), tmp_path, 1, False
        )
        == 0
    )
    assert read_index(tmp_path) == {
        "jp/000000123": art,
        "en/000000123": art,
        "jp/000000222": CardArt(tmp_path / ("b" * 64 + ".mp4")),
    }


def test_cache_tracks_regional_bundle_dependencies(tmp_path, monkeypatch):
    art = SimpleNamespace(
        RENDER_VERSION=1,
        PAGE_VERSION=1,
        inspect_bundle=lambda p: ([p.with_name("shared")], False),
    )
    monkeypatch.setitem(sys.modules, "d4dj_utils.card_art", art)
    bundles = {}
    for region in ("jp", "en"):
        bundle = tmp_path / region / "bundle"
        bundle.parent.mkdir()
        bundle.write_bytes(b"same")
        bundle.with_name("shared").write_bytes(b"same")
        bundles[f"{region}/000000123"] = Source(bundle)
    initial = render_card_art.plan(bundles, tmp_path)
    assert list(initial.values()) == [list(bundles)]
    monkeypatch.setattr(render_card_art, "DURATION_SECONDS", 15)
    (original,) = initial
    (changed,) = render_card_art.plan(bundles, tmp_path)
    assert changed.video != original.video and changed.page == original.page
    art.PAGE_VERSION += 1
    (upgraded,) = render_card_art.plan(bundles, tmp_path)
    assert upgraded.video == changed.video and upgraded.page != changed.page
    (tmp_path / "en/shared").write_bytes(b"different")
    assert len(render_card_art.plan(bundles, tmp_path)) == 2
    (tmp_path / "jp/shared").write_bytes(b"different")
    (tmp_path / "jp/bundle").write_bytes(b"changed")
    assert len(render_card_art.plan(bundles, tmp_path)) == 2


@pytest.mark.parametrize("size", [0, MAX_BYTES + 1])
def test_invalid_output_never_becomes_a_cache_hit(
    tmp_path, monkeypatch, size, inline_workers
):
    def encode(bundle, path, *, birthday):
        with path.open("wb") as f:
            f.truncate(size)

    monkeypatch.setattr(render_card_art, "encode", encode)
    job = Job(Source(Path("bundle")), tmp_path / "clip.mp4", "video")
    ((_, error),) = render_card_art.render_jobs([job], 1)
    assert error
    assert not list(tmp_path.iterdir())


def test_batch_isolates_missing_inputs_and_failed_encodes(
    tmp_path, monkeypatch, inline_workers
):
    def dependencies(path):
        if path.name == "corrupt":
            raise ValueError("invalid bundle")
        return [path.with_name("missing-effect")], False

    art = SimpleNamespace(
        RENDER_VERSION=1,
        PAGE_VERSION=1,
        inspect_bundle=dependencies,
        render_page=lambda *a, **kw: "<html>art</html>",
    )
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

    def encode(bundle, path, *, birthday):
        if bundle.name == "broken":
            raise RuntimeError("unplayable scene")
        path.write_bytes(b"complete")

    monkeypatch.setattr(render_card_art, "encode", encode)
    failures = render_card_art.build(
        {k: Source(p) for k, p in paths.items()},
        tmp_path,
        1,
        False,
        complete_regions=("jp",),
    )
    assert failures == 3
    index = read_index(tmp_path)
    assert set(index) == {"jp/000000002", "jp/000000003", "en/000000100"}
    assert index["jp/000000002"].video.stem == previous["jp/000000002"]
    assert (
        available_animations(tmp_path)["jp/000000003"].video.read_bytes() == b"complete"
    )


def test_render_variants_once_and_resume_failed_page(
    tmp_path, monkeypatch, inline_workers
):
    bundle = tmp_path / "bundle"
    bundle.write_bytes(b"prefab")
    key = "jp/000000123"
    other = "en/000000123"
    sources = {key: Source(bundle, 630), other: Source(bundle, 630)}
    art = SimpleNamespace(
        RENDER_VERSION=1, PAGE_VERSION=1, inspect_bundle=lambda p: ([], True)
    )
    monkeypatch.setitem(sys.modules, "d4dj_utils.card_art", art)
    seen = []

    def encode(source, path, *, birthday):
        seen.append(birthday)
        path.write_bytes(b"frame" if birthday else b"plain")

    monkeypatch.setattr(render_card_art, "encode", encode)
    art.render_page = Mock(return_value="live")
    assert render_card_art.build(sources, tmp_path, 1, False) == 0
    assert seen == [False, True]
    art.render_page.assert_called_once_with(bundle, birthday=630)
    initial = available_animations(tmp_path)
    assert initial[key] == initial[other]
    assert initial[key].birthday.read_bytes() == b"frame"
    assert initial[key].video.read_bytes() == b"plain"
    assert initial[key].page.read_text() == "live"

    art.PAGE_VERSION = 2
    art.render_page.side_effect = ValueError("bad page")
    assert render_card_art.build(sources, tmp_path, 1, False) == 2
    assert available_animations(tmp_path) == initial
    art.render_page.side_effect = None
    assert render_card_art.build(sources, tmp_path, 1, False) == 0
    changed = available_animations(tmp_path)
    assert changed[key].page != initial[key].page and seen == [False, True]
    render_card_art.prune(tmp_path)
    assert not initial[key].page.exists() and changed[key].page.exists()
    changed[key].page.unlink()
    changed[key].birthday.unlink()
    assert available_animations(tmp_path)[key] == CardArt(initial[key].video)
    assert render_card_art.build(sources, tmp_path, 1, False) == 0
    assert available_animations(tmp_path) == changed and seen == [False, True, True]


def test_worker_crash_only_skips_broken_card(tmp_path, monkeypatch, inline_workers):
    calls = []

    def worker(job, work_dir):
        bundle, target = job.source.bundle, job.target
        calls.append(bundle.name)
        if bundle.name == "bad":
            (work_dir / target.name).write_bytes(b"unfinished")
            raise BrokenProcessPool("worker exited")
        return target, None

    monkeypatch.setattr(render_card_art, "render", worker)
    jobs = [
        Job(Source(Path(name)), tmp_path / f"{name}.mp4", "video")
        for name in ("first", "bad", "last")
    ]
    first, bad, last = render_card_art.render_jobs(jobs, 2)
    assert calls == ["first", "bad", "bad", "last"]
    assert first == (jobs[0].target, None) and last == (jobs[-1].target, None)
    assert bad[0] == jobs[1].target and "worker exited" in bad[1]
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
        Scene=lambda path: SimpleNamespace(),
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
    assert stream["color_range"] == "tv"
    assert (
        stream["color_space"]
        == stream["color_primaries"]
        == stream["color_transfer"]
        == "bt709"
    )
    assert (stream["width"], stream["height"]) == size
    assert stream["avg_frame_rate"] == "30/1" and stream["nb_frames"] == "900"
    assert float(stream["duration"]) == 30
    assert 0 < clip.stat().st_size <= MAX_BYTES
    data = clip.read_bytes()
    assert data.index(b"moov") < data.index(b"mdat")
