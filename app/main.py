from __future__ import annotations

import os
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path

from fastapi import (
    Cookie,
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
)
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.audit import AuditLogger
from app.auth import AuthenticatedUser, AuthService
from app.config import Settings
from app.db import Database, IntentFeedback
from app.document_chat import DocumentChatEngine, DocumentChatError
from app.folder_picker import choose_workspace_directory
from app.intent import IntentSearchEngine, OpenAICompatibleClient
from app.llm_settings import LlmCredentials, LlmSettingsService
from app.releases import ReleaseService
from app.svn_service import (
    FileChangedError,
    SvnConflictError,
    SvnError,
    UnsafePathError,
    svn_credentials,
)
from app.templates import KeyValueTemplate
from app.tortoise import TortoiseClient, TortoiseError
from app.versioning import ConfigVersionGenerator, VersionGeneratorError
from app.workspaces import WorkspaceManager, WorkspaceServicePool

settings = Settings.from_env()
database = Database(settings.data_dir / "svn-tool.db")
auth = AuthService(database, settings.session_hours)
audit = AuditLogger(database)
pool = WorkspaceServicePool(
    settings.allowed_extensions,
    settings.max_file_bytes,
    settings.data_dir / "locks",
)
workspaces = WorkspaceManager(
    settings.scan_root, settings.scan_depth, database, pool
)
releases = ReleaseService(database, workspaces)
version_generator = ConfigVersionGenerator()
tortoise = TortoiseClient(settings.tortoise_proc)
key_value_template = KeyValueTemplate()
intent_search = IntentSearchEngine(
    workspaces,
    settings.data_dir / "intent-index",
    candidate_limit=settings.intent_max_candidates,
    prompt_dir=settings.prompts_dir,
)
llm_settings = LlmSettingsService(
    database, settings.data_dir, settings.llm_encryption_key
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    database.initialize()
    workspaces.discover()
    yield


app = FastAPI(title="SVN 工具", version="1.0.0", lifespan=lifespan)


@app.middleware("http")
async def disable_frontend_cache(request: Request, call_next):
    response = await call_next(request)
    if not request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.middleware("http")
async def bind_svn_credentials(request: Request, call_next):
    credentials = auth.credentials(request.cookies.get("svn_session"))
    token = svn_credentials.set(credentials)
    try:
        return await call_next(request)
    finally:
        svn_credentials.reset(token)


class LoginRequest(BaseModel):
    username: str = ""
    password: str = ""
    workspace_id: int | None = None


class UserRequest(BaseModel):
    username: str
    role: str


class WorkspaceUpdateRequest(BaseModel):
    name: str
    kind: str


class WorkspaceAddRequest(BaseModel):
    path: str = Field(min_length=1, max_length=4096)


class WorkspacePairRequest(BaseModel):
    name: str
    client_workspace_id: int
    server_workspace_id: int
    is_default: bool = False


class SaveFileRequest(BaseModel):
    content: str
    sha256: str = Field(min_length=64, max_length=64)
    encoding: str


class TemplateSaveRequest(BaseModel):
    values: dict[str, str]
    sha256: str = Field(min_length=64, max_length=64)
    encoding: str


class ReleaseCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str = ""
    client_workspace_id: int
    server_workspace_id: int


class CommitRequest(BaseModel):
    paths: list[str] = Field(min_length=1)
    message: str = Field(min_length=1, max_length=2000)


class RestoreFileRequest(BaseModel):
    path: str = Field(min_length=1)
    revision: str = Field(pattern=r"^[1-9]\d*$")
    sha256: str = Field(min_length=64, max_length=64)


class ConflictEditorRequest(BaseModel):
    path: str = Field(min_length=1, max_length=4096)


class ConfirmRequest(BaseModel):
    succeeded: bool
    reason: str = ""


class LlmOverrideRequest(BaseModel):
    base_url: str = Field(default="", max_length=2048)
    api_key: str = Field(default="", max_length=4096)
    model: str = Field(default="", max_length=200)


class IntentSearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    llm_mode: str = Field(default="server", pattern=r"^(server|local|account)$")
    llm: LlmOverrideRequest | None = None


class IntentFeedbackRequest(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    label: str = Field(pattern=r"^(relevant|irrelevant)$")
    workspace_id: int
    path: str = Field(min_length=1, max_length=4096)
    line: int = Field(ge=1)
    field: str = Field(default="", max_length=500)
    evidence: str = Field(min_length=1, max_length=10000)
    reason: str = Field(default="", max_length=500)
    source: str = Field(pattern=r"^(llm|rule)$")


class ChatHistoryMessage(BaseModel):
    role: str = Field(pattern=r"^(user|assistant)$")
    content: str = Field(min_length=1, max_length=4000)


class DocumentChatRequest(BaseModel):
    workspace_id: int
    path: str = Field(min_length=1, max_length=4096)
    sha256: str = Field(min_length=64, max_length=64)
    question: str = Field(min_length=2, max_length=1000)
    history: list[ChatHistoryMessage] = Field(default_factory=list, max_length=6)
    quality_mode: str = Field(default="free", pattern=r"^(free|advanced)$")
    scope: str = Field(default="current", pattern=r"^(current|cross_document)$")


class LlmSettingRequest(BaseModel):
    base_url: str = Field(min_length=1, max_length=2048)
    api_key: str = Field(min_length=1, max_length=4096)
    model: str = Field(min_length=1, max_length=200)


def bootstrap_guard(
    x_svn_tool_bootstrap: str | None = Header(default=None),
) -> None:
    if x_svn_tool_bootstrap != "1":
        raise HTTPException(status_code=403, detail="缺少工作副本初始化标记")


def svn_error_detail(error: SvnError) -> str:
    output = error.output.strip()
    svn_lines = [
        line.strip()
        for line in output.splitlines()
        if line.strip().casefold().startswith("svn:")
    ]
    detail = "\n".join(svn_lines[-4:]) or output or str(error)
    return detail[:1200]


def current_user(
    svn_session: str | None = Cookie(default=None),
) -> AuthenticatedUser:
    user = auth.authenticate(svn_session)
    if user is None:
        raise HTTPException(status_code=401, detail="请使用SVN账号重新登录")
    return user


def operator(user: AuthenticatedUser = Depends(current_user)) -> AuthenticatedUser:
    if user.role not in {"admin", "operator"}:
        raise HTTPException(status_code=403, detail="当前角色没有写权限")
    return user


def administrator(
    user: AuthenticatedUser = Depends(current_user),
) -> AuthenticatedUser:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return user


def csrf_guard(
    svn_session: str | None = Cookie(default=None),
    x_csrf_token: str = Header(default=""),
) -> None:
    if not svn_session or auth.csrf_token(svn_session) != x_csrf_token:
        raise HTTPException(status_code=403, detail="CSRF校验失败，请重新登录")


@app.exception_handler(SvnError)
def handle_svn_error(_, error: SvnError) -> JSONResponse:
    return JSONResponse(
        status_code=400,
        content={"detail": str(error), "output": error.output},
    )


@app.exception_handler(FileChangedError)
def handle_file_changed(_, error: FileChangedError) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(error)})


@app.exception_handler(SvnConflictError)
def handle_svn_conflict(_, error: SvnConflictError) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content={"detail": str(error), "conflicts": error.conflicts},
    )


@app.exception_handler(UnsafePathError)
def handle_unsafe_path(_, error: UnsafePathError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(error)})


@app.exception_handler(TortoiseError)
def handle_tortoise_error(_, error: TortoiseError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(error)})


@app.exception_handler(DocumentChatError)
def handle_document_chat_error(_, error: DocumentChatError) -> JSONResponse:
    return JSONResponse(status_code=502, content={"detail": str(error)})


@app.exception_handler(VersionGeneratorError)
def handle_generator_error(_, error: VersionGeneratorError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(error)})


@app.post("/api/auth/login")
def login(payload: LoginRequest, response: Response) -> dict[str, object]:
    registered = workspaces.list()
    if not registered:
        raise HTTPException(status_code=503, detail="未发现SVN工作副本，无法验证账号")
    if payload.workspace_id is not None:
        registered = [
            workspace
            for workspace in registered
            if workspace.id == payload.workspace_id
        ]
        if not registered:
            raise HTTPException(status_code=404, detail="所选SVN工作副本不存在")
    if payload.password:
        username = payload.username.strip()
        if not username:
            raise HTTPException(status_code=422, detail="请输入 SVN 账号")
        password: str | None = payload.password
    else:
        service = workspaces.service(registered[0].id)
        try:
            service.validate_cached_credentials()
            username = service.cached_username()
            password = None
        except SvnError as error:
            raise HTTPException(
                status_code=401,
                detail="本机SVN凭据已失效，请先用TortoiseSVN更新一次",
            ) from error
    try:
        token, csrf, user = auth.login(username, password)
    except ValueError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    response.set_cookie(
        "svn_session",
        token,
        httponly=True,
        samesite="strict",
        max_age=settings.session_hours * 3600,
    )
    return {"user": asdict(user), "csrfToken": csrf}


@app.post("/api/auth/bootstrap-workspace")
def bootstrap_workspace(
    payload: WorkspaceAddRequest,
    _: None = Depends(bootstrap_guard),
) -> dict[str, object]:
    added = workspaces.add_selection(payload.path)
    return {
        "workspace": _workspace(added[0]),
        "workspaces": [_workspace(workspace) for workspace in added],
    }


@app.post("/api/auth/bootstrap-workspace/pick")
def pick_bootstrap_workspace(
    _: None = Depends(bootstrap_guard),
) -> dict[str, object]:
    try:
        selected = choose_workspace_directory()
    except RuntimeError as error:
        raise HTTPException(status_code=500, detail=str(error)) from error
    if not selected:
        return {"cancelled": True}
    added = workspaces.add_selection(selected)
    return {
        "cancelled": False,
        "workspace": _workspace(added[0]),
        "workspaces": [_workspace(workspace) for workspace in added],
    }


@app.post("/api/auth/bootstrap-workspace/{workspace_id}/tortoise-auth")
def open_bootstrap_tortoise_auth(
    workspace_id: int,
    _: None = Depends(bootstrap_guard),
) -> dict[str, object]:
    workspace = workspaces.get(workspace_id)
    pid = tortoise.open_update(Path(workspace.path))
    return {"opened": True, "pid": pid, "workspace": _workspace(workspace)}


@app.get("/api/auth/svn-cache")
def svn_cache(
    workspace_id: int | None = Query(default=None, alias="workspaceId"),
) -> dict[str, object]:
    registered = workspaces.list()
    if not registered:
        return {"available": False, "username": "", "hasWorkspaces": False}
    if workspace_id is not None:
        registered = [
            workspace for workspace in registered if workspace.id == workspace_id
        ]
        if not registered:
            raise HTTPException(status_code=404, detail="所选SVN工作副本不存在")
    failures: list[str] = []
    for workspace in registered:
        service = workspaces.service(workspace.id)
        try:
            service.validate_cached_credentials()
            return {
                "available": True,
                "username": service.cached_username(),
                "hasWorkspaces": True,
                "workspaceId": workspace.id,
            }
        except SvnError as error:
            failures.append(f"{workspace.name}：{svn_error_detail(error)}")
    return {
        "available": False,
        "username": "",
        "hasWorkspaces": True,
        "workspaceId": registered[0].id,
        "error": failures[-1] if failures else "未找到可用 SVN 缓存凭据",
    }


@app.post("/api/auth/logout", dependencies=[Depends(csrf_guard)])
def logout(
    response: Response,
    svn_session: str | None = Cookie(default=None),
) -> dict[str, bool]:
    auth.logout(svn_session)
    response.delete_cookie("svn_session")
    return {"ok": True}


@app.get("/api/auth/me")
def me(user: AuthenticatedUser = Depends(current_user)) -> dict[str, object]:
    return {"user": asdict(user)}


@app.get("/api/intent/settings")
def get_intent_settings(
    user: AuthenticatedUser = Depends(current_user),
) -> dict[str, object]:
    account = llm_settings.get(user.id)
    return {
        "serverAvailable": _server_llm_credentials().available,
        "chat": {
            "freeModel": settings.chat_model,
            "advancedModel": settings.chat_advanced_model,
        },
        "account": {
            "configured": bool(account and account.available),
            "baseUrl": account.base_url if account else "",
            "model": account.model if account else "",
        },
    }


@app.put("/api/intent/settings", dependencies=[Depends(csrf_guard)])
def save_intent_settings(
    payload: LlmSettingRequest,
    user: AuthenticatedUser = Depends(current_user),
) -> dict[str, object]:
    saved = llm_settings.save(
        user.id, payload.base_url, payload.api_key, payload.model
    )
    audit.write("intent.settings.save", user.id, {})
    return {
        "account": {
            "configured": True,
            "baseUrl": saved.base_url,
            "model": saved.model,
        }
    }


@app.delete("/api/intent/settings", dependencies=[Depends(csrf_guard)])
def delete_intent_settings(
    user: AuthenticatedUser = Depends(current_user),
) -> dict[str, bool]:
    llm_settings.delete(user.id)
    audit.write("intent.settings.delete", user.id, {})
    return {"ok": True}


@app.post("/api/intent-search", dependencies=[Depends(csrf_guard)])
def search_intent(
    payload: IntentSearchRequest,
    user: AuthenticatedUser = Depends(current_user),
) -> dict[str, object]:
    credentials = _intent_credentials(payload, user.id)
    client = (
        OpenAICompatibleClient(
            credentials.base_url,
            credentials.api_key,
            credentials.model,
            timeout=settings.llm_timeout_seconds,
        )
        if credentials.available
        else None
    )
    engine = IntentSearchEngine(
        workspaces,
        settings.data_dir / "intent-index",
        llm=client,
        candidate_limit=settings.intent_max_candidates,
        prompt_dir=settings.prompts_dir,
    )
    try:
        intent_search.refresh()
        engine.index = intent_search.index
        response = engine.search(payload.query, limit=10)
    finally:
        if client is not None:
            client.close()

    results: list[dict[str, object]] = []
    for item in response.results:
        try:
            content = workspaces.service(item.workspace_id).read_file(
                item.path
            ).content
            lines = content.splitlines()
            verified = (
                1 <= item.line <= len(lines)
                and lines[item.line - 1].strip() == item.evidence
            )
        except (KeyError, OSError, ValueError):
            verified = False
        if not verified:
            continue
        confidence = (
            item.score
            if response.used_llm
            else min(0.95, item.score / (item.score + 10))
        )
        results.append(
            {
                "workspaceId": item.workspace_id,
                "path": item.path,
                "field": item.field or "",
                "line": item.line,
                "evidence": item.evidence,
                "reason": item.reason,
                "confidence": round(confidence, 3),
                "verified": True,
            }
        )
    audit.write(
        "intent.search",
        user.id,
        {"query": payload.query, "matches": len(results)},
    )
    return {
        "results": results,
        "meta": {
            "source": "llm" if response.used_llm else "rule",
            "expandedQueries": list(response.expanded_queries),
        },
    }


@app.post("/api/intent-feedback", dependencies=[Depends(csrf_guard)])
def save_intent_feedback(
    payload: IntentFeedbackRequest,
    user: AuthenticatedUser = Depends(current_user),
) -> dict[str, object]:
    file = workspaces.service(payload.workspace_id).read_file(payload.path)
    lines = file.content.splitlines()
    if (
        payload.line > len(lines)
        or lines[payload.line - 1].strip() != payload.evidence.strip()
    ):
        raise HTTPException(status_code=409, detail="搜索证据已变化，请重新搜索后标注")
    with database.session() as session:
        item = session.scalar(
            select(IntentFeedback).where(
                IntentFeedback.user_id == user.id,
                IntentFeedback.query == payload.query.strip(),
                IntentFeedback.workspace_id == payload.workspace_id,
                IntentFeedback.path == payload.path,
                IntentFeedback.line == payload.line,
            )
        )
        if item is None:
            item = IntentFeedback(
                user_id=user.id,
                query=payload.query.strip(),
                workspace_id=payload.workspace_id,
                path=payload.path,
                line=payload.line,
                evidence=payload.evidence.strip(),
            )
            session.add(item)
        item.label = payload.label
        item.field = payload.field.strip()
        item.reason = payload.reason.strip()
        item.source = payload.source
        session.flush()
        feedback_id = item.id
    audit.write(
        "intent.feedback",
        user.id,
        {
            "feedbackId": feedback_id,
            "label": payload.label,
            "workspaceId": payload.workspace_id,
            "path": payload.path,
            "line": payload.line,
        },
    )
    return {"id": feedback_id, "label": payload.label}


@app.get("/api/intent-feedback/export")
def export_intent_feedback(
    limit: int = Query(default=5000, ge=1, le=20000),
    _: AuthenticatedUser = Depends(administrator),
) -> dict[str, object]:
    with database.session() as session:
        items = list(
            session.scalars(
                select(IntentFeedback)
                .order_by(IntentFeedback.updated_at.desc())
                .limit(limit)
            )
        )
    return {
        "items": [
            {
                "query": item.query,
                "label": item.label,
                "workspaceId": item.workspace_id,
                "path": item.path,
                "line": item.line,
                "field": item.field,
                "evidence": item.evidence,
                "reason": item.reason,
                "source": item.source,
                "updatedAt": item.updated_at.isoformat(),
            }
            for item in items
        ]
    }


@app.post("/api/document-chat", dependencies=[Depends(csrf_guard)])
def document_chat(
    payload: DocumentChatRequest,
    user: AuthenticatedUser = Depends(current_user),
) -> dict[str, object]:
    server = _server_llm_credentials()
    model = (
        settings.chat_advanced_model
        if payload.quality_mode == "advanced"
        else settings.chat_model
    )
    credentials = LlmCredentials(
        server.base_url,
        server.api_key,
        model,
    )
    if not credentials.available:
        raise HTTPException(status_code=503, detail="当前没有可用的大模型配置")
    client = OpenAICompatibleClient(
        credentials.base_url,
        credentials.api_key,
        credentials.model,
        timeout=settings.llm_timeout_seconds,
    )
    search_engine = IntentSearchEngine(
        workspaces,
        settings.data_dir / "intent-index",
        llm=client,
        candidate_limit=settings.intent_max_candidates,
        prompt_dir=settings.prompts_dir,
    )
    try:
        intent_search.refresh()
        search_engine.index = intent_search.index
        engine = DocumentChatEngine(
            workspaces,
            search_engine,
            client,
            prompt_dir=settings.prompts_dir,
        )
        response = engine.answer(
            payload.workspace_id,
            payload.path,
            payload.sha256,
            payload.question,
            [item.model_dump() for item in payload.history],
            cross_document=payload.scope == "cross_document",
        )
    finally:
        client.close()
    audit.write(
        "document.chat",
        user.id,
        {
            "workspaceId": payload.workspace_id,
            "path": payload.path,
            "citations": len(response.citations),
            "scope": payload.scope,
        },
    )
    return {
        "answer": response.answer,
        "citations": [
            {
                "sourceId": item.source_id,
                "kind": item.kind,
                "workspaceId": item.workspace_id,
                "workspaceName": item.workspace_name,
                "path": item.path,
                "revision": item.revision,
                "sha256": item.sha256,
                "lineStart": item.line_start,
                "lineEnd": item.line_end,
                "excerpt": item.excerpt,
            }
            for item in response.citations
        ],
        "meta": {
            "sourceCount": response.source_count,
            "model": credentials.model,
            "qualityMode": payload.quality_mode,
        },
    }


@app.get("/api/users")
def users(_: AuthenticatedUser = Depends(administrator)) -> dict[str, object]:
    return {"users": [asdict(user) for user in auth.list_users()]}


@app.post("/api/users", dependencies=[Depends(csrf_guard)])
def create_user(
    payload: UserRequest,
    _: AuthenticatedUser = Depends(administrator),
) -> dict[str, object]:
    try:
        user = auth.create_user(payload.username, payload.role)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"user": asdict(user)}


@app.get("/api/health")
def health() -> dict[str, object]:
    return {
        "ok": True,
        "version": app.version,
        "scanRoot": str(settings.scan_root) if settings.scan_root else "全部本地磁盘",
        "scanRoots": [str(root) for root in workspaces.scan_roots],
        "svnExecutable": os.getenv("SVN_EXECUTABLE", "svn"),
    }


@app.get("/api/workspaces")
def list_workspaces(
    _: AuthenticatedUser = Depends(current_user),
) -> dict[str, object]:
    return {"workspaces": [_workspace(item) for item in workspaces.list()]}


@app.post("/api/workspaces", dependencies=[Depends(csrf_guard)])
def add_workspace(
    payload: WorkspaceAddRequest,
    user: AuthenticatedUser = Depends(operator),
) -> dict[str, object]:
    workspace = workspaces.add(payload.path)
    audit.write(
        "workspace.add",
        user.id,
        {"path": workspace.path},
        "workspace",
        str(workspace.id),
    )
    return {"workspace": _workspace(workspace)}


@app.post("/api/workspaces/scan", dependencies=[Depends(csrf_guard)])
def scan_workspaces(
    user: AuthenticatedUser = Depends(operator),
) -> dict[str, object]:
    found = workspaces.discover()
    audit.write("workspace.scan", user.id, {"count": len(found)})
    return {"workspaces": [_workspace(item) for item in found]}


@app.patch("/api/workspaces/{workspace_id}", dependencies=[Depends(csrf_guard)])
def update_workspace(
    workspace_id: int,
    payload: WorkspaceUpdateRequest,
    user: AuthenticatedUser = Depends(operator),
) -> dict[str, object]:
    try:
        workspace = workspaces.update_metadata(
            workspace_id, name=payload.name, kind=payload.kind
        )
    except (KeyError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    audit.write(
        "workspace.update",
        user.id,
        payload.model_dump(),
        "workspace",
        str(workspace_id),
    )
    return {"workspace": _workspace(workspace)}


@app.delete(
    "/api/workspaces/{workspace_id}",
    dependencies=[Depends(csrf_guard)],
)
def remove_workspace(
    workspace_id: int,
    user: AuthenticatedUser = Depends(operator),
) -> dict[str, bool]:
    try:
        workspace = workspaces.deactivate(workspace_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    audit.write(
        "workspace.remove",
        user.id,
        {"path": workspace.path},
        "workspace",
        str(workspace_id),
    )
    return {"removed": True}


@app.get("/api/workspace-pairs")
def list_workspace_pairs(
    _: AuthenticatedUser = Depends(current_user),
) -> dict[str, object]:
    return {
        "pairs": [
            {
                "id": item.id,
                "name": item.name,
                "clientWorkspaceId": item.client_workspace_id,
                "serverWorkspaceId": item.server_workspace_id,
                "isDefault": item.is_default,
            }
            for item in workspaces.list_pairs()
        ]
    }


@app.post("/api/workspace-pairs", dependencies=[Depends(csrf_guard)])
def create_workspace_pair(
    payload: WorkspacePairRequest,
    user: AuthenticatedUser = Depends(operator),
) -> dict[str, object]:
    try:
        item = workspaces.create_pair(
            payload.name,
            payload.client_workspace_id,
            payload.server_workspace_id,
            payload.is_default,
        )
    except (KeyError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    audit.write(
        "workspace_pair.create",
        user.id,
        payload.model_dump(),
        "workspace_pair",
        str(item.id),
    )
    return {
        "pair": {
            "id": item.id,
            "name": item.name,
            "clientWorkspaceId": item.client_workspace_id,
            "serverWorkspaceId": item.server_workspace_id,
            "isDefault": item.is_default,
        }
    }


@app.get("/api/workspaces/{workspace_id}/files")
def list_files(
    workspace_id: int,
    query: str = Query(default="", max_length=200),
    _: AuthenticatedUser = Depends(current_user),
) -> dict[str, object]:
    return {"files": workspaces.service(workspace_id).list_files(query, limit=5000)}


@app.get("/api/workspaces/{workspace_id}/status")
def workspace_status(
    workspace_id: int,
    _: AuthenticatedUser = Depends(current_user),
) -> dict[str, object]:
    service = workspaces.service(workspace_id)
    try:
        remote = service.remote_status()
    except SvnError as error:
        remote = {
            "hasUpdates": False,
            "updates": [],
            "error": svn_error_detail(error),
        }
    return {
        "files": service.status(),
        "svn": service.info(),
        "remote": remote,
    }


@app.post(
    "/api/workspaces/{workspace_id}/update",
    dependencies=[Depends(csrf_guard)],
)
def update_working_copy(
    workspace_id: int,
    user: AuthenticatedUser = Depends(operator),
) -> dict[str, object]:
    result = workspaces.service(workspace_id).update()
    audit.write("svn.update", user.id, result, "workspace", str(workspace_id))
    return result


@app.get("/api/integrations/tortoise")
def tortoise_status(
    _: AuthenticatedUser = Depends(current_user),
) -> dict[str, bool]:
    return {"available": tortoise.available()}


@app.post(
    "/api/workspaces/{workspace_id}/conflict-editor",
    dependencies=[Depends(csrf_guard)],
)
def open_conflict_editor(
    workspace_id: int,
    payload: ConflictEditorRequest,
    user: AuthenticatedUser = Depends(operator),
) -> dict[str, object]:
    service = workspaces.service(workspace_id)
    path = service.conflict_file_path(payload.path)
    pid = tortoise.open_conflict_editor(path, service.root)
    normalized = path.relative_to(service.root).as_posix()
    audit.write(
        "svn.conflict_editor",
        user.id,
        {"path": normalized},
        "workspace",
        str(workspace_id),
    )
    return {"started": True, "path": normalized, "pid": pid}


@app.post(
    "/api/workspaces/{workspace_id}/generate-version",
    dependencies=[Depends(csrf_guard)],
)
def generate_workspace_version(
    workspace_id: int,
    user: AuthenticatedUser = Depends(operator),
) -> dict[str, object]:
    workspace = workspaces.get(workspace_id)
    if workspace.kind != "client":
        raise HTTPException(status_code=400, detail="只有客户端目录可以生成版本文件")
    service = workspaces.service(workspace_id)
    updated = service.update()
    conflicts = updated["conflicts"]
    if conflicts:
        raise SvnConflictError([str(path) for path in conflicts])
    result = version_generator.open_for_manual_use(service)
    audit.write(
        "version.generate",
        user.id,
        asdict(result),
        "workspace",
        str(workspace_id),
    )
    return {"generation": asdict(result)}


@app.post(
    "/api/workspaces/{workspace_id}/commit",
    dependencies=[Depends(csrf_guard)],
)
def commit_workspace(
    workspace_id: int,
    payload: CommitRequest,
    user: AuthenticatedUser = Depends(operator),
) -> dict[str, str]:
    result = workspaces.service(workspace_id).commit(payload.paths, payload.message)
    audit.write(
        "svn.commit",
        user.id,
        {"paths": payload.paths, "revision": result["revision"]},
        "workspace",
        str(workspace_id),
    )
    return result


@app.get("/api/workspaces/{workspace_id}/file")
def read_file(
    workspace_id: int,
    path: str = Query(min_length=1),
    _: AuthenticatedUser = Depends(current_user),
) -> dict[str, object]:
    file = workspaces.service(workspace_id).read_file(path)
    payload = file.__dict__
    payload["template"] = (
        key_value_template.name
        if key_value_template.matches(path, file.content)
        else None
    )
    return payload


@app.put(
    "/api/workspaces/{workspace_id}/file",
    dependencies=[Depends(csrf_guard)],
)
def save_file(
    workspace_id: int,
    path: str,
    payload: SaveFileRequest,
    user: AuthenticatedUser = Depends(operator),
) -> dict[str, str]:
    saved = workspaces.service(workspace_id).write_file(
        path, payload.content, payload.sha256, payload.encoding
    )
    audit.write(
        "file.save", user.id, {"path": path}, "workspace", str(workspace_id)
    )
    return saved.__dict__


@app.get("/api/workspaces/{workspace_id}/template")
def template_fields(
    workspace_id: int,
    path: str,
    _: AuthenticatedUser = Depends(current_user),
) -> dict[str, object]:
    file = workspaces.service(workspace_id).read_file(path)
    if not key_value_template.matches(path, file.content):
        raise HTTPException(status_code=400, detail="该文件不匹配key-value模板")
    return {
        "path": path,
        "fields": key_value_template.parse(file.content),
        "sha256": file.sha256,
        "encoding": file.encoding,
    }


@app.put(
    "/api/workspaces/{workspace_id}/template",
    dependencies=[Depends(csrf_guard)],
)
def save_template(
    workspace_id: int,
    path: str,
    payload: TemplateSaveRequest,
    user: AuthenticatedUser = Depends(operator),
) -> dict[str, object]:
    service = workspaces.service(workspace_id)
    file = service.read_file(path)
    content = key_value_template.apply(file.content, payload.values)
    saved = service.write_file(path, content, payload.sha256, payload.encoding)
    audit.write(
        "template.save", user.id, {"path": path}, "workspace", str(workspace_id)
    )
    return saved.__dict__


@app.get("/api/workspaces/{workspace_id}/diff")
def diff(
    workspace_id: int,
    path: str,
    _: AuthenticatedUser = Depends(current_user),
) -> dict[str, str]:
    return {"path": path, "diff": workspaces.service(workspace_id).diff(path)}


@app.get("/api/workspaces/{workspace_id}/history")
def file_history(
    workspace_id: int,
    path: str,
    limit: int = Query(default=50, ge=1, le=200),
    _: AuthenticatedUser = Depends(current_user),
) -> dict[str, object]:
    entries = workspaces.service(workspace_id).history(path, limit)
    return {"path": path, "history": [asdict(item) for item in entries]}


@app.get("/api/workspaces/{workspace_id}/file-at-revision")
def file_at_revision(
    workspace_id: int,
    path: str,
    revision: str = Query(pattern=r"^[1-9]\d*$"),
    _: AuthenticatedUser = Depends(current_user),
) -> dict[str, object]:
    return workspaces.service(workspace_id).read_at_revision(
        path, revision
    ).__dict__


@app.get("/api/workspaces/{workspace_id}/diff-revisions")
def diff_revisions(
    workspace_id: int,
    path: str,
    from_revision: str = Query(pattern=r"^[1-9]\d*$"),
    to_revision: str = Query(pattern=r"^(working|[1-9]\d*)$"),
    _: AuthenticatedUser = Depends(current_user),
) -> dict[str, str]:
    result = workspaces.service(workspace_id).diff_revisions(
        path, from_revision, to_revision
    )
    return {"path": path, "diff": result}


@app.post(
    "/api/workspaces/{workspace_id}/restore",
    dependencies=[Depends(csrf_guard)],
)
def restore_file(
    workspace_id: int,
    payload: RestoreFileRequest,
    user: AuthenticatedUser = Depends(operator),
) -> dict[str, object]:
    restored = workspaces.service(workspace_id).restore_at_revision(
        payload.path, payload.revision, payload.sha256
    )
    audit.write(
        "svn.restore",
        user.id,
        {"path": payload.path, "revision": payload.revision},
        "workspace",
        str(workspace_id),
    )
    return {"file": restored.__dict__}


@app.get("/api/releases")
def list_releases(
    _: AuthenticatedUser = Depends(current_user),
) -> dict[str, object]:
    return {"releases": [_release(item) for item in releases.list()]}


@app.post("/api/releases", dependencies=[Depends(csrf_guard)])
def create_release(
    payload: ReleaseCreateRequest,
    user: AuthenticatedUser = Depends(operator),
) -> dict[str, object]:
    release = releases.create(
        payload.title,
        payload.description,
        payload.client_workspace_id,
        payload.server_workspace_id,
        user.id,
    )
    return {"release": _release(release)}


@app.get("/api/releases/{release_id}")
def get_release(
    release_id: int,
    _: AuthenticatedUser = Depends(current_user),
) -> dict[str, object]:
    return {"release": _release(releases.get(release_id))}


@app.post("/api/releases/{release_id}/prepare", dependencies=[Depends(csrf_guard)])
def prepare_release(
    release_id: int,
    user: AuthenticatedUser = Depends(operator),
) -> dict[str, object]:
    return {"release": _release(releases.prepare(release_id, user.id))}


@app.post(
    "/api/releases/{release_id}/generate-version",
    dependencies=[Depends(csrf_guard)],
)
def generate_version(
    release_id: int,
    user: AuthenticatedUser = Depends(operator),
) -> dict[str, object]:
    release = releases.get(release_id)
    service = workspaces.service(release.client_workspace_id)
    result = version_generator.generate(service)
    updated = releases.mark_version_generated(
        release_id, user.id, str(asdict(result))
    )
    audit.write(
        "version.generate",
        user.id,
        asdict(result),
        "release",
        str(release_id),
    )
    return {"release": _release(updated), "generation": asdict(result)}


@app.post(
    "/api/releases/{release_id}/commit/{side}",
    dependencies=[Depends(csrf_guard)],
)
def commit_release(
    release_id: int,
    side: str,
    payload: CommitRequest,
    user: AuthenticatedUser = Depends(operator),
) -> dict[str, object]:
    return {
        "release": _release(
            releases.commit_side(
                release_id, side, payload.paths, payload.message, user.id
            )
        )
    }


@app.post(
    "/api/releases/{release_id}/confirm",
    dependencies=[Depends(csrf_guard)],
)
def confirm_release(
    release_id: int,
    payload: ConfirmRequest,
    user: AuthenticatedUser = Depends(operator),
) -> dict[str, object]:
    return {
        "release": _release(
            releases.confirm(
                release_id, payload.succeeded, payload.reason, user.id
            )
        )
    }


@app.post("/api/releases/{release_id}/retry", dependencies=[Depends(csrf_guard)])
def retry_release(
    release_id: int,
    user: AuthenticatedUser = Depends(operator),
) -> dict[str, object]:
    return {"release": _release(releases.retry(release_id, user.id))}


@app.post(
    "/api/releases/{release_id}/rollback/{side}",
    dependencies=[Depends(csrf_guard)],
)
def rollback_release(
    release_id: int,
    side: str,
    user: AuthenticatedUser = Depends(operator),
) -> dict[str, object]:
    result = releases.create_rollback(release_id, side, user.id)
    return {
        "release": _release(result["release"]),
        "result": result["result"],
    }


@app.get("/api/audit")
def audit_events(
    limit: int = Query(default=200, ge=1, le=1000),
    _: AuthenticatedUser = Depends(current_user),
) -> dict[str, object]:
    return {
        "events": [
            {
                "id": item.id,
                "actorId": item.actor_id,
                "action": item.action,
                "resourceType": item.resource_type,
                "resourceId": item.resource_id,
                "details": item.details_json,
                "createdAt": item.created_at.isoformat(),
            }
            for item in audit.list(limit)
        ]
    }


def _server_llm_credentials() -> LlmCredentials:
    base_url = settings.llm_base_url.rstrip("/")
    if base_url.casefold() == "https://ai.pocketcity.com":
        base_url = f"{base_url}/v1"
    return LlmCredentials(
        base_url,
        settings.llm_api_key,
        settings.llm_model,
    )


def _intent_credentials(
    payload: IntentSearchRequest, user_id: int
) -> LlmCredentials:
    if payload.llm_mode == "local" and payload.llm is not None:
        return LlmCredentials(
            payload.llm.base_url.strip().rstrip("/"),
            payload.llm.api_key.strip(),
            payload.llm.model.strip(),
        )
    if payload.llm_mode == "account":
        return llm_settings.get(user_id) or LlmCredentials("", "", "")
    return _server_llm_credentials()


def _workspace(item) -> dict[str, object]:
    return {
        "id": item.id,
        "path": item.path,
        "name": item.name,
        "kind": item.kind,
        "url": item.url,
        "revision": item.revision,
        "active": item.active,
    }


def _release(item) -> dict[str, object]:
    return {
        "id": item.id,
        "title": item.title,
        "description": item.description,
        "status": item.status,
        "clientWorkspaceId": item.client_workspace_id,
        "serverWorkspaceId": item.server_workspace_id,
        "clientRevision": item.client_revision,
        "serverRevision": item.server_revision,
        "failureReason": item.failure_reason,
        "createdAt": item.created_at.isoformat(),
        "confirmedAt": item.confirmed_at.isoformat() if item.confirmed_at else None,
        "steps": [
            {
                "name": step.name,
                "status": step.status,
                "output": step.output,
                "revision": step.revision,
            }
            for step in item.steps
        ],
    }


frontend_directory = Path(__file__).parent.parent / "frontend" / "dist"
if not frontend_directory.exists():
    frontend_directory = Path(__file__).parent / "static"
app.mount("/", StaticFiles(directory=frontend_directory, html=True), name="static")
