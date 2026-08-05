from __future__ import annotations

import os
import subprocess
from pathlib import Path


class TortoiseError(RuntimeError):
    pass


class TortoiseClient:
    """Locate and safely launch the installed TortoiseSVN UI."""

    def __init__(self, configured_path: str = "") -> None:
        self.configured_path = configured_path.strip()

    def locate(self) -> Path | None:
        candidates: list[Path] = []
        if self.configured_path:
            candidates.append(Path(self.configured_path))
        if os.name == "nt":
            candidates.extend(self._registry_candidates())
            for variable in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
                root = os.getenv(variable)
                if not root:
                    continue
                if variable == "LOCALAPPDATA":
                    candidates.append(
                        Path(root)
                        / "Programs"
                        / "TortoiseSVN"
                        / "bin"
                        / "TortoiseProc.exe"
                    )
                else:
                    candidates.append(
                        Path(root)
                        / "TortoiseSVN"
                        / "bin"
                        / "TortoiseProc.exe"
                    )
        for candidate in candidates:
            try:
                resolved = candidate.expanduser().resolve()
            except OSError:
                continue
            if resolved.is_file() and resolved.name.casefold() == "tortoiseproc.exe":
                return resolved
        return None

    def available(self) -> bool:
        return self.locate() is not None

    def open_conflict_editor(self, file_path: Path, workspace_root: Path) -> int:
        executable = self.locate()
        if executable is None:
            raise TortoiseError(
                "未找到 TortoiseSVN，请先安装或配置 SVN_TORTOISE_PROC"
            )
        try:
            process = subprocess.Popen(
                [
                    str(executable),
                    "/command:conflicteditor",
                    f"/path:{file_path}",
                ],
                cwd=workspace_root,
            )
        except OSError as error:
            raise TortoiseError(f"无法打开 TortoiseSVN 冲突编辑器：{error}") from error
        return process.pid

    def open_update(self, workspace_root: Path) -> int:
        executable = self.locate()
        if executable is None:
            raise TortoiseError("未找到 TortoiseSVN，无法打开认证更新窗口")
        try:
            process = subprocess.Popen(
                [
                    str(executable),
                    "/command:update",
                    f"/path:{workspace_root}",
                    "/closeonend:3",
                ],
                cwd=workspace_root,
            )
        except OSError as error:
            raise TortoiseError(f"无法打开 TortoiseSVN 更新窗口：{error}") from error
        return process.pid

    @staticmethod
    def _registry_candidates() -> list[Path]:
        try:
            import winreg
        except ImportError:
            return []
        candidates: list[Path] = []
        keys = (
            (
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\TortoiseProc.exe",
                "",
            ),
            (
                winreg.HKEY_CURRENT_USER,
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\TortoiseProc.exe",
                "",
            ),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\TortoiseSVN", "Directory"),
        )
        for hive, key_name, value_name in keys:
            try:
                with winreg.OpenKey(hive, key_name) as key:
                    value, _ = winreg.QueryValueEx(key, value_name)
            except OSError:
                continue
            path = Path(str(value))
            candidates.append(
                path / "bin" / "TortoiseProc.exe"
                if path.is_dir() or path.suffix == ""
                else path
            )
        return candidates
