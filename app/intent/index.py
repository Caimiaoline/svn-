from __future__ import annotations

import gzip
import hashlib
import json
import re
import threading
from pathlib import Path
from typing import Any

from app.intent.models import IndexedLine, IndexStats

_CACHE_VERSION = 4
_FIELD_PATTERN = re.compile(
    r"^\s*[\{\[]?\s*[\"']?([A-Za-z_][\w.-]{0,127})[\"']?\s*(?:=|:)\s*"
)
_COMMENT_PREFIXES = ("#", "//", ";", "--")
_MAX_RECORDS_PER_FILE = 80
_MAX_COMMENTS_PER_FILE = 10


class IntentIndex:
    """Incremental line index spanning every active WorkspaceManager workspace."""

    def __init__(self, workspace_manager: Any, cache_dir: Path) -> None:
        self.workspace_manager = workspace_manager
        self.cache_dir = Path(cache_dir)
        self.cache_path = self.cache_dir / "index.json.gz"
        self._records: tuple[IndexedLine, ...] = ()
        self._lock = threading.RLock()

    @property
    def records(self) -> tuple[IndexedLine, ...]:
        with self._lock:
            return self._records

    def refresh(self) -> IndexStats:
        """Refresh changed files and reuse cached records for unchanged files."""
        with self._lock:
            cached_files = self._read_cache()
            next_files: dict[str, dict[str, object]] = {}
            records: list[IndexedLine] = []
            file_count = indexed_count = reused_count = 0
            workspaces = list(self.workspace_manager.list())

            for workspace in workspaces:
                service = self.workspace_manager.service(workspace.id)
                for relative_path in service.list_files("", limit=500_000):
                    file_count += 1
                    key = f"{workspace.id}:{relative_path}"
                    signature = self._signature(Path(workspace.path) / relative_path)
                    cached = cached_files.get(key)
                    if cached is not None and cached.get("signature") == signature:
                        loaded = self._deserialize_records(cached.get("records"))
                        if loaded is not None:
                            records.extend(loaded)
                            next_files[key] = cached
                            reused_count += 1
                            continue

                    try:
                        content = service.read_file(relative_path).content
                    except (OSError, UnicodeError, ValueError):
                        continue
                    file_records = self._index_content(
                        workspace.id, workspace.name, relative_path, content
                    )
                    records.extend(file_records)
                    next_files[key] = {
                        "signature": signature,
                        "records": [record.to_dict() for record in file_records],
                    }
                    indexed_count += 1

            records.sort(
                key=lambda item: (
                    item.workspace_name.casefold(),
                    item.path.casefold(),
                    item.line,
                )
            )
            self._records = tuple(records)
            self._write_cache(next_files)
            return IndexStats(
                workspaces=len(workspaces),
                files=file_count,
                indexed_files=indexed_count,
                reused_files=reused_count,
                lines=len(records),
            )

    @staticmethod
    def _signature(path: Path) -> str:
        try:
            stat = path.stat()
        except OSError:
            return "missing"
        return f"{stat.st_size}:{stat.st_mtime_ns}"

    @staticmethod
    def _index_content(
        workspace_id: int,
        workspace_name: str,
        relative_path: str,
        content: str,
    ) -> list[IndexedLine]:
        results: list[IndexedLine] = []
        seen_fields: set[str] = set()
        comment_count = 0
        for line_number, raw_line in enumerate(content.splitlines(), start=1):
            evidence = raw_line.strip()
            if not evidence:
                continue
            evidence = evidence[:1000]
            match = _FIELD_PATTERN.match(raw_line)
            field = match.group(1) if match else None
            if field is not None:
                normalized_field = field.casefold()
                if normalized_field in seen_fields:
                    continue
                seen_fields.add(normalized_field)
            else:
                if not evidence.startswith(_COMMENT_PREFIXES):
                    continue
                if comment_count >= _MAX_COMMENTS_PER_FILE:
                    continue
                comment_count += 1
            identity = f"{workspace_id}\0{relative_path}\0{line_number}\0{evidence}"
            candidate_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
            results.append(
                IndexedLine(
                    candidate_id=candidate_id,
                    workspace_id=workspace_id,
                    workspace_name=str(workspace_name),
                    path=relative_path,
                    line=line_number,
                    field=field,
                    evidence=evidence,
                )
            )
            if len(results) >= _MAX_RECORDS_PER_FILE:
                break
        return results

    def _read_cache(self) -> dict[str, dict[str, object]]:
        try:
            with gzip.open(self.cache_path, "rt", encoding="utf-8") as source:
                payload = json.load(source)
        except (OSError, UnicodeError, json.JSONDecodeError):
            return {}
        if (
            not isinstance(payload, dict)
            or payload.get("version") != _CACHE_VERSION
            or not isinstance(payload.get("files"), dict)
        ):
            return {}
        return {
            key: value
            for key, value in payload["files"].items()
            if isinstance(key, str) and isinstance(value, dict)
        }

    @staticmethod
    def _deserialize_records(value: object) -> list[IndexedLine] | None:
        if not isinstance(value, list):
            return None
        try:
            return [
                IndexedLine(
                    candidate_id=item["candidate_id"],
                    workspace_id=item["workspace_id"],
                    workspace_name=item["workspace_name"],
                    path=item["path"],
                    line=item["line"],
                    field=item.get("field"),
                    evidence=item["evidence"],
                )
                for item in value
                if isinstance(item, dict)
            ]
        except (KeyError, TypeError):
            return None

    def _write_cache(self, files: dict[str, dict[str, object]]) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        temporary = self.cache_path.with_suffix(".tmp.gz")
        payload = {"version": _CACHE_VERSION, "files": files}
        with gzip.open(temporary, "wt", encoding="utf-8") as destination:
            json.dump(
                payload,
                destination,
                ensure_ascii=False,
                separators=(",", ":"),
            )
        temporary.replace(self.cache_path)
