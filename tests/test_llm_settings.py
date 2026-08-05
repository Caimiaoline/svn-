from pathlib import Path

from sqlalchemy import select

from app.db import Database, LlmSetting, User
from app.llm_settings import LlmSettingsService


def test_account_llm_settings_encrypt_api_key(tmp_path: Path) -> None:
    database = Database(tmp_path / "data.db")
    database.initialize()
    with database.session() as session:
        user = User(
            username="tester",
            password_hash="",
            role="admin",
        )
        session.add(user)
        session.flush()
        user_id = user.id

    service = LlmSettingsService(database, tmp_path / "data")
    saved = service.save(
        user_id,
        "https://relay.example/v1/",
        "secret-api-key",
        "model-name",
    )
    assert saved.base_url == "https://relay.example/v1"

    with database.session() as session:
        row = session.scalar(
            select(LlmSetting).where(LlmSetting.user_id == user_id)
        )
        assert row is not None
        assert row.encrypted_api_key != "secret-api-key"
        assert "secret-api-key" not in row.encrypted_api_key

    loaded = service.get(user_id)
    assert loaded is not None
    assert loaded.api_key == "secret-api-key"
    assert loaded.available

    service.delete(user_id)
    assert service.get(user_id) is None
