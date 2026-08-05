from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import httpx

from app.intent import IntentSearchEngine, OpenAICompatibleClient


@dataclass(frozen=True)
class FakeWorkspace:
    id: int
    name: str
    path: str


class FakeService:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.read_count = 0

    def list_files(self, _query: str = "", limit: int = 500) -> list[str]:
        return sorted(
            path.relative_to(self.root).as_posix()
            for path in self.root.rglob("*")
            if path.is_file()
        )[:limit]

    def read_file(self, path: str) -> SimpleNamespace:
        self.read_count += 1
        return SimpleNamespace(content=(self.root / path).read_text(encoding="utf-8"))


class FakeWorkspaceManager:
    def __init__(self, roots: list[tuple[str, Path]]) -> None:
        self.workspaces = [
            FakeWorkspace(index, name, str(root))
            for index, (name, root) in enumerate(roots, start=1)
        ]
        self.services = {
            workspace.id: FakeService(Path(workspace.path))
            for workspace in self.workspaces
        }

    def list(self) -> list[FakeWorkspace]:
        return self.workspaces

    def service(self, workspace_id: int) -> FakeService:
        return self.services[workspace_id]


class RankingLLM:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def complete_json(self, _prompt: str, payload: dict[str, object]) -> object:
        self.calls.append(payload)
        if "candidates" not in payload:
            return {"queries": ["auth enabled"], "keywords": ["auth.enabled"]}
        candidate = payload["candidates"][0]
        return {
            "results": [
                {
                    "candidate_id": candidate["candidate_id"],
                    "score": 0.97,
                    "reason": "认证开关字段",
                }
            ]
        }


class OverlongExpansionLLM(RankingLLM):
    def complete_json(self, prompt: str, payload: dict[str, object]) -> object:
        if "candidates" not in payload:
            return {
                "queries": [f"query-{index}" for index in range(12)],
                "keywords": [f"keyword-{index}" for index in range(14)],
            }
        return super().complete_json(prompt, payload)


def build_manager(tmp_path: Path) -> FakeWorkspaceManager:
    client = tmp_path / "client"
    server = tmp_path / "server"
    client.mkdir()
    server.mkdir()
    (client / "client.ini").write_text(
        "# client settings\nfeature_name = dashboard\n", encoding="utf-8"
    )
    (server / "application.yml").write_text(
        "port: 8080\nauth.enabled: true\ntimeout: 30\n", encoding="utf-8"
    )
    return FakeWorkspaceManager([("客户端", client), ("服务器", server)])


def test_incremental_index_spans_workspaces_and_reuses_cache(tmp_path: Path) -> None:
    manager = build_manager(tmp_path)
    cache_dir = tmp_path / "data" / "intent-index"
    engine = IntentSearchEngine(manager, cache_dir)

    first = engine.refresh()
    assert first.workspaces == 2
    assert first.indexed_files == 2
    assert first.lines == 5
    assert cache_dir.joinpath("index.json.gz").is_file()

    second = IntentSearchEngine(manager, cache_dir).refresh()
    assert second.reused_files == 2
    assert second.indexed_files == 0
    assert sum(service.read_count for service in manager.services.values()) == 2

    server_file = Path(manager.workspaces[1].path) / "application.yml"
    server_file.write_text(
        "port: 8080\nauth.enabled: false\ntimeout: 120\nnew_field: yes\n",
        encoding="utf-8",
    )
    third = engine.refresh()
    assert third.indexed_files == 1
    assert third.reused_files == 1
    result = engine.search("new_field", limit=1).results[0]
    assert (result.path, result.line, result.field, result.evidence) == (
        "application.yml",
        4,
        "new_field",
        "new_field: yes",
    )


def test_two_stage_llm_search_returns_only_grounded_candidate(tmp_path: Path) -> None:
    manager = build_manager(tmp_path)
    llm = RankingLLM()
    engine = IntentSearchEngine(
        manager, tmp_path / "data" / "intent-index", llm=llm
    )
    engine.refresh()

    response = engine.search("登录功能开关在哪里", limit=3)

    assert response.used_llm
    assert len(llm.calls) == 2
    assert response.expanded_queries == ("auth enabled", "auth.enabled")
    assert len(response.results) == 1
    result = response.results[0]
    assert result.path == "application.yml"
    assert result.line == 2
    assert result.field == "auth.enabled"
    assert result.evidence == "auth.enabled: true"


def test_query_expansion_truncates_overlong_model_lists(tmp_path: Path) -> None:
    engine = IntentSearchEngine(
        build_manager(tmp_path),
        tmp_path / "data" / "intent-index",
        llm=OverlongExpansionLLM(),
    )

    assert engine._expand("test") == (
        *(f"query-{index}" for index in range(8)),
        *(f"keyword-{index}" for index in range(8)),
    )


class InvalidRankingLLM(RankingLLM):
    def complete_json(self, prompt: str, payload: dict[str, object]) -> object:
        valid = super().complete_json(prompt, payload)
        if "candidates" in payload:
            item = valid["results"][0]
            item["path"] = "../../invented.ini"
        return valid


def test_invalid_or_ungrounded_model_json_falls_back_to_rules(
    tmp_path: Path,
) -> None:
    manager = build_manager(tmp_path)
    engine = IntentSearchEngine(
        manager,
        tmp_path / "data" / "intent-index",
        llm=InvalidRankingLLM(),
    )
    engine.refresh()

    response = engine.search("timeout", limit=2)

    assert not response.used_llm
    assert response.expanded_queries == ()
    assert response.results[0].path == "application.yml"
    assert response.results[0].line == 3
    assert response.results[0].evidence == "timeout: 30"
    assert response.results[0].reason == "规则匹配"


def test_openai_compatible_client_uses_config_without_exposing_key() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["authorization"] = request.headers["Authorization"]
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": '{"queries":["a"],"keywords":["b"]}'}}
                ]
            },
        )

    secret = "not-for-logs"
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = OpenAICompatibleClient(
        "https://relay.example/v1/",
        secret,
        "mock-model",
        http_client=http_client,
    )

    result = client.complete_json("prompt", {"query": "test"})

    assert result == {"queries": ["a"], "keywords": ["b"]}
    assert captured["url"] == "https://relay.example/v1/chat/completions"
    assert captured["authorization"] == f"Bearer {secret}"
    assert captured["body"]["model"] == "mock-model"
    assert secret not in repr(client)
    http_client.close()
