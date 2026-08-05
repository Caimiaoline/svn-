from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.svn_service import FileChangedError, SvnService, UnsafePathError
from app.tortoise import TortoiseClient


def run(*arguments: str, cwd: Path | None = None) -> None:
    subprocess.run(
        list(arguments),
        cwd=cwd,
        check=True,
        capture_output=True,
    )


@pytest.fixture()
def service(tmp_path: Path) -> SvnService:
    repository = tmp_path / "repository"
    working_copy = tmp_path / "working-copy"
    run("svnadmin", "create", str(repository))
    repository_url = repository.as_uri()
    run("svn", "mkdir", f"{repository_url}/trunk", "-m", "initialize")
    run("svn", "checkout", f"{repository_url}/trunk", str(working_copy))

    config = working_copy / "config.txt"
    config.write_text("clientVersion=1.0.0\n", encoding="utf-8")
    run("svn", "add", "config.txt", cwd=working_copy)
    run("svn", "commit", "-m", "seed", cwd=working_copy)

    return SvnService(working_copy, (".txt", ".json"), 1024 * 1024)


def test_edit_diff_and_commit(service: SvnService) -> None:
    service.validate()
    assert service.list_files() == ["config.txt"]

    original = service.read_file("config.txt")
    saved = service.write_file(
        "config.txt",
        "clientVersion=1.0.1\n",
        original.sha256,
        original.encoding,
    )

    assert saved.content.replace("\r\n", "\n") == "clientVersion=1.0.1\n"
    assert service.status()[0]["item"] == "modified"
    assert "+clientVersion=1.0.1" in service.diff("config.txt")

    result = service.commit(["config.txt"], "test: update client version")
    assert result["revision"].isdigit()
    assert result["output"].strip()
    assert service.status() == []


def test_remote_status_reports_available_updates(
    service: SvnService, tmp_path: Path
) -> None:
    second_copy = tmp_path / "second-copy"
    run("svn", "checkout", service.info()["url"], str(second_copy))
    (second_copy / "config.txt").write_text("clientVersion=3.0.0\n", encoding="utf-8")
    run("svn", "commit", "-m", "remote update", cwd=second_copy)

    remote = service.remote_status()

    assert remote["hasUpdates"] is True
    assert remote["updates"] == [
        {"path": "config.txt", "item": "modified", "props": "none"}
    ]
    service.update()
    assert service.remote_status() == {"hasUpdates": False, "updates": []}


def test_history_diff_and_restore_at_revision(service: SvnService) -> None:
    original = service.read_file("config.txt")
    updated = service.write_file(
        "config.txt",
        "clientVersion=2.0.0\n",
        original.sha256,
        original.encoding,
    )
    commit = service.commit(["config.txt"], "test: second config commit")

    history = service.history("config.txt")
    assert len(history) == 2
    assert history[0].revision == commit["revision"]
    assert history[0].message == "test: second config commit"
    assert history[0].author
    assert history[0].date
    assert history[1].message == "seed"

    previous_revision = history[1].revision
    current_revision = history[0].revision
    previous = service.read_at_revision("config.txt", previous_revision)
    current = service.read_at_revision("config.txt", current_revision)
    assert previous.content.replace("\r\n", "\n") == "clientVersion=1.0.0\n"
    assert previous.sha256 == original.sha256
    assert current.content.replace("\r\n", "\n") == "clientVersion=2.0.0\n"
    assert current.sha256 == updated.sha256

    revision_diff = service.diff_revisions(
        "config.txt", previous_revision, current_revision
    )
    assert "-clientVersion=1.0.0" in revision_diff
    assert "+clientVersion=2.0.0" in revision_diff

    restored = service.restore_at_revision(
        "config.txt", previous_revision, updated.sha256
    )
    assert restored.content.replace("\r\n", "\n") == "clientVersion=1.0.0\n"
    assert service.status() == [
        {
            "path": "config.txt",
            "item": "modified",
            "props": "none",
            "revision": current_revision,
        }
    ]
    assert service.history("config.txt") == history

    with pytest.raises(FileChangedError):
        service.restore_at_revision(
            "config.txt", current_revision, updated.sha256
        )


def test_rejects_stale_file_save(service: SvnService) -> None:
    original = service.read_file("config.txt")
    (service.root / "config.txt").write_text("changed elsewhere", encoding="utf-8")

    with pytest.raises(FileChangedError):
        service.write_file(
            "config.txt",
            "my change",
            original.sha256,
            original.encoding,
        )


def test_preserves_existing_crlf_line_endings(service: SvnService) -> None:
    path = service.root / "config.txt"
    path.write_bytes(b"first=1\r\nsecond=2\r\n")
    original = service.read_file("config.txt")

    service.write_file(
        "config.txt",
        "first=1\nsecond=3\n",
        original.sha256,
        original.encoding,
    )

    assert path.read_bytes() == b"first=1\r\nsecond=3\r\n"


def test_rejects_paths_outside_working_copy(
    service: SvnService, tmp_path: Path
) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")

    with pytest.raises(UnsafePathError):
        service.read_file("../outside.txt")


def test_rejects_disallowed_file_type(service: SvnService) -> None:
    executable = service.root / "tool.exe"
    executable.write_bytes(b"binary")

    assert "tool.exe" in service.list_files()
    with pytest.raises(UnsafePathError):
        service.read_file("tool.exe")


def test_groups_conflict_artifacts_and_reports_update_conflicts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "config.txt"
    config.write_text("merged=false\n", encoding="utf-8")
    service = SvnService(tmp_path, (".txt",), 1024)
    status_xml = f"""<?xml version="1.0"?>
<status><target path="{tmp_path}">
  <entry path="{config}"><wc-status item="conflicted" props="none" revision="8"/></entry>
  <entry path="{config}.mine"><wc-status item="unversioned" props="none"/></entry>
  <entry path="{config}.r7"><wc-status item="unversioned" props="none"/></entry>
  <entry path="{config}.r8"><wc-status item="unversioned" props="none"/></entry>
</target></status>"""

    def fake_run(*arguments: str, **_: object) -> str:
        if arguments[0] == "status":
            return status_xml
        if arguments[0] == "update":
            return "C config.txt"
        if arguments[0] == "info":
            return """<info><entry revision="8"><url>file:///repo</url>
<repository><root>file:///repo</root></repository></entry></info>"""
        raise AssertionError(arguments)

    monkeypatch.setattr(service, "_run", fake_run)

    assert service.status() == [
        {
            "path": "config.txt",
            "item": "conflicted",
            "props": "none",
            "revision": "8",
            "artifacts": [
                "config.txt.mine",
                "config.txt.r7",
                "config.txt.r8",
            ],
        }
    ]
    assert service.update()["conflicts"] == ["config.txt"]
    assert service.conflict_file_path("config.txt") == config


def test_tortoise_client_uses_argument_array(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    executable = tmp_path / "TortoiseProc.exe"
    executable.write_bytes(b"")
    config = tmp_path / "config.txt"
    config.write_text("a=1", encoding="utf-8")
    popen = Mock(return_value=SimpleNamespace(pid=123))
    monkeypatch.setattr(subprocess, "Popen", popen)

    pid = TortoiseClient(str(executable)).open_conflict_editor(config, tmp_path)

    assert pid == 123
    command = popen.call_args.args[0]
    assert command == [
        str(executable),
        "/command:conflicteditor",
        f"/path:{config}",
    ]
    assert popen.call_args.kwargs == {"cwd": tmp_path}
