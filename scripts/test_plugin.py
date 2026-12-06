"""End-to-end unit & integration tests for the aistudio-fallback plugin."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
PLUGIN_ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from agent_engine import AgentEngine
from dpapi import decrypt_str, encrypt_str, mask_api_key
from project_discovery import (
    build_mention_context,
    discover_antigravity_projects,
    extract_inline_project_mentions,
    list_project_files,
    uri_to_local_path,
)
from storage import PluginStore, resolve_data_dir
from workspace_tools import execute_tool, resolve_target_path


class PluginTests(unittest.TestCase):
    def test_dpapi_and_mask(self) -> None:
        secret = "AIza_test_placeholder_7890"
        blob = encrypt_str(secret)
        self.assertNotEqual(blob, secret)
        self.assertEqual(decrypt_str(blob), secret)
        self.assertEqual(mask_api_key(secret), "AIza...7890")
        self.assertEqual(mask_api_key("short"), "*****")

    def test_resolve_data_dir_ignores_unexpanded_template(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = resolve_data_dir(tmp)
            self.assertEqual(p, Path(tmp))
        # Unexpanded ${PLUGIN_DATA} must fall back cleanly
        p2 = resolve_data_dir("${PLUGIN_DATA}")
        self.assertNotIn("${", str(p2))

    def test_storage_vault_snapshots_and_sessions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = PluginStore(Path(tmp))
            cfg = store.save_api_key("AIza_fake_placeholder_9876")
            self.assertTrue(cfg["keyConfigured"])
            self.assertEqual(cfg["keyHint"], "AIza...9876")
            self.assertEqual(store.get_api_key(), "AIza_fake_placeholder_9876")

            # Vault file must not contain plaintext key
            raw_vault = (Path(tmp) / "vault.json").read_text(encoding="utf-8")
            self.assertNotIn("AIza_fake_placeholder_9876", raw_vault)

            # Snapshots dedup rolling non-quota per conversation, keep quota errors prioritized
            store.upsert_snapshot(
                {
                    "conversation_id": "conv_1",
                    "last_user_input": "first normal",
                    "is_quota_error": False,
                    "summary_text": "s1",
                    "captured_at": "2026-12-03T10:00:00Z",
                }
            )
            store.upsert_snapshot(
                {
                    "conversation_id": "conv_1",
                    "last_user_input": "second normal",
                    "is_quota_error": False,
                    "summary_text": "s2",
                    "captured_at": "2026-12-03T10:01:00Z",
                }
            )
            store.upsert_snapshot(
                {
                    "conversation_id": "conv_1",
                    "last_user_input": "quota hit",
                    "is_quota_error": True,
                    "summary_text": "s_quota",
                    "captured_at": "2026-12-03T09:59:00Z",
                }
            )
            snaps = store.list_snapshots()
            self.assertEqual(len(snaps), 2)
            self.assertTrue(snaps[0]["is_quota_error"])
            self.assertEqual(snaps[1]["last_user_input"], "second normal")

            sess = store.create_session(snapshot_id=snaps[0]["snapshot_id"])
            self.assertIn("s_quota", sess["handoff_context"])
            self.assertEqual(len(store.list_sessions()), 1)

    def test_stop_hook_subprocess(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            transcript = Path(tmp) / "transcript.jsonl"
            transcript.write_text(
                "\n".join(
                    [
                        json.dumps(
                            {
                                "type": "USER_INPUT",
                                "content": "<USER_REQUEST>\n帮我重构 auth.py\n</USER_REQUEST>\n<ADDITIONAL_METADATA>\nignore\n</ADDITIONAL_METADATA>",
                            }
                        ),
                        json.dumps({"type": "PLANNER_RESPONSE", "content": "好的，我将先检查 auth.py。"}),
                    ]
                ),
                encoding="utf-8",
            )
            hook_input = json.dumps(
                {
                    "conversationId": "conv_abc",
                    "workspacePaths": [tmp],
                    "transcriptPath": str(transcript),
                    "modelName": "gemini-4-neon-high",
                    "lastUserInput": "帮我重构 auth.py",
                    "terminationReason": "ERROR",
                    "error": "429 RESOURCE_EXHAUSTED: Quota exceeded",
                    "cwd": tmp,
                }
            )
            env = dict(os.environ)
            env["PLUGIN_DATA"] = str(data_dir)
            proc = subprocess.run(
                [sys.executable, "-u", str(SCRIPTS_DIR / "stop_hook.py")],
                input=hook_input,
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=env,
                timeout=10,
            )
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(proc.stdout.strip(), "{}")
            snaps = PluginStore(data_dir).list_snapshots()
            self.assertEqual(len(snaps), 1)
            self.assertTrue(snaps[0]["is_quota_error"])
            self.assertIn("帮我重构 auth.py", snaps[0]["summary_text"])

    def test_workspace_tools_and_outside_check(self) -> None:
        with tempfile.TemporaryDirectory() as ws:
            (Path(ws) / "hello.txt").write_text("line1\nneedle here\nline3\n", encoding="utf-8")
            res_list, err = execute_tool("list_dir", {"path": "."}, ws)
            self.assertFalse(err)
            self.assertEqual([e["name"] for e in res_list["entries"]], ["hello.txt"])

            res_read, err = execute_tool("read_file", {"path": "hello.txt", "start_line": 2, "end_line": 2}, ws)
            self.assertFalse(err)
            self.assertIn("2: needle here", res_read["content"])

            res_search, err = execute_tool("search_files", {"pattern": "needle", "path": "."}, ws)
            self.assertFalse(err)
            self.assertEqual(len(res_search["matches"]), 1)

            res_write, err = execute_tool("write_file", {"path": "out.txt", "content": "abc"}, ws)
            self.assertFalse(err)
            self.assertEqual((Path(ws) / "out.txt").read_text(encoding="utf-8"), "abc")

            res_edit, err = execute_tool("edit_file", {"path": "out.txt", "old_text": "abc", "new_text": "xyz"}, ws)
            self.assertFalse(err)
            self.assertEqual((Path(ws) / "out.txt").read_text(encoding="utf-8"), "xyz")

            res_cmd, err = execute_tool("run_command", {"command": "Write-Output 'ok_ps'"}, ws)
            self.assertFalse(err)
            self.assertIn("ok_ps", res_cmd["stdout"])

            _, outside = resolve_target_path(ws, "C:\\Windows\\System32\\drivers\\etc\\hosts")
            self.assertTrue(outside)

    def test_agent_engine_safe_then_approval_and_deny(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "ws"
            ws.mkdir()
            (ws / "note.txt").write_text("original", encoding="utf-8")
            store = PluginStore(Path(tmp) / "data")
            store.save_api_key("AIzaSyFakeKey0001")

            calls_log: list[dict] = []

            def fake_client(**kwargs):
                calls_log.append(kwargs)
                step = len(calls_log)
                if step == 1:
                    return {
                        "id": "int_1",
                        "status": "requires_action",
                        "text": "",
                        "function_calls": [{"id": "fc_1", "name": "read_file", "arguments": {"path": "note.txt"}}],
                        "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
                    }
                if step == 2:
                    return {
                        "id": "int_2",
                        "status": "requires_action",
                        "text": "我需要写入一个新文件。",
                        "function_calls": [
                            {"id": "fc_2", "name": "write_file", "arguments": {"path": "new.txt", "content": "hello"}}
                        ],
                        "usage": {"input_tokens": 20, "output_tokens": 10, "total_tokens": 30},
                    }
                if step == 3:
                    return {
                        "id": "int_3",
                        "status": "completed",
                        "text": "已完成写入 new.txt。",
                        "function_calls": [],
                        "usage": {"input_tokens": 15, "output_tokens": 8, "total_tokens": 23},
                    }
                if step == 4:
                    return {
                        "id": "int_4",
                        "status": "requires_action",
                        "text": "",
                        "function_calls": [{"id": "fc_3", "name": "run_command", "arguments": {"command": "echo hi"}}],
                        "usage": {"input_tokens": 5, "output_tokens": 5, "total_tokens": 10},
                    }
                return {
                    "id": "int_5",
                    "status": "completed",
                    "text": "好的，已取消执行命令。",
                    "function_calls": [],
                    "usage": {"input_tokens": 5, "output_tokens": 5, "total_tokens": 10},
                }

            engine = AgentEngine(store, client_fn=fake_client)
            sess = store.create_session(workspace_dir=str(ws), agent_mode=True)
            paused = engine.send_user_message(sess["session_id"], "读取 note.txt 并创建 new.txt")

            # read_file ran automatically, paused on write_file
            self.assertEqual(len(paused["pending_approvals"]), 1)
            self.assertEqual(paused["pending_approvals"][0]["name"], "write_file")
            self.assertFalse((ws / "new.txt").exists())

            # Verify tools and system_instruction were passed on continuation turn too
            self.assertIsNotNone(calls_log[1].get("tools"))
            self.assertIsNotNone(calls_log[1].get("system_instruction"))
            self.assertEqual(calls_log[1]["previous_interaction_id"], "int_1")

            resumed = engine.resolve_approvals(
                sess["session_id"], [{"call_id": "fc_2", "approved": True}]
            )
            self.assertEqual(resumed["pending_approvals"], [])
            self.assertEqual((ws / "new.txt").read_text(encoding="utf-8"), "hello")
            self.assertEqual(resumed["messages"][-1]["content"], "已完成写入 new.txt。")
            self.assertEqual(resumed["usage"]["total_tokens"], 68)

            # Deny path
            paused2 = engine.send_user_message(sess["session_id"], "运行命令")
            self.assertEqual(len(paused2["pending_approvals"]), 1)
            resumed2 = engine.resolve_approvals(
                sess["session_id"], [{"call_id": "fc_3", "approved": False}]
            )
            self.assertEqual(resumed2["pending_approvals"], [])
            self.assertIn("已取消", resumed2["messages"][-1]["content"])

    def test_mcp_server_stdio_protocol(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            requests = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "resources/list"},
                {"jsonrpc": "2.0", "id": 4, "method": "resources/read", "params": {"uri": "ui://aistudio-fallback/app.html"}},
                {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "aistudio_open_workbench", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "app_get_state", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "aistudio_status", "arguments": {}}},
                {
                    "jsonrpc": "2.0",
                    "id": 8,
                    "method": "tools/call",
                    "params": {"name": "app_list_project_files", "arguments": {"workspace_dir": str(PLUGIN_ROOT), "query": "mcp_server"}},
                },
            ]
            stdin_data = "\n".join(json.dumps(r) for r in requests) + "\n"
            proc = subprocess.run(
                [sys.executable, "-u", str(SCRIPTS_DIR / "mcp_server.py"), "--data-dir", tmp],
                input=stdin_data,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            lines = [json.loads(line) for line in proc.stdout.strip().splitlines() if line.strip()]
            by_id = {msg["id"]: msg for msg in lines}

            self.assertIn("resources", by_id[1]["result"]["capabilities"])
            tools = by_id[2]["result"]["tools"]
            tool_names = {t["name"] for t in tools}
            self.assertIn("aistudio_open_workbench", tool_names)
            self.assertIn("app_get_state", tool_names)
            self.assertIn("app_list_project_files", tool_names)

            resources = by_id[3]["result"]["resources"]
            self.assertEqual(resources[0]["mimeType"], "text/html;profile=mcp-app")

            html = by_id[4]["result"]["contents"][0]["text"]
            self.assertIn("<div id=\"app\">", html)
            self.assertNotIn("https://", html.split("<script>")[0])

            workbench_sc = by_id[5]["result"]["structuredContent"]
            self.assertIn("activeSession", workbench_sc)
            state_sc = by_id[6]["result"]["structuredContent"]
            self.assertIn("config", state_sc)
            self.assertIn("projects", state_sc)
            self.assertTrue(len(state_sc["projects"]) >= 1)
            self.assertIn("snapshotCount", by_id[7]["result"]["structuredContent"])
            files_sc = by_id[8]["result"]["structuredContent"]
            self.assertTrue(any(f["rel_path"].endswith("mcp_server.py") for f in files_sc["files"]))

    def test_project_discovery_and_mentions(self) -> None:
        decoded = uri_to_local_path("file:///c%3A/Users/user/Projects/my%20project")
        self.assertEqual(decoded.lower(), r"c:\users\user\projects\my project")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj_cfg_dir = root / "projects_cfg"
            scratch_dir = root / "scratch"
            proj_cfg_dir.mkdir()
            scratch_dir.mkdir()

            proj_dir = root / "my project"
            proj_dir.mkdir()
            (proj_dir / "README.md").write_text("# My Project\nDemo service", encoding="utf-8")
            (proj_dir / "main.py").write_text("print('hi')\n", encoding="utf-8")

            app_scratch = scratch_dir / "demo-app"
            app_scratch.mkdir()
            (app_scratch / "app.py").write_text("x = 1\n", encoding="utf-8")

            proj_uri = proj_dir.resolve().as_uri()
            (proj_cfg_dir / "p1.json").write_text(
                json.dumps(
                    {
                        "id": "p1",
                        "name": "my project",
                        "projectResources": {"resources": [{"gitFolder": {"folderUri": proj_uri}}]},
                    }
                ),
                encoding="utf-8",
            )

            discovered = discover_antigravity_projects(
                projects_dir=proj_cfg_dir,
                scratch_dir=scratch_dir,
            )
            self.assertEqual([d["name"] for d in discovered], ["my project", "demo-app"])
            self.assertEqual(discovered[0]["source"], "project")
            self.assertEqual(discovered[1]["source"], "scratch")

            files = list_project_files(str(proj_dir), query="main")
            self.assertEqual(len(files), 1)
            self.assertEqual(files[0]["rel_path"], "main.py")

            inline = extract_inline_project_mentions("请帮我分析 @my project 的架构", discovered)
            self.assertEqual(len(inline), 1)
            self.assertEqual(inline[0]["name"], "my project")

            ctx = build_mention_context(
                [
                    {"type": "project", "name": "my project", "path": str(proj_dir)},
                    {"type": "file", "name": "main.py", "path": str(proj_dir / "main.py")},
                ],
                str(proj_dir),
            )
            self.assertIn("My Project", ctx)
            self.assertIn("1: print('hi')", ctx)

        # Real local Antigravity discovery should find existing scratch/project dirs
        real_projects = discover_antigravity_projects()
        self.assertTrue(len(real_projects) >= 1)

    def test_agent_engine_mentions_and_autobind(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "demo_proj"
            ws.mkdir()
            (ws / "README.md").write_text("Demo Project Docs", encoding="utf-8")
            (ws / "core.py").write_text("def run():\n    return 42\n", encoding="utf-8")

            store = PluginStore(root / "data")
            store.save_api_key("AIzaSyFakeKeyMentions")
            captured_inputs: list[str] = []

            def fake_client(**kwargs):
                captured_inputs.append(str(kwargs.get("input_payload")))
                return {
                    "id": "int_m1",
                    "status": "completed",
                    "text": "已查看引用项目和 core.py。",
                    "function_calls": [],
                    "usage": {"input_tokens": 12, "output_tokens": 6, "total_tokens": 18},
                }

            engine = AgentEngine(store, client_fn=fake_client)
            sess = store.create_session(workspace_dir="", agent_mode=True)
            updated = engine.send_user_message(
                sess["session_id"],
                "总结一下项目结构和 core.py",
                mentions=[
                    {"type": "project", "name": "demo_proj", "path": str(ws), "source": "scratch"},
                    {"type": "file", "name": "core.py", "path": str(ws / "core.py"), "rel_path": "core.py"},
                ],
            )
            self.assertEqual(Path(updated["workspace_dir"]).resolve(), ws.resolve())
            self.assertEqual(len(updated["messages"][0]["mentions"]), 2)
            self.assertIn("Demo Project Docs", captured_inputs[0])
            self.assertIn("def run():", captured_inputs[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
