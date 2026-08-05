from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path

from app.svn_service import SvnService


class VersionGeneratorError(RuntimeError):
    pass


@dataclass(frozen=True)
class GenerationResult:
    executable: str
    selected_count: int
    changed_paths: list[str]
    elapsed_seconds: float
    mode: str


class ConfigVersionGenerator:
    """通过 Windows UI Automation 包装既有版本生成器。

    原程序没有已知命令行接口。窗口会优先最小化；若 UIA 无法在最小化状态
    操作，会短暂恢复窗口后自动完成，不把原生窗口嵌入浏览器。
    """

    EXECUTABLE_NAMES = (
        "ConfigResVersion.exe",
        "ConfigResVersionTool.exe",
    )

    def locate(self, workspace_root: Path) -> Path:
        for name in self.EXECUTABLE_NAMES:
            candidate = workspace_root / name
            if candidate.is_file():
                return candidate
        matches = sorted(workspace_root.glob("ConfigResVersion*.exe"))
        if matches:
            return matches[0]
        raise VersionGeneratorError(
            f"在客户端工作副本根目录找不到 ConfigResVersion.exe：{workspace_root}"
        )

    def open_for_manual_use(
        self,
        service: SvnService,
        *,
        executable: Path | None = None,
    ) -> GenerationResult:
        """打开版本生成器并默认全选，后续操作和关闭由用户完成。"""
        if os.name != "nt":
            raise VersionGeneratorError("ConfigResVersion.exe 只能在 Windows 运行")
        executable = executable or self.locate(service.root)
        started = time.monotonic()

        try:
            from pywinauto import Application
            from pywinauto.timings import TimeoutError as PywinautoTimeout
        except ImportError as error:
            raise VersionGeneratorError("缺少 pywinauto，无法操作版本工具") from error

        selected_count = 0
        try:
            application = Application(backend="uia").start(
                str(executable), work_dir=str(executable.parent), timeout=20
            )
            window = application.window(title_re=".*生成配置文件版本.*")
            window.wait("exists enabled", timeout=20)
            window.restore()
            window.set_focus()
            for checkbox in window.descendants(control_type="CheckBox"):
                if checkbox.get_toggle_state() == 0:
                    try:
                        checkbox.toggle()
                    except Exception:
                        checkbox.click_input()
                selected_count += 1
        except PywinautoTimeout as error:
            raise VersionGeneratorError("等待版本生成器窗口超时") from error
        except Exception as error:
            raise VersionGeneratorError(f"打开版本生成器失败：{error}") from error

        return GenerationResult(
            executable=str(executable),
            selected_count=selected_count,
            changed_paths=[],
            elapsed_seconds=round(time.monotonic() - started, 2),
            mode="manual",
        )

    def generate(
        self,
        service: SvnService,
        *,
        timeout: int = 90,
        executable: Path | None = None,
    ) -> GenerationResult:
        if os.name != "nt":
            raise VersionGeneratorError("ConfigResVersion.exe 只能在 Windows 运行")
        executable = executable or self.locate(service.root)
        before = {item["path"]: item["item"] for item in service.status()}
        started = time.monotonic()

        try:
            from pywinauto import Application
            from pywinauto.timings import TimeoutError as PywinautoTimeout
        except ImportError as error:
            raise VersionGeneratorError("缺少 pywinauto，无法自动操作版本工具") from error

        application = None
        selected_count = 0
        mode = "minimized"
        try:
            application = Application(backend="uia").start(
                str(executable), work_dir=str(executable.parent), timeout=20
            )
            window = application.window(title_re=".*生成配置文件版本.*")
            window.wait("exists enabled", timeout=20)
            try:
                window.minimize()
            except Exception:
                mode = "visible"

            checkboxes = window.descendants(control_type="CheckBox")
            for checkbox in checkboxes:
                try:
                    if checkbox.get_toggle_state() == 0:
                        checkbox.toggle()
                    selected_count += 1
                except Exception:
                    mode = "visible"
                    window.restore()
                    if checkbox.get_toggle_state() == 0:
                        checkbox.click_input()
                    selected_count += 1

            button = window.child_window(
                title="生成版本文件", control_type="Button"
            )
            try:
                button.invoke()
            except Exception:
                mode = "visible"
                window.restore()
                button.click_input()

            self._dismiss_result_dialog(application, timeout)
            self._wait_for_change(service, before, timeout)
        except PywinautoTimeout as error:
            raise VersionGeneratorError("等待版本生成器窗口或结果超时") from error
        except VersionGeneratorError:
            raise
        except Exception as error:
            raise VersionGeneratorError(f"版本生成失败：{error}") from error
        finally:
            if application is not None:
                try:
                    application.kill()
                except Exception:
                    pass

        after = {item["path"]: item["item"] for item in service.status()}
        changed = sorted(set(after) - set(before) | {
            path for path in after if after.get(path) != before.get(path)
        })
        return GenerationResult(
            executable=str(executable),
            selected_count=selected_count,
            changed_paths=changed,
            elapsed_seconds=round(time.monotonic() - started, 2),
            mode=mode,
        )

    @staticmethod
    def _dismiss_result_dialog(application, timeout: int) -> None:
        deadline = time.monotonic() + min(timeout, 15)
        while time.monotonic() < deadline:
            for window in application.windows():
                try:
                    for title in ("确定", "OK", "关闭"):
                        button = window.child_window(
                            title=title, control_type="Button"
                        )
                        if button.exists(timeout=0.1):
                            button.invoke()
                            return
                except Exception:
                    continue
            time.sleep(0.25)

    @staticmethod
    def _wait_for_change(
        service: SvnService, before: dict[str, str], timeout: int
    ) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            after = {item["path"]: item["item"] for item in service.status()}
            if after != before:
                return
            time.sleep(0.5)
        raise VersionGeneratorError("版本工具执行后未检测到 SVN 文件变化")
