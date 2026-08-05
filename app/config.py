from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

try:
    from app._trial_credentials import (
        CHAT_ADVANCED_MODEL as BUNDLED_CHAT_ADVANCED_MODEL,
    )
    from app._trial_credentials import CHAT_MODEL as BUNDLED_CHAT_MODEL
    from app._trial_credentials import LLM_API_KEY as BUNDLED_LLM_API_KEY
    from app._trial_credentials import LLM_BASE_URL as BUNDLED_LLM_BASE_URL
    from app._trial_credentials import LLM_MODEL as BUNDLED_LLM_MODEL
except ImportError:
    BUNDLED_LLM_BASE_URL = ""
    BUNDLED_LLM_API_KEY = ""
    BUNDLED_LLM_MODEL = ""
    BUNDLED_CHAT_MODEL = "DeepSeek-V4-Pro"
    BUNDLED_CHAT_ADVANCED_MODEL = "gpt-5.6-sol"

DEFAULT_EXTENSIONS = (
    ".txt",
    ".csv",
    ".tsv",
    ".json",
    ".ini",
    ".cfg",
    ".config",
    ".conf",
    ".xml",
    ".yaml",
    ".yml",
    ".properties",
    ".lua",
    ".toml",
    ".sql",
    ".md",
    ".js",
    ".ts",
    ".cls",
    ".bas",
)


@dataclass(frozen=True)
class Settings:
    scan_root: Path | None
    data_dir: Path
    allowed_extensions: tuple[str, ...]
    max_file_bytes: int
    scan_depth: int
    session_hours: int
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    chat_model: str
    chat_advanced_model: str
    llm_timeout_seconds: int
    intent_max_candidates: int
    prompts_dir: Path
    llm_encryption_key: str
    tortoise_proc: str

    @classmethod
    def from_env(cls) -> Settings:
        raw_scan_root = os.getenv("SVN_SCAN_ROOT", "").strip()
        raw_extensions = os.getenv("SVN_ALLOWED_EXTENSIONS", "")
        extensions = tuple(
            item.strip().lower()
            for item in raw_extensions.split(",")
            if item.strip()
        ) or DEFAULT_EXTENSIONS

        return cls(
            scan_root=Path(raw_scan_root).resolve() if raw_scan_root else None,
            data_dir=Path(os.getenv("SVN_DATA_DIR", "data")).resolve(),
            allowed_extensions=extensions,
            max_file_bytes=int(os.getenv("SVN_MAX_FILE_BYTES", "2097152")),
            scan_depth=int(os.getenv("SVN_SCAN_DEPTH", "6")),
            session_hours=int(os.getenv("SVN_SESSION_HOURS", "12")),
            llm_base_url=os.getenv(
                "SVN_LLM_BASE_URL", BUNDLED_LLM_BASE_URL
            ).rstrip("/"),
            llm_api_key=os.getenv("SVN_LLM_API_KEY", BUNDLED_LLM_API_KEY),
            llm_model=os.getenv("SVN_LLM_MODEL", BUNDLED_LLM_MODEL),
            chat_model=os.getenv("SVN_CHAT_MODEL", BUNDLED_CHAT_MODEL),
            chat_advanced_model=os.getenv(
                "SVN_CHAT_ADVANCED_MODEL", BUNDLED_CHAT_ADVANCED_MODEL
            ),
            llm_timeout_seconds=int(os.getenv("SVN_LLM_TIMEOUT_SECONDS", "30")),
            intent_max_candidates=int(
                os.getenv("SVN_INTENT_MAX_CANDIDATES", "30")
            ),
            prompts_dir=Path(
                os.getenv(
                    "SVN_PROMPTS_DIR",
                    str(Path(__file__).parent / "prompts"),
                )
            ).resolve(),
            llm_encryption_key=os.getenv("SVN_LLM_ENCRYPTION_KEY", ""),
            tortoise_proc=os.getenv("SVN_TORTOISE_PROC", ""),
        )
