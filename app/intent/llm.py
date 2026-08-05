from __future__ import annotations

import json
from typing import Any, Protocol

import httpx


class JsonLLM(Protocol):
    def complete_json(self, system_prompt: str, payload: dict[str, object]) -> object:
        """Return one decoded JSON value."""


class OpenAICompatibleClient:
    """Minimal OpenAI-compatible client. The API key is never logged or exposed."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        *,
        timeout: float = 30.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        if not base_url.strip() or not api_key or not model.strip():
            raise ValueError("base_url, api_key and model are required")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._api_key = api_key
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(timeout=timeout)

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(base_url={self.base_url!r}, "
            f"model={self.model!r}, api_key='***')"
        )

    def complete_json(self, system_prompt: str, payload: dict[str, object]) -> object:
        endpoint = (
            self.base_url
            if self.base_url.endswith("/chat/completions")
            else f"{self.base_url}/chat/completions"
        )
        response = self._client.post(
            endpoint,
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.model,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {
                        "role": "user",
                        "content": json.dumps(payload, ensure_ascii=False),
                    },
                ],
            },
        )
        response.raise_for_status()
        envelope = response.json()
        try:
            content = envelope["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as error:
            raise ValueError("invalid OpenAI-compatible response") from error
        if not isinstance(content, str):
            raise ValueError("model content must be a JSON string")
        try:
            return json.loads(content)
        except json.JSONDecodeError as error:
            raise ValueError("model returned invalid JSON") from error

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> OpenAICompatibleClient:
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()
