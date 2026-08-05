from __future__ import annotations

import hashlib
import os
import zipfile

import pytest

from app import svn_bootstrap


def test_ensure_svn_uses_bundled_copy_when_system_svn_is_missing(
    monkeypatch, tmp_path
) -> None:
    svn_path = tmp_path / "tools" / "sliksvn" / "bin" / "svn.exe"
    svn_path.parent.mkdir(parents=True)
    svn_path.write_bytes(b"portable svn")
    verified = []
    monkeypatch.setattr(svn_bootstrap.shutil, "which", lambda _: None)
    monkeypatch.setattr(
        svn_bootstrap, "_find_svn_on_environment_paths", lambda: None
    )
    monkeypatch.setattr(svn_bootstrap, "_find_installed_svn", lambda: None)
    monkeypatch.setattr(svn_bootstrap, "_verify_svn", verified.append)
    monkeypatch.setenv("PATH", "")
    monkeypatch.setenv(
        "SVN_EXECUTABLE", os.environ.get("SVN_EXECUTABLE", "svn")
    )

    result = svn_bootstrap.ensure_svn(tmp_path)

    assert result == svn_path.resolve()
    assert verified == [svn_path.resolve()]
    assert os.environ["PATH"].split(os.pathsep)[0] == str(svn_path.parent.resolve())
    assert os.environ["SVN_EXECUTABLE"] == str(svn_path.resolve())


def test_ensure_svn_prefers_system_copy_over_bundled_copy(
    monkeypatch, tmp_path
) -> None:
    bundled_root = tmp_path / "bundle"
    bundled_svn = bundled_root / "tools" / "sliksvn" / "bin" / "svn.exe"
    bundled_svn.parent.mkdir(parents=True)
    bundled_svn.write_bytes(b"bundled svn")
    system_svn = tmp_path / "system" / "svn.exe"
    system_svn.parent.mkdir()
    system_svn.write_bytes(b"system svn")
    monkeypatch.setattr(
        svn_bootstrap.shutil,
        "which",
        lambda _: str(bundled_svn),
    )
    monkeypatch.setattr(
        svn_bootstrap, "_find_installed_svn", lambda: system_svn
    )
    monkeypatch.setattr(svn_bootstrap, "_verify_svn", lambda _: None)
    monkeypatch.setenv("PATH", os.environ.get("PATH", ""))
    monkeypatch.setenv(
        "SVN_EXECUTABLE", os.environ.get("SVN_EXECUTABLE", "svn")
    )

    result = svn_bootstrap.ensure_svn(
        tmp_path / "writable",
        bundled_directory=bundled_root,
    )

    assert result == system_svn.resolve()
    assert os.environ["SVN_EXECUTABLE"] == str(system_svn)


def test_ensure_svn_prefers_bundled_tortoise_over_slik(
    monkeypatch, tmp_path
) -> None:
    bundle = tmp_path / "bundle" / "tools"
    tortoise_svn = bundle / "tortoisesvn-cli" / "svn.exe"
    slik_svn = bundle / "sliksvn-1.14.5" / "bin" / "svn.exe"
    tortoise_svn.parent.mkdir(parents=True)
    slik_svn.parent.mkdir(parents=True)
    tortoise_svn.write_bytes(b"tortoise svn")
    slik_svn.write_bytes(b"slik svn")
    monkeypatch.setattr(svn_bootstrap, "_find_installed_svn", lambda: None)
    monkeypatch.setattr(
        svn_bootstrap, "_find_svn_on_environment_paths", lambda: None
    )
    monkeypatch.setattr(svn_bootstrap.shutil, "which", lambda _: None)
    monkeypatch.setattr(svn_bootstrap, "_verify_svn", lambda _: None)
    monkeypatch.setenv("PATH", "")
    monkeypatch.setenv(
        "SVN_EXECUTABLE", os.environ.get("SVN_EXECUTABLE", "svn")
    )

    result = svn_bootstrap.ensure_svn(
        tmp_path / "writable",
        bundled_directory=tmp_path / "bundle",
    )

    assert result == tortoise_svn.resolve()


def test_ensure_svn_reads_windows_environment_paths(monkeypatch, tmp_path) -> None:
    svn_path = tmp_path / "TortoiseSVN" / "bin" / "svn.exe"
    svn_path.parent.mkdir(parents=True)
    svn_path.write_bytes(b"installed svn")
    verified = []
    monkeypatch.setattr(svn_bootstrap.shutil, "which", lambda _: None)
    monkeypatch.setattr(svn_bootstrap, "winreg", None)
    monkeypatch.setattr(svn_bootstrap, "_find_installed_svn", lambda: None)
    monkeypatch.setattr(svn_bootstrap, "_verify_svn", verified.append)
    monkeypatch.setenv("PATH", str(svn_path.parent))
    monkeypatch.setenv(
        "SVN_EXECUTABLE", os.environ.get("SVN_EXECUTABLE", "svn")
    )

    result = svn_bootstrap.ensure_svn(tmp_path)

    assert result == svn_path.resolve()
    assert verified == [svn_path.resolve()]


def test_ensure_svn_reports_download_progress(monkeypatch, tmp_path) -> None:
    svn_path = tmp_path / "downloaded" / "svn.exe"
    progress = []
    monkeypatch.setenv("PATH", os.environ.get("PATH", ""))
    monkeypatch.setenv(
        "SVN_EXECUTABLE", os.environ.get("SVN_EXECUTABLE", "svn")
    )

    def fake_download(_, callback):
        svn_path.parent.mkdir()
        svn_path.write_bytes(b"downloaded svn")
        callback("正在下载", 50)
        return svn_path

    monkeypatch.setattr(svn_bootstrap.shutil, "which", lambda _: None)
    monkeypatch.setattr(svn_bootstrap, "_find_svn_on_environment_paths", lambda: None)
    monkeypatch.setattr(svn_bootstrap, "_find_installed_svn", lambda: None)
    monkeypatch.setattr(svn_bootstrap, "download_portable_svn", fake_download)
    monkeypatch.setattr(svn_bootstrap, "_verify_svn", lambda _: None)

    svn_bootstrap.ensure_svn(tmp_path, lambda message, percent: progress.append((message, percent)))

    assert [percent for _, percent in progress] == [5, 50, 95, 100]


def test_download_portable_svn_checks_hash_and_extracts(monkeypatch, tmp_path) -> None:
    payload = tmp_path / "payload.zip"
    with zipfile.ZipFile(payload, "w") as package:
        package.writestr("SlikSvn/bin/svn.exe", b"portable svn")
    expected_hash = hashlib.sha256(payload.read_bytes()).hexdigest()

    def fake_download(destination, _) -> None:
        destination.write_bytes(payload.read_bytes())

    monkeypatch.setattr(svn_bootstrap, "_download_archive", fake_download)
    monkeypatch.setattr(svn_bootstrap, "SVN_ARCHIVE_SHA256", expected_hash)
    tools_directory = tmp_path / "tools"

    result = svn_bootstrap.download_portable_svn(tools_directory)

    assert result.is_file()
    assert result.name == "svn.exe"
    assert not list(tools_directory.glob("*.download"))


def test_download_portable_svn_rejects_bad_hash(monkeypatch, tmp_path) -> None:
    def fake_download(destination, _) -> None:
        destination.write_bytes(b"not the expected archive")

    monkeypatch.setattr(svn_bootstrap, "_download_archive", fake_download)

    with pytest.raises(svn_bootstrap.SvnBootstrapError, match="校验失败"):
        svn_bootstrap.download_portable_svn(tmp_path / "tools")
