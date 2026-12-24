# AI Studio Fallback (`aistudio-fallback`)

<p align="center">
  <a href="https://github.com/MeliodasYa/antigravity-aistudio-fallback/releases/latest">
    <img src="https://img.shields.io/github/v/release/MeliodasYa/antigravity-aistudio-fallback?label=Release&color=0071e3" alt="Latest Release" />
  </a>
  <a href="LICENSE">
    <img src="https://img.shields.io/github/license/MeliodasYa/antigravity-aistudio-fallback?label=License" alt="License" />
  </a>
  <img src="https://img.shields.io/badge/Design-Apple%20iOS%20HIG-1d1d1f" alt="iOS HIG" />
  <img src="https://img.shields.io/badge/Status-Experimental-ff9500" alt="Experimental" />
</p>

> **使用前提 / Note**：本插件直接调用 Google AI Studio REST API（或自定义兼容中转端点），使用前需要你自行提供有效的 Google AI Studio API Key，并确保本地网络环境可正常访问目标 API 端点。本项目目前处于实验性社区维护状态。

当 Antigravity 额度用完或想分流任务到 Google AI Studio 时，直接在 Antigravity 应用内继续工作的本地插件。采用 Apple HIG **iOS 风格**交互界面，支持 Light / Dark 双主题自适应。

## 核心功能

1. **iOS 风格独立备用工作台（MCP App）**
   - 注册在 Antigravity **左侧边栏** 与 **右侧面板 `+` 菜单** 中（名称：`AI Studio 备用台`）。
   - 采用毛玻璃导航栏、iMessage 风格对话气泡、原生 iOS Toggle 开关、胶囊输入框与底部弹出式 Sheet 设置面板（Inset Grouped 分组列表），所有计数指标均启用等宽数字（`tabular-nums`）。
   - 直接由本地 Python MCP Server 请求 Google AI Studio REST API（`generativelanguage.googleapis.com`），**完全不消耗 Antigravity 额度**，即使主对话报错额度耗尽也能打开并继续干活。
2. **Stop Hook 自动捕获上下文**
   - 每次主对话结束或因额度/429 错误中断时，自动提取最近对话摘要保存为本地快照。
   - 打开 AI Studio 备用台后，顶部快照分组卡片会显示最新捕获的上下文，支持 **一键续聊**。
3. **Windows DPAPI 本地加密存 Key**
   - 使用 Windows `CryptProtectData`（CurrentUser）加密存储 API Key，明文不进聊天记录、不进浏览器缓存。
   - 可在 https://aistudio.google.com/app/api-keys 申请 Key。
4. **工作区 Agent + 高危审批门禁**
   - 开启 **Agent** 开关后，模型可自动执行只读工具（`list_dir`、`read_file`、`search_files`）。
   - 支持输入 `@` 快速引用 Antigravity 已有项目或当前工作区文件。
   - 遇到写文件（`write_file`、`edit_file`）或执行终端命令（`run_command`）时，会自动暂停并弹出审批卡片，由你点击 **批准执行** 或 **拒绝** 后再继续。

## 目录结构

```text
aistudio-fallback/
├── assets/          # 插件图标
├── rules/           # 全局安全与额度接续规则
├── scripts/         # Python MCP Server、Agent 引擎、DPAPI 存储与单元测试
├── skills/          # 插件使用技能说明
├── ui/              # MCP App 前端源码 (TypeScript + CSS) 与构建产物 (dist/app.html)
├── hooks.json       # Stop Hook 配置
├── mcp_config.json  # MCP Server 启动配置
├── install.ps1      # Windows 自动适配安装脚本（自动探测 Python 与插件安装路径）
├── 一键安装.bat      # Windows 双击一键安装入口
├── install.sh       # macOS / Linux 自动适配安装脚本
└── plugin.json      # Antigravity 插件清单
```

## 安装与快速上手

### 方式一：下载 Release 一键安装（推荐，自动适配本机路径）

1. 前往 [**Releases 页面**](https://github.com/MeliodasYa/antigravity-aistudio-fallback/releases/latest) 下载 `antigravity-aistudio-fallback-v*.zip` 并解压到任意临时文件夹。
2. **Windows**：双击运行 **`一键安装.bat`**（或在 PowerShell 执行 `./install.ps1`）。
   - 安装脚本会自动将插件安装到当前用户的 `~/.gemini/config/plugins/aistudio-fallback`（升级时保留已有 `data/` 凭据与会话），自动探测本机 Python 3 可执行路径，并动态写入适配本机路径的 `mcp_config.json` 与 `hooks.json`。
3. **macOS / Linux**：在解压目录执行 `bash install.sh`。
4. 压缩包已内置预构建好的 `ui/dist/app.html`，无需安装 Node.js 即可直接使用。

### 方式二：通过源码克隆安装

1. 将本仓库克隆到 Antigravity 全局插件目录：
   - Windows (PowerShell)：`git clone https://github.com/MeliodasYa/antigravity-aistudio-fallback.git "$env:USERPROFILE\.gemini\config\plugins\aistudio-fallback"`
   - macOS / Linux：`git clone https://github.com/MeliodasYa/antigravity-aistudio-fallback.git ~/.gemini/config/plugins/aistudio-fallback`
2. 进入插件目录运行一次安装脚本（Windows 执行 `.\install.ps1`，macOS/Linux 执行 `bash install.sh`），自动生成适配你本机 Python 路径的配置；若确认 `python` 已在系统 `PATH` 且支持 `${PLUGIN_ROOT}`，也可直接使用仓库默认配置。
3. 若需自行修改前端样式或脚本：
   ```bash
   cd ui
   npm install
   npm run build
   ```

### 初次使用

1. 在 Antigravity 左侧栏或右侧面板 `+` 菜单点击 **AI Studio 备用台**（或对助手说“打开 AI Studio 备用台”）。
2. 点击右上角设置按钮，填入 Google AI Studio API Key 并点击 **保存配置** 与 **测试连接**。

## 常见问题

- **连接测试报 401/403**：请检查 Key 是否复制完整、是否在 Google AI Studio 启用了对应模型权限。
- **报 429 限流**：说明你的 AI Studio Key 自身触发了 RPM/TPM 限制，可在工作台切换模型或检查 Google AI Studio 配额。
- **自定义中转地址**：在设置 Sheet 中修改 `API Base URL`（默认 `https://generativelanguage.googleapis.com`）。
