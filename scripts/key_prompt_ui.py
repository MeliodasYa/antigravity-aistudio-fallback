"""Masked local tkinter dialog for entering and testing the Google AI Studio API Key."""

from __future__ import annotations

import argparse
import sys
import tkinter as tk
from pathlib import Path
from tkinter import ttk

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from gemini_client import DEFAULT_BASE_URL, test_api_key
from storage import PluginStore, resolve_data_dir


def open_key_dialog(data_dir: Path) -> None:
    store = PluginStore(data_dir)
    cfg = store.get_public_config()

    root = tk.Tk()
    root.title("AI Studio Fallback - 安全配置 API Key")
    root.geometry("500x285")
    root.resizable(False, False)

    frame = ttk.Frame(root, padding=16)
    frame.pack(fill="both", expand=True)

    ttk.Label(
        frame,
        text="输入 Google AI Studio API Key（本地 Windows DPAPI 加密保存，绝不进入聊天记录）",
        wraplength=460,
    ).pack(anchor="w", pady=(0, 10))

    hint_text = (
        f"当前状态：已配置 ({cfg['keyHint']}，来源: {cfg['keySource']})"
        if cfg["keyConfigured"]
        else "当前状态：未配置 API Key"
    )
    status_var = tk.StringVar(value=hint_text)

    ttk.Label(frame, text="API Key:").pack(anchor="w")
    key_var = tk.StringVar()
    key_entry = ttk.Entry(frame, textvariable=key_var, show="*", width=58)
    key_entry.pack(fill="x", pady=(4, 10))
    key_entry.focus_set()

    ttk.Label(frame, text="Base URL:").pack(anchor="w")
    url_var = tk.StringVar(value=cfg.get("baseUrl") or DEFAULT_BASE_URL)
    url_entry = ttk.Entry(frame, textvariable=url_var, width=58)
    url_entry.pack(fill="x", pady=(4, 12))

    status_label = ttk.Label(frame, textvariable=status_var, wraplength=460, foreground="#1a73e8")
    status_label.pack(anchor="w", pady=(0, 12))

    def on_test() -> None:
        candidate = key_var.get().strip() or store.get_api_key()
        if not candidate:
            status_var.set("请先输入 API Key 再测试。")
            return
        status_var.set("正在连接 Google AI Studio 验证...")
        root.update_idletasks()
        res = test_api_key(candidate, base_url=url_var.get().strip() or DEFAULT_BASE_URL)
        if res["ok"]:
            status_var.set(f"连接成功！延迟 {res['latency_ms']} ms，可用模型数 {len(res['models'])}。")
        else:
            status_var.set(f"测试失败：{res['error']}")

    def on_save() -> None:
        raw_key = key_var.get().strip()
        raw_url = url_var.get().strip() or DEFAULT_BASE_URL
        store.update_settings(base_url=raw_url)
        if raw_key:
            updated = store.save_api_key(raw_key)
            status_var.set(f"已加密保存（{updated['keyHint']}）。可关闭窗口。")
            key_var.set("")
        else:
            status_var.set("已更新 Base URL 设置。")

    btn_row = ttk.Frame(frame)
    btn_row.pack(fill="x", pady=(4, 0))
    ttk.Button(btn_row, text="测试连接", command=on_test).pack(side="left")
    ttk.Button(btn_row, text="保存", command=on_save).pack(side="left", padx=8)
    ttk.Button(btn_row, text="关闭", command=root.destroy).pack(side="right")

    root.mainloop()


def main() -> int:
    parser = argparse.ArgumentParser(description="AI Studio API Key DPAPI input dialog")
    parser.add_argument("--data-dir", default=None)
    args = parser.parse_args()
    open_key_dialog(resolve_data_dir(args.data_dir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
