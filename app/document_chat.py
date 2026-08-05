from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from app.intent.llm import JsonLLM
from app.intent.search import IntentSearchEngine
from app.prompts import load_prompt
from app.svn_service import FileChangedError

_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_.-]+|[\u3400-\u9fff]+")


class DocumentChatError(RuntimeError):
    pass


@dataclass(frozen=True)
class ChatCitation:
    source_id: str
    kind: str
    workspace_id: int
    workspace_name: str
    path: str
    revision: str
    sha256: str
    line_start: int
    line_end: int
    excerpt: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class ChatResponse:
    answer: str
    citations: tuple[ChatCitation, ...]
    source_count: int


class DocumentChatEngine:
    """Grounded, read-only chat for the currently opened configuration file."""

    def __init__(
        self,
        workspace_manager: Any,
        search_engine: IntentSearchEngine,
        llm: JsonLLM,
        *,
        prompt_dir: Path | None = None,
        max_sources: int = 8,
    ) -> None:
        self.workspaces = workspace_manager
        self.search = search_engine
        self.llm = llm
        self.max_sources = max_sources
        self.prompt = load_prompt("document_chat", prompt_dir)

    def answer(
        self,
        workspace_id: int,
        path: str,
        expected_sha256: str,
        question: str,
        history: list[dict[str, str]],
        *,
        cross_document: bool = False,
    ) -> ChatResponse:
        question = question.strip()
        if not question:
            raise ValueError("问题不能为空")
        service = self.workspaces.service(workspace_id)
        current = service.read_file(path)
        if current.sha256 != expected_sha256:
            raise FileChangedError("当前文件内容已变化，请刷新后重新提问")

        workspace = self.workspaces.get(workspace_id)
        sources = self._current_file_sources(
            workspace_id,
            workspace.name,
            str(workspace.revision or ""),
            current.path,
            current.sha256,
            current.content,
            question,
            max_chunks=2 if cross_document else 4,
        )
        sources.extend(
            self._related_sources(
                question,
                sources,
                limit=6 if cross_document else 4,
                exclude_current_file=cross_document,
            )
        )
        sources = sources[: self.max_sources]
        if not sources:
            raise DocumentChatError("没有找到可用于回答的文件内容")

        payload = self.llm.complete_json(
            self.prompt,
            {
                "question": question,
                "history": [
                    {
                        "role": item["role"],
                        "content": item["content"][:2000],
                    }
                    for item in history[-6:]
                ],
                "sources": [
                    {
                        "source_id": source.source_id,
                        "kind": source.kind,
                        "workspace": source.workspace_name,
                        "path": source.path,
                        "line_start": source.line_start,
                        "line_end": source.line_end,
                        "content": source.excerpt,
                    }
                    for source in sources
                ],
            },
        )
        if not isinstance(payload, dict) or set(payload) != {
            "answer",
            "citation_ids",
        }:
            raise DocumentChatError("模型返回格式无效")
        answer = payload["answer"]
        citation_ids = payload["citation_ids"]
        if (
            not isinstance(answer, str)
            or not answer.strip()
            or len(answer) > 12000
            or not isinstance(citation_ids, list)
            or any(not isinstance(item, str) for item in citation_ids)
        ):
            raise DocumentChatError("模型返回内容无效")
        by_id = {source.source_id: source for source in sources}
        citations = tuple(
            by_id[source_id]
            for source_id in dict.fromkeys(citation_ids)
            if source_id in by_id
        )
        if not citations:
            raise DocumentChatError("模型回答没有可验证的文件引用")
        return ChatResponse(answer.strip(), citations, len(sources))

    def _current_file_sources(
        self,
        workspace_id: int,
        workspace_name: str,
        revision: str,
        path: str,
        sha256: str,
        content: str,
        question: str,
        *,
        max_chunks: int = 4,
    ) -> list[ChatCitation]:
        lines = content.splitlines()
        if not lines:
            return []
        chunks: list[tuple[int, int, str, float]] = []
        terms = {
            token.casefold()
            for token in _TOKEN_PATTERN.findall(question)
            if len(token) > 1
        }
        for start in range(0, len(lines), 60):
            end = min(len(lines), start + 60)
            text = "\n".join(
                f"{line_number}: {lines[line_number - 1]}"
                for line_number in range(start + 1, end + 1)
            )
            folded = text.casefold()
            score = float(sum(folded.count(term) for term in terms))
            if start == 0:
                score += 0.25
            chunks.append((start + 1, end, text[:7000], score))
        chunks.sort(key=lambda item: (-item[3], item[0]))
        selected = sorted(chunks[:max_chunks], key=lambda item: item[0])
        return [
            ChatCitation(
                source_id=f"current-{index}",
                kind="current_file",
                workspace_id=workspace_id,
                workspace_name=workspace_name,
                path=path,
                revision=revision,
                sha256=sha256,
                line_start=start,
                line_end=end,
                excerpt=text,
            )
            for index, (start, end, text, _) in enumerate(selected, start=1)
        ]

    def _related_sources(
        self,
        question: str,
        existing: list[ChatCitation],
        *,
        limit: int = 4,
        exclude_current_file: bool = False,
    ) -> list[ChatCitation]:
        existing_keys = {
            (source.workspace_id, source.path, source.line_start)
            for source in existing
        }
        existing_files = {
            (source.workspace_id, source.path)
            for source in existing
            if source.kind == "current_file"
        }
        try:
            response = self.search.search(question, limit=max(8, limit * 2))
        except Exception:
            return []
        related: list[ChatCitation] = []
        for result in response.results:
            key = (result.workspace_id, result.path, result.line)
            if key in existing_keys:
                continue
            if exclude_current_file and (
                result.workspace_id,
                result.path,
            ) in existing_files:
                continue
            try:
                service = self.workspaces.service(result.workspace_id)
                file = service.read_file(result.path)
                lines = file.content.splitlines()
                if (
                    result.line < 1
                    or result.line > len(lines)
                    or lines[result.line - 1].strip() != result.evidence
                ):
                    continue
                workspace = self.workspaces.get(result.workspace_id)
            except (KeyError, OSError, ValueError):
                continue
            start = max(1, result.line - 2)
            end = min(len(lines), result.line + 2)
            excerpt = "\n".join(
                f"{number}: {lines[number - 1]}"
                for number in range(start, end + 1)
            )
            related.append(
                ChatCitation(
                    source_id=f"related-{len(related) + 1}",
                    kind="config_file",
                    workspace_id=result.workspace_id,
                    workspace_name=workspace.name,
                    path=result.path,
                    revision=str(workspace.revision or ""),
                    sha256=file.sha256,
                    line_start=start,
                    line_end=end,
                    excerpt=excerpt,
                )
            )
            if len(related) >= limit:
                break
        return related
