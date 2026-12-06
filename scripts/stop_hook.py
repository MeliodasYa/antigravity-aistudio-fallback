"""Antigravity Stop hook: captures conversation context & quota interruption snapshots."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from storage import PluginStore, now_iso, resolve_data_dir

QUOTA_KEYWORDS = (
    "quota",
    "429",
    "rate limit",
    "rate_limit",
    "resource_exhausted",
    "resource exhausted",
    "exhausted",
    "capacity",
    "insufficient",
    "limit reached",
    "too many requests",
    "额度",
    "配额",
    "限流",
)

_WRAPPER_RE = re.compile(
    r"</?(?:USER_REQUEST|ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|SYSTEM_MESSAGE)>",
    re.IGNORECASE,
)


def _clean_user_text(raw: str) -> str:
    text = raw or ""
    # Extract inner USER_REQUEST if present
    m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", text, flags=re.DOTALL)
    if m:
        text = m.group(1)
    else:
        text = re.sub(r"<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>", "", text, flags=re.DOTALL)
        text = re.sub(r"<USER_SETTINGS_CHANGE>.*?</USER_SETTINGS_CHANGE>", "", text, flags=re.DOTALL)
        text = _WRAPPER_RE.sub("", text)
    return text.strip()


def _extract_recent_turns(transcript_path: str, max_turns: int = 6) -> list[dict[str, str]]:
    if not transcript_path:
        return []
    path = Path(transcript_path)
    if not path.exists() or not path.is_file():
        return []

    turns: list[dict[str, str]] = []
    try:
        # Read tail lines safely (at most last 400 lines to keep hook fast)
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()[-400:]
    except OSError:
        return []

    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue

        step_type = str(obj.get("type") or "")
        content = obj.get("content")
        if step_type == "USER_INPUT" and isinstance(content, str):
            cleaned = _clean_user_text(content)
            if cleaned:
                turns.append({"role": "User", "text": cleaned[:700]})
        elif step_type == "PLANNER_RESPONSE":
            text_val = ""
            if isinstance(content, str):
                text_val = content
            elif isinstance(obj.get("response"), str):
                text_val = obj["response"]
            elif isinstance(obj.get("text"), str):
                text_val = obj["text"]
            text_val = text_val.strip()
            if text_val:
                turns.append({"role": "Assistant", "text": text_val[:700]})

    return turns[-max_turns:]


def build_snapshot_from_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Construct a structured handoff snapshot from a Stop hook or manual capture payload."""
    conv_id = str(payload.get("conversationId") or "unknown")
    workspaces = payload.get("workspacePaths") or []
    workspace_dir = str(workspaces[0]) if workspaces else str(payload.get("cwd") or "")
    transcript_path = str(payload.get("transcriptPath") or "")
    model_name = str(payload.get("modelName") or "")
    last_user_input = _clean_user_text(str(payload.get("lastUserInput") or ""))
    term_reason = str(payload.get("terminationReason") or "")
    error_text = str(payload.get("error") or "")

    lower_err = error_text.lower()
    is_quota_error = term_reason == "MAX_TOKEN_BUDGET_EXCEEDED" or (
        term_reason == "ERROR" and any(k in lower_err for k in QUOTA_KEYWORDS)
    )
    is_error = term_reason in ("ERROR", "MAX_TOKEN_BUDGET_EXCEEDED") or bool(error_text.strip())

    turns = _extract_recent_turns(transcript_path, max_turns=6)
    if not turns and last_user_input:
        turns = [{"role": "User", "text": last_user_input[:700]}]

    lines: list[str] = []
    if workspace_dir:
        lines.append(f"- 工作区: {workspace_dir}")
    if model_name:
        lines.append(f"- 原模型: {model_name}")
    if term_reason:
        lines.append(f"- 中断原因: {term_reason}")
    if error_text:
        lines.append(f"- 错误详情: {error_text[:300]}")
    if turns:
        lines.append("\n### 最近对话摘录")
        for t in turns:
            lines.append(f"**{t['role']}**: {t['text']}")

    summary_text = "\n".join(lines).strip()
    if len(summary_text) > 4000:
        summary_text = summary_text[:3980] + "\n... [truncated]"

    return {
        "conversation_id": conv_id,
        "workspace_dir": workspace_dir,
        "model_name": model_name,
        "termination_reason": term_reason,
        "error": error_text[:500],
        "is_quota_error": is_quota_error,
        "is_error": is_error,
        "last_user_input": last_user_input[:300],
        "summary_text": summary_text,
        "captured_at": now_iso(),
    }


def main() -> int:
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    try:
        raw = sys.stdin.read().strip()
        if raw:
            payload = json.loads(raw)
            if isinstance(payload, dict):
                snap = build_snapshot_from_payload(payload)
                if snap.get("summary_text") or snap.get("last_user_input") or snap.get("is_error"):
                    store = PluginStore(resolve_data_dir())
                    store.upsert_snapshot(snap)
    except Exception as exc:
        print(f"[aistudio-fallback stop_hook] non-fatal error: {exc}", file=sys.stderr)

    # Always output {} and exit 0 so Antigravity is never blocked.
    print("{}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
