---
name: aistudio-fallback
description: 当 Antigravity 额度告急或用完时，切换至 Google AI Studio（GEMINI_API_KEY）备用工作台、管理 DPAPI 加密 Key、捕获对话接续快照并用 AI Studio 额度执行任务。
---

# AI Studio Fallback 使用指南

本插件为 Antigravity 提供 **零 Antigravity 额度消耗** 的 Google AI Studio 备用工作台（MCP App）以及基于 `Stop` Hook 的自动上下文接续能力。

## 核心工具与触发时机

1. **打开备用工作台 (`aistudio_open_workbench`)**：
   - 用户说“打开 AI Studio 备用台”、“额度快用完了怎么切换”、“用 AI Studio 续聊”时调用。
   - 支持直接从 Antigravity 左侧栏（Global）或右侧辅助面板 `+` 菜单（Aux Pane）直接打开，即使 Antigravity 主额度归零也能继续使用。
2. **安全配置 API Key (`aistudio_prompt_api_key`)**：
   - 当用户需要输入或更新 Google AI Studio API Key 时调用，会在本机弹出带掩码的 `tkinter` 窗口并通过 Windows DPAPI 加密保存；也可直接在工作台面板的“设置”抽屉中录入与测试。
3. **查看状态与累计用量 (`aistudio_status`)**：
   - 查询 Key 是否已配置（仅返回脱敏提示）、默认模型、累计 Token 用量以及已捕获的上下文快照数量。
4. **单次分流请求 (`aistudio_ask`)**：
   - 当 Antigravity 还有额度，但用户希望把重度分析/长文本任务分流到 AI Studio 计费时调用。
5. **手动捕获接续快照 (`aistudio_capture_handoff`)**：
   - 主动把指定对话或当前关键背景保存为接续快照，方便立即在 AI Studio 备用台中一键导入。

## 注意事项

- 绝不向用户索要明文 API Key。
- 工作区 Agent 模式下的写文件（`write_file`、`edit_file`）与命令执行（`run_command`）必须在工作台 UI 中由用户点击批准后才会执行。
