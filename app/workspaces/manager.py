from __future__ import annotations

import ctypes
import hashlib
import os
import threading
from pathlib import Path

from sqlalchemy import select

from app.db import Database, Workspace, WorkspacePair
from app.svn_service import SvnError, SvnService

SKIPPED_DIRECTORIES = {
    "$recycle.bin",
    "system volume information",
    "windows",
    "program files",
    "program files (x86)",
    "programdata",
    "recovery",
    "perflogs",
    "appdata",
    ".git",
    ".svn",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
}


class WorkspaceServicePool:
    def __init__(
        self,
        allowed_extensions: tuple[str, ...],
        max_file_bytes: int,
        lock_dir: Path,
    ) -> None:
        self.allowed_extensions = allowed_extensions
        self.max_file_bytes = max_file_bytes
        self.lock_dir = lock_dir
        self.lock_dir.mkdir(parents=True, exist_ok=True)
        self._services: dict[str, SvnService] = {}
        self._lock = threading.Lock()

    def get(self, path: str | Path) -> SvnService:
        resolved = str(Path(path).resolve())
        with self._lock:
            if resolved not in self._services:
                digest = hashlib.sha256(resolved.encode("utf-8")).hexdigest()
                self._services[resolved] = SvnService(
                    Path(resolved),
                    self.allowed_extensions,
                    self.max_file_bytes,
                    external_lock_path=self.lock_dir / f"{digest}.lock",
                )
            return self._services[resolved]


class WorkspaceManager:
    def __init__(
        self,
        scan_root: Path | None,
        max_depth: int,
        database: Database,
        pool: WorkspaceServicePool,
    ) -> None:
        self.scan_roots = (
            [scan_root.resolve()] if scan_root is not None else fixed_drive_roots()
        )
        self.scan_root = self.scan_roots[0] if self.scan_roots else Path.cwd()
        self.max_depth = max_depth
        self.database = database
        self.pool = pool

    def discover(self) -> list[Workspace]:
        discovered_paths = self._find_working_copies()
        results: list[Workspace] = []
        with self.database.session() as session:
            known = {
                item.path: item
                for item in session.scalars(select(Workspace)).all()
            }
            for path in discovered_paths:
                service = self.pool.get(path)
                try:
                    info = service.info()
                except SvnError:
                    continue
                key = str(path)
                workspace = known.get(key)
                if workspace is not None and not workspace.active:
                    continue
                if workspace is None:
                    workspace = Workspace(
                        path=key,
                        name=path.name or key,
                        kind=self._infer_kind(path, info["url"]),
                    )
                    session.add(workspace)
                workspace.url = info["url"]
                workspace.repository_root = info["repositoryRoot"]
                workspace.revision = info["revision"]
                workspace.active = True
                session.flush()
                results.append(workspace)
        return results

    def add(self, path_value: str) -> Workspace:
        path_value = path_value.strip().strip('"')
        if not path_value:
            raise ValueError("请输入 SVN 工作副本目录")
        selected_path = Path(path_value).expanduser().resolve()
        path = self._working_copy_root(selected_path)
        service = self.pool.get(path)
        service.validate()
        info = service.info()
        normalized = os.path.normcase(os.path.normpath(str(path)))
        with self.database.session() as session:
            workspace = next(
                (
                    item
                    for item in session.scalars(select(Workspace)).all()
                    if os.path.normcase(os.path.normpath(item.path)) == normalized
                ),
                None,
            )
            if workspace is None:
                workspace = Workspace(
                    path=str(path),
                    name=path.name or str(path),
                    kind=self._infer_kind(path, info["url"]),
                )
                session.add(workspace)
            workspace.path = str(path)
            workspace.url = info["url"]
            workspace.repository_root = info["repositoryRoot"]
            workspace.revision = info["revision"]
            workspace.active = True
            session.flush()
            return workspace

    def add_selection(self, path_value: str) -> list[Workspace]:
        path_value = path_value.strip().strip('"')
        if not path_value:
            raise ValueError("请输入 SVN 工作副本或项目集合目录")
        selected_path = Path(path_value).expanduser().resolve()
        if not selected_path.is_dir():
            raise SvnError(f"目录不存在：{selected_path}")
        working_copy_root = self._ancestor_working_copy_root(selected_path)
        paths = (
            [working_copy_root]
            if working_copy_root is not None
            else self._find_working_copies_below(selected_path)
        )
        if not paths:
            raise SvnError(f"所选目录下未发现 SVN 工作副本：{selected_path}")
        return [self.add(str(path)) for path in paths]

    @staticmethod
    def _working_copy_root(selected_path: Path) -> Path:
        if not selected_path.is_dir():
            raise SvnError(f"工作副本目录不存在：{selected_path}")
        root = WorkspaceManager._ancestor_working_copy_root(selected_path)
        if root is not None:
            return root
        raise SvnError(
            f"所选目录不在 SVN 工作副本内：{selected_path}"
        )

    @staticmethod
    def _ancestor_working_copy_root(selected_path: Path) -> Path | None:
        for candidate in (selected_path, *selected_path.parents):
            if (candidate / ".svn").is_dir():
                return candidate
        return None

    def deactivate(self, workspace_id: int) -> Workspace:
        with self.database.session() as session:
            workspace = session.get(Workspace, workspace_id)
            if workspace is None:
                raise KeyError(f"工作副本不存在：{workspace_id}")
            workspace.active = False
            session.flush()
            return workspace

    def list(self) -> list[Workspace]:
        with self.database.session() as session:
            return list(
                session.scalars(
                    select(Workspace)
                    .where(Workspace.active.is_(True))
                    .order_by(Workspace.kind, Workspace.name)
                ).all()
            )

    def get(self, workspace_id: int) -> Workspace:
        with self.database.session() as session:
            workspace = session.get(Workspace, workspace_id)
            if workspace is None or not workspace.active:
                raise KeyError(f"工作副本不存在：{workspace_id}")
            return workspace

    def update_metadata(
        self, workspace_id: int, *, name: str, kind: str
    ) -> Workspace:
        if kind not in {"client", "server", "other"}:
            raise ValueError("工作副本类型无效")
        with self.database.session() as session:
            workspace = session.get(Workspace, workspace_id)
            if workspace is None:
                raise KeyError(f"工作副本不存在：{workspace_id}")
            workspace.name = name.strip() or Path(workspace.path).name
            workspace.kind = kind
            session.flush()
            return workspace

    def service(self, workspace_id: int) -> SvnService:
        return self.pool.get(self.get(workspace_id).path)

    def list_pairs(self) -> list[WorkspacePair]:
        with self.database.session() as session:
            return list(
                session.scalars(
                    select(WorkspacePair).order_by(
                        WorkspacePair.is_default.desc(), WorkspacePair.name
                    )
                ).all()
            )

    def create_pair(
        self,
        name: str,
        client_workspace_id: int,
        server_workspace_id: int,
        is_default: bool = False,
    ) -> WorkspacePair:
        client = self.get(client_workspace_id)
        server = self.get(server_workspace_id)
        if client.id == server.id:
            raise ValueError("客户端和服务器不能是同一个工作副本")
        with self.database.session() as session:
            if is_default:
                for item in session.scalars(select(WorkspacePair)):
                    item.is_default = False
            pair = WorkspacePair(
                name=name.strip() or f"{client.name} + {server.name}",
                client_workspace_id=client.id,
                server_workspace_id=server.id,
                is_default=is_default,
            )
            session.add(pair)
            session.flush()
            return pair

    def _find_working_copies(self) -> list[Path]:
        return self._find_working_copies_below(*self.scan_roots)

    def _find_working_copies_below(self, *roots: Path) -> list[Path]:
        found: list[Path] = []
        stack: list[tuple[Path, int]] = [
            (root, 0) for root in roots if root.is_dir()
        ]
        visited: set[Path] = set()
        while stack:
            current, depth = stack.pop()
            try:
                resolved = current.resolve()
                if resolved in visited:
                    continue
                visited.add(resolved)
                if (current / ".svn").is_dir():
                    found.append(resolved)
                    continue
                if depth >= self.max_depth:
                    continue
                with os.scandir(current) as entries:
                    for entry in entries:
                        if (
                            entry.name.casefold() in SKIPPED_DIRECTORIES
                            or not entry.is_dir(follow_symlinks=False)
                            or entry.is_symlink()
                        ):
                            continue
                        stack.append((Path(entry.path), depth + 1))
            except (OSError, PermissionError):
                continue
        return sorted(found, key=lambda item: str(item).casefold())

    @staticmethod
    def _infer_kind(path: Path, url: str = "") -> str:
        url_name = url.rstrip("/").rsplit("/", 1)[-1] if url else ""
        identity = f"{path.name} {url_name}".casefold()
        if any(
            token in identity
            for token in ("客户端", "client", "前端", "frontend", "clientconfig")
        ):
            return "client"
        if any(
            token in identity
            for token in (
                "服务器",
                "服务端",
                "接口",
                "发奖服",
                "server",
                "backend",
                "service",
                "api",
            )
        ):
            return "server"
        return "other"


def fixed_drive_roots() -> list[Path]:
    if os.name != "nt":
        anchor = Path.cwd().anchor
        return [Path(anchor)] if anchor else [Path.cwd()]
    drive_mask = ctypes.windll.kernel32.GetLogicalDrives()
    roots: list[Path] = []
    for index in range(26):
        if not drive_mask & (1 << index):
            continue
        root = f"{chr(ord('A') + index)}:\\"
        if ctypes.windll.kernel32.GetDriveTypeW(root) == 3:
            roots.append(Path(root))
    return roots
