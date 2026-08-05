from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path

try:
    import winreg
except ImportError:
    winreg = None

SVN_VERSION = "1.14.5"
SVN_ARCHIVE_NAME = f"Slik-Subversion-{SVN_VERSION}-x64.zip"
SVN_DOWNLOAD_URL = f"https://sliksvn.com/pub/{SVN_ARCHIVE_NAME}"
SVN_ARCHIVE_SHA256 = "77d4fe02999dda3bdc3a20e86243ae6ede99aaf072b4c12b0cdedb54d88e954a"
ProgressCallback = Callable[[str, int], None]


class SvnBootstrapError(RuntimeError):
    pass


def ensure_svn(
    runtime_directory: Path,
    progress: ProgressCallback | None = None,
    bundled_directory: Path | None = None,
) -> Path:
    bundled_tools = (bundled_directory or runtime_directory) / "tools"
    local = _find_installed_svn()
    if local is None:
        local = _find_svn_on_environment_paths()
    if local is None:
        discovered = shutil.which("svn")
        local = Path(discovered).resolve() if discovered else None
    if local is None:
        bundled_tortoise = bundled_tools / "tortoisesvn-cli" / "svn.exe"
        local = (
            bundled_tortoise.resolve()
            if bundled_tortoise.is_file()
            else _find_local_svn(bundled_tools)
        )
    if local is None:
        tools_directory = runtime_directory / "tools"
        print("未找到 SVN 命令行工具，正在自动下载并配置…")
        _report(progress, "正在准备下载 SVN 命令行工具…", 5)
        local = download_portable_svn(tools_directory, progress)

    _prepend_to_path(local.parent)
    os.environ["SVN_EXECUTABLE"] = str(local)
    _report(progress, "正在验证 SVN 命令行工具…", 95)
    _verify_svn(local)
    _report(progress, "SVN 环境配置完成", 100)
    print(f"SVN 命令行工具已就绪：{local}")
    return local


def download_portable_svn(
    tools_directory: Path, progress: ProgressCallback | None = None
) -> Path:
    tools_directory.mkdir(parents=True, exist_ok=True)
    archive = tools_directory / f"{SVN_ARCHIVE_NAME}.download"
    destination = tools_directory / f"sliksvn-{SVN_VERSION}"

    try:
        _download_archive(archive, progress)
        _report(progress, "正在校验下载文件…", 75)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        if digest.casefold() != SVN_ARCHIVE_SHA256.casefold():
            raise SvnBootstrapError("下载的 SVN 工具校验失败，请检查网络后重试。")

        if destination.exists():
            shutil.rmtree(destination)
        destination.mkdir(parents=True)
        _report(progress, "正在解压 SVN 工具…", 82)
        _safe_extract(archive, destination)

        svn_path = _find_local_svn(destination)
        if svn_path is None:
            installers = sorted(destination.rglob("*.msi"))
            if installers:
                _report(progress, "正在配置便携 SVN 环境…", 88)
                _extract_msi(installers[0], destination / "portable")
    except SvnBootstrapError:
        raise
    except Exception as error:
        raise SvnBootstrapError(f"自动下载 SVN 工具失败：{error}") from error
    finally:
        archive.unlink(missing_ok=True)

    svn_path = _find_local_svn(destination)
    if svn_path is None:
        raise SvnBootstrapError("下载完成，但压缩包中未找到 svn.exe。")
    return svn_path


def _download_archive(
    destination: Path, progress: ProgressCallback | None = None
) -> None:
    request = urllib.request.Request(
        SVN_DOWNLOAD_URL,
        headers={"User-Agent": "Mozilla/5.0 SVNTool/1.0"},
    )
    with (
        urllib.request.urlopen(request, timeout=60) as response,
        destination.open("wb") as output,
    ):
        total = int(response.headers.get("Content-Length", "0"))
        downloaded = 0
        while chunk := response.read(128 * 1024):
            output.write(chunk)
            downloaded += len(chunk)
            percent = 10 + int(downloaded / total * 60) if total else 40
            _report(progress, "正在下载 SVN 命令行工具…", min(percent, 70))


def _extract_msi(installer: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [
            "msiexec.exe",
            "/a",
            str(installer),
            "/qn",
            f"TARGETDIR={destination.resolve()}",
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if result.returncode not in {0, 1641, 3010}:
        detail = result.stderr.strip() or f"Windows Installer 错误 {result.returncode}"
        raise SvnBootstrapError(f"无法解压 SVN 工具：{detail}")


def _find_local_svn(root: Path) -> Path | None:
    if not root.exists():
        return None
    matches = sorted(root.rglob("svn.exe"))
    return matches[0].resolve() if matches else None


def _find_installed_svn() -> Path | None:
    roots = [
        os.getenv("ProgramW6432", ""),
        os.getenv("ProgramFiles", ""),
        os.getenv("ProgramFiles(x86)", ""),
        os.getenv("LocalAppData", ""),
    ]
    relative_paths = (
        Path("TortoiseSVN") / "bin" / "svn.exe",
        Path("SlikSvn") / "bin" / "svn.exe",
        Path("Subversion") / "bin" / "svn.exe",
        Path("VisualSVN Server") / "bin" / "svn.exe",
        Path("CollabNet Subversion Client") / "svn.exe",
        Path("Programs") / "SlikSvn" / "bin" / "svn.exe",
        Path("Programs") / "TortoiseSVN" / "bin" / "svn.exe",
    )
    for root in roots:
        if not root:
            continue
        for relative in relative_paths:
            candidate = Path(root) / relative
            if candidate.is_file():
                return candidate.resolve()
    registry = _find_svn_from_registry()
    if registry is not None:
        return registry
    return None


def _find_svn_on_environment_paths() -> Path | None:
    path_values = [os.environ.get("PATH", "")]
    if winreg is not None:
        locations = (
            (winreg.HKEY_CURRENT_USER, r"Environment", "Path"),
            (
                winreg.HKEY_LOCAL_MACHINE,
                r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
                "Path",
            ),
        )
        for hive, key_name, value_name in locations:
            try:
                with winreg.OpenKey(hive, key_name) as key:
                    value, _ = winreg.QueryValueEx(key, value_name)
                    path_values.append(str(value))
            except OSError:
                continue
    for path_value in path_values:
        expanded = os.path.expandvars(path_value)
        for entry in expanded.split(os.pathsep):
            candidate = Path(entry.strip().strip('"')) / "svn.exe"
            if candidate.is_file():
                return candidate.resolve()
    return None


def _find_svn_from_registry() -> Path | None:
    if winreg is None:
        return None
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for key_name in (r"SOFTWARE\TortoiseSVN", r"SOFTWARE\WOW6432Node\TortoiseSVN"):
            try:
                with winreg.OpenKey(hive, key_name) as key:
                    for value_name in ("Directory", "InstallDir"):
                        try:
                            value, _ = winreg.QueryValueEx(key, value_name)
                        except OSError:
                            continue
                        root = Path(os.path.expandvars(str(value)))
                        for candidate in (root / "bin" / "svn.exe", root / "svn.exe"):
                            if candidate.is_file():
                                return candidate.resolve()
            except OSError:
                continue
    return None


def _prepend_to_path(directory: Path) -> None:
    current = os.environ.get("PATH", "")
    entries = current.split(os.pathsep) if current else []
    normalized = {entry.casefold() for entry in entries}
    if str(directory).casefold() not in normalized:
        os.environ["PATH"] = os.pathsep.join((str(directory), current))


def _verify_svn(svn_path: Path) -> None:
    try:
        result = subprocess.run(
            [str(svn_path), "--version", "--quiet"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise SvnBootstrapError(f"无法运行自动配置的 svn.exe：{error}") from error
    if result.returncode != 0:
        detail = result.stderr.strip() or "未知错误"
        raise SvnBootstrapError(f"svn.exe 检测失败：{detail}")


def _safe_extract(archive: Path, destination: Path) -> None:
    destination_root = destination.resolve()
    with zipfile.ZipFile(archive) as package:
        for member in package.infolist():
            target = (destination / member.filename).resolve()
            if not target.is_relative_to(destination_root):
                raise SvnBootstrapError("SVN 工具压缩包包含不安全路径。")
        package.extractall(destination)


def _report(
    progress: ProgressCallback | None, message: str, percent: int
) -> None:
    if progress is not None:
        progress(message, max(0, min(percent, 100)))
