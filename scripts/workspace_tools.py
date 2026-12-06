"""Local workspace tools with safe read-only execution and high-risk approval gating."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any

SAFE_TOOLS = {"list_dir", "read_file", "search_files"}
APPROVAL_TOOLS = {"write_file", "edit_file", "run_command"}

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build"}
MAX_READ_LINES = 300
MAX_TEXT_CHARS = 16000

WORKSPACE_TOOL_DECLARATIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "name": "list_dir",
        "description": "List files and subdirectories inside a workspace directory (read-only).",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Relative or absolute directory path (default '.').",
                }
            },
        },
    },
    {
        "type": "function",
        "name": "read_file",
        "description": "Read a slice of a text file with line numbers (read-only).",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File path to read."},
                "start_line": {"type": "integer", "description": "1-based start line (default 1)."},
                "end_line": {"type": "integer", "description": "1-based inclusive end line (default 200)."},
            },
            "required": ["path"],
        },
    },
    {
        "type": "function",
        "name": "search_files",
        "description": "Search for a text or regex pattern across files in a directory (read-only).",
        "parameters": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "Regex or plain substring to search for."},
                "path": {"type": "string", "description": "Directory or file path to search (default '.')."},
                "max_results": {"type": "integer", "description": "Maximum matches to return (default 50)."},
            },
            "required": ["pattern"],
        },
    },
    {
        "type": "function",
        "name": "write_file",
        "description": "Create or overwrite a file with new contents (requires user approval).",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Target file path."},
                "content": {"type": "string", "description": "Full content to write."},
            },
            "required": ["path", "content"],
        },
    },
    {
        "type": "function",
        "name": "edit_file",
        "description": "Replace an exact substring in an existing file (requires user approval).",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Target file path."},
                "old_text": {"type": "string", "description": "Exact existing text to replace."},
                "new_text": {"type": "string", "description": "Replacement text."},
            },
            "required": ["path", "old_text", "new_text"],
        },
    },
    {
        "type": "function",
        "name": "run_command",
        "description": "Execute a PowerShell command in the workspace (requires user approval).",
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "PowerShell command to execute."},
                "cwd": {"type": "string", "description": "Optional working directory (default workspace root)."},
                "timeout": {"type": "integer", "description": "Timeout in seconds (default 30, max 120)."},
            },
            "required": ["command"],
        },
    },
]


def _effective_workspace(workspace_dir: str | None) -> Path:
    raw = (workspace_dir or "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    return Path.cwd().resolve()


def resolve_target_path(workspace_dir: str | None, raw_path: str | None) -> tuple[Path, bool]:
    """Resolve a path relative to workspace_dir and report if it escapes the workspace."""
    base = _effective_workspace(workspace_dir)
    raw = (raw_path or ".").strip() or "."
    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        candidate = base / candidate
    resolved = candidate.resolve()
    try:
        resolved.relative_to(base)
        outside = False
    except ValueError:
        outside = True
    return resolved, outside


def _truncate(text: str, limit: int = MAX_TEXT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [truncated {len(text) - limit} chars]"


def build_approval_preview(name: str, arguments: dict[str, Any], workspace_dir: str | None) -> dict[str, Any]:
    """Construct a structured preview card payload for a high-risk tool call."""
    args = arguments or {}
    if name == "write_file":
        target, outside = resolve_target_path(workspace_dir, args.get("path"))
        content = str(args.get("content") or "")
        existed = target.exists()
        return {
            "name": name,
            "title": f"{'覆盖写入文件' if existed else '创建新文件'}: {target.name}",
            "target_path": str(target),
            "outside_workspace": outside,
            "summary": f"{'覆盖' if existed else '新建'} {target}（{len(content)} 字符，{content.count(chr(10)) + 1} 行）",
            "preview": _truncate(content, 2400),
            "arguments": args,
        }

    if name == "edit_file":
        target, outside = resolve_target_path(workspace_dir, args.get("path"))
        old_text = str(args.get("old_text") or "")
        new_text = str(args.get("new_text") or "")
        preview = f"--- 原文 ---\n{_truncate(old_text, 1000)}\n+++ 替换为 +++\n{_truncate(new_text, 1000)}"
        return {
            "name": name,
            "title": f"修改文件: {target.name}",
            "target_path": str(target),
            "outside_workspace": outside,
            "summary": f"编辑 {target}",
            "preview": preview,
            "arguments": args,
        }

    if name == "run_command":
        command = str(args.get("command") or "")
        cwd_raw = args.get("cwd")
        cwd_path, outside = resolve_target_path(workspace_dir, cwd_raw or ".")
        return {
            "name": name,
            "title": "执行 PowerShell 命令",
            "target_path": str(cwd_path),
            "outside_workspace": outside,
            "summary": f"工作目录: {cwd_path}",
            "preview": command,
            "arguments": args,
        }

    return {
        "name": name,
        "title": f"执行工具: {name}",
        "target_path": str(_effective_workspace(workspace_dir)),
        "outside_workspace": False,
        "summary": str(args),
        "preview": "",
        "arguments": args,
    }


def _exec_list_dir(args: dict[str, Any], workspace_dir: str | None) -> dict[str, Any]:
    target, outside = resolve_target_path(workspace_dir, args.get("path", "."))
    if not target.exists():
        raise FileNotFoundError(f"Directory not found: {target}")
    if not target.is_dir():
        raise NotADirectoryError(f"Not a directory: {target}")
    entries: list[dict[str, Any]] = []
    for child in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))[:200]:
        entry: dict[str, Any] = {
            "name": child.name,
            "type": "dir" if child.is_dir() else "file",
        }
        if child.is_file():
            try:
                entry["size"] = child.stat().st_size
            except OSError:
                pass
        entries.append(entry)
    return {"path": str(target), "outside_workspace": outside, "entries": entries}


def _exec_read_file(args: dict[str, Any], workspace_dir: str | None) -> dict[str, Any]:
    target, outside = resolve_target_path(workspace_dir, args["path"])
    if not target.exists():
        raise FileNotFoundError(f"File not found: {target}")
    if not target.is_file():
        raise IsADirectoryError(f"Not a file: {target}")
    start_line = max(1, int(args.get("start_line") or 1))
    req_end = int(args.get("end_line") or (start_line + 199))
    end_line = max(start_line, min(req_end, start_line + MAX_READ_LINES - 1))

    text = target.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    total_lines = len(lines)
    slice_lines = lines[start_line - 1 : end_line]
    numbered = "\n".join(f"{start_line + idx}: {line}" for idx, line in enumerate(slice_lines))
    return {
        "path": str(target),
        "outside_workspace": outside,
        "start_line": start_line,
        "end_line": min(end_line, total_lines),
        "total_lines": total_lines,
        "content": _truncate(numbered),
    }


def _exec_search_files(args: dict[str, Any], workspace_dir: str | None) -> dict[str, Any]:
    pattern = str(args["pattern"])
    target, outside = resolve_target_path(workspace_dir, args.get("path", "."))
    max_results = max(1, min(int(args.get("max_results") or 50), 100))
    if not target.exists():
        raise FileNotFoundError(f"Path not found: {target}")

    try:
        regex = re.compile(pattern)
    except re.error:
        regex = re.compile(re.escape(pattern))

    matches: list[dict[str, Any]] = []
    files_to_scan: list[Path] = []
    if target.is_file():
        files_to_scan = [target]
    else:
        for root, dirs, files in os.walk(target):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for fn in files:
                files_to_scan.append(Path(root) / fn)
                if len(files_to_scan) >= 2000:
                    break
            if len(files_to_scan) >= 2000:
                break

    for fp in files_to_scan:
        try:
            if fp.stat().st_size > 1_000_000:
                continue
            with fp.open("r", encoding="utf-8", errors="ignore") as fh:
                for lineno, line in enumerate(fh, start=1):
                    if regex.search(line):
                        matches.append(
                            {
                                "path": str(fp),
                                "line": lineno,
                                "text": line.rstrip("\r\n")[:240],
                            }
                        )
                        if len(matches) >= max_results:
                            return {
                                "path": str(target),
                                "outside_workspace": outside,
                                "truncated": True,
                                "matches": matches,
                            }
        except OSError:
            continue

    return {
        "path": str(target),
        "outside_workspace": outside,
        "truncated": False,
        "matches": matches,
    }


def _exec_write_file(args: dict[str, Any], workspace_dir: str | None) -> dict[str, Any]:
    target, outside = resolve_target_path(workspace_dir, args["path"])
    content = str(args.get("content") or "")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return {
        "ok": True,
        "path": str(target),
        "outside_workspace": outside,
        "bytes_written": len(content.encode("utf-8")),
    }


def _exec_edit_file(args: dict[str, Any], workspace_dir: str | None) -> dict[str, Any]:
    target, outside = resolve_target_path(workspace_dir, args["path"])
    if not target.exists() or not target.is_file():
        raise FileNotFoundError(f"File not found: {target}")
    old_text = str(args["old_text"])
    new_text = str(args["new_text"])
    original = target.read_text(encoding="utf-8")
    count = original.count(old_text)
    if count == 0:
        raise ValueError("old_text not found in target file")
    updated = original.replace(old_text, new_text, 1)
    target.write_text(updated, encoding="utf-8")
    return {
        "ok": True,
        "path": str(target),
        "outside_workspace": outside,
        "occurrences_found": count,
        "replaced": 1,
    }


def _exec_run_command(args: dict[str, Any], workspace_dir: str | None) -> dict[str, Any]:
    command = str(args["command"])
    cwd_path, outside = resolve_target_path(workspace_dir, args.get("cwd") or ".")
    if not cwd_path.exists() or not cwd_path.is_dir():
        cwd_path = _effective_workspace(workspace_dir)
    timeout = max(1, min(int(args.get("timeout") or 30), 120))
    ps_cmd = f"[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; {command}"
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
        cwd=str(cwd_path),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
    )
    return {
        "exit_code": proc.returncode,
        "cwd": str(cwd_path),
        "outside_workspace": outside,
        "stdout": _truncate(proc.stdout),
        "stderr": _truncate(proc.stderr),
    }


def execute_tool(name: str, arguments: dict[str, Any], workspace_dir: str | None) -> tuple[dict[str, Any], bool]:
    """Execute a workspace tool and return (result_dict, is_error)."""
    args = arguments or {}
    try:
        if name == "list_dir":
            return _exec_list_dir(args, workspace_dir), False
        if name == "read_file":
            return _exec_read_file(args, workspace_dir), False
        if name == "search_files":
            return _exec_search_files(args, workspace_dir), False
        if name == "write_file":
            return _exec_write_file(args, workspace_dir), False
        if name == "edit_file":
            return _exec_edit_file(args, workspace_dir), False
        if name == "run_command":
            res = _exec_run_command(args, workspace_dir)
            return res, res.get("exit_code", 0) != 0
        return {"error": f"Unknown tool: {name}"}, True
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}, True
