from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, select

from app.db import Database, SessionToken, User


@dataclass(frozen=True)
class AuthenticatedUser:
    id: int
    username: str
    role: str


class AuthService:
    def __init__(self, database: Database, session_hours: int) -> None:
        self.database = database
        self.session_hours = session_hours
        self._credentials: dict[str, tuple[str, str] | None] = {}

    def login(
        self, username: str, password: str | None = None
    ) -> tuple[str, str, AuthenticatedUser]:
        clean_username = username.strip()
        with self.database.session() as session:
            user = session.scalar(
                select(User).where(User.username == clean_username)
            )
            if user is None:
                user = User(
                    username=clean_username,
                    password_hash="!svn-managed",
                    role="admin",
                )
                session.add(user)
                session.flush()
            if not user.active:
                raise ValueError("该SVN账号已被停用")
            raw_token = secrets.token_urlsafe(40)
            token_hash = self._hash(raw_token)
            csrf = secrets.token_urlsafe(24)
            session.add(
                SessionToken(
                    token_hash=token_hash,
                    csrf_token=csrf,
                    user_id=user.id,
                    expires_at=datetime.utcnow()
                    + timedelta(hours=self.session_hours),
                )
            )
            self._credentials[token_hash] = (
                (clean_username, password) if password is not None else None
            )
            return raw_token, csrf, self._view(user)

    def authenticate(self, raw_token: str | None) -> AuthenticatedUser | None:
        if not raw_token:
            return None
        token_hash = self._hash(raw_token)
        if token_hash not in self._credentials:
            return None
        with self.database.session() as session:
            token = session.scalar(
                select(SessionToken).where(
                    SessionToken.token_hash == token_hash
                )
            )
            if token is None or token.expires_at <= datetime.utcnow():
                return None
            if not token.user.active:
                return None
            return self._view(token.user)

    def csrf_token(self, raw_token: str) -> str | None:
        with self.database.session() as session:
            token = session.scalar(
                select(SessionToken).where(
                    SessionToken.token_hash == self._hash(raw_token)
                )
            )
            return token.csrf_token if token else None

    def credentials(self, raw_token: str | None) -> tuple[str, str] | None:
        if not raw_token:
            return None
        return self._credentials.get(self._hash(raw_token))

    def logout(self, raw_token: str | None) -> None:
        if not raw_token:
            return
        token_hash = self._hash(raw_token)
        self._credentials.pop(token_hash, None)
        with self.database.session() as session:
            session.execute(
                delete(SessionToken).where(
                    SessionToken.token_hash == token_hash
                )
            )

    def list_users(self) -> list[AuthenticatedUser]:
        with self.database.session() as session:
            return [
                self._view(user)
                for user in session.scalars(select(User).order_by(User.username))
            ]

    def create_user(self, username: str, role: str) -> AuthenticatedUser:
        if role not in {"admin", "operator", "viewer"}:
            raise ValueError("角色无效")
        with self.database.session() as session:
            if session.scalar(
                select(User.id).where(User.username == username.strip())
            ):
                raise ValueError("用户名已存在")
            user = User(
                username=username.strip(),
                password_hash="!svn-managed",
                role=role,
            )
            session.add(user)
            session.flush()
            return self._view(user)

    @staticmethod
    def _hash(raw_token: str) -> str:
        return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

    @staticmethod
    def _view(user: User) -> AuthenticatedUser:
        return AuthenticatedUser(user.id, user.username, user.role)
