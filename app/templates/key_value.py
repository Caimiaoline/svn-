from __future__ import annotations

import re
from dataclasses import dataclass

LINE_PATTERN = re.compile(
    r"^(?P<prefix>\s*)(?P<key>[A-Za-z_][\w.-]*)(?P<separator>\s*[=:]\s*)(?P<value>.*)$"
)


@dataclass(frozen=True)
class KeyValueField:
    key: str
    value: str


class KeyValueTemplate:
    name = "key-value"

    def matches(self, path: str, content: str) -> bool:
        if not path.lower().endswith((".txt", ".conf", ".cfg", ".ini", ".properties")):
            return False
        parsed = self.parse(content)
        return 0 < len(parsed) <= 300

    def parse(self, content: str) -> list[dict[str, str]]:
        fields: list[dict[str, str]] = []
        seen: set[str] = set()
        for line in content.splitlines():
            match = LINE_PATTERN.match(line)
            if not match:
                continue
            key = match.group("key")
            if key in seen:
                continue
            seen.add(key)
            fields.append({"key": key, "value": match.group("value")})
        return fields

    def apply(self, content: str, values: dict[str, str]) -> str:
        known = {field["key"] for field in self.parse(content)}
        unknown = set(values) - known
        if unknown:
            raise ValueError(f"模板包含未知字段：{', '.join(sorted(unknown))}")
        result: list[str] = []
        for line in content.splitlines(keepends=True):
            body = line.rstrip("\r\n")
            ending = line[len(body) :]
            match = LINE_PATTERN.match(body)
            if match and match.group("key") in values:
                body = (
                    f"{match.group('prefix')}{match.group('key')}"
                    f"{match.group('separator')}{values[match.group('key')]}"
                )
            result.append(body + ending)
        return "".join(result)
