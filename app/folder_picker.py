from __future__ import annotations


def choose_workspace_directory() -> str:
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            return filedialog.askdirectory(
                parent=root,
                title="选择 SVN 工作副本根目录",
                mustexist=True,
            )
        finally:
            root.destroy()
    except Exception as error:
        raise RuntimeError(f"无法打开目录选择窗口：{error}") from error
