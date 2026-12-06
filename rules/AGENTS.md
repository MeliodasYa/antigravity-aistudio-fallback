# AI Studio Fallback 安全与额度接续规则

1. **严禁索要或打印明文 API Key**：绝不让用户在聊天框中输入明文 Google AI Studio API Key（`GEMINI_API_KEY`）；需要配置或更换 Key 时，必须引导用户调用 `aistudio_prompt_api_key`（弹出本机掩码弹窗）或在 `aistudio_open_workbench` 的设置抽屉中输入。对话中仅允许引用脱敏提示（如 `AIza...7xQ9`）和状态信息。
2. **额度分流与备用工作台**：当用户希望节省 Antigravity 额度、遇到额度告急/429，或请求通过 AI Studio 额度执行任务时，优先使用 `aistudio_open_workbench`、`aistudio_ask` 或 `aistudio_capture_handoff`。
3. **不篡改主对话认证或绕过限制**：仅通过官方 Google AI Studio REST API 与合规的本地 MCP App / Hook 机制工作，不修改宿主二进制或绕过权限检查。
