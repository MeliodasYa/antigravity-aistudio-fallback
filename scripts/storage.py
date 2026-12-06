"""Persistent local storage for AI Studio Fallback (DPAPI vault, snapshots, sessions, usage)."""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dpapi import decrypt_str, encrypt_str, mask_api_key

DEFAULT_MODEL = "gemini-4-hydrogen"
DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com"
MAX_SNAPSHOTS = 15


def now_iso() -> str:
    """Return current UTC ISO-8601 timestamp."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def resolve_data_dir(cli_arg: str | None = None) -> Path:
    """Resolve a consistent shared data directory for both mcp_server.py and stop_hook.py."""
    if cli_arg and cli_arg.strip() and "${" not in cli_arg:
        path = Path(cli_arg.strip())
    else:
        env_dir = os.environ.get("PLUGIN_DATA", "").strip()
        if env_dir and "${" not in env_dir:
            path = Path(env_dir)
        else:
            path = Path(__file__).resolve().parent.parent / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        raw = path.read_text(encoding="utf-8")
        if not raw.strip():
            return default
        return json.loads(raw)
    except Exception:
        return default


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    tmp_path.write_text(payload, encoding="utf-8")
    os.replace(tmp_path, path)


class PluginStore:
    """Manages encrypted credentials, usage stats, handoff snapshots, and chat sessions."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.vault_path = self.data_dir / "vault.json"
        self.snapshots_path = self.data_dir / "handoff_snapshots.json"
        self.sessions_dir = self.data_dir / "sessions"
        self.sessions_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Vault & Settings
    # ------------------------------------------------------------------
    def _load_vault(self) -> dict[str, Any]:
        data = _read_json(self.vault_path, {})
        if not isinstance(data, dict):
            data = {}
        data.setdefault("encrypted_api_key", "")
        data.setdefault("default_model", DEFAULT_MODEL)
        data.setdefault("base_url", DEFAULT_BASE_URL)
        data.setdefault("agent_mode_default", True)
        usage = data.setdefault("usage", {})
        if not isinstance(usage, dict):
            usage = {}
            data["usage"] = usage
        usage.setdefault("input_tokens", 0)
        usage.setdefault("output_tokens", 0)
        usage.setdefault("total_tokens", 0)
        usage.setdefault("requests", 0)
        return data

    def _save_vault(self, data: dict[str, Any]) -> None:
        _atomic_write_json(self.vault_path, data)

    def save_api_key(self, api_key: str) -> dict[str, Any]:
        """Encrypt and save the Google AI Studio API key using Windows DPAPI."""
        cleaned = (api_key or "").strip()
        if not cleaned:
            raise ValueError("API Key 不能为空")
        vault = self._load_vault()
        vault["encrypted_api_key"] = encrypt_str(cleaned)
        vault["updated_at"] = now_iso()
        self._save_vault(vault)
        return self.get_public_config()

    def clear_api_key(self) -> dict[str, Any]:
        """Remove the stored encrypted API key from the local vault."""
        vault = self._load_vault()
        vault["encrypted_api_key"] = ""
        vault["updated_at"] = now_iso()
        self._save_vault(vault)
        return self.get_public_config()

    def get_api_key_with_source(self) -> tuple[str, str]:
        """Return (plaintext_key, source) where source is 'vault', 'env', or 'none'."""
        vault = self._load_vault()
        blob = vault.get("encrypted_api_key", "")
        if blob:
            try:
                decrypted = decrypt_str(blob).strip()
                if decrypted:
                    return decrypted, "vault"
            except Exception:
                pass
        env_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if env_key:
            return env_key, "env"
        return "", "none"

    def get_api_key(self) -> str:
        """Return decrypted API key from vault or GEMINI_API_KEY environment variable."""
        key, _ = self.get_api_key_with_source()
        return key

    def update_settings(
        self,
        default_model: str | None = None,
        base_url: str | None = None,
        agent_mode_default: bool | None = None,
    ) -> dict[str, Any]:
        """Update non-sensitive configuration fields in vault.json."""
        vault = self._load_vault()
        if default_model is not None and default_model.strip():
            vault["default_model"] = default_model.strip()
        if base_url is not None:
            cleaned_url = base_url.strip().rstrip("/")
            vault["base_url"] = cleaned_url or DEFAULT_BASE_URL
        if agent_mode_default is not None:
            vault["agent_mode_default"] = bool(agent_mode_default)
        vault["updated_at"] = now_iso()
        self._save_vault(vault)
        return self.get_public_config()

    def get_public_config(self) -> dict[str, Any]:
        """Return non-sensitive config and masked key hint for UI/model responses."""
        vault = self._load_vault()
        key, source = self.get_api_key_with_source()
        return {
            "keyConfigured": bool(key),
            "keySource": source,
            "keyHint": mask_api_key(key) if key else "",
            "defaultModel": vault.get("default_model") or DEFAULT_MODEL,
            "baseUrl": vault.get("base_url") or DEFAULT_BASE_URL,
            "agentModeDefault": bool(vault.get("agent_mode_default", True)),
            "usage": dict(vault.get("usage") or {}),
            "dataDir": str(self.data_dir),
        }

    def record_usage(self, input_tokens: int, output_tokens: int, total_tokens: int) -> dict[str, Any]:
        """Accumulate request and token counts in vault.json."""
        vault = self._load_vault()
        usage = vault["usage"]
        usage["input_tokens"] = int(usage.get("input_tokens", 0)) + max(0, int(input_tokens or 0))
        usage["output_tokens"] = int(usage.get("output_tokens", 0)) + max(0, int(output_tokens or 0))
        inc_total = int(total_tokens or 0)
        if inc_total <= 0:
            inc_total = max(0, int(input_tokens or 0)) + max(0, int(output_tokens or 0))
        usage["total_tokens"] = int(usage.get("total_tokens", 0)) + inc_total
        usage["requests"] = int(usage.get("requests", 0)) + 1
        self._save_vault(vault)
        return dict(usage)

    # ------------------------------------------------------------------
    # Handoff Snapshots
    # ------------------------------------------------------------------
    def _load_snapshots_raw(self) -> list[dict[str, Any]]:
        data = _read_json(self.snapshots_path, [])
        return data if isinstance(data, list) else []

    def _save_snapshots_raw(self, items: list[dict[str, Any]]) -> None:
        _atomic_write_json(self.snapshots_path, items)

    def upsert_snapshot(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        """Insert or update a handoff snapshot, keeping rolling snapshots deduped per conversation."""
        items = self._load_snapshots_raw()
        snap = dict(snapshot)
        snap.setdefault("snapshot_id", f"snap_{uuid.uuid4().hex[:10]}")
        snap.setdefault("captured_at", now_iso())
        conv_id = str(snap.get("conversation_id") or "")
        is_quota = bool(snap.get("is_quota_error"))

        filtered: list[dict[str, Any]] = []
        for existing in items:
            if existing.get("snapshot_id") == snap["snapshot_id"]:
                continue
            # Keep distinct error/quota snapshots, but update rolling non-quota snapshot per conversation
            if (
                not is_quota
                and conv_id
                and existing.get("conversation_id") == conv_id
                and not existing.get("is_quota_error")
            ):
                continue
            filtered.append(existing)

        filtered.append(snap)
        filtered.sort(
            key=lambda s: (1 if s.get("is_quota_error") else 0, str(s.get("captured_at") or "")),
            reverse=True,
        )
        filtered = filtered[:MAX_SNAPSHOTS]
        self._save_snapshots_raw(filtered)
        return snap

    def list_snapshots(self) -> list[dict[str, Any]]:
        items = self._load_snapshots_raw()
        items.sort(
            key=lambda s: (1 if s.get("is_quota_error") else 0, str(s.get("captured_at") or "")),
            reverse=True,
        )
        return items

    def get_snapshot(self, snapshot_id: str) -> dict[str, Any] | None:
        for item in self._load_snapshots_raw():
            if item.get("snapshot_id") == snapshot_id:
                return item
        return None

    def delete_snapshot(self, snapshot_id: str) -> bool:
        items = self._load_snapshots_raw()
        new_items = [s for s in items if s.get("snapshot_id") != snapshot_id]
        if len(new_items) == len(items):
            return False
        self._save_snapshots_raw(new_items)
        return True

    # ------------------------------------------------------------------
    # Sessions
    # ------------------------------------------------------------------
    def _session_path(self, session_id: str) -> Path:
        safe_id = "".join(c for c in session_id if c.isalnum() or c in ("-", "_"))
        if not safe_id:
            raise ValueError("Invalid session_id")
        return self.sessions_dir / f"{safe_id}.json"

    def list_sessions(self) -> list[dict[str, Any]]:
        summaries: list[dict[str, Any]] = []
        for fp in self.sessions_dir.glob("*.json"):
            sess = _read_json(fp, None)
            if not isinstance(sess, dict) or not sess.get("session_id"):
                continue
            summaries.append(
                {
                    "session_id": sess["session_id"],
                    "title": sess.get("title") or "未命名会话",
                    "model": sess.get("model") or DEFAULT_MODEL,
                    "workspace_dir": sess.get("workspace_dir") or "",
                    "agent_mode": bool(sess.get("agent_mode", True)),
                    "updated_at": sess.get("updated_at") or sess.get("created_at") or "",
                    "created_at": sess.get("created_at") or "",
                    "message_count": len(sess.get("messages") or []),
                    "pending_count": len(sess.get("pending_approvals") or []),
                    "has_handoff": bool(sess.get("handoff_context")),
                    "usage": dict(sess.get("usage") or {}),
                }
            )
        summaries.sort(key=lambda s: str(s.get("updated_at") or ""), reverse=True)
        return summaries

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        path = self._session_path(session_id)
        data = _read_json(path, None)
        return data if isinstance(data, dict) else None

    def save_session(self, session: dict[str, Any]) -> dict[str, Any]:
        sess = dict(session)
        sess["updated_at"] = now_iso()
        _atomic_write_json(self._session_path(sess["session_id"]), sess)
        return sess

    def create_session(
        self,
        title: str | None = None,
        model: str | None = None,
        workspace_dir: str | None = None,
        agent_mode: bool | None = None,
        snapshot_id: str | None = None,
    ) -> dict[str, Any]:
        config = self.get_public_config()
        session_id = f"sess_{uuid.uuid4().hex[:10]}"
        handoff_context = ""
        resolved_workspace = (workspace_dir or "").strip()
        resolved_title = (title or "").strip()

        if snapshot_id:
            snap = self.get_snapshot(snapshot_id)
            if snap:
                handoff_context = str(snap.get("summary_text") or "")
                if not resolved_workspace and snap.get("workspace_dir"):
                    resolved_workspace = str(snap["workspace_dir"])
                if not resolved_title:
                    hint = str(snap.get("last_user_input") or "").strip().splitlines()[0][:24] if snap.get("last_user_input") else ""
                    resolved_title = f"续聊: {hint}" if hint else "Antigravity 接续会话"

        if not resolved_title:
            resolved_title = f"AI Studio 会话 {datetime.now().strftime('%H:%M')}"

        session: dict[str, Any] = {
            "session_id": session_id,
            "title": resolved_title,
            "model": (model or config["defaultModel"]).strip(),
            "workspace_dir": resolved_workspace,
            "agent_mode": config["agentModeDefault"] if agent_mode is None else bool(agent_mode),
            "created_at": now_iso(),
            "updated_at": now_iso(),
            "last_interaction_id": None,
            "handoff_snapshot_id": snapshot_id or "",
            "handoff_context": handoff_context,
            "messages": [],
            "pending_approvals": [],
            "partial_tool_results": [],
            "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "requests": 0},
        }
        return self.save_session(session)

    def delete_session(self, session_id: str) -> bool:
        path = self._session_path(session_id)
        if not path.exists():
            return False
        path.unlink()
        return True
