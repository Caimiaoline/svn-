from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.document_chat import DocumentChatEngine, DocumentChatError
from app.svn_service import FileChangedError, SvnService


@dataclass
class FakeWorkspace:
    id: int
    name: str
    revision: str


class FakeManager:
    def __init__(self, root: Path) -> None:
        self.workspace = FakeWorkspace(1, "客户端", "12")
        self._service = SvnService(root, (".txt",), 1024 * 1024)

    def get(self, workspace_id: int) -> FakeWorkspace:
        assert workspace_id == 1
        return self.workspace

    def service(self, workspace_id: int) -> SvnService:
        assert workspace_id == 1
        return self._service


class EmptySearch:
    @staticmethod
    def search(_question: str, limit: int = 8) -> SimpleNamespace:
        assert limit == 8
        return SimpleNamespace(results=[])


class GroundedLLM:
    def complete_json(self, _prompt: str, payload: dict[str, object]) -> object:
        source_id = payload["sources"][0]["source_id"]
        return {
            "answer": "把 feature.enabled 调整为 false，并先确认业务影响。",
            "citation_ids": [source_id],
        }


class ForgingLLM:
    @staticmethod
    def complete_json(_prompt: str, _payload: dict[str, object]) -> object:
        return {
            "answer": "这是一个没有真实来源的回答。",
            "citation_ids": ["invented-source"],
        }


class CrossDocumentManager:
    def __init__(self, roots: dict[int, Path]) -> None:
        self.workspaces = {
            1: FakeWorkspace(1, "客户端", "12"),
            2: FakeWorkspace(2, "服务器", "18"),
        }
        self.services = {
            workspace_id: SvnService(root, (".txt",), 1024 * 1024)
            for workspace_id, root in roots.items()
        }

    def get(self, workspace_id: int) -> FakeWorkspace:
        return self.workspaces[workspace_id]

    def service(self, workspace_id: int) -> SvnService:
        return self.services[workspace_id]


class CrossDocumentSearch:
    @staticmethod
    def search(_question: str, limit: int = 8) -> SimpleNamespace:
        assert limit == 12
        return SimpleNamespace(
            results=[
                SimpleNamespace(
                    workspace_id=1,
                    path="current.txt",
                    line=1,
                    evidence="feature.enabled=true",
                ),
                SimpleNamespace(
                    workspace_id=2,
                    path="related.txt",
                    line=2,
                    evidence="shared.limit=20",
                ),
            ]
        )


class RelatedSourceLLM:
    def complete_json(self, _prompt: str, payload: dict[str, object]) -> object:
        sources = payload["sources"]
        related = next(
            source for source in sources if source["kind"] == "config_file"
        )
        return {
            "answer": "服务器的 shared.limit 当前为 20。",
            "citation_ids": [related["source_id"]],
        }


def build_engine(
    tmp_path: Path, llm: GroundedLLM | ForgingLLM
) -> tuple[DocumentChatEngine, SvnService]:
    config = tmp_path / "config.txt"
    config.write_text(
        "# feature switch\nfeature.enabled=true\ntimeout=30\n",
        encoding="utf-8",
    )
    manager = FakeManager(tmp_path)
    engine = DocumentChatEngine(manager, EmptySearch(), llm)
    return engine, manager.service(1)


def test_document_chat_returns_only_server_verified_citations(
    tmp_path: Path,
) -> None:
    engine, service = build_engine(tmp_path, GroundedLLM())
    file = service.read_file("config.txt")

    response = engine.answer(
        1,
        "config.txt",
        file.sha256,
        "怎么关闭这个功能",
        [{"role": "user", "content": "请根据文件回答"}],
    )

    assert "feature.enabled" in response.answer
    assert len(response.citations) == 1
    citation = response.citations[0]
    assert citation.path == "config.txt"
    assert citation.sha256 == file.sha256
    assert "feature.enabled=true" in citation.excerpt


def test_document_chat_rejects_stale_file_and_forged_citation(
    tmp_path: Path,
) -> None:
    engine, service = build_engine(tmp_path, ForgingLLM())
    file = service.read_file("config.txt")

    with pytest.raises(FileChangedError):
        engine.answer(1, "config.txt", "0" * 64, "解释配置", [])
    with pytest.raises(DocumentChatError, match="没有可验证"):
        engine.answer(1, "config.txt", file.sha256, "解释配置", [])


def test_cross_document_chat_uses_other_verified_files(tmp_path: Path) -> None:
    client_root = tmp_path / "client"
    server_root = tmp_path / "server"
    client_root.mkdir()
    server_root.mkdir()
    (client_root / "current.txt").write_text(
        "feature.enabled=true\n", encoding="utf-8"
    )
    (server_root / "related.txt").write_text(
        "name=shared\nshared.limit=20\n", encoding="utf-8"
    )
    manager = CrossDocumentManager({1: client_root, 2: server_root})
    engine = DocumentChatEngine(
        manager,
        CrossDocumentSearch(),
        RelatedSourceLLM(),
    )
    current = manager.service(1).read_file("current.txt")

    response = engine.answer(
        1,
        "current.txt",
        current.sha256,
        "跨文档查找 shared.limit",
        [],
        cross_document=True,
    )

    assert response.answer == "服务器的 shared.limit 当前为 20。"
    assert len(response.citations) == 1
    assert response.citations[0].workspace_id == 2
    assert response.citations[0].path == "related.txt"
    assert response.citations[0].sha256 == manager.service(2).read_file(
        "related.txt"
    ).sha256
