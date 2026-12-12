"""Pure-Python stdio MCP Server & MCP App host for aistudio-fallback."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
PLUGIN_ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from agent_engine import AgentEngine
from gemini_client import PRESET_MODELS, create_interaction, test_api_key
from project_discovery import discover_antigravity_projects, list_project_files
from stop_hook import build_snapshot_from_payload
from storage import PluginStore, resolve_data_dir

SERVER_INFO = {"name": "aistudio-fallback", "version": "1.0.0"}
SUPPORTED_VERSIONS = ["2025-06-18", "2025-03-26", "2024-11-05"]
APP_URI = "ui://aistudio-fallback/app.html"
UI_HTML_PATH = PLUGIN_ROOT / "ui" / "dist" / "app.html"

APP_RESOURCE = {
    "uri": APP_URI,
    "name": "AI Studio Fallback",
    "description": "当 Antigravity 额度耗尽时，在本地直接连接 Google AI Studio 的交互式工作台。",
    "mimeType": "text/html;profile=mcp-app",
    "_meta": {"ui": {"prefersBorder": False}},
}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "aistudio_open_workbench",
        "title": "AI Studio Fallback",
        "description": (
            "打开 AI Studio Fallback 交互式工作台（支持侧边辅助面板与全屏视图）。"
            "不消耗 Antigravity 额度，可直接配置 DPAPI 加密 Key、导入中断上下文快照并在本地工作区续聊。"
        ),
        "_meta": {
            "ui": {"resourceUri": APP_URI},
            "com.google.antigravity/ui": {
                "entrypoints": [
                    {"type": "aux_pane", "title": "AI Studio Fallback"},
                    {"type": "global", "title": "AI Studio Fallback"},
                ]
            },
        },
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace_dir": {"type": "string", "description": "可选工作区目录路径"},
                "session_id": {"type": "string", "description": "可选要打开的会话 ID"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "aistudio_status",
        "description": "查看 AI Studio API Key 配置状态（脱敏）、当前默认模型、累计用量和已捕获的上下文快照数量。",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "aistudio_prompt_api_key",
        "description": "在本机弹出带掩码的图形窗口，让用户安全输入并用 Windows DPAPI 加密保存 Google AI Studio API Key。",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "aistudio_ask",
        "description": "使用用户的 Google AI Studio API Key 发起单次模型请求（不创建工作区修改），适合将长文本或重度分析分流到 AI Studio 额度。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "要发送给 AI Studio 模型的提示词"},
                "model": {"type": "string", "description": "可选模型 ID，默认读取配置（如 gemini-4-hydrogen）"},
                "system_instruction": {"type": "string", "description": "可选系统指令"},
            },
            "required": ["prompt"],
            "additionalProperties": False,
        },
    },
    {
        "name": "aistudio_capture_handoff",
        "description": "手动保存一条对话接续快照到本地，方便在 AI Studio 备用台中一键导入续聊。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "summary": {"type": "string", "description": "当前任务背景、已完成进展与待继续目标的简明摘要"},
                "workspace_dir": {"type": "string", "description": "关联工作区目录（可选）"},
                "conversation_id": {"type": "string", "description": "关联对话 ID（可选）"},
                "is_quota_error": {"type": "boolean", "description": "是否因额度耗尽触发（可选）"},
            },
            "required": ["summary"],
            "additionalProperties": False,
        },
    },
    # ---------------- App-only tools (hidden from model) ----------------
    {
        "name": "app_get_state",
        "description": "Fetch full UI state (config, sessions, active session, snapshots).",
        "_meta": {"ui": {"visibility": ["app"]}},
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "app_save_config",
        "description": "Save API key (DPAPI encrypted) and/or settings from the UI.",
        "_meta": {"ui": {"visibility": ["app"]}},
        "inputSchema": {
            "type": "object",
            "properties": {
                "api_key": {"type": "string"},
                "clear_api_key": {"type": "boolean"},
                "default_model": {"type": "string"},
                "base_url": {"type": "string"},
                "agent_mode_default": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "app_test_connection",
        "description": "Test stored or provided API key against AI Studio /v1beta/models.",
        "_meta": {"ui": {"visibility": ["app"]}},
        "inputSchema": {
            "type": "object",
            "properties": {
                "api_key": {"type": "string"},
                "base_url": {"type": "string"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "app_create_session",
        "description": "Create a new AI Studio chat session (optionally importing a handoff snapshot).",
        "_meta": {"ui": {"visibility": ["app"]}},
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "model": {"type": "string"},
                "workspace_dir": {"type": "string"},
                "agent_mode": {"type": "boolean"},
                "snapshot_id": {"type": "string"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "app_delete_session",
        "description": "Delete a saved AI Studio chat session.",
        "_meta": {"ui": {"visibility": ["app"]}},
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string"},
            },
            "required": ["session_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "app_delete_snapshot",
        "description": "Delete or dismiss a handoff snapshot.",
        "_meta": {"ui": {"visibility": ["app"]}},
        "inputSchema": {
            "type": "object",
            "properties": {
                "snapshot_id": {"type": "string"},
            },
            "required": ["snapshot_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "app_send_message",
        "description": "Send a user prompt in a session and drive read-only tools until reply or approval pause.",
        "_meta": {"ui": {"visibility": ["app"]}},
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string"},
                "text": {"type": "string"},
                "model": {"type": "string"},
                "workspace_dir": {"type": "string"},
                "agent_mode": {"type": "boolean"},
                "mentions": {
                    "type": "array",
                    "items": {"type": "object"},
                },
            },
            "required": ["session_id", "text"],
            "additionalProperties": False,
        },
    },
    {
        "name": "app_list_project_files",
        "description": "List relative file paths in a workspace directory for @file autocomplete.",
        "_meta": {"ui": {"visibility": ["app"]}},
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace_dir": {"type": "string"},
                "query": {"type": "string"},
            },
            "required": ["workspace_dir"],
            "additionalProperties": False,
        },
    },
    {
        "name": "app_resolve_approvals",
        "description": "Approve or reject pending high-risk tool calls in a session and resume.",
        "_meta": {"ui": {"visibility": ["app"]}},
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string"},
                "decisions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "call_id": {"type": "string"},
                            "approved": {"type": "boolean"},
                            "note": {"type": "string"},
                        },
                        "required": ["call_id", "approved"],
                    },
                },
            },
            "required": ["session_id", "decisions"],
            "additionalProperties": False,
        },
    },
    {
        "name": "app_open_key_dialog",
        "description": "Launch the local masked tkinter API key dialog.",
        "_meta": {"ui": {"visibility": ["app"]}},
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
]


def _reply(msg_id: Any, result: dict[str, Any]) -> None:
    payload = {"jsonrpc": "2.0", "id": msg_id, "result": result}
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _reply_error(msg_id: Any, code: int, message: str) -> None:
    payload = {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _tool_result(text: str, structured: dict[str, Any] | None = None, is_error: bool = False) -> dict[str, Any]:
    res: dict[str, Any] = {
        "content": [{"type": "text", "text": text}],
        "isError": is_error,
    }
    if structured is not None:
        res["structuredContent"] = structured
    return res


def _build_full_state(
    store: PluginStore,
    session_id: str | None = None,
    workspace_dir: str | None = None,
) -> dict[str, Any]:
    config = store.get_public_config()
    sessions = store.list_sessions()
    snapshots = store.list_snapshots()

    active_session: dict[str, Any] | None = None
    if session_id:
        active_session = store.get_session(session_id)
    if active_session is None and sessions:
        active_session = store.get_session(sessions[0]["session_id"])
    if active_session is None:
        active_session = store.create_session(
            title="AI Studio 备用会话",
            workspace_dir=workspace_dir or "",
        )
        sessions = store.list_sessions()

    return {
        "config": config,
        "presetModels": PRESET_MODELS,
        "sessions": sessions,
        "activeSession": active_session,
        "snapshots": snapshots,
        "projects": discover_antigravity_projects(snapshots),
    }


def _launch_key_dialog(data_dir: Path) -> None:
    script = SCRIPTS_DIR / "key_prompt_ui.py"
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen(
        [sys.executable, "-u", str(script), "--data-dir", str(data_dir)],
        creationflags=creationflags,
    )


class McpServerApp:
    """Handles JSON-RPC tool and resource calls for aistudio-fallback."""

    def __init__(self, data_dir: Path | None = None, client_fn=create_interaction) -> None:
        self.data_dir = data_dir or resolve_data_dir()
        self.store = PluginStore(self.data_dir)
        self.engine = AgentEngine(self.store, client_fn=client_fn)

    def handle_tool_call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "aistudio_open_workbench":
            state = _build_full_state(
                self.store,
                session_id=args.get("session_id"),
                workspace_dir=args.get("workspace_dir"),
            )
            cfg = state["config"]
            key_desc = f"已配置 ({cfg['keyHint']})" if cfg["keyConfigured"] else "未配置（请在面板右上角设置中填写）"
            snap_count = len(state["snapshots"])
            summary = (
                f"已就绪 AI Studio 备用工作台。API Key: {key_desc} | "
                f"默认模型: {cfg['defaultModel']} | 已捕获上下文快照: {snap_count} 条。"
            )
            return _tool_result(summary, structured=state)

        if name == "aistudio_status":
            cfg = self.store.get_public_config()
            snaps = self.store.list_snapshots()
            sessions = self.store.list_sessions()
            data = {
                "config": cfg,
                "snapshotCount": len(snaps),
                "sessionCount": len(sessions),
                "latestSnapshot": snaps[0] if snaps else None,
            }
            summary = json.dumps(data, ensure_ascii=False, indent=2)
            return _tool_result(summary, structured=data)

        if name == "aistudio_prompt_api_key":
            _launch_key_dialog(self.data_dir)
            return _tool_result(
                "已在本机弹出安全加密弹窗，请在弹窗中输入并保存 Google AI Studio API Key（采用 Windows DPAPI 加密，明文不经过对话）。"
            )

        if name == "aistudio_ask":
            api_key = self.store.get_api_key()
            if not api_key:
                return _tool_result(
                    "尚未配置 Google AI Studio API Key。请调用 `aistudio_prompt_api_key` 或打开 `AI Studio 备用台` 在设置中保存 Key。",
                    is_error=True,
                )
            cfg = self.store.get_public_config()
            model = (args.get("model") or cfg["defaultModel"]).strip()
            res = create_interaction(
                api_key=api_key,
                model=model,
                input_payload=str(args["prompt"]),
                system_instruction=args.get("system_instruction"),
                base_url=cfg["baseUrl"],
            )
            usage = res.get("usage") or {}
            self.store.record_usage(
                usage.get("input_tokens", 0),
                usage.get("output_tokens", 0),
                usage.get("total_tokens", 0),
            )
            text = res.get("text") or "（模型未返回文本）"
            footer = f"\n\n---\n*[AI Studio `{model}` | tokens: {usage.get('total_tokens', 0)}]*"
            return _tool_result(text + footer, structured={"model": model, "text": text, "usage": usage})

        if name == "aistudio_capture_handoff":
            snap = build_snapshot_from_payload(
                {
                    "conversationId": args.get("conversation_id") or "manual",
                    "workspacePaths": [args["workspace_dir"]] if args.get("workspace_dir") else [],
                    "lastUserInput": str(args["summary"])[:200],
                    "terminationReason": "ERROR" if args.get("is_quota_error") else "MANUAL",
                    "error": "Manual quota handoff" if args.get("is_quota_error") else "",
                }
            )
            snap["summary_text"] = str(args["summary"]).strip()[:4000]
            saved = self.store.upsert_snapshot(snap)
            return _tool_result(
                f"已保存接续快照 `{saved['snapshot_id']}`，打开「AI Studio 备用台」即可一键导入续聊。",
                structured={"snapshot": saved},
            )

        # ---- App-only tools ----
        if name == "app_get_state":
            state = _build_full_state(self.store, session_id=args.get("session_id"))
            return _tool_result("ok", structured=state)

        if name == "app_save_config":
            if args.get("clear_api_key"):
                self.store.clear_api_key()
            elif args.get("api_key"):
                self.store.save_api_key(str(args["api_key"]))
            self.store.update_settings(
                default_model=args.get("default_model"),
                base_url=args.get("base_url"),
                agent_mode_default=args.get("agent_mode_default"),
            )
            state = _build_full_state(self.store)
            return _tool_result("配置已更新", structured=state)

        if name == "app_test_connection":
            cfg = self.store.get_public_config()
            candidate = str(args.get("api_key") or "").strip() or self.store.get_api_key()
            base_url = str(args.get("base_url") or cfg["baseUrl"]).strip() or cfg["baseUrl"]
            result = test_api_key(candidate, base_url=base_url)
            return _tool_result(
                "连接成功" if result["ok"] else result["error"],
                structured=result,
                is_error=not result["ok"],
            )

        if name == "app_create_session":
            sess = self.store.create_session(
                title=args.get("title"),
                model=args.get("model"),
                workspace_dir=args.get("workspace_dir"),
                agent_mode=args.get("agent_mode"),
                snapshot_id=args.get("snapshot_id"),
            )
            state = _build_full_state(self.store, session_id=sess["session_id"])
            return _tool_result("已创建会话", structured=state)

        if name == "app_delete_session":
            self.store.delete_session(str(args["session_id"]))
            state = _build_full_state(self.store)
            return _tool_result("已删除会话", structured=state)

        if name == "app_delete_snapshot":
            self.store.delete_snapshot(str(args["snapshot_id"]))
            state = _build_full_state(self.store)
            return _tool_result("已删除快照", structured=state)

        if name == "app_send_message":
            sess = self.engine.send_user_message(
                session_id=str(args["session_id"]),
                text=str(args["text"]),
                model=args.get("model"),
                workspace_dir=args.get("workspace_dir"),
                agent_mode=args.get("agent_mode"),
                mentions=args.get("mentions"),
            )
            state = _build_full_state(self.store, session_id=sess["session_id"])
            return _tool_result("ok", structured=state)

        if name == "app_list_project_files":
            ws = str(args.get("workspace_dir") or "")
            q = str(args.get("query") or "")
            files = list_project_files(ws, query=q, limit=80)
            return _tool_result(
                f"Found {len(files)} files",
                structured={"workspace_dir": ws, "files": files},
            )

        if name == "app_resolve_approvals":
            sess = self.engine.resolve_approvals(
                session_id=str(args["session_id"]),
                decisions=list(args.get("decisions") or []),
            )
            state = _build_full_state(self.store, session_id=sess["session_id"])
            return _tool_result("ok", structured=state)

        if name == "app_open_key_dialog":
            _launch_key_dialog(self.data_dir)
            return _tool_result("已弹出本地加密录入窗口", structured={"launched": True})

        raise KeyError(f"Unknown tool: {name}")

    def handle_message(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        """Process a single JSON-RPC request/notification and return response dict (or None)."""
        msg_id = msg.get("id")
        method = msg.get("method", "")
        params = msg.get("params") or {}
        is_notification = msg_id is None

        if method == "initialize":
            asked = params.get("protocolVersion")
            negotiated = asked if asked in SUPPORTED_VERSIONS else SUPPORTED_VERSIONS[0]
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": negotiated,
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "resources": {"listChanged": False},
                    },
                    "serverInfo": SERVER_INFO,
                    "instructions": (
                        "Google AI Studio 备用工作台服务（Windows DPAPI 加密）。"
                        "绝不在聊天中索要明文 API Key；配置 Key 请调用 aistudio_prompt_api_key 或打开 aistudio_open_workbench。"
                    ),
                },
            }

        if method in ("notifications/initialized", "notifications/cancelled"):
            return None

        if method == "ping":
            return None if is_notification else {"jsonrpc": "2.0", "id": msg_id, "result": {}}

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}

        if method == "resources/list":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"resources": [APP_RESOURCE]}}

        if method == "resources/read":
            uri = str(params.get("uri") or "")
            if uri != APP_URI:
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "error": {"code": -32602, "message": f"Unknown resource URI: {uri}"},
                }
            if not UI_HTML_PATH.exists():
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "error": {"code": -32603, "message": f"UI bundle missing: {UI_HTML_PATH}"},
                }
            html = UI_HTML_PATH.read_text(encoding="utf-8")
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "contents": [
                        {
                            "uri": APP_URI,
                            "mimeType": "text/html;profile=mcp-app",
                            "text": html,
                        }
                    ]
                },
            }

        if method == "prompts/list":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"prompts": []}}

        if method == "tools/call":
            tool_name = str(params.get("name") or "")
            tool_args = params.get("arguments") or {}
            try:
                res = self.handle_tool_call(tool_name, tool_args)
                return {"jsonrpc": "2.0", "id": msg_id, "result": res}
            except Exception as exc:
                state = None
                if tool_name.startswith("app_"):
                    try:
                        state = _build_full_state(self.store, session_id=tool_args.get("session_id"))
                    except Exception:
                        state = None
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": _tool_result(f"执行失败: {exc}", structured=state, is_error=True),
                }

        if not is_notification:
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description="AI Studio Fallback MCP Server")
    parser.add_argument("--data-dir", default=None)
    args, _ = parser.parse_known_args()

    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    app = McpServerApp(data_dir=resolve_data_dir(args.data_dir))

    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError as exc:
            print(f"[aistudio-fallback] invalid JSON: {exc}", file=sys.stderr)
            _reply_error(None, -32700, "Parse error")
            continue
        try:
            resp = app.handle_message(msg)
            if resp is not None:
                sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()
        except Exception as exc:
            print(f"[aistudio-fallback] unhandled error: {exc}", file=sys.stderr)
            if msg.get("id") is not None:
                _reply_error(msg.get("id"), -32603, str(exc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
