from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class IndexedLine:
    candidate_id: str
    workspace_id: int
    workspace_name: str
    path: str
    line: int
    field: str | None
    evidence: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class SearchResult:
    workspace_id: int
    workspace_name: str
    path: str
    line: int
    field: str | None
    evidence: str
    score: float
    reason: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class SearchResponse:
    query: str
    results: tuple[SearchResult, ...]
    used_llm: bool
    expanded_queries: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "query": self.query,
            "results": [result.to_dict() for result in self.results],
            "used_llm": self.used_llm,
            "expanded_queries": list(self.expanded_queries),
        }


@dataclass(frozen=True)
class IndexStats:
    workspaces: int
    files: int
    indexed_files: int
    reused_files: int
    lines: int

    def to_dict(self) -> dict[str, int]:
        return asdict(self)
