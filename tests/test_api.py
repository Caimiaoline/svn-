from __future__ import annotations

import importlib
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient


def test_login_csrf_and_workspace_api(
    tmp_path: Path, monkeypatch
) -> None:
    repository = tmp_path / "repository"
    working_copy = tmp_path / "客户端"
    subprocess.run(["svnadmin", "create", str(repository)], check=True)
    subprocess.run(
        ["svn", "mkdir", f"{repository.as_uri()}/trunk", "-m", "initialize"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["svn", "checkout", f"{repository.as_uri()}/trunk", str(working_copy)],
        check=True,
        capture_output=True,
    )
    config = working_copy / "config.txt"
    config.write_text("clientVersion=1.0.0\n", encoding="utf-8")
    subprocess.run(["svn", "add", "config.txt"], cwd=working_copy, check=True)
    subprocess.run(
        ["svn", "commit", "-m", "seed config"],
        cwd=working_copy,
        check=True,
        capture_output=True,
    )
    config.write_text("clientVersion=2.0.0\n", encoding="utf-8")
    subprocess.run(
        ["svn", "commit", "-m", "update config"],
        cwd=working_copy,
        check=True,
        capture_output=True,
    )
    monkeypatch.setenv("SVN_SCAN_ROOT", str(tmp_path))
    monkeypatch.setenv("SVN_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("SVN_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("SVN_LLM_API_KEY", raising=False)
    monkeypatch.delenv("SVN_LLM_MODEL", raising=False)

    import app.main

    main = importlib.reload(app.main)
    with TestClient(main.app) as client:
        assert client.get("/api/health").status_code == 200
        frontend = client.get("/")
        assert frontend.status_code == 200
        assert frontend.headers["cache-control"] == "no-store"
        assert client.get("/api/workspaces").status_code == 401

        cache = client.get("/api/auth/svn-cache")
        assert cache.status_code == 200
        assert cache.json()["available"] is True

        login = client.post("/api/auth/login", json={})
        assert login.status_code == 200
        csrf = login.json()["csrfToken"]
        assert client.get("/api/auth/me").json()["user"]["role"] == "admin"

        assert client.post("/api/workspaces/scan").status_code == 403
        scan = client.post(
            "/api/workspaces/scan", headers={"X-CSRF-Token": csrf}
        )
        assert scan.status_code == 200
        assert len(scan.json()["workspaces"]) == 1
        workspace_id = scan.json()["workspaces"][0]["id"]
        service = main.workspaces.service(workspace_id)

        def fail_remote_status():
            raise main.SvnError(
                "SVN 命令执行失败",
                output="无法连接远程仓库",
            )

        monkeypatch.setattr(service, "remote_status", fail_remote_status)
        offline_status = client.get(f"/api/workspaces/{workspace_id}/status")
        assert offline_status.status_code == 200
        assert offline_status.json()["remote"] == {
            "hasUpdates": False,
            "updates": [],
            "error": "无法连接远程仓库",
        }
        assert client.get(
            f"/api/workspaces/{workspace_id}/files"
        ).json()["files"] == ["config.txt"]

        added = client.post(
            "/api/workspaces",
            headers={"X-CSRF-Token": csrf},
            json={"path": str(working_copy)},
        )
        assert added.status_code == 200
        assert added.json()["workspace"]["id"] == workspace_id
        invalid = client.post(
            "/api/workspaces",
            headers={"X-CSRF-Token": csrf},
            json={"path": str(tmp_path / "missing")},
        )
        assert invalid.status_code == 400

        history = client.get(
            f"/api/workspaces/{workspace_id}/history",
            params={"path": "config.txt"},
        )
        assert history.status_code == 200
        revisions = history.json()["history"]
        assert len(revisions) == 2
        previous_revision = revisions[-1]["revision"]
        current_revision = revisions[0]["revision"]

        historical = client.get(
            f"/api/workspaces/{workspace_id}/file-at-revision",
            params={"path": "config.txt", "revision": previous_revision},
        )
        assert historical.status_code == 200
        assert "1.0.0" in historical.json()["content"]

        revision_diff = client.get(
            f"/api/workspaces/{workspace_id}/diff-revisions",
            params={
                "path": "config.txt",
                "from_revision": previous_revision,
                "to_revision": current_revision,
            },
        )
        assert revision_diff.status_code == 200
        assert "+clientVersion=2.0.0" in revision_diff.json()["diff"]

        current = client.get(
            f"/api/workspaces/{workspace_id}/file",
            params={"path": "config.txt"},
        ).json()
        restored = client.post(
            f"/api/workspaces/{workspace_id}/restore",
            headers={"X-CSRF-Token": csrf},
            json={
                "path": "config.txt",
                "revision": previous_revision,
                "sha256": current["sha256"],
            },
        )
        assert restored.status_code == 200
        assert "1.0.0" in restored.json()["file"]["content"]

        intent_settings = client.get("/api/intent/settings")
        assert intent_settings.status_code == 200
        assert intent_settings.json()["serverAvailable"] is False
        assert intent_settings.json()["chat"] == {
            "freeModel": "DeepSeek-V4-Pro",
            "advancedModel": "gpt-5.6-sol",
        }
        saved_settings = client.put(
            "/api/intent/settings",
            headers={"X-CSRF-Token": csrf},
            json={
                "base_url": "https://relay.example/v1",
                "api_key": "test-key",
                "model": "test-model",
            },
        )
        assert saved_settings.status_code == 200
        assert saved_settings.json()["account"]["configured"] is True

        intent = client.post(
            "/api/intent-search",
            headers={"X-CSRF-Token": csrf},
            json={"query": "clientVersion", "llm_mode": "server"},
        )
        assert intent.status_code == 200
        result = intent.json()["results"][0]
        assert result["field"] == "clientVersion"

        feedback = client.post(
            "/api/intent-feedback",
            headers={"X-CSRF-Token": csrf},
            json={
                "query": "clientVersion",
                "label": "relevant",
                "workspace_id": workspace_id,
                "path": result["path"],
                "line": result["line"],
                "field": result["field"],
                "evidence": result["evidence"],
                "reason": result["reason"],
                "source": intent.json()["meta"]["source"],
            },
        )
        assert feedback.status_code == 200
        assert feedback.json()["label"] == "relevant"

        exported = client.get("/api/intent-feedback/export")
        assert exported.status_code == 200
        assert exported.json()["items"][0]["query"] == "clientVersion"
        assert exported.json()["items"][0]["label"] == "relevant"

        removed = client.delete(
            f"/api/workspaces/{workspace_id}",
            headers={"X-CSRF-Token": csrf},
        )
        assert removed.status_code == 200
        assert removed.json()["removed"] is True
        assert client.get("/api/workspaces").json()["workspaces"] == []

        empty_cache = client.get("/api/auth/svn-cache").json()
        assert empty_cache["hasWorkspaces"] is False
        monkeypatch.setattr(
            main, "choose_workspace_directory", lambda: str(working_copy)
        )
        picked = client.post(
            "/api/auth/bootstrap-workspace/pick",
            headers={"X-SVN-Tool-Bootstrap": "1"},
        )
        assert picked.status_code == 200
        picked_id = picked.json()["workspace"]["id"]
        assert (
            client.delete(
                f"/api/workspaces/{picked_id}",
                headers={"X-CSRF-Token": csrf},
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/auth/bootstrap-workspace",
                json={"path": str(working_copy)},
            ).status_code
            == 403
        )
        bootstrapped = client.post(
            "/api/auth/bootstrap-workspace",
            headers={"X-SVN-Tool-Bootstrap": "1"},
            json={"path": str(working_copy)},
        )
        assert bootstrapped.status_code == 200
        assert bootstrapped.json()["workspace"]["path"] == str(
            working_copy.resolve()
        )
        assert len(bootstrapped.json()["workspaces"]) == 1
        bootstrap_id = bootstrapped.json()["workspace"]["id"]
        monkeypatch.setattr(main.tortoise, "open_update", lambda _: 4321)
        tortoise_auth = client.post(
            f"/api/auth/bootstrap-workspace/{bootstrap_id}/tortoise-auth",
            headers={"X-SVN-Tool-Bootstrap": "1"},
        )
        assert tortoise_auth.status_code == 200
        assert tortoise_auth.json()["pid"] == 4321
        assert client.get("/api/auth/svn-cache").json()["hasWorkspaces"] is True
        selected_cache = client.get(
            "/api/auth/svn-cache",
            params={"workspaceId": bootstrap_id},
        )
        assert selected_cache.status_code == 200
        assert selected_cache.json()["available"] is True
        selected_service = main.workspaces.service(bootstrap_id)

        def reject_validation(*_) -> None:
            raise AssertionError("manual login must not contact SVN")

        monkeypatch.setattr(
            selected_service,
            "validate_credentials",
            reject_validation,
        )
        manual_login = client.post(
            "/api/auth/login",
            json={
                "username": "tester",
                "password": "not-yet-validated",
                "workspace_id": bootstrap_id,
            },
        )
        assert manual_login.status_code == 200
        assert main.auth.credentials(client.cookies["svn_session"]) == (
            "tester",
            "not-yet-validated",
        )
        observed_credentials = []
        original_info = selected_service.info

        def observe_credentials():
            observed_credentials.append(main.svn_credentials.get())
            return original_info()

        monkeypatch.setattr(selected_service, "info", observe_credentials)
        assert (
            client.get(f"/api/workspaces/{bootstrap_id}/status").status_code
            == 200
        )
        assert observed_credentials
        assert set(observed_credentials) == {
            ("tester", "not-yet-validated")
        }
        assert (
            client.post(
                "/api/auth/login",
                json={"workspace_id": bootstrap_id},
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/auth/login",
                json={"workspace_id": 999999},
            ).status_code
            == 404
        )
        repeated = client.post(
            "/api/auth/bootstrap-workspace",
            headers={"X-SVN-Tool-Bootstrap": "1"},
            json={"path": str(working_copy)},
        )
        assert repeated.status_code == 200
