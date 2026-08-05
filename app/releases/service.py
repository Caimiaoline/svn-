from __future__ import annotations

import json
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.db import AuditEvent, Database, Release, ReleaseStep
from app.workspaces import WorkspaceManager

STEP_NAMES = (
    "update",
    "client_edit",
    "version_generate",
    "client_commit",
    "server_edit",
    "server_commit",
    "feishu_confirmation",
)


class ReleaseService:
    def __init__(
        self, database: Database, workspaces: WorkspaceManager
    ) -> None:
        self.database = database
        self.workspaces = workspaces

    def create(
        self,
        title: str,
        description: str,
        client_workspace_id: int,
        server_workspace_id: int,
        actor_id: int,
    ) -> Release:
        self.workspaces.get(client_workspace_id)
        self.workspaces.get(server_workspace_id)
        with self.database.session() as session:
            release = Release(
                title=title.strip(),
                description=description.strip(),
                client_workspace_id=client_workspace_id,
                server_workspace_id=server_workspace_id,
                created_by_id=actor_id,
            )
            release.steps = [
                ReleaseStep(name=name, position=index)
                for index, name in enumerate(STEP_NAMES)
            ]
            session.add(release)
            session.flush()
            self._audit(session, actor_id, "release.create", release.id, {})
            return release

    def list(self) -> list[Release]:
        with self.database.session() as session:
            return list(
                session.scalars(
                    select(Release)
                    .options(selectinload(Release.steps))
                    .order_by(Release.created_at.desc())
                ).all()
            )

    def get(self, release_id: int) -> Release:
        with self.database.session() as session:
            release = session.scalar(
                select(Release)
                .where(Release.id == release_id)
                .options(selectinload(Release.steps))
            )
            if release is None:
                raise KeyError(f"发布单不存在：{release_id}")
            return release

    def prepare(self, release_id: int, actor_id: int) -> Release:
        release = self.get(release_id)
        if release.status not in {"draft", "failed"}:
            raise ValueError("当前状态不能重新准备")
        client = self.workspaces.service(release.client_workspace_id)
        server = self.workspaces.service(release.server_workspace_id)
        if client.status() or server.status():
            raise ValueError("两侧工作副本必须没有本地改动，请先处理现有变更")
        client_result = client.update()
        server_result = server.update()
        with self.database.session() as session:
            current = self._require(session, release_id)
            current.status = "client_editing"
            step = self._step(current, "update")
            self._complete_step(
                step,
                f"client:\n{client_result['output']}\nserver:\n{server_result['output']}",
            )
            self._step(current, "client_edit").status = "active"
            self._audit(session, actor_id, "release.prepare", release_id, {})
            return current

    def mark_version_generated(
        self, release_id: int, actor_id: int, output: str
    ) -> Release:
        with self.database.session() as session:
            release = self._require(session, release_id)
            if release.status not in {"client_editing", "client_ready"}:
                raise ValueError("当前状态不能生成客户端版本")
            self._complete_step(self._step(release, "client_edit"))
            self._complete_step(self._step(release, "version_generate"), output)
            self._step(release, "client_commit").status = "active"
            release.status = "client_ready"
            self._audit(
                session, actor_id, "release.version_generated", release_id, {}
            )
            return release

    def commit_side(
        self,
        release_id: int,
        side: str,
        paths: list[str],
        message: str,
        actor_id: int,
    ) -> Release:
        release = self.get(release_id)
        if side == "client":
            if release.status not in {"client_editing", "client_ready"}:
                raise ValueError("客户端步骤当前不可提交")
            workspace_id = release.client_workspace_id
            step_name = "client_commit"
        elif side == "server":
            if release.status not in {"client_committed", "server_editing", "server_ready"}:
                raise ValueError("必须先完成客户端提交")
            workspace_id = release.server_workspace_id
            step_name = "server_commit"
        else:
            raise ValueError("提交侧必须为 client 或 server")

        try:
            result = self.workspaces.service(workspace_id).commit(paths, message)
        except Exception as error:
            self._record_failure(release_id, actor_id, str(error))
            raise

        with self.database.session() as session:
            current = self._require(session, release_id)
            self._complete_step(
                self._step(current, step_name),
                result["output"],
                result["revision"],
            )
            if side == "client":
                current.client_revision = result["revision"]
                current.status = "client_committed"
                self._step(current, "server_edit").status = "active"
            else:
                self._complete_step(self._step(current, "server_edit"))
                current.server_revision = result["revision"]
                current.status = "waiting_confirmation"
                self._step(current, "feishu_confirmation").status = "active"
            current.failure_reason = ""
            self._audit(
                session,
                actor_id,
                f"release.commit_{side}",
                release_id,
                {"paths": paths, "revision": result["revision"]},
            )
            return current

    def confirm(
        self, release_id: int, succeeded: bool, reason: str, actor_id: int
    ) -> Release:
        with self.database.session() as session:
            release = self._require(session, release_id)
            if release.status != "waiting_confirmation":
                raise ValueError("发布单尚未进入飞书确认阶段")
            step = self._step(release, "feishu_confirmation")
            release.confirmed_at = datetime.now(UTC)
            if succeeded:
                release.status = "completed"
                self._complete_step(step, reason or "人工确认飞书发布成功")
            else:
                release.status = "partial_failure"
                release.failure_reason = reason.strip() or "飞书发布结果失败"
                step.status = "failed"
                step.output = release.failure_reason
            self._audit(
                session,
                actor_id,
                "release.confirm",
                release_id,
                {"succeeded": succeeded, "reason": reason},
            )
            return release

    def retry(self, release_id: int, actor_id: int) -> Release:
        with self.database.session() as session:
            release = self._require(session, release_id)
            if release.status not in {"partial_failure", "failed"}:
                raise ValueError("只有失败状态可以重试")
            release.failure_reason = ""
            if release.client_revision and not release.server_revision:
                release.status = "server_editing"
                self._step(release, "server_edit").status = "active"
            elif release.client_revision and release.server_revision:
                release.status = "waiting_confirmation"
                self._step(release, "feishu_confirmation").status = "active"
            else:
                release.status = "client_editing"
                self._step(release, "client_edit").status = "active"
            self._audit(session, actor_id, "release.retry", release_id, {})
            return release

    def create_rollback(
        self, release_id: int, side: str, actor_id: int
    ) -> dict[str, object]:
        release = self.get(release_id)
        revision = (
            release.client_revision if side == "client" else release.server_revision
        )
        workspace_id = (
            release.client_workspace_id
            if side == "client"
            else release.server_workspace_id
        )
        if not revision:
            raise ValueError("该侧没有可回滚的提交版本")
        result = self.workspaces.service(workspace_id).reverse_merge(revision)
        with self.database.session() as session:
            current = self._require(session, release_id)
            current.status = "rollback_ready"
            self._audit(
                session,
                actor_id,
                "release.rollback_draft",
                release_id,
                {"side": side, "revision": revision},
            )
        return {"release": self.get(release_id), "result": result}

    def _record_failure(self, release_id: int, actor_id: int, reason: str) -> None:
        with self.database.session() as session:
            release = self._require(session, release_id)
            release.status = (
                "partial_failure" if release.client_revision else "failed"
            )
            release.failure_reason = reason
            self._audit(
                session, actor_id, "release.failure", release_id, {"reason": reason}
            )

    @staticmethod
    def _require(session, release_id: int) -> Release:
        release = session.scalar(
            select(Release)
            .where(Release.id == release_id)
            .options(selectinload(Release.steps))
        )
        if release is None:
            raise KeyError(f"发布单不存在：{release_id}")
        return release

    @staticmethod
    def _step(release: Release, name: str) -> ReleaseStep:
        return next(step for step in release.steps if step.name == name)

    @staticmethod
    def _complete_step(
        step: ReleaseStep, output: str = "", revision: str = ""
    ) -> None:
        step.status = "completed"
        step.output = output
        step.revision = revision
        step.completed_at = datetime.now(UTC)

    @staticmethod
    def _audit(session, actor_id: int, action: str, release_id: int, details) -> None:
        session.add(
            AuditEvent(
                actor_id=actor_id,
                action=action,
                resource_type="release",
                resource_id=str(release_id),
                details_json=json.dumps(details, ensure_ascii=False),
            )
        )
