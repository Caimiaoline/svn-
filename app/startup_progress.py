from __future__ import annotations

import sys


class StartupProgress:
    def __init__(self) -> None:
        self.root = None
        self.message = None
        self.value = None
        self.gui_available = True

    def update(self, message: str, percent: int) -> None:
        if self.root is None and self.gui_available:
            self._create_window()
        if self.root is None:
            print(f"[{percent:3d}%] {message}")
            return
        try:
            self.message.set(message)
            self.value.set(percent)
            self.root.update_idletasks()
            self.root.update()
        except Exception:
            self.gui_available = False
            self.root = None
            print(f"[{percent:3d}%] {message}")

    def show_error(self, message: str) -> None:
        if self.root is None:
            return
        try:
            from tkinter import messagebox

            messagebox.showerror("SVN 环境配置失败", message, parent=self.root)
        except Exception:
            print(message, file=sys.stderr)

    def close(self) -> None:
        if self.root is not None:
            try:
                self.root.destroy()
            except Exception:
                pass
            self.root = None

    def _create_window(self) -> None:
        try:
            import tkinter as tk
            from tkinter import ttk

            root = tk.Tk()
            root.title("SVN 工具首次启动配置")
            root.geometry("460x150")
            root.resizable(False, False)
            root.attributes("-topmost", True)
            root.protocol("WM_DELETE_WINDOW", lambda: None)

            frame = ttk.Frame(root, padding=24)
            frame.pack(fill="both", expand=True)
            self.message = tk.StringVar(value="正在检测 SVN 环境…")
            self.value = tk.IntVar(value=0)
            ttk.Label(frame, textvariable=self.message).pack(anchor="w", pady=(0, 14))
            ttk.Progressbar(
                frame,
                variable=self.value,
                maximum=100,
                mode="determinate",
                length=410,
            ).pack(fill="x")
            ttk.Label(frame, text="首次配置完成后，后续启动无需再次下载。").pack(
                anchor="w", pady=(12, 0)
            )
            root.update_idletasks()
            x = (root.winfo_screenwidth() - root.winfo_width()) // 2
            y = (root.winfo_screenheight() - root.winfo_height()) // 2
            root.geometry(f"+{x}+{y}")
            self.root = root
        except Exception:
            self.gui_available = False
