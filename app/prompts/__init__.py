from __future__ import annotations

from importlib.resources import files
from pathlib import Path


def load_prompt(name: str, prompt_dir: Path | None = None) -> str:
    """Load a bundled prompt without depending on the process working directory."""
    if not name or "/" in name or "\\" in name:
        raise ValueError("invalid prompt name")
    if prompt_dir is not None:
        path = prompt_dir / f"{name}.txt"
        if path.is_file():
            return path.read_text(encoding="utf-8")
    return files(__package__).joinpath(f"{name}.txt").read_text(encoding="utf-8")


__all__ = ["load_prompt"]
