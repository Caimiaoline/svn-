from __future__ import annotations

import hashlib
import locale
import os
import re
import subprocess
import tempfile
import threading
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path

import portalocker

svn_credentials: ContextVar[tuple[str, str] | None] = ContextVar(
    "svn_credentials", default=None
)


def set_svn_credentials(username: str, password: str) -> None:
    svn_credentials.set((username, password))


def clear_svn_credentials() -> None:
    svn_credentials.set(None)


class SvnError(RuntimeError):
    def __init__(self, message: str, *, output: str = "") -> None:
        super().__init__(message)
        self.output = output


class UnsafePathError(ValueError):
    pass


class FileChangedError(RuntimeError):
    pass


class SvnConflictError(RuntimeError):
    def __init__(self, conflicts: list[str]) -> None:
        super().__init__("更新后存在冲突，请先处理冲突文件")
        self.conflicts = conflicts


@dataclass(frozen=True)
class FileContent:
    path: str
    content: str
    encoding: str
    sha256: str


@dataclass(frozen=True)
class HistoryEntry:
    revision: str
    author: str
    date: str
    message: str


class SvnService:
    def __init__(
        self,
        root: Path,
        allowed_extensions: tuple[str, ...],
        max_file_bytes: int,
        external_lock_path: Path | None = None,
    ) -> None:
        self.root = root.resolve()
        self.allowed_extensions = {
            extension if extension.startswith(".") else f".{extension}"
            for extension in allowed_extensions
        }
        self.max_file_bytes = max_file_bytes
        self.lock = threading.RLock()
        self.external_lock_path = external_lock_path

    def validate(self) -> None:
        if not self.root.is_dir():
            raise SvnError(f"工作副本目录不存在：{self.root}")
        if not (self.root / ".svn").is_dir():
            raise SvnError(f"目录不是 SVN 工作副本：{self.root}")
        self._run("info", "--xml")

    def validate_credentials(self, username: str, password: str) -> None:
        repository_url = self.info()["url"]
        if not repository_url:
            raise SvnError("工作副本缺少SVN仓库地址")
        token = svn_credentials.set((username, password))
        try:
            self._run("info", repository_url, "--xml")
        finally:
            svn_credentials.reset(token)

    def validate_cached_credentials(self) -> None:
        repository_url = self.info()["url"]
        if not repository_url:
            raise SvnError("工作副本缺少SVN仓库地址")
        token = svn_credentials.set(None)
        try:
            self._run("info", repository_url, "--xml", "--non-interactive")
        finally:
            svn_credentials.reset(token)

    def cached_username(self) -> str:
        token = svn_credentials.set(None)
        try:
            output = self._run("auth", allow_empty=True)
        finally:
            svn_credentials.reset(token)
        match = re.search(r"^Username:\s*(.+?)\s*$", output, re.MULTILINE)
        return match.group(1) if match else os.getenv("USERNAME", "svn-user")

    def info(self) -> dict[str, str]:
        xml = self._run("info", "--xml")
        root = ET.fromstring(xml)
        entry = root.find("entry")
        if entry is None:
            raise SvnError("无法解析 SVN 工作副本信息")
        repository = entry.find("repository")
        return {
            "path": str(self.root),
            "url": entry.findtext("url", ""),
            "revision": entry.attrib.get("revision", ""),
            "repositoryRoot": (
                repository.findtext("root", "") if repository is not None else ""
            ),
        }

    def update(self) -> dict[str, object]:
        with self._write_guard():
            output = self._run("update", "--non-interactive")
            conflicts = self.conflicted_paths()
            return {"output": output, "conflicts": conflicts, **self.info()}

    def list_files(self, query: str = "", limit: int = 500) -> list[str]:
        query = query.casefold().strip()
        files: list[str] = []
        for current_root, directories, names in os.walk(self.root):
            directories[:] = [
                name for name in directories if name != ".svn"
            ]
            for name in names:
                path = Path(current_root, name)
                relative = path.relative_to(self.root).as_posix()
                if query and query not in relative.casefold():
                    continue
                files.append(relative)
                if len(files) >= limit:
                    return sorted(files)
        return sorted(files)

    def status(self) -> list[dict[str, object]]:
        xml = self._run("status", "--xml")
        root = ET.fromstring(xml)
        raw_results: list[dict[str, object]] = []
        for entry in root.findall(".//entry"):
            status = entry.find("wc-status")
            if status is None:
                continue
            raw_results.append(
                {
                    "path": self._relative_status_path(entry.attrib["path"]),
                    "item": status.attrib.get("item", ""),
                    "props": status.attrib.get("props", ""),
                    "revision": status.attrib.get("revision", ""),
                }
            )
        conflicted = {
            str(item["path"])
            for item in raw_results
            if item["item"] == "conflicted"
        }
        artifacts: dict[str, list[str]] = {path: [] for path in conflicted}
        visible: list[dict[str, object]] = []
        for item in raw_results:
            path = str(item["path"])
            owner = next(
                (
                    base
                    for base in conflicted
                    if path == f"{base}.mine"
                    or re.fullmatch(rf"{re.escape(base)}\.r\d+", path)
                ),
                None,
            )
            if owner is not None and item["item"] == "unversioned":
                artifacts[owner].append(path)
                continue
            visible.append(item)
        for item in visible:
            path = str(item["path"])
            if path in artifacts:
                item["artifacts"] = sorted(artifacts[path])
        results = visible
        return results

    def remote_status(self) -> dict[str, object]:
        xml = self._run("status", "-u", "--xml")
        root = ET.fromstring(xml)
        updates: list[dict[str, str]] = []
        update_states = {"added", "deleted", "modified", "replaced"}
        for entry in root.findall(".//entry"):
            status = entry.find("repos-status")
            if status is None:
                continue
            item = status.attrib.get("item", "")
            props = status.attrib.get("props", "")
            if item not in update_states and props not in update_states:
                continue
            updates.append(
                {
                    "path": self._relative_status_path(entry.attrib["path"]),
                    "item": item,
                    "props": props,
                }
            )
        return {"hasUpdates": bool(updates), "updates": updates}

    def conflicted_paths(self) -> list[str]:
        return sorted(
            str(item["path"])
            for item in self.status()
            if item["item"] == "conflicted"
        )

    def conflict_file_path(self, relative_path: str) -> Path:
        path = self._safe_file(relative_path)
        normalized = path.relative_to(self.root).as_posix()
        if normalized not in self.conflicted_paths():
            raise ValueError(f"文件不是冲突状态：{normalized}")
        return path

    def read_file(self, relative_path: str) -> FileContent:
        path = self._safe_file(relative_path)
        raw = path.read_bytes()
        if len(raw) > self.max_file_bytes:
            raise ValueError(
                f"文件超过大小限制：{len(raw)} > {self.max_file_bytes}"
            )
        content, encoding = self._decode(raw)
        return FileContent(
            path=path.relative_to(self.root).as_posix(),
            content=content,
            encoding=encoding,
            sha256=hashlib.sha256(raw).hexdigest(),
        )

    def write_file(
        self,
        relative_path: str,
        content: str,
        expected_sha256: str,
        encoding: str,
    ) -> FileContent:
        with self._write_guard():
            path = self._safe_file(relative_path)
            current = path.read_bytes()
            current_hash = hashlib.sha256(current).hexdigest()
            if current_hash != expected_sha256:
                raise FileChangedError("文件已被其他人修改，请刷新后重试")

            normalized_encoding = self._validated_encoding(encoding)
            current_text, _ = self._decode(current)
            newline = self._newline_style(current_text)
            normalized_content = content.replace("\r\n", "\n").replace("\r", "\n")
            if newline != "\n":
                normalized_content = normalized_content.replace("\n", newline)
            raw = normalized_content.encode(normalized_encoding)
            if len(raw) > self.max_file_bytes:
                raise ValueError("保存内容超过文件大小限制")

            descriptor, temporary_name = tempfile.mkstemp(
                prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
            )
            try:
                with os.fdopen(descriptor, "wb") as temporary:
                    temporary.write(raw)
                    temporary.flush()
                    os.fsync(temporary.fileno())
                os.replace(temporary_name, path)
            finally:
                if os.path.exists(temporary_name):
                    os.unlink(temporary_name)

            return self.read_file(relative_path)

    def diff(self, relative_path: str) -> str:
        path = self._safe_file(relative_path)
        relative = path.relative_to(self.root).as_posix()
        return self._run("diff", "--", relative, allow_empty=True)

    def history(self, relative_path: str, limit: int = 50) -> list[HistoryEntry]:
        path = self._safe_file(relative_path)
        relative = path.relative_to(self.root).as_posix()
        xml = self._run(
            "log",
            "--xml",
            "--limit",
            str(max(1, min(limit, 200))),
            "--",
            relative,
        )
        root = ET.fromstring(xml)
        return [
            HistoryEntry(
                revision=entry.attrib.get("revision", ""),
                author=entry.findtext("author", ""),
                date=entry.findtext("date", ""),
                message=entry.findtext("msg", ""),
            )
            for entry in root.findall("logentry")
        ]

    def read_at_revision(
        self, relative_path: str, revision: str
    ) -> FileContent:
        revision = self._validated_revision(revision)
        path = self._safe_file(relative_path)
        relative = path.relative_to(self.root).as_posix()
        raw = self._run_bytes("cat", "-r", revision, "--", relative)
        if len(raw) > self.max_file_bytes:
            raise ValueError("历史文件超过大小限制")
        content, encoding = self._decode(raw)
        return FileContent(
            path=relative,
            content=content,
            encoding=encoding,
            sha256=hashlib.sha256(raw).hexdigest(),
        )

    def diff_revisions(
        self, relative_path: str, from_revision: str, to_revision: str
    ) -> str:
        path = self._safe_file(relative_path)
        relative = path.relative_to(self.root).as_posix()
        from_revision = self._validated_revision(from_revision)
        if to_revision == "working":
            arguments = ("diff", "-r", from_revision, "--", relative)
        else:
            to_revision = self._validated_revision(to_revision)
            arguments = (
                "diff",
                "-r",
                f"{from_revision}:{to_revision}",
                "--",
                relative,
            )
        return self._run(*arguments, allow_empty=True)

    def restore_at_revision(
        self,
        relative_path: str,
        revision: str,
        expected_sha256: str,
    ) -> FileContent:
        revision = self._validated_revision(revision)
        with self._write_guard():
            path = self._safe_file(relative_path)
            current = path.read_bytes()
            if hashlib.sha256(current).hexdigest() != expected_sha256:
                raise FileChangedError("文件已被其他人修改，请刷新后重试")
            relative = path.relative_to(self.root).as_posix()
            raw = self._run_bytes("cat", "-r", revision, "--", relative)
            if len(raw) > self.max_file_bytes:
                raise ValueError("历史文件超过大小限制")
            self._atomic_write(path, raw)
            return self.read_file(relative_path)

    def commit(self, paths: list[str], message: str) -> dict[str, str]:
        clean_message = message.strip()
        if not clean_message:
            raise ValueError("提交说明不能为空")
        if not paths:
            raise ValueError("至少选择一个文件")

        with self._write_guard():
            self._run("update", "--non-interactive")
            conflicts = self.conflicted_paths()
            if conflicts:
                raise SvnConflictError(conflicts)
            status_by_path = {item["path"]: item for item in self.status()}
            normalized_paths: list[str] = []
            blocked_states = {"conflicted", "missing", "obstructed", "external"}
            for relative_path in dict.fromkeys(paths):
                path = self._safe_file(relative_path)
                normalized = path.relative_to(self.root).as_posix()
                status = status_by_path.get(normalized)
                if status is None or status["item"] in {"normal", "none"}:
                    raise ValueError(f"文件没有可提交的改动：{normalized}")
                if status["item"] in blocked_states:
                    raise ValueError(
                        f"文件状态 {status['item']}，禁止提交：{normalized}"
                    )
                normalized_paths.append(normalized)

            output = self._run(
                "commit",
                *normalized_paths,
                "--message",
                clean_message,
                "--non-interactive",
            )
            info = self.info()
            info["revision"] = self._run(
                "info", "--show-item", "revision", normalized_paths[0]
            ).strip()
            return {"output": output, **info}

    def reverse_merge(self, revision: str) -> dict[str, str]:
        if not revision.isdigit():
            raise ValueError("回滚版本号必须为数字")
        with self._write_guard():
            if self.status():
                raise ValueError("创建回滚草稿前，工作副本必须没有本地改动")
            output = self._run("merge", "-c", f"-{revision}", ".", "--non-interactive")
            return {"output": output, **self.info()}

    def revert_all(self) -> str:
        with self._write_guard():
            return self._run("revert", "--recursive", ".", allow_empty=True)

    @contextmanager
    def _write_guard(self):
        with self.lock:
            if self.external_lock_path is None:
                yield
                return
            self.external_lock_path.parent.mkdir(parents=True, exist_ok=True)
            with portalocker.Lock(
                self.external_lock_path, mode="a", timeout=30
            ):
                yield

    def _safe_file(self, relative_path: str) -> Path:
        if not relative_path or "\x00" in relative_path:
            raise UnsafePathError("文件路径无效")
        candidate = (self.root / relative_path).resolve()
        try:
            candidate.relative_to(self.root)
        except ValueError as error:
            raise UnsafePathError("禁止访问工作副本之外的文件") from error
        if not candidate.is_file():
            raise FileNotFoundError(f"文件不存在：{relative_path}")
        if candidate.suffix.lower() not in self.allowed_extensions:
            raise UnsafePathError(f"不允许编辑此文件类型：{candidate.suffix}")
        return candidate

    @staticmethod
    def _validated_revision(revision: str) -> str:
        if not revision.isdigit() or int(revision) < 1:
            raise ValueError("SVN版本号必须为正整数")
        return revision

    @staticmethod
    def _atomic_write(path: Path, raw: bytes) -> None:
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
        )
        try:
            with os.fdopen(descriptor, "wb") as temporary:
                temporary.write(raw)
                temporary.flush()
                os.fsync(temporary.fileno())
            os.replace(temporary_name, path)
        finally:
            if os.path.exists(temporary_name):
                os.unlink(temporary_name)

    def _relative_status_path(self, value: str) -> str:
        path = Path(value)
        if not path.is_absolute():
            return path.as_posix()
        try:
            return path.resolve().relative_to(self.root).as_posix()
        except ValueError:
            return value

    @staticmethod
    def _validated_encoding(encoding: str) -> str:
        allowed = {"utf-8", "utf-8-sig", "gb18030", "big5"}
        normalized = encoding.lower()
        if normalized not in allowed:
            raise ValueError(f"不支持的文件编码：{encoding}")
        return normalized

    @staticmethod
    def _decode(raw: bytes) -> tuple[str, str]:
        if raw.startswith(b"\xef\xbb\xbf"):
            return raw.decode("utf-8-sig"), "utf-8-sig"
        for encoding in ("utf-8", "gb18030", "big5"):
            try:
                return raw.decode(encoding), encoding
            except UnicodeDecodeError:
                continue
        raise ValueError("无法识别文件编码")

    @staticmethod
    def _newline_style(content: str) -> str:
        if "\r\n" in content:
            return "\r\n"
        if "\r" in content:
            return "\r"
        return "\n"

    def _run(
        self, *arguments: str, allow_empty: bool = False, timeout: int = 120
    ) -> str:
        credentials = svn_credentials.get()
        command = [os.getenv("SVN_EXECUTABLE", "svn")]
        password_input = None
        if credentials:
            username, password = credentials
            command.extend(
                [
                    "--username",
                    username,
                    "--password-from-stdin",
                    "--non-interactive",
                    "--no-auth-cache",
                ]
            )
            password_input = f"{password}\n".encode()
        command.extend(arguments)
        try:
            result = subprocess.run(
                command,
                cwd=self.root,
                capture_output=True,
                check=False,
                timeout=timeout,
                input=password_input,
            )
        except FileNotFoundError as error:
            raise SvnError("未找到 svn 命令，请安装 SVN 命令行工具") from error
        except subprocess.TimeoutExpired as error:
            raise SvnError("SVN 命令执行超时") from error

        stdout = self._decode_command_output(result.stdout)
        stderr = self._decode_command_output(result.stderr)
        output = "\n".join(part for part in (stdout, stderr) if part).strip()
        if result.returncode != 0:
            raise SvnError("SVN 命令执行失败", output=output)
        if not output and not allow_empty:
            return ""
        return output

    def _run_bytes(self, *arguments: str, timeout: int = 120) -> bytes:
        credentials = svn_credentials.get()
        command = [os.getenv("SVN_EXECUTABLE", "svn")]
        password_input = None
        if credentials:
            username, password = credentials
            command.extend(
                [
                    "--username",
                    username,
                    "--password-from-stdin",
                    "--non-interactive",
                    "--no-auth-cache",
                ]
            )
            password_input = f"{password}\n".encode()
        command.extend(arguments)
        try:
            result = subprocess.run(
                command,
                cwd=self.root,
                capture_output=True,
                check=False,
                timeout=timeout,
                input=password_input,
            )
        except FileNotFoundError as error:
            raise SvnError("未找到 svn 命令，请安装 SVN 命令行工具") from error
        except subprocess.TimeoutExpired as error:
            raise SvnError("SVN 命令执行超时") from error
        if result.returncode != 0:
            raise SvnError(
                "SVN 命令执行失败",
                output=self._decode_command_output(result.stderr),
            )
        return result.stdout

    @staticmethod
    def _decode_command_output(raw: bytes) -> str:
        if not raw:
            return ""
        encodings = ("utf-8", locale.getpreferredencoding(False), "gb18030")
        for encoding in dict.fromkeys(encodings):
            try:
                return raw.decode(encoding)
            except (UnicodeDecodeError, LookupError):
                continue
        return raw.decode("utf-8", errors="replace")
