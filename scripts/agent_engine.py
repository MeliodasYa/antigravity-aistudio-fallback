"""Multi-turn Gemini Interactions agent loop with local read-only auto-exec and high-risk approval gate."""

from __future__ import annotations

import json
from typing import Any, Callable

from gemini_client import create_interaction
from project_discovery import (
    build_mention_context,
    discover_antigravity_projects,
    extract_inline_project_mentions,
)
from storage import PluginStore, now_iso
from workspace_tools import (
    SAFE_TOOLS,
    WORKSPACE_TOOL_DECLARATIONS,
    build_approval_preview,
    execute_tool,
)

MAX_AGENT_STEPS = 8


def _build_system_instruction(session: dict[str, Any]) -> str:
    parts = [
        "你是运行在 Antigravity 本地备用工作台中的 AI Studio 工程助手，直接由用户的 Google AI Studio API 额度驱动。",
        "请用简体中文（技术标识符、代码和路径保留英文）给出准确、精炼、可直接落地的回答。",
    ]
    workspace_dir = str(session.get("workspace_dir") or "").strip()
    if workspace_dir:
        parts.append(f"当前本地工作区根目录：{workspace_dir}")
    if session.get("agent_mode"):
        parts.append(
            "你已启用工作区 Agent 工具：`list_dir`、`read_file`、`search_files`（只读自动执行），"
            "以及 `write_file`、`edit_file`、`run_command`（需用户在界面批准后执行）。"
            "涉及代码或文件修改时，请先用只读工具核实真实文件内容，再提出修改。"
        )
    handoff = str(session.get("handoff_context") or "").strip()
    if handoff:
        parts.append(
            "以下是从先前 Antigravity 对话中自动捕获的上下文快照，请在此基础上无缝继续：\n"
            f"{handoff}"
        )
    return "\n\n".join(parts)


def _summarize_tool_result(result: dict[str, Any]) -> str:
    raw = json.dumps(result, ensure_ascii=False)
    if len(raw) <= 600:
        return raw
    return raw[:600] + "..."


class AgentEngine:
    """Drives AI Studio chat turns and tool-approval pauses for a session."""

    def __init__(
        self,
        store: PluginStore,
        client_fn: Callable[..., dict[str, Any]] = create_interaction,
    ) -> None:
        self.store = store
        self.client_fn = client_fn

    def _accumulate_usage(self, session: dict[str, Any], usage: dict[str, Any]) -> None:
        in_tok = int(usage.get("input_tokens") or 0)
        out_tok = int(usage.get("output_tokens") or 0)
        tot_tok = int(usage.get("total_tokens") or 0)
        sess_usage = session.setdefault(
            "usage", {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "requests": 0}
        )
        sess_usage["input_tokens"] = int(sess_usage.get("input_tokens", 0)) + in_tok
        sess_usage["output_tokens"] = int(sess_usage.get("output_tokens", 0)) + out_tok
        sess_usage["total_tokens"] = int(sess_usage.get("total_tokens", 0)) + (tot_tok or (in_tok + out_tok))
        sess_usage["requests"] = int(sess_usage.get("requests", 0)) + 1
        self.store.record_usage(in_tok, out_tok, tot_tok)

    def _drive_loop(
        self,
        session: dict[str, Any],
        initial_input: Any,
        carried_trace: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        config = self.store.get_public_config()
        api_key = self.store.get_api_key()
        if not api_key:
            raise RuntimeError("尚未配置 Google AI Studio API Key，请先在设置中保存 Key。")

        base_url = config["baseUrl"]
        model = session.get("model") or config["defaultModel"]
        agent_mode = bool(session.get("agent_mode", True))
        workspace_dir = str(session.get("workspace_dir") or "").strip() or None
        tools = WORKSPACE_TOOL_DECLARATIONS if agent_mode else None
        system_instruction = _build_system_instruction(session)

        current_input = initial_input
        tool_trace: list[dict[str, Any]] = list(carried_trace or [])

        for step_num in range(MAX_AGENT_STEPS):
            res = self.client_fn(
                api_key=api_key,
                model=model,
                input_payload=current_input,
                previous_interaction_id=session.get("last_interaction_id"),
                system_instruction=system_instruction,
                tools=tools,
                base_url=base_url,
            )
            if res.get("id"):
                session["last_interaction_id"] = res["id"]
            self._accumulate_usage(session, res.get("usage") or {})

            text = str(res.get("text") or "").strip()
            calls = list(res.get("function_calls") or [])

            if not calls:
                session["messages"].append(
                    {
                        "role": "assistant",
                        "content": text or "（模型未返回文本内容）",
                        "created_at": now_iso(),
                        "tool_trace": tool_trace,
                        "usage": res.get("usage") or {},
                    }
                )
                return self.store.save_session(session)

            safe_calls = [c for c in calls if c.get("name") in SAFE_TOOLS]
            risky_calls = [c for c in calls if c.get("name") not in SAFE_TOOLS]

            batch_results: list[dict[str, Any]] = []
            for fc in safe_calls:
                result_obj, is_err = execute_tool(
                    fc["name"], fc.get("arguments") or {}, workspace_dir
                )
                tool_trace.append(
                    {
                        "call_id": fc["id"],
                        "name": fc["name"],
                        "arguments": fc.get("arguments") or {},
                        "approved": True,
                        "auto_executed": True,
                        "is_error": is_err,
                        "result_preview": _summarize_tool_result(result_obj),
                    }
                )
                batch_results.append(
                    {
                        "type": "function_result",
                        "name": fc["name"],
                        "call_id": fc["id"],
                        "result": result_obj,
                        "is_error": is_err,
                    }
                )

            if risky_calls:
                if text:
                    session["messages"].append(
                        {
                            "role": "assistant",
                            "content": text,
                            "created_at": now_iso(),
                            "tool_trace": tool_trace,
                            "usage": res.get("usage") or {},
                        }
                    )
                elif tool_trace:
                    session["messages"].append(
                        {
                            "role": "assistant",
                            "content": "已读取相关工作区信息，以下高危操作需要你的批准：",
                            "created_at": now_iso(),
                            "tool_trace": tool_trace,
                        }
                    )

                session["partial_tool_results"] = batch_results
                session["pending_approvals"] = [
                    {
                        "call_id": fc["id"],
                        **build_approval_preview(fc["name"], fc.get("arguments") or {}, workspace_dir),
                    }
                    for fc in risky_calls
                ]
                return self.store.save_session(session)

            # All calls in this batch were safe read-only tools.
            if step_num + 1 >= MAX_AGENT_STEPS:
                note = (
                    f"{text}\n\n" if text else ""
                ) + f"已连续自动执行 {MAX_AGENT_STEPS} 轮只读工具调用。为控制开销已暂停，发送“继续”即可接着执行。"
                session["messages"].append(
                    {
                        "role": "assistant",
                        "content": note,
                        "created_at": now_iso(),
                        "tool_trace": tool_trace,
                        "usage": res.get("usage") or {},
                    }
                )
                return self.store.save_session(session)

            current_input = batch_results

        return self.store.save_session(session)

    def send_user_message(
        self,
        session_id: str,
        text: str,
        *,
        model: str | None = None,
        workspace_dir: str | None = None,
        agent_mode: bool | None = None,
        mentions: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Send a user prompt in the given session and run the AI Studio turn."""
        session = self.store.get_session(session_id)
        if not session:
            raise KeyError(f"Session not found: {session_id}")
        if session.get("pending_approvals"):
            raise RuntimeError("当前会话还有待审批的高危操作，请先在页面中批准或拒绝后再发送新消息。")

        cleaned = (text or "").strip()
        if not cleaned:
            raise ValueError("消息内容不能为空。")

        if model and model.strip():
            session["model"] = model.strip()
        explicit_ws = workspace_dir.strip() if workspace_dir is not None else ""
        if workspace_dir is not None:
            session["workspace_dir"] = explicit_ws
        if agent_mode is not None:
            session["agent_mode"] = bool(agent_mode)

        # Combine explicit UI mentions with inline @project fallback detection
        known_projects = discover_antigravity_projects(self.store.list_snapshots())
        inline_mentions = extract_inline_project_mentions(cleaned, known_projects)
        resolved_mentions: list[dict[str, Any]] = []
        seen_keys: set[tuple[str, str]] = set()
        for item in [*(mentions or []), *inline_mentions]:
            if not isinstance(item, dict):
                continue
            mtype = str(item.get("type") or "file")
            mpath = str(item.get("path") or item.get("rel_path") or "").strip()
            mname = str(item.get("name") or item.get("rel_path") or mpath).strip()
            if not mpath and not mname:
                continue
            dedup_key = (mtype, mpath.lower())
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)
            compact: dict[str, Any] = {
                "type": mtype,
                "name": mname,
                "path": mpath,
            }
            if item.get("source"):
                compact["source"] = str(item["source"])
            if item.get("rel_path"):
                compact["rel_path"] = str(item["rel_path"])
            resolved_mentions.append(compact)

        # Auto-bind workspace_dir if a project was mentioned and workspace isn't set yet
        first_proj = next((m for m in resolved_mentions if m.get("type") == "project" and m.get("path")), None)
        if first_proj and (not session.get("workspace_dir") or not explicit_ws):
            if not session.get("workspace_dir"):
                session["workspace_dir"] = str(first_proj["path"])

        mention_context = build_mention_context(resolved_mentions, session.get("workspace_dir"))
        initial_input = (
            f"{mention_context}\n\n---\n用户请求：\n{cleaned}" if mention_context else cleaned
        )

        msg_entry: dict[str, Any] = {
            "role": "user",
            "content": cleaned,
            "created_at": now_iso(),
        }
        if resolved_mentions:
            msg_entry["mentions"] = resolved_mentions
        session.setdefault("messages", []).append(msg_entry)
        if len(session["messages"]) == 1 and session.get("title", "").startswith("AI Studio 会话"):
            session["title"] = cleaned.splitlines()[0][:28]

        self.store.save_session(session)
        try:
            return self._drive_loop(session, initial_input)
        except Exception as exc:
            session["messages"].append(
                {
                    "role": "error",
                    "content": str(exc),
                    "created_at": now_iso(),
                }
            )
            self.store.save_session(session)
            raise

    def resolve_approvals(self, session_id: str, decisions: list[dict[str, Any]]) -> dict[str, Any]:
        """Apply user approve/deny decisions for pending high-risk tool calls and resume."""
        session = self.store.get_session(session_id)
        if not session:
            raise KeyError(f"Session not found: {session_id}")
        pending = list(session.get("pending_approvals") or [])
        if not pending:
            return session

        decision_map = {str(d.get("call_id")): d for d in decisions if d.get("call_id")}
        workspace_dir = str(session.get("workspace_dir") or "").strip() or None

        combined_results: list[dict[str, Any]] = list(session.get("partial_tool_results") or [])
        trace_entries: list[dict[str, Any]] = []
        remaining: list[dict[str, Any]] = []

        for item in pending:
            cid = str(item.get("call_id"))
            if cid not in decision_map:
                remaining.append(item)
                continue
            dec = decision_map[cid]
            approved = bool(dec.get("approved"))
            note = str(dec.get("note") or "").strip()
            if approved:
                result_obj, is_err = execute_tool(
                    item["name"], item.get("arguments") or {}, workspace_dir
                )
            else:
                reason = note or "User rejected this high-risk operation in the AI Studio workbench."
                result_obj = {"denied": True, "reason": reason}
                is_err = True

            trace_entries.append(
                {
                    "call_id": cid,
                    "name": item["name"],
                    "arguments": item.get("arguments") or {},
                    "approved": approved,
                    "auto_executed": False,
                    "is_error": is_err,
                    "result_preview": _summarize_tool_result(result_obj),
                }
            )
            combined_results.append(
                {
                    "type": "function_result",
                    "name": item["name"],
                    "call_id": cid,
                    "result": result_obj,
                    "is_error": is_err,
                }
            )

        if remaining:
            # Save partial progress until all pending calls in this batch are decided
            session["partial_tool_results"] = combined_results
            session["pending_approvals"] = remaining
            if trace_entries:
                session["messages"].append(
                    {
                        "role": "assistant",
                        "content": "已处理部分工具审批，请继续处理剩余操作。",
                        "created_at": now_iso(),
                        "tool_trace": trace_entries,
                    }
                )
            return self.store.save_session(session)

        session["pending_approvals"] = []
        session["partial_tool_results"] = []
        self.store.save_session(session)

        try:
            return self._drive_loop(session, combined_results, carried_trace=trace_entries)
        except Exception as exc:
            session["messages"].append(
                {
                    "role": "error",
                    "content": str(exc),
                    "created_at": now_iso(),
                }
            )
            self.store.save_session(session)
            raise
