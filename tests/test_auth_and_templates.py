from pathlib import Path

import pytest

from app.auth import AuthService
from app.db import Database
from app.templates import KeyValueTemplate


def test_authentication_and_roles(tmp_path: Path) -> None:
    database = Database(tmp_path / "auth.db")
    database.initialize()
    auth = AuthService(database, 12)

    token, csrf, admin = auth.login("svn-user", "svn-password")
    assert admin.role == "admin"
    assert auth.authenticate(token) == admin
    assert auth.csrf_token(token) == csrf
    assert auth.credentials(token) == ("svn-user", "svn-password")

    viewer = auth.create_user("viewer", "viewer")
    assert viewer.role == "viewer"

    auth.logout(token)
    assert auth.authenticate(token) is None
    assert auth.credentials(token) is None

    cached_token, _, cached_user = auth.login("cached-svn-user")
    assert auth.authenticate(cached_token) == cached_user
    assert auth.credentials(cached_token) is None


def test_key_value_template_preserves_comments_and_format() -> None:
    template = KeyValueTemplate()
    original = "# comment\r\nclientVersion = 1.0\r\nenabled:true\r\n"

    assert template.matches("config.txt", original)
    fields = template.parse(original)
    assert fields == [
        {"key": "clientVersion", "value": "1.0"},
        {"key": "enabled", "value": "true"},
    ]

    updated = template.apply(
        original, {"clientVersion": "1.1", "enabled": "false"}
    )
    assert updated == "# comment\r\nclientVersion = 1.1\r\nenabled:false\r\n"


def test_key_value_template_rejects_unknown_fields() -> None:
    with pytest.raises(ValueError):
        KeyValueTemplate().apply("known=1\n", {"unknown": "2"})
