from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path

from app.intent.index import IntentIndex
from app.intent.llm import JsonLLM
from app.intent.models import IndexedLine, IndexStats, SearchResponse, SearchResult
from app.prompts import load_prompt

_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_.-]+|[\u3400-\u9fff]+")


@dataclass(frozen=True)
class _ScoredCandidate:
    record: IndexedLine
    score: float


class IntentSearchEngine:
    """Grounded two-stage intent search with deterministic rule fallback."""

    def __init__(
        self,
        workspace_manager: object,
        cache_dir: Path,
        *,
        llm: JsonLLM | None = None,
        candidate_limit: int = 60,
        prompt_dir: Path | None = None,
    ) -> None:
        if candidate_limit < 1:
            raise ValueError("candidate_limit must be positive")
        self.index = IntentIndex(workspace_manager, cache_dir)
        self.llm = llm
        self.candidate_limit = candidate_limit
        self._expansion_prompt = load_prompt("query_expansion", prompt_dir)
        self._ranking_prompt = load_prompt("candidate_ranking", prompt_dir)

    def refresh(self) -> IndexStats:
        return self.index.refresh()

    def search(self, query: str, *, limit: int = 10) -> SearchResponse:
        query = query.strip()
        if not query:
            raise ValueError("query must not be empty")
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        if not self.index.records:
            self.refresh()

        rule_candidates = self._recall((query,), self.candidate_limit)
        if self.llm is None:
            return self._rule_response(query, rule_candidates, limit)

        try:
            expanded = self._expand(query)
            expanded_candidates = self._recall(
                (query, *expanded), self.candidate_limit
            )
            ranked = self._rank(query, expanded, expanded_candidates, limit)
        except Exception:
            # Remote, schema, and grounding failures all fall back to local rules.
            return self._rule_response(query, rule_candidates, limit)

        return SearchResponse(
            query=query,
            results=tuple(ranked),
            used_llm=True,
            expanded_queries=tuple(expanded),
        )

    def _expand(self, query: str) -> tuple[str, ...]:
        assert self.llm is not None
        payload = self.llm.complete_json(
            self._expansion_prompt, {"query": query}
        )
        if not isinstance(payload, dict) or set(payload) != {"queries", "keywords"}:
            raise ValueError("invalid expansion schema")
        values: list[str] = []
        for key in ("queries", "keywords"):
            items = payload[key]
            if not isinstance(items, list) or not items:
                raise ValueError("invalid expansion list")
            accepted = 0
            for item in items:
                if not isinstance(item, str) or not item.strip():
                    continue
                values.append(item.strip())
                accepted += 1
                if accepted == 8:
                    break
            if accepted == 0:
                raise ValueError("invalid expansion item")
        return tuple(dict.fromkeys(values))

    def _rank(
        self,
        query: str,
        expanded: tuple[str, ...],
        candidates: list[_ScoredCandidate],
        limit: int,
    ) -> list[SearchResult]:
        if not candidates:
            return []
        assert self.llm is not None
        candidate_map = {
            item.record.candidate_id: item.record for item in candidates
        }
        payload = self.llm.complete_json(
            self._ranking_prompt,
            {
                "query": query,
                "expanded_queries": list(expanded),
                "limit": limit,
                "candidates": [
                    {
                        "candidate_id": item.record.candidate_id,
                        "workspace": item.record.workspace_name,
                        "path": item.record.path,
                        "line": item.record.line,
                        "field": item.record.field,
                        "evidence": item.record.evidence,
                        "rule_score": item.score,
                    }
                    for item in candidates
                ],
            },
        )
        if not isinstance(payload, dict) or set(payload) != {"results"}:
            raise ValueError("invalid ranking schema")
        items = payload["results"]
        if not isinstance(items, list) or not 1 <= len(items) <= limit:
            raise ValueError("invalid ranking results")

        seen: set[str] = set()
        results: list[SearchResult] = []
        for item in items:
            if not isinstance(item, dict) or set(item) != {
                "candidate_id",
                "score",
                "reason",
            }:
                raise ValueError("invalid ranked item schema")
            candidate_id = item["candidate_id"]
            score = item["score"]
            reason = item["reason"]
            if (
                not isinstance(candidate_id, str)
                or candidate_id not in candidate_map
                or candidate_id in seen
                or isinstance(score, bool)
                or not isinstance(score, (int, float))
                or not math.isfinite(score)
                or not 0 <= score <= 1
                or not isinstance(reason, str)
            ):
                raise ValueError("invalid or ungrounded ranked item")
            seen.add(candidate_id)
            record = candidate_map[candidate_id]
            results.append(
                self._result(record, float(score), reason.strip()[:300])
            )
        return results

    def _recall(
        self, queries: tuple[str, ...], limit: int
    ) -> list[_ScoredCandidate]:
        normalized_queries = tuple(
            item.casefold().strip() for item in queries if item.strip()
        )
        terms = {
            token.casefold()
            for item in normalized_queries
            for token in _TOKEN_PATTERN.findall(item)
            if token
        }
        scored: list[_ScoredCandidate] = []
        for record in self.index.records:
            path = record.path.casefold()
            evidence = record.evidence.casefold()
            field = (record.field or "").casefold()
            workspace = record.workspace_name.casefold()
            score = 0.0
            for item in normalized_queries:
                if item in evidence:
                    score += 12
                elif item in path or item in field:
                    score += 8
            for term in terms:
                if term in field:
                    score += 6
                if term in evidence:
                    score += 4
                if term in path:
                    score += 3
                if term in workspace:
                    score += 1
            if score:
                scored.append(_ScoredCandidate(record, score))
        scored.sort(
            key=lambda item: (
                -item.score,
                item.record.workspace_name.casefold(),
                item.record.path.casefold(),
                item.record.line,
            )
        )
        return scored[:limit]

    def _rule_response(
        self,
        query: str,
        candidates: list[_ScoredCandidate],
        limit: int,
    ) -> SearchResponse:
        return SearchResponse(
            query=query,
            results=tuple(
                self._result(item.record, item.score, "规则匹配")
                for item in candidates[:limit]
            ),
            used_llm=False,
            expanded_queries=(),
        )

    @staticmethod
    def _result(record: IndexedLine, score: float, reason: str) -> SearchResult:
        return SearchResult(
            workspace_id=record.workspace_id,
            workspace_name=record.workspace_name,
            path=record.path,
            line=record.line,
            field=record.field,
            evidence=record.evidence,
            score=score,
            reason=reason,
        )
