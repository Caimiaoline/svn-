from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app.db import Database
from app.releases import ReleaseService
from app.svn_service import SvnError
from app.workspaces import WorkspaceManager, WorkspaceServicePool
from app.workspaces import manager as manager_module


def run(*arguments: str, cwd: Path | None = None) -> None:
    subprocess.run(list(arguments), cwd=cwd, check=True, capture_output=True)


def create_working_copy(root: Path, name: str) -> Path:
    repository = root / f"{name}-repository"
    working_copy = root / name
    run("svnadmin", "create", str(repository))
    run("svn", "mkdir", f"{repository.as_uri()}/trunk", "-m", "initialize")
    run("svn", "checkout", f"{repository.as_uri()}/trunk", str(working_copy))
    (working_copy / "config.txt").write_text("version=1\n", encoding="utf-8")
    run("svn", "add", "config.txt", cwd=working_copy)
    run("svn", "commit", "-m", "seed", cwd=working_copy)
    return working_copy


def build_manager(tmp_path: Path) -> tuple[Database, WorkspaceManager]:
    create_working_copy(tmp_path, "客户端")
    create_working_copy(tmp_path, "服务器")
    database = Database(tmp_path / "data" / "test.db")
    database.initialize()
    pool = WorkspaceServicePool(
        (".txt", ".conf"), 1024 * 1024, tmp_path / "locks"
    )
    manager = WorkspaceManager(tmp_path, 3, database, pool)
    return database, manager


def test_discovers_and_classifies_working_copies(tmp_path: Path) -> None:
    _, manager = build_manager(tmp_path)

    found = manager.discover()

    assert len(found) == 2
    assert {workspace.kind for workspace in found} == {"client", "server"}
    assert all(workspace.url.startswith("file:") for workspace in found)
    client = next(item for item in found if item.kind == "client")
    server = next(item for item in found if item.kind == "server")
    pair = manager.create_pair("默认", client.id, server.id, True)
    assert pair.is_default
    assert manager.list_pairs()[0].name == "默认"


def test_scans_all_fixed_roots_and_classifies_common_aliases(
    monkeypatch, tmp_path
) -> None:
    drive_c = tmp_path / "C"
    drive_e = tmp_path / "E"
    client = drive_c / "Users" / "tester" / "frontend-client"
    award_server = drive_e / "项目" / "发奖服"
    other = drive_e / "rg"
    for working_copy in (client, award_server, other):
        (working_copy / ".svn").mkdir(parents=True)
    monkeypatch.setattr(
        manager_module, "fixed_drive_roots", lambda: [drive_c, drive_e]
    )
    database = Database(tmp_path / "data" / "test.db")
    database.initialize()
    pool = WorkspaceServicePool(
        (".txt",), 1024 * 1024, tmp_path / "locks"
    )
    manager = WorkspaceManager(None, 6, database, pool)

    found = manager._find_working_copies()

    assert set(found) == {
        client.resolve(),
        award_server.resolve(),
        other.resolve(),
    }
    assert manager._infer_kind(client) == "client"
    assert manager._infer_kind(award_server) == "server"
    assert manager._infer_kind(other) == "other"


def test_manual_workspace_persists_outside_scan_root(tmp_path: Path) -> None:
    scan_root = tmp_path / "scan-root"
    scan_root.mkdir()
    manual = create_working_copy(tmp_path, "自定义目录")
    database = Database(tmp_path / "data" / "test.db")
    database.initialize()
    pool = WorkspaceServicePool(
        (".txt",), 1024 * 1024, tmp_path / "locks"
    )
    manager = WorkspaceManager(scan_root, 2, database, pool)
    nested = manual / "ROOT" / "WEB-INF" / "classes"
    nested.mkdir(parents=True)

    added = manager.add(f'"{nested}"')

    assert added.path == str(manual.resolve())
    selected = manager.add_selection(str(tmp_path))
    assert [item.path for item in selected] == [str(manual.resolve())]
    assert manager.discover() == []
    restarted = WorkspaceManager(scan_root, 2, database, pool)
    assert [item.path for item in restarted.list()] == [str(manual.resolve())]

    restarted.deactivate(added.id)
    assert restarted.list() == []
    with pytest.raises(SvnError, match="工作副本目录不存在"):
        restarted.add(str(tmp_path / "missing"))


def test_client_server_release_happy_path(tmp_path: Path) -> None:
    database, manager = build_manager(tmp_path)
    found = manager.discover()
    client = next(item for item in found if item.kind == "client")
    server = next(item for item in found if item.kind == "server")

    from app.auth import AuthService

    auth = AuthService(database, 12)
    _, _, actor = auth.login("svn-user", "password123")
    service = ReleaseService(database, manager)
    release = service.create(
        "测试发布", "", client.id, server.id, actor.id
    )
    release = service.prepare(release.id, actor.id)
    assert release.status == "client_editing"

    client_svn = manager.service(client.id)
    client_file = client_svn.read_file("config.txt")
    client_svn.write_file(
        "config.txt", "version=2\n", client_file.sha256, client_file.encoding
    )
    service.mark_version_generated(release.id, actor.id, "fake generator")
    release = service.commit_side(
        release.id, "client", ["config.txt"], "client version", actor.id
    )
    assert release.status == "client_committed"

    server_svn = manager.service(server.id)
    server_file = server_svn.read_file("config.txt")
    server_svn.write_file(
        "config.txt", "version=2\n", server_file.sha256, server_file.encoding
    )
    release = service.commit_side(
        release.id, "server", ["config.txt"], "server version", actor.id
    )
    assert release.status == "waiting_confirmation"

    release = service.confirm(release.id, True, "飞书成功", actor.id)
    assert release.status == "completed"
    assert all(step.status == "completed" for step in release.steps)


def test_partial_failure_can_retry(tmp_path: Path) -> None:
    database, manager = build_manager(tmp_path)
    found = manager.discover()
    client = next(item for item in found if item.kind == "client")
    server = next(item for item in found if item.kind == "server")
    from app.auth import AuthService

    auth = AuthService(database, 12)
    _, _, actor = auth.login("svn-user", "password123")
    service = ReleaseService(database, manager)
    release = service.create("失败测试", "", client.id, server.id, actor.id)
    service.prepare(release.id, actor.id)
    client_svn = manager.service(client.id)
    file = client_svn.read_file("config.txt")
    client_svn.write_file("config.txt", "version=2\n", file.sha256, file.encoding)
    service.mark_version_generated(release.id, actor.id, "done")
    release = service.commit_side(
        release.id, "client", ["config.txt"], "client", actor.id
    )

    try:
        service.commit_side(
            release.id, "server", ["config.txt"], "server", actor.id
        )
    except ValueError:
        pass

    failed = service.get(release.id)
    assert failed.status == "partial_failure"
    retried = service.retry(release.id, actor.id)
    assert retried.status == "server_editing"
