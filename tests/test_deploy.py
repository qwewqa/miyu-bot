import io
import os
import socket
import subprocess
import sys
import tarfile
from unittest.mock import Mock, call

import pytest

import deploy
import deploy_host as host
from main import notify_ready


def commit(repo):
    deploy.git(repo, "add", ".")
    deploy.git(
        repo,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.invalid",
        "-c",
        "commit.gpgSign=false",
        "commit",
        "-qm",
        "test",
    )
    return deploy.revision(repo)


def checkout(directory, paths):
    directory.mkdir(parents=True, exist_ok=True)
    deploy.git(directory, "init", "-q")
    deploy.git(directory, "symbolic-ref", "HEAD", "refs/heads/master")
    for name in paths:
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture\n")
    return commit(directory)


def test_package_only_committed_runtime_and_pinned_chart(tmp_path):
    bot = tmp_path / "bot with spaces"
    library = tmp_path / "d4dj-utils"
    extension = library / deploy.EXTENSION
    checkout(
        bot, [*deploy.BOT_FILES, "config.json", ".env", "scripts.yaml", "assets/test"]
    )
    (bot / ".gitattributes").write_bytes(b"*.py text=auto\n")
    commit(bot)
    deploy.git(bot, "config", "core.autocrlf", "true")
    deploy.git(bot, "config", "core.eol", "crlf")
    checkout(library, ["d4dj_utils/__init__.py", *deploy.LIBRARY_FILES[1:]])
    pin = checkout(extension, ["__init__.py", "chart/mix.py", "tools/private"])
    deploy.git(
        library,
        "update-index",
        "--add",
        "--cacheinfo",
        f"160000,{pin},{deploy.EXTENSION}",
    )
    commit(library)

    _, payload = deploy.package(bot)
    with tarfile.open(fileobj=io.BytesIO(payload)) as archive:
        files = archive.getnames()
        assert archive.extractfile("miyu-bot/main.py").read() == b"fixture\n"
        assert "d4dj-utils/d4dj_utils/extended/chart/mix.py" in files
        assert "d4dj-utils/d4dj_utils/extended/tools/private" not in files
        for name in ("config.json", ".env", "scripts.yaml", "assets/test"):
            assert f"miyu-bot/{name}" not in files

    (extension / "chart/mix.py").write_text("uncommitted")
    with pytest.raises(SystemExit, match="changes"):
        deploy.package(bot)
    commit(extension)
    with pytest.raises(SystemExit, match="pinned commit"):
        deploy.package(bot)


def test_revision_ignores_only_root_ide_settings(tmp_path):
    head = checkout(tmp_path, [".idea/modules.xml", "main.py"])
    (tmp_path / ".idea/modules.xml").write_text("changed")
    deploy.git(tmp_path, "add", ".idea/modules.xml")
    (tmp_path / ".vscode").mkdir()
    (tmp_path / ".vscode/settings.json").write_text("{}")
    assert deploy.revision(tmp_path) == head
    nested = tmp_path / "pkg/.idea"
    nested.mkdir(parents=True)
    (nested / "settings.xml").write_text("untracked")
    with pytest.raises(SystemExit, match="changes"):
        deploy.revision(tmp_path)


@pytest.mark.parametrize("action", ["check", "data"])
def test_ssh_sets_remote_permissions_without_a_local_shell(monkeypatch, action):
    monkeypatch.setattr(sys, "argv", ["deploy.py", "miyu-test", action])
    monkeypatch.setattr(deploy, "package", Mock())
    run = Mock(return_value=subprocess.CompletedProcess([], 3))
    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(SystemExit) as error:
        deploy.main()
    assert error.value.code == 3
    command = run.call_args.args[0]
    assert command[0] == "ssh"
    assert command[-2:] == ["miyu-test", f"umask 022; python3 - {action}"]
    assert "StrictHostKeyChecking=yes" in command
    assert not run.call_args.kwargs.get("shell")


@pytest.mark.skipif(os.name == "nt", reason="systemd runs on Linux")
def test_notify_once_on_discord_ready(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as listener:
        listener.bind("notify")
        listener.settimeout(1)
        monkeypatch.setenv("NOTIFY_SOCKET", "notify")
        notify_ready()
        assert listener.recv(32) == b"READY=1"
    assert "NOTIFY_SOCKET" not in os.environ
    notify_ready()


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setattr(host, "ROOT", tmp_path)
    control = Mock()
    monkeypatch.setattr(host, "service", control)
    return control


@pytest.mark.skipif(os.name == "nt", reason="server uses POSIX symlinks")
def test_failed_release_restores_link_before_restarting(service):
    old, new = host.release("old"), host.release("new")
    old.mkdir(parents=True)
    new.mkdir()
    host.point_to(old)
    starts = []

    def control(action):
        if action == "start":
            starts.append((host.ROOT / "current").resolve())
            if starts[-1] == new:
                raise RuntimeError("no ready event")

    service.side_effect = control
    with pytest.raises(RuntimeError, match="Restored"):
        host.restart(lambda: host.point_to(new), lambda: host.point_to(old))
    assert starts == [new, old]
    assert service.call_args_list == [call("stop"), call("start")] * 2


@pytest.mark.skipif(os.name == "nt", reason="server uses POSIX symlinks")
def test_failed_activation_keeps_stopped_service_stopped(service, monkeypatch):
    old, new = host.release("old"), host.release("new")
    old.mkdir(parents=True)
    new.mkdir()
    host.point_to(old)
    state = f"Type=notify\nWorkingDirectory={host.ROOT}/current/miyu-bot\nActiveState=inactive\n"
    monkeypatch.setattr(subprocess, "check_output", lambda *a, **kw: state)
    previous, running = host.current_release(activating=True)
    service.side_effect = [None, RuntimeError("startup failed"), None]
    with pytest.raises(RuntimeError, match="Restored"):
        host.restart(
            lambda: host.point_to(new),
            lambda: host.point_to(previous),
            was_running=running,
        )
    assert (host.ROOT / "current").resolve() == old
    assert service.call_args_list == [call("stop"), call("start"), call("stop")]


def test_failed_rollback_stops_automatic_restarts_and_reports_failure(service):
    service.side_effect = [
        None,
        RuntimeError("candidate"),
        None,
        RuntimeError("previous"),
        None,
    ]
    with pytest.raises(RuntimeError, match="candidate.*Rollback.*previous"):
        host.restart(Mock(), Mock())
    assert service.call_args_list == [call("stop"), call("start")] * 2 + [call("stop")]


def test_old_service_is_rejected_before_switching(service, monkeypatch):
    monkeypatch.setattr(subprocess, "check_output", lambda *a, **kw: "Type=simple\n")
    with pytest.raises(RuntimeError, match="systemd unit"):
        host.deploy("code", "new")
    service.assert_not_called()


@pytest.mark.parametrize("name", ["..", "/tmp/other", "test/other"])
def test_release_must_be_one_directory_name(service, name):
    with pytest.raises(RuntimeError, match="release name"):
        host.release(name)


@pytest.fixture
def producer(tmp_path):
    repo = tmp_path / "producer"
    checkout(repo, host.DATA_FILES)
    deploy.git(tmp_path, "clone", "-q", str(repo), "data")
    return repo


def test_data_fast_forward_rollback_and_retry(service, producer):
    old = host.data_revision()
    host.update_data(old)
    service.assert_not_called()
    (producer / "jp/card-art.json").write_bytes(b"new")
    new = commit(producer)
    service.side_effect = [None, RuntimeError("startup"), None, None]
    with pytest.raises(RuntimeError, match="Restored"):
        host.update_data(old)
    assert host.data_revision() == old
    service.side_effect = None
    host.update_data(old)
    assert host.data_revision() == new


def test_missing_regional_index_keeps_service_running(service, producer):
    (producer / "en/card-art.json").unlink()
    commit(producer)
    old = host.data_revision()
    with pytest.raises(RuntimeError, match="Missing en/card-art.json"):
        host.update_data(old)
    assert host.data_revision() == old
    service.assert_not_called()


def test_sparse_checkout_must_include_new_indexes(service, producer):
    data = host.ROOT / "data"
    deploy.git(data, "sparse-checkout", "set", "--no-cone", "/*", "!/en/card-art.json")
    old = host.data_revision()
    (producer / "jp/card-art.json").write_bytes(b"published")
    commit(producer)
    with pytest.raises(RuntimeError, match="Missing en/card-art.json.*Restored"):
        host.update_data(old)
    assert host.data_revision() == old
    assert service.call_args_list == [call("stop"), call("start")]


def test_divergent_data_keeps_service_running(service, producer):
    (producer / "jp/card-art.json").write_bytes(b"published")
    commit(producer)
    data = host.ROOT / "data"
    (data / "jp/card-art.json").write_bytes(b"local")
    old = commit(data)
    with pytest.raises(RuntimeError, match="Cannot fast-forward"):
        host.update_data(old)
    assert host.data_revision() == old
    service.assert_not_called()
