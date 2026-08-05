from __future__ import annotations

from app import config


def test_bundled_llm_credentials_are_used_as_defaults(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(config, "BUNDLED_LLM_BASE_URL", "https://trial.example/v1")
    monkeypatch.setattr(config, "BUNDLED_LLM_API_KEY", "trial-key")
    monkeypatch.setattr(config, "BUNDLED_LLM_MODEL", "trial-model")
    monkeypatch.setattr(config, "BUNDLED_CHAT_MODEL", "free-model")
    monkeypatch.setattr(config, "BUNDLED_CHAT_ADVANCED_MODEL", "advanced-model")
    for name in (
        "SVN_LLM_BASE_URL",
        "SVN_LLM_API_KEY",
        "SVN_LLM_MODEL",
        "SVN_CHAT_MODEL",
        "SVN_CHAT_ADVANCED_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SVN_DATA_DIR", str(tmp_path))

    settings = config.Settings.from_env()

    assert settings.llm_base_url == "https://trial.example/v1"
    assert settings.llm_api_key == "trial-key"
    assert settings.llm_model == "trial-model"
    assert settings.chat_model == "free-model"
    assert settings.chat_advanced_model == "advanced-model"


def test_environment_overrides_bundled_llm_credentials(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(config, "BUNDLED_LLM_BASE_URL", "https://trial.example/v1")
    monkeypatch.setattr(config, "BUNDLED_LLM_API_KEY", "trial-key")
    monkeypatch.setattr(config, "BUNDLED_LLM_MODEL", "trial-model")
    monkeypatch.setenv("SVN_LLM_BASE_URL", "https://override.example/v1/")
    monkeypatch.setenv("SVN_LLM_API_KEY", "override-key")
    monkeypatch.setenv("SVN_LLM_MODEL", "override-model")
    monkeypatch.setenv("SVN_DATA_DIR", str(tmp_path))

    settings = config.Settings.from_env()

    assert settings.llm_base_url == "https://override.example/v1"
    assert settings.llm_api_key == "override-key"
    assert settings.llm_model == "override-model"
