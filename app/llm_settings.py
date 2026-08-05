from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass
from pathlib import Path

from cryptography.fernet import Fernet
from sqlalchemy import select

from app.db import Database, LlmSetting


@dataclass(frozen=True)
class LlmCredentials:
    base_url: str
    api_key: str
    model: str

    @property
    def available(self) -> bool:
        return bool(self.base_url and self.api_key and self.model)


class LlmSettingsService:
    def __init__(
        self, database: Database, data_dir: Path, encryption_key: str = ""
    ) -> None:
        self.database = database
        self.fernet = Fernet(
            self._resolve_key(data_dir, encryption_key)
        )

    def get(self, user_id: int) -> LlmCredentials | None:
        with self.database.session() as session:
            setting = session.scalar(
                select(LlmSetting).where(LlmSetting.user_id == user_id)
            )
            if setting is None:
                return None
            api_key = (
                self.fernet.decrypt(
                    setting.encrypted_api_key.encode("ascii")
                ).decode("utf-8")
                if setting.encrypted_api_key
                else ""
            )
            return LlmCredentials(setting.base_url, api_key, setting.model)

    def save(
        self, user_id: int, base_url: str, api_key: str, model: str
    ) -> LlmCredentials:
        credentials = LlmCredentials(
            base_url.strip().rstrip("/"),
            api_key.strip(),
            model.strip(),
        )
        if not credentials.available:
            raise ValueError("API地址、API Key和模型名称都不能为空")
        encrypted = self.fernet.encrypt(
            credentials.api_key.encode("utf-8")
        ).decode("ascii")
        with self.database.session() as session:
            setting = session.scalar(
                select(LlmSetting).where(LlmSetting.user_id == user_id)
            )
            if setting is None:
                setting = LlmSetting(user_id=user_id)
                session.add(setting)
            setting.base_url = credentials.base_url
            setting.model = credentials.model
            setting.encrypted_api_key = encrypted
        return credentials

    def delete(self, user_id: int) -> None:
        with self.database.session() as session:
            setting = session.scalar(
                select(LlmSetting).where(LlmSetting.user_id == user_id)
            )
            if setting is not None:
                session.delete(setting)

    @staticmethod
    def _resolve_key(data_dir: Path, configured: str) -> bytes:
        if configured:
            return base64.urlsafe_b64encode(
                hashlib.sha256(configured.encode("utf-8")).digest()
            )
        path = data_dir / "llm-secret.key"
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            return path.read_bytes().strip()
        key = Fernet.generate_key()
        path.write_bytes(key)
        return key
