from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.svn_bootstrap import SVN_VERSION, download_portable_svn  # noqa: E402


def prepare_tortoise_cli(vendor_root: Path) -> Path:
    candidates = [
        Path(root) / "TortoiseSVN"
        for root in (
            os.getenv("ProgramW6432", ""),
            os.getenv("ProgramFiles", ""),
            os.getenv("ProgramFiles(x86)", ""),
        )
        if root
    ]
    installation = next(
        (
            candidate
            for candidate in candidates
            if (candidate / "bin" / "svn.exe").is_file()
        ),
        None,
    )
    if installation is None:
        raise RuntimeError(
            "TortoiseSVN command-line tools are required to build this package."
        )

    source_bin = installation / "bin"
    destination = vendor_root / "tortoisesvn-cli"
    destination.mkdir(parents=True, exist_ok=True)
    for source in [source_bin / "svn.exe", *source_bin.glob("*.dll")]:
        shutil.copy2(source, destination / source.name)
    for source in installation.glob("*License*"):
        shutil.copy2(source, destination / source.name)

    executable = destination / "svn.exe"
    result = subprocess.run(
        [str(executable), "--version", "--quiet"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"Bundled TortoiseSVN CLI verification failed: {result.stderr}"
        )
    return executable


def main() -> None:
    vendor_root = ROOT / "vendor"
    tortoise_svn = prepare_tortoise_cli(vendor_root)
    expected = vendor_root / f"sliksvn-{SVN_VERSION}"
    matches = sorted(expected.rglob("svn.exe")) if expected.exists() else []
    svn_path = matches[0] if matches else download_portable_svn(vendor_root)
    print(f"Bundled TortoiseSVN ready: {tortoise_svn}")
    print(f"Bundled SVN ready: {svn_path}")


if __name__ == "__main__":
    main()
