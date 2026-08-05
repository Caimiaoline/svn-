import json
from typing import Any

from sqlalchemy import select

from app.db import AuditEvent, Database


class AuditLogger:
    def __init__(self, database: Database) -> None:
        self.database = database

    def write(
        self,
        action: str,
        actor_id: int | None,
        details: dict[str, Any],
        resource_type: str = "",
        resource_id: str = "",
    ) -> None:
        with self.database.session() as session:
            session.add(
                AuditEvent(
                    actor_id=actor_id,
                    action=action,
                    resource_type=resource_type,
                    resource_id=resource_id,
                    details_json=json.dumps(details, ensure_ascii=False),
                )
            )

    def list(self, limit: int = 200) -> list[AuditEvent]:
        with self.database.session() as session:
            return list(
                session.scalars(
                    select(AuditEvent)
                    .order_by(AuditEvent.created_at.desc())
                    .limit(min(limit, 1000))
                ).all()
            )
