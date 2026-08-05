from __future__ import annotations

import socket
import sys

import pytest

import run_server


def test_configure_runtime_uses_executable_directory_when_frozen(
    monkeypatch, tmp_path
) -> None:
    executable = tmp_path / "svn-tool.exe"
    monkeypatch.setattr(run_server.sys, "frozen", True, raising=False)
    monkeypatch.setattr(run_server.sys, "executable", str(executable))
    monkeypatch.delenv("SVN_DATA_DIR", raising=False)

    run_server.configure_runtime()

    assert run_server.os.environ["SVN_DATA_DIR"] == str(tmp_path / "data")


def test_port_is_available_detects_an_existing_listener() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]

        assert run_server.port_is_available("127.0.0.1", port) is False


def test_main_reports_missing_svn_before_loading_application(
    monkeypatch, tmp_path
) -> None:
    def fail_svn_setup(_, __, *, bundled_directory) -> None:
        assert bundled_directory == run_server.bundled_root()
        raise run_server.SvnBootstrapError("自动下载 SVN 工具失败")

    monkeypatch.setenv("SVN_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(run_server.sys, "frozen", False, raising=False)
    monkeypatch.setattr(run_server, "ensure_svn", fail_svn_setup)

    with pytest.raises(SystemExit) as caught:
        run_server.main()

    assert caught.value.code == 1


def test_fail_startup_handles_closed_console_input(monkeypatch) -> None:
    def closed_input(_) -> None:
        raise EOFError

    monkeypatch.setattr(run_server.sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", closed_input)

    with pytest.raises(SystemExit) as caught:
        run_server.fail_startup("端口已占用")

    assert caught.value.code == 1
