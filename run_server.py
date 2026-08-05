from __future__ import annotations

import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn

from app.startup_progress import StartupProgress
from app.svn_bootstrap import SvnBootstrapError, ensure_svn


def runtime_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def bundled_root() -> Path:
    return Path(getattr(sys, "_MEIPASS", runtime_root())).resolve()


def configure_runtime() -> None:
    os.environ.setdefault("SVN_DATA_DIR", str(runtime_root() / "data"))


def port_is_available(host: str, port: int) -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind((host, port))
    except OSError:
        return False
    return True


def open_browser_when_ready(host: str, port: int, timeout: float = 20.0) -> None:
    browser_host = "127.0.0.1" if host in {"0.0.0.0", "::"} else host
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((browser_host, port), timeout=0.25):
                startup_token = int(time.time() * 1000)
                webbrowser.open(
                    f"http://{browser_host}:{port}/?startup={startup_token}"
                )
                return
        except OSError:
            time.sleep(0.2)


def fail_startup(message: str) -> None:
    print(f"\n无法启动：{message}")
    if getattr(sys, "frozen", False) and sys.stdin.isatty():
        try:
            input("按回车键关闭窗口…")
        except EOFError:
            pass
    raise SystemExit(1)


def main() -> None:
    configure_runtime()
    host = os.getenv("SVN_HOST", "127.0.0.1")
    port = int(os.getenv("SVN_PORT", "18765"))

    setup_progress = StartupProgress()
    try:
        ensure_svn(
            runtime_root(),
            setup_progress.update,
            bundled_directory=bundled_root(),
        )
    except SvnBootstrapError as error:
        setup_progress.show_error(str(error))
        setup_progress.close()
        fail_startup(str(error))
    setup_progress.close()
    if not port_is_available(host, port):
        fail_startup(f"端口 {port} 已被占用，请先关闭已运行的 SVN 工具。")

    from app.main import app

    if os.getenv("SVN_OPEN_BROWSER", "1").casefold() not in {"0", "false", "no"}:
        threading.Thread(
            target=open_browser_when_ready,
            args=(host, port),
            daemon=True,
        ).start()

    print(f"SVN 工具已启动：http://127.0.0.1:{port}")
    uvicorn.run(
        app,
        host=host,
        port=port,
        workers=1,
    )


if __name__ == "__main__":
    main()
