"""Discover Antigravity projects, scratch workspaces, and files for @mention support."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".mypy_cache", ".pytest_cache"}
MAX_SCAN_FILES = 1500
MAX_SCAN_DEPTH = 4
MAX_MENTION_CONTEXT_CHARS = 8000


def uri_to_local_path(raw_uri: str) -> str:
    """Convert a file:/// URI (e.g. file:///c%3A/Users/user/Projects/my%20project) to a local path."""
    text = (raw_uri or "").strip()
    if not text:
        return ""
    if not text.lower().startswith("file://"):
        return str(Path(text).expanduser())
    parsed = urlparse(text)
    path_part = unquote(parsed.path or "")
    # Windows drive letter form: /c:/Users/... -> c:/Users/...
    if re.match(r"^/[a-zA-Z]:", path_part):
        path_part = path_part[1:]
    elif parsed.netloc and path_part:
        path_part = f"//{parsed.netloc}{path_part}"
    return str(Path(path_part))


def _norm_path(path_str: str) -> str:
    try:
        return str(Path(path_str).expanduser().resolve()).lower()
    except OSError:
        return path_str.strip().lower()


def _extract_uris_from_project_json(data: dict[str, Any]) -> list[str]:
    uris: list[str] = []
    pr = data.get("projectResources")
    if not isinstance(pr, dict):
        return uris
    resources = pr.get("resources")
    if not isinstance(resources, list):
        return uris
    for item in resources:
        if not isinstance(item, dict):
            continue
        for key in ("gitFolder", "localFolder", "folder", "workspaceFolder"):
            sub = item.get(key)
            if isinstance(sub, dict) and sub.get("folderUri"):
                uris.append(str(sub["folderUri"]))
        if item.get("folderUri"):
            uris.append(str(item["folderUri"]))
    return uris


def discover_antigravity_projects(
    snapshots: list[dict[str, Any]] | None = None,
    *,
    projects_dir: Path | None = None,
    scratch_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Discover registered Antigravity projects, scratch workspaces, and recent snapshot dirs."""
    home = Path.home()
    cfg_projects = projects_dir or (home / ".gemini" / "config" / "projects")
    cfg_scratch = scratch_dir or (home / ".gemini" / "antigravity" / "scratch")

    seen: set[str] = set()
    registered: list[dict[str, Any]] = []
    scratch_items: list[dict[str, Any]] = []
    recent_items: list[dict[str, Any]] = []

    def add_entry(name: str, raw_path: str, source: str, project_id: str = "") -> None:
        cleaned = (raw_path or "").strip()
        if not cleaned:
            return
        try:
            p = Path(cleaned).expanduser().resolve()
        except OSError:
            return
        if not p.exists() or not p.is_dir():
            return
        norm = str(p).lower()
        if norm in seen:
            return
        seen.add(norm)
        entry = {
            "id": project_id or f"{source}:{p.name}",
            "name": (name or p.name).strip(),
            "path": str(p),
            "source": source,
        }
        if source == "project":
            registered.append(entry)
        elif source == "scratch":
            scratch_items.append(entry)
        else:
            recent_items.append(entry)

    # 1. Registered Antigravity projects (~/.gemini/config/projects/*.json)
    if cfg_projects.exists() and cfg_projects.is_dir():
        for fp in sorted(cfg_projects.glob("*.json")):
            try:
                data = json.loads(fp.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            proj_name = str(data.get("name") or "")
            proj_id = str(data.get("id") or fp.stem)
            for uri in _extract_uris_from_project_json(data):
                local_path = uri_to_local_path(uri)
                add_entry(proj_name, local_path, "project", project_id=proj_id)

    # 2. Antigravity scratch subdirectories (~/.gemini/antigravity/scratch/*)
    if cfg_scratch.exists() and cfg_scratch.is_dir():
        try:
            subdirs = [d for d in cfg_scratch.iterdir() if d.is_dir()]
        except OSError:
            subdirs = []
        for sub in sorted(subdirs, key=lambda d: d.name.lower()):
            add_entry(sub.name, str(sub), "scratch", project_id=f"scratch:{sub.name}")

    # 3. Recent workspace dirs from handoff snapshots
    for snap in snapshots or []:
        ws = str(snap.get("workspace_dir") or "").strip()
        if ws:
            add_entry(Path(ws).name or ws, ws, "recent")

    registered.sort(key=lambda x: x["name"].lower())
    scratch_items.sort(key=lambda x: x["name"].lower())
    return registered + scratch_items + recent_items


def list_project_files(workspace_dir: str, query: str = "", limit: int = 80) -> list[dict[str, str]]:
    """List relative file paths inside workspace_dir (up to depth 4) filtered by query."""
    ws_raw = (workspace_dir or "").strip()
    if not ws_raw:
        return []
    try:
        base = Path(ws_raw).expanduser().resolve()
    except OSError:
        return []
    if not base.exists() or not base.is_dir():
        return []

    q = (query or "").strip().lower()
    collected: list[dict[str, str]] = []
    scanned = 0

    for root, dirs, files in os.walk(base):
        rel_root = Path(root).relative_to(base)
        depth = 0 if str(rel_root) == "." else len(rel_root.parts)
        if depth >= MAX_SCAN_DEPTH:
            dirs[:] = []
        else:
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))

        for fn in sorted(files):
            scanned += 1
            if scanned > MAX_SCAN_FILES:
                break
            full = Path(root) / fn
            rel = str(full.relative_to(base)).replace("\\", "/")
            if q and q not in rel.lower():
                continue
            collected.append({"name": fn, "rel_path": rel, "path": str(full)})
            if len(collected) >= limit:
                return collected
        if scanned > MAX_SCAN_FILES:
            break

    return collected


def extract_inline_project_mentions(text: str, projects: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Match @project_name tokens typed inline in text using longest-match case-insensitive lookup."""
    if not text or "@" not in text or not projects:
        return []

    # Sort longest name first so "@my project" matches before "@my"
    sorted_projs = sorted(projects, key=lambda p: len(str(p.get("name") or "")), reverse=True)
    matched: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    lower_text = text.lower()

    for proj in sorted_projs:
        name = str(proj.get("name") or "").strip()
        if not name:
            continue
        needle = f"@{name.lower()}"
        idx = lower_text.find(needle)
        while idx != -1:
            before_ok = idx == 0 or text[idx - 1].isspace() or text[idx - 1] in ("(", "[", "{", "，", "：", ":")
            after_idx = idx + len(needle)
            after_ok = (
                after_idx >= len(text)
                or text[after_idx].isspace()
                or text[after_idx] in (",", ".", ";", ":", "!", "?", ")", "]", "}", "，", "。", "：", "、")
            )
            if before_ok and after_ok:
                norm = _norm_path(str(proj["path"]))
                if norm not in seen_paths:
                    seen_paths.add(norm)
                    matched.append(
                        {
                            "type": "project",
                            "name": name,
                            "path": str(proj["path"]),
                            "source": str(proj.get("source") or "project"),
                        }
                    )
                break
            idx = lower_text.find(needle, idx + 1)

    return matched


def _summarize_project_for_context(name: str, proj_path: str) -> str:
    p = Path(proj_path)
    if not p.exists() or not p.is_dir():
        return f"### 引用项目 @{name}\n- 路径: `{proj_path}`（目录不存在）"

    entries: list[str] = []
    try:
        children = sorted(p.iterdir(), key=lambda c: (not c.is_dir(), c.name.lower()))
        for child in children[:40]:
            if child.name in SKIP_DIRS:
                continue
            entries.append(f"{child.name}/" if child.is_dir() else child.name)
    except OSError:
        pass

    blocks = [
        f"### 引用项目 @{name}",
        f"- 绝对路径: `{p}`",
        f"- 顶层目录 ({len(entries)} 项): {', '.join(entries) if entries else '(空)'}",
    ]

    for doc_name in ("GEMINI.md", "README.md"):
        doc_path = p / doc_name
        if doc_path.exists() and doc_path.is_file():
            try:
                snippet = doc_path.read_text(encoding="utf-8", errors="replace").strip()[:1500]
                if snippet:
                    blocks.append(f"- `{doc_name}` 摘要:\n```markdown\n{snippet}\n```")
                break
            except OSError:
                pass
    return "\n".join(blocks)


def _summarize_file_for_context(name: str, file_path: str, workspace_dir: str | None) -> str:
    p = Path(file_path)
    if not p.is_absolute() and workspace_dir:
        p = Path(workspace_dir) / p
    try:
        p = p.resolve()
    except OSError:
        pass
    if not p.exists() or not p.is_file():
        return f"### 引用文件 @{name}\n- 路径: `{p}`（文件不存在）"

    try:
        raw = p.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return f"### 引用文件 @{name}\n- 路径: `{p}`（读取失败: {exc}）"

    lines = raw.splitlines()
    numbered_lines: list[str] = []
    char_count = 0
    for idx, line in enumerate(lines, start=1):
        formatted = f"{idx}: {line}"
        if char_count + len(formatted) + 1 > 4000:
            numbered_lines.append(f"... [truncated, total {len(lines)} lines]")
            break
        numbered_lines.append(formatted)
        char_count += len(formatted) + 1

    return f"### 引用文件 @{name}\n- 路径: `{p}`\n```\n" + "\n".join(numbered_lines) + "\n```"


def build_mention_context(mentions: list[dict[str, Any]], workspace_dir: str | None = None) -> str:
    """Build a bounded context block for attached @project and @file mentions."""
    if not mentions:
        return ""
    sections: list[str] = ["以下是用户在消息中通过 @ 引用的本地项目/文件上下文："]
    total_chars = len(sections[0])

    for item in mentions:
        mtype = str(item.get("type") or "file")
        name = str(item.get("name") or item.get("rel_path") or item.get("path") or "item")
        path = str(item.get("path") or item.get("rel_path") or "")
        if mtype == "project":
            sec = _summarize_project_for_context(name, path)
        else:
            sec = _summarize_file_for_context(name, path, workspace_dir)

        if total_chars + len(sec) + 2 > MAX_MENTION_CONTEXT_CHARS:
            remaining = MAX_MENTION_CONTEXT_CHARS - total_chars - 40
            if remaining > 120:
                sections.append(sec[:remaining] + "\n... [mention context truncated]")
            break
        sections.append(sec)
        total_chars += len(sec) + 2

    return "\n\n".join(sections)
