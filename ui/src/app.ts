import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from '@modelcontextprotocol/ext-apps';

interface PublicConfig {
  keyConfigured: boolean;
  keySource: string;
  keyHint: string;
  defaultModel: string;
  baseUrl: string;
  agentModeDefault: boolean;
  usage: {
    input_tokens: number;
    output_tokens: number;
    total_tokens: number;
    requests: number;
  };
}

interface SessionSummary {
  session_id: string;
  title: string;
  model: string;
  workspace_dir: string;
  agent_mode: boolean;
  updated_at: string;
  message_count: number;
  pending_count: number;
  has_handoff: boolean;
}

interface ToolTraceItem {
  call_id: string;
  name: string;
  arguments: Record<string, unknown>;
  approved: boolean;
  auto_executed: boolean;
  is_error: boolean;
  result_preview: string;
}

interface MentionItem {
  type: 'project' | 'file';
  name: string;
  path: string;
  source?: string;
  rel_path?: string;
}

interface ChatMessage {
  role: 'user' | 'assistant' | 'error';
  content: string;
  created_at?: string;
  mentions?: MentionItem[];
  tool_trace?: ToolTraceItem[];
  usage?: { input_tokens?: number; output_tokens?: number; total_tokens?: number };
}

interface PendingApproval {
  call_id: string;
  name: string;
  title: string;
  target_path: string;
  outside_workspace: boolean;
  summary: string;
  preview: string;
}

interface ActiveSession {
  session_id: string;
  title: string;
  model: string;
  workspace_dir: string;
  agent_mode: boolean;
  handoff_context?: string;
  messages: ChatMessage[];
  pending_approvals: PendingApproval[];
  usage: { input_tokens: number; output_tokens: number; total_tokens: number; requests: number };
}

interface Snapshot {
  snapshot_id: string;
  conversation_id: string;
  workspace_dir: string;
  model_name: string;
  termination_reason: string;
  error: string;
  is_quota_error: boolean;
  is_error: boolean;
  last_user_input: string;
  summary_text: string;
  captured_at: string;
}

interface ProjectEntry {
  id: string;
  name: string;
  path: string;
  source: string;
}

interface FileEntry {
  name: string;
  rel_path: string;
  path: string;
}

interface AppState {
  config: PublicConfig;
  presetModels: string[];
  sessions: SessionSummary[];
  activeSession: ActiveSession;
  snapshots: Snapshot[];
  projects?: ProjectEntry[];
}

const app = new App({ name: 'AI Studio Fallback', version: '1.0.0' }, {});

let currentState: AppState | null = null;
let busy = false;
let busyText = '';
let isRefreshing = false;
let refreshFeedback = '';
let refreshFeedbackTimer: number | null = null;
let settingsOpen = false;
let testStatus = '';
let testOk: boolean | null = null;
let customModelMode = false;
let customModelValue = '';
let canOpenLinks = false;

// Draft & @mention state (preserved across renders)
let draftText = '';
let pendingMentions: MentionItem[] = [];
let mentionOpen = false;
let mentionQuery = '';
let mentionTriggerStart = -1;
let mentionActiveIdx = 0;
let cachedFilesDir = '';
let cachedFiles: FileEntry[] = [];

const rootEl = document.getElementById('app') as HTMLDivElement;

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

type IconName =
  | 'folder'
  | 'file'
  | 'refresh'
  | 'settings'
  | 'plus'
  | 'trash'
  | 'arrowUp'
  | 'at'
  | 'close'
  | 'external'
  | 'shield'
  | 'sparkles';

function svgIcon(name: IconName, size = 14): string {
  const base = `class="svg-icon" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"`;
  switch (name) {
    case 'folder':
      return `<svg ${base}><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z"/></svg>`;
    case 'file':
      return `<svg ${base}><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><polyline points="14 3 14 8 19 8"/></svg>`;
    case 'refresh':
      return `<svg ${base}><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>`;
    case 'settings':
      return `<svg ${base}><line x1="4" y1="6" x2="20" y2="6"/><line x1="4" y1="12" x2="20" y2="12"/><line x1="4" y1="18" x2="20" y2="18"/><circle cx="9" cy="6" r="2" fill="currentColor"/><circle cx="15" cy="12" r="2" fill="currentColor"/><circle cx="10" cy="18" r="2" fill="currentColor"/></svg>`;
    case 'plus':
      return `<svg ${base}><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>`;
    case 'trash':
      return `<svg ${base}><polyline points="3 6 5 6 21 6"/><path d="M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg>`;
    case 'arrowUp':
      return `<svg ${base} stroke-width="2.1"><line x1="12" y1="19" x2="12" y2="5"/><polyline points="6 11 12 5 18 11"/></svg>`;
    case 'at':
      return `<svg ${base}><circle cx="12" cy="12" r="4"/><path d="M16 8v5a3 3 0 0 0 6 0v-1a10 10 0 1 0-3.92 7.94"/></svg>`;
    case 'close':
      return `<svg ${base}><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>`;
    case 'external':
      return `<svg ${base}><path d="M14 4h6v6"/><line x1="10" y1="14" x2="20" y2="4"/><path d="M19 13v5a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h5"/></svg>`;
    case 'shield':
      return `<svg ${base}><path d="M12 3l7 3v5c0 5-3.5 8.5-7 10-3.5-1.5-7-5-7-10V6l7-3z"/><line x1="12" y1="8" x2="12" y2="12"/><circle cx="12" cy="15.5" r="0.6" fill="currentColor"/></svg>`;
    case 'sparkles':
      return `<svg ${base}><path d="M12 3l1.8 4.6L18.5 9.4l-4.7 1.8L12 16l-1.8-4.8L5.5 9.4l4.7-1.8L12 3z"/><path d="M19 16l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8.8-2z"/></svg>`;
  }
}

function renderMarkdown(raw: string): string {
  const parts = raw.split(/(```[\s\S]*?```)/g);
  return parts
    .map((segment) => {
      if (segment.startsWith('```') && segment.endsWith('```')) {
        const inner = segment.slice(3, -3);
        const nl = inner.indexOf('\n');
        const code = nl >= 0 ? inner.slice(nl + 1) : inner;
        return `<pre><code>${escapeHtml(code)}</code></pre>`;
      }
      let safe = escapeHtml(segment);
      safe = safe.replace(/`([^`\n]+)`/g, '<code>$1</code>');
      safe = safe.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
      const lines = safe.split('\n');
      return lines
        .map((line) => {
          if (line.startsWith('### ')) return `<p><strong>${line.slice(4)}</strong></p>`;
          if (line.startsWith('## ')) return `<p><strong>${line.slice(3)}</strong></p>`;
          if (line.startsWith('# ')) return `<p><strong>${line.slice(2)}</strong></p>`;
          return line ? `<p>${line}</p>` : '';
        })
        .join('');
    })
    .join('');
}

function sourceLabel(source?: string): string {
  if (source === 'project') return '项目';
  if (source === 'scratch') return 'Scratch';
  if (source === 'recent') return '最近';
  return '文件';
}

async function loadWorkspaceFiles(wsDir: string, force = false): Promise<void> {
  const cleaned = wsDir.trim();
  if (!cleaned) {
    cachedFilesDir = '';
    cachedFiles = [];
    if (mentionOpen) renderMentionPopover();
    return;
  }
  if (!force && cleaned === cachedFilesDir && cachedFiles.length > 0) return;
  cachedFilesDir = cleaned;
  try {
    const res = (await app.callServerTool({
      name: 'app_list_project_files',
      arguments: { workspace_dir: cleaned, query: '' },
    })) as { structuredContent?: { workspace_dir?: string; files?: FileEntry[] } };
    if (cachedFilesDir === cleaned) {
      cachedFiles = res?.structuredContent?.files || [];
      if (mentionOpen) renderMentionPopover();
    }
  } catch {
    // Non-fatal background cache fetch
  }
}

function getFilteredMentionOptions(): MentionItem[] {
  const q = mentionQuery.trim().toLowerCase();
  const projects = currentState?.projects || [];
  const projItems: MentionItem[] = projects
    .filter((p) => !q || p.name.toLowerCase().includes(q) || p.path.toLowerCase().includes(q))
    .slice(0, 12)
    .map((p) => ({
      type: 'project',
      name: p.name,
      path: p.path,
      source: p.source,
    }));

  const fileItems: MentionItem[] = cachedFiles
    .filter((f) => !q || f.rel_path.toLowerCase().includes(q) || f.name.toLowerCase().includes(q))
    .slice(0, 12)
    .map((f) => ({
      type: 'file',
      name: f.rel_path,
      rel_path: f.rel_path,
      path: f.path,
      source: 'file',
    }));

  return [...projItems, ...fileItems];
}

function renderMentionChips(): void {
  const container = document.getElementById('mention-chips');
  if (!container) return;
  if (pendingMentions.length === 0) {
    container.innerHTML = '';
    container.classList.add('hidden');
    return;
  }
  container.classList.remove('hidden');
  container.innerHTML = pendingMentions
    .map((m, idx) => {
      const icon = svgIcon(m.type === 'project' ? 'folder' : 'file', 12);
      return `<span class="mention-chip">${icon}<span>@${escapeHtml(m.name)}</span><button type="button" data-remove-mention="${idx}" title="移除">${svgIcon('close', 11)}</button></span>`;
    })
    .join('');

  container.querySelectorAll('[data-remove-mention]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const idx = Number(btn.getAttribute('data-remove-mention'));
      if (!Number.isNaN(idx)) {
        pendingMentions.splice(idx, 1);
        renderMentionChips();
      }
    });
  });
}

function renderMentionPopover(): void {
  const pop = document.getElementById('mention-popover');
  if (!pop) return;
  if (!mentionOpen) {
    pop.classList.add('hidden');
    pop.innerHTML = '';
    return;
  }

  const options = getFilteredMentionOptions();
  if (options.length === 0) {
    pop.classList.remove('hidden');
    pop.innerHTML = `<div class="mention-popover-head">未找到匹配的项目或文件（输入关键词筛选，Esc 关闭）</div>`;
    return;
  }

  if (mentionActiveIdx >= options.length) mentionActiveIdx = 0;
  if (mentionActiveIdx < 0) mentionActiveIdx = options.length - 1;

  pop.classList.remove('hidden');
  pop.innerHTML = `
    <div class="mention-popover-head">选择 Antigravity 项目或当前工作区文件（↑↓ 选择，Enter/Tab 确认，Esc 关闭）</div>
    ${options
      .map((opt, idx) => {
        const badgeCls = opt.type === 'project' ? 'pill-info' : 'pill-ok';
        const subText = opt.type === 'project' ? opt.path : opt.rel_path || opt.path;
        const icon = svgIcon(opt.type === 'project' ? 'folder' : 'file', 13);
        return `<button type="button" class="mention-option ${idx === mentionActiveIdx ? 'active' : ''}" data-mention-idx="${idx}">
          <div class="mention-opt-main">
            <span class="mention-opt-name">${icon}<span>@${escapeHtml(opt.name)}</span></span>
            <span class="mention-opt-path">${escapeHtml(subText)}</span>
          </div>
          <span class="pill ${badgeCls}">${escapeHtml(sourceLabel(opt.source))}</span>
        </button>`;
      })
      .join('')}
  `;

  pop.querySelectorAll('[data-mention-idx]').forEach((btn) => {
    btn.addEventListener('mousedown', (e) => {
      e.preventDefault();
      const idx = Number(btn.getAttribute('data-mention-idx'));
      const chosen = options[idx];
      if (chosen) selectMentionOption(chosen);
    });
  });
}

function selectMentionOption(item: MentionItem): void {
  const ta = document.getElementById('prompt-input') as HTMLTextAreaElement | null;
  if (ta && mentionTriggerStart >= 0) {
    const val = ta.value;
    const cursor = ta.selectionStart ?? val.length;
    const before = val.slice(0, mentionTriggerStart);
    const after = val.slice(cursor);
    const nextVal = before + after;
    ta.value = nextVal;
    draftText = nextVal;
    ta.setSelectionRange(before.length, before.length);
  }

  const exists = pendingMentions.some(
    (m) => m.type === item.type && m.path.toLowerCase() === item.path.toLowerCase(),
  );
  if (!exists) {
    pendingMentions.push(item);
  }

  if (item.type === 'project' && item.path) {
    if (currentState) currentState.activeSession.workspace_dir = item.path;
    const wsInp = document.getElementById('workspace-input') as HTMLInputElement | null;
    if (wsInp) wsInp.value = item.path;
    const picker = document.getElementById('project-picker') as HTMLSelectElement | null;
    if (picker) picker.value = item.path;
    void loadWorkspaceFiles(item.path);
  }

  mentionOpen = false;
  mentionQuery = '';
  mentionTriggerStart = -1;
  mentionActiveIdx = 0;
  renderMentionChips();
  renderMentionPopover();
  ta?.focus();
}

function applyResultState(result: { structuredContent?: unknown; isError?: boolean; content?: Array<{ text?: string }> }): void {
  const sc = result?.structuredContent as Partial<AppState> | undefined;
  if (sc && sc.config && sc.activeSession) {
    currentState = sc as AppState;
    const preset = currentState.presetModels || [];
    const sessModel = currentState.activeSession.model;
    if (sessModel && !preset.includes(sessModel)) {
      customModelMode = true;
      customModelValue = sessModel;
    }
    const ws = currentState.activeSession.workspace_dir || '';
    if (ws && ws !== cachedFilesDir) {
      void loadWorkspaceFiles(ws);
    }
    render();
  }
}

async function callTool(name: string, args: Record<string, unknown>, label: string): Promise<Record<string, unknown> | null> {
  busy = true;
  busyText = label;
  render();
  try {
    const result = await app.callServerTool({ name, arguments: args });
    applyResultState(result as any);
    return (result as any) || null;
  } catch (err) {
    testStatus = `操作失败: ${String(err)}`;
    testOk = false;
    return null;
  } finally {
    busy = false;
    busyText = '';
    render();
  }
}

function getSelectedModel(): string {
  if (customModelMode) {
    return customModelValue.trim() || currentState?.config.defaultModel || 'gemini-4-hydrogen';
  }
  const sel = document.getElementById('model-select') as HTMLSelectElement | null;
  return sel?.value || currentState?.activeSession.model || 'gemini-4-hydrogen';
}

function getWorkspaceInput(): string {
  const inp = document.getElementById('workspace-input') as HTMLInputElement | null;
  return inp ? inp.value.trim() : currentState?.activeSession.workspace_dir || '';
}

function getAgentModeInput(): boolean {
  const chk = document.getElementById('agent-mode-checkbox') as HTMLInputElement | null;
  return chk ? chk.checked : currentState?.activeSession.agent_mode ?? true;
}

function render(): void {
  if (!currentState) {
    rootEl.innerHTML = `<div class="chat-area"><div class="empty-state"><div class="empty-icon-wrap">${svgIcon('sparkles', 22)}</div><h3>正在连接 AI Studio 备用工作台</h3><p>本地 MCP 服务初始化中</p></div></div>`;
    return;
  }

  const { config, presetModels, sessions, activeSession, snapshots } = currentState;
  const projects = currentState.projects || [];
  const keyBadge = config.keyConfigured
    ? `<span class="pill pill-ok tabular-nums"><span class="status-dot"></span>已就绪 (${escapeHtml(config.keyHint)})</span>`
    : `<span class="pill pill-danger"><span class="status-dot"></span>未配置 Key</span>`;

  const modelOptions = presetModels
    .map(
      (m) =>
        `<option value="${escapeHtml(m)}" ${!customModelMode && activeSession.model === m ? 'selected' : ''}>${escapeHtml(m)}</option>`,
    )
    .join('');

  const projectOptions = projects
    .map(
      (p) =>
        `<option value="${escapeHtml(p.path)}" ${activeSession.workspace_dir.toLowerCase() === p.path.toLowerCase() ? 'selected' : ''}>[${escapeHtml(sourceLabel(p.source))}] ${escapeHtml(p.name)}</option>`,
    )
    .join('');

  const sessionOptions = sessions
    .map(
      (s) =>
        `<option value="${escapeHtml(s.session_id)}" ${s.session_id === activeSession.session_id ? 'selected' : ''}>${escapeHtml(s.title)} (${s.message_count})</option>`,
    )
    .join('');

  const handoffHtml =
    snapshots.length > 0
      ? `<div class="handoff-banner">
          <div class="handoff-banner-head">
            <span class="tabular-nums">捕获到 Antigravity 上下文快照 (${snapshots.length})</span>
          </div>
          ${snapshots
            .slice(0, 3)
            .map(
              (snap) => `
              <div class="handoff-item">
                <div class="handoff-meta">
                  <div class="handoff-title">
                    ${
                      snap.is_quota_error
                        ? '<span class="pill pill-danger"><span class="status-dot"></span>额度中断</span>'
                        : '<span class="pill pill-info"><span class="status-dot"></span>最近对话</span>'
                    }
                    <span class="handoff-title-text">${escapeHtml(snap.last_user_input || snap.termination_reason || '未命名上下文')}</span>
                  </div>
                  <div class="handoff-sub tabular-nums">${escapeHtml(snap.captured_at)} ${snap.workspace_dir ? '· ' + escapeHtml(snap.workspace_dir) : ''}</div>
                </div>
                <div class="row-gap">
                  <button class="btn btn-primary btn-sm" data-import-snap="${escapeHtml(snap.snapshot_id)}" ${busy ? 'disabled' : ''}>一键续聊</button>
                  <button class="btn btn-sm" data-del-snap="${escapeHtml(snap.snapshot_id)}" ${busy ? 'disabled' : ''}>忽略</button>
                </div>
              </div>`,
            )
            .join('')}
        </div>`
      : '';

  const messagesHtml =
    activeSession.messages.length === 0
      ? `<div class="empty-state">
          <div class="empty-icon-wrap">${svgIcon('sparkles', 22)}</div>
          <h3>Google AI Studio 备用工作台</h3>
          <p>直接调用本地 AI Studio API 额度，不消耗 Antigravity 额度。支持输入 <code>@</code> 直接引用 Antigravity 项目或文件。${
            config.keyConfigured
              ? '现在就可以直接提问、选择项目，或点击上方快照一键续聊。'
              : '请先点击右上角设置按钮录入 Google AI Studio API Key。'
          }</p>
          ${!config.keyConfigured ? '<button class="btn btn-primary" id="empty-open-settings">立即配置 API Key</button>' : ''}
        </div>`
      : activeSession.messages
          .map((m) => {
            const roleLabel =
              m.role === 'user' ? '你' : m.role === 'error' ? '错误' : `AI Studio · ${escapeHtml(activeSession.model)}`;
            const mentionBadges =
              m.mentions && m.mentions.length > 0
                ? `<div class="msg-mentions">${m.mentions
                    .map(
                      (mt) =>
                        `<span class="pill pill-info">${svgIcon(mt.type === 'project' ? 'folder' : 'file', 11)}<span>@${escapeHtml(mt.name)}</span></span>`,
                    )
                    .join('')}</div>`
                : '';
            const traceHtml =
              m.tool_trace && m.tool_trace.length > 0
                ? `<details class="tool-trace">
                    <summary class="tabular-nums">工具执行记录 (${m.tool_trace.length} 步)</summary>
                    ${m.tool_trace
                      .map(
                        (t) =>
                          `<div class="tool-trace-item">[${t.auto_executed ? '自动' : t.approved ? '已批准' : '已拒绝'}] ${escapeHtml(t.name)}(${escapeHtml(JSON.stringify(t.arguments))}) => ${escapeHtml(t.result_preview)}</div>`,
                      )
                      .join('')}
                  </details>`
                : '';
            return `<div class="msg msg-${m.role}">
              <div class="msg-role">${roleLabel}</div>
              ${mentionBadges}
              <div class="bubble">${m.role === 'user' ? `<p>${escapeHtml(m.content).replace(/\n/g, '<br>')}</p>` : renderMarkdown(m.content)}</div>
              ${traceHtml}
            </div>`;
          })
          .join('');

  const approvals = activeSession.pending_approvals || [];
  const approvalsHtml =
    approvals.length > 0
      ? `<div class="approval-panel">
          <div class="approval-header">
            <span class="row-gap tabular-nums">${svgIcon('shield', 15)}<span>高危操作审批 (${approvals.length} 项待确认)</span></span>
            ${
              approvals.length > 1
                ? `<div class="row-gap">
                    <button class="btn btn-success btn-sm" id="approve-all-btn" ${busy ? 'disabled' : ''}>全部批准</button>
                    <button class="btn btn-danger btn-sm" id="reject-all-btn" ${busy ? 'disabled' : ''}>全部拒绝</button>
                  </div>`
                : ''
            }
          </div>
          ${approvals
            .map(
              (ap) => `<div class="approval-card">
                <div class="row-gap" style="justify-content: space-between;">
                  <strong>${escapeHtml(ap.title)}</strong>
                  ${ap.outside_workspace ? '<span class="pill pill-danger"><span class="status-dot"></span>工作区外路径</span>' : '<span class="pill pill-info">' + escapeHtml(ap.name) + '</span>'}
                </div>
                <div style="font-size: 11.5px; color: var(--apple-label-secondary);">${escapeHtml(ap.summary)}</div>
                <pre>${escapeHtml(ap.preview || '')}</pre>
                <div class="approval-actions">
                  <button class="btn btn-success btn-sm" data-approve="${escapeHtml(ap.call_id)}" ${busy ? 'disabled' : ''}>批准执行</button>
                  <button class="btn btn-danger btn-sm" data-reject="${escapeHtml(ap.call_id)}" ${busy ? 'disabled' : ''}>拒绝</button>
                </div>
              </div>`,
            )
            .join('')}
        </div>`
      : '';

  const settingsDrawerHtml = settingsOpen
    ? `<div class="drawer-backdrop" id="settings-backdrop">
        <div class="ios-sheet" role="dialog" aria-modal="true" aria-label="AI Studio 连接设置">
          <div class="ios-grabber"></div>
          <div class="ios-sheet-header">
            <h3>AI Studio 连接设置</h3>
            <button class="btn btn-tinted btn-sm" id="close-settings-btn">完成</button>
          </div>
          <div class="ios-group">
            <div class="ios-group-row">
              <label class="ios-group-label" for="cfg-api-key">Google AI Studio API Key（本机 DPAPI 加密保存）</label>
              <input type="password" id="cfg-api-key" placeholder="${config.keyConfigured ? `已保存: ${escapeHtml(config.keyHint)}（留空则保持不变）` : '输入 AIza... 密钥'}" autocomplete="off" />
            </div>
            <div class="ios-group-row">
              <label class="ios-group-label" for="cfg-default-model">默认模型</label>
              <select id="cfg-default-model">
                ${presetModels
                  .map((m) => `<option value="${escapeHtml(m)}" ${config.defaultModel === m ? 'selected' : ''}>${escapeHtml(m)}</option>`)
                  .join('')}
              </select>
            </div>
            <div class="ios-group-row">
              <label class="ios-group-label" for="cfg-base-url">API Base URL</label>
              <input type="text" id="cfg-base-url" value="${escapeHtml(config.baseUrl)}" />
            </div>
            <label class="ios-group-row ios-group-row-inline" style="cursor: pointer;">
              <span class="ios-group-label" style="color: var(--apple-label-primary); font-size: 13px;">新会话默认启用工作区 Agent</span>
              <span class="ios-switch">
                <input type="checkbox" id="cfg-agent-default" ${config.agentModeDefault ? 'checked' : ''} />
                <span class="ios-switch-track"><span class="ios-switch-thumb"></span></span>
              </span>
            </label>
          </div>
          ${
            testStatus
              ? `<div class="pill ${testOk ? 'pill-ok' : 'pill-danger'} tabular-nums" style="white-space: normal; border-radius: 10px; padding: 8px 12px;">${escapeHtml(testStatus)}</div>`
              : ''
          }
          <div class="row-gap">
            <button class="btn btn-primary" id="save-settings-btn" ${busy ? 'disabled' : ''}>保存配置</button>
            <button class="btn btn-tinted" id="test-conn-btn" ${busy ? 'disabled' : ''}>测试连接</button>
            <button class="btn" id="native-dialog-btn" ${busy ? 'disabled' : ''}>系统弹窗录入</button>
            ${config.keyConfigured ? `<button class="btn btn-danger" id="clear-key-btn" ${busy ? 'disabled' : ''}>清除 Key</button>` : ''}
          </div>
          ${
            canOpenLinks
              ? `<div><button class="btn btn-tinted btn-sm" id="open-aistudio-link"><span>前往 Google AI Studio 获取 API Key</span>${svgIcon('external', 12)}</button></div>`
              : `<div style="font-size: 11.5px; color: var(--apple-label-tertiary);">获取 Key 地址: https://aistudio.google.com/app/api-keys</div>`
          }
        </div>
      </div>`
    : '';

  rootEl.innerHTML = `
    <header class="ios-navbar">
      <div class="ios-nav-title-wrap">
        <span class="ios-nav-title">AI Studio 备用台</span>
        ${keyBadge}
      </div>
      <div class="spacer"></div>
      <div class="ios-nav-actions">
        <button class="btn btn-tinted btn-sm" id="new-session-btn" ${busy ? 'disabled' : ''} title="新建对话">${svgIcon('plus', 13)}<span>新对话</span></button>
        <button class="btn btn-icon ${isRefreshing ? 'is-spinning' : ''}" id="refresh-btn" ${busy ? 'disabled' : ''} title="同步最新快照、会话与项目文件" aria-label="同步数据">${svgIcon('refresh', 14)}</button>
        <button class="btn btn-icon" id="open-settings-btn" title="设置" aria-label="设置">${svgIcon('settings', 15)}</button>
      </div>
    </header>

    <section class="ios-control-deck">
      <div class="ios-deck-row">
        <label class="field-inline">
          <span>模型</span>
          <select class="ios-select" id="model-select" ${busy ? 'disabled' : ''}>
            ${modelOptions}
            <option value="__custom__" ${customModelMode ? 'selected' : ''}>自定义模型...</option>
          </select>
        </label>
        ${
          customModelMode
            ? `<input class="ios-input" id="custom-model-input" placeholder="输入模型 ID" value="${escapeHtml(customModelValue)}" />`
            : ''
        }
        <label class="field-inline">
          <span>项目</span>
          <select class="ios-select tabular-nums" id="project-picker" ${busy ? 'disabled' : ''}>
            <option value="">选择已有项目 (${projects.length})</option>
            ${projectOptions}
          </select>
        </label>
        <input class="ios-input input-wide" id="workspace-input" placeholder="工作区绝对路径（可选）" value="${escapeHtml(activeSession.workspace_dir || '')}" />
        <label class="ios-switch-wrap">
          <span>Agent</span>
          <span class="ios-switch">
            <input type="checkbox" id="agent-mode-checkbox" ${activeSession.agent_mode ? 'checked' : ''} />
            <span class="ios-switch-track"><span class="ios-switch-thumb"></span></span>
          </span>
        </label>
      </div>
      <div class="ios-deck-row">
        <select class="ios-select tabular-nums" id="session-select" ${busy ? 'disabled' : ''}>${sessionOptions}</select>
        <button class="btn btn-sm btn-danger" id="del-session-btn" ${busy || sessions.length <= 1 ? 'disabled' : ''} title="删除当前会话">${svgIcon('trash', 12)}<span>删除</span></button>
        <div class="spacer"></div>
        <span class="usage-text tabular-nums">本会话 ${activeSession.usage?.total_tokens || 0} tok · 累计 ${config.usage?.total_tokens || 0} tok</span>
      </div>
    </section>

    ${handoffHtml}

    <main class="chat-area" id="chat-area">
      ${
        activeSession.handoff_context
          ? `<details class="context-chip"><summary>已导入 Antigravity 上下文快照（点击展开）</summary><pre>${escapeHtml(activeSession.handoff_context)}</pre></details>`
          : ''
      }
      ${messagesHtml}
      ${approvalsHtml}
    </main>

    <footer class="composer">
      <div class="mention-popover hidden" id="mention-popover"></div>
      <div class="mention-chips hidden" id="mention-chips"></div>
      <div class="composer-row">
        <button class="composer-at-btn" id="at-mention-btn" type="button" title="引用项目或文件 (@)" aria-label="引用项目或文件" ${busy || approvals.length > 0 ? 'disabled' : ''}>${svgIcon('at', 15)}</button>
        <div class="composer-input-wrap">
          <textarea id="prompt-input" rows="1" placeholder="${
            approvals.length > 0
              ? '请先完成上方高危操作审批...'
              : config.keyConfigured
                ? '发送给 AI Studio，输入 @ 引用项目或文件...'
                : '请先点击右上角设置配置 API Key...'
          }" ${busy || approvals.length > 0 ? 'disabled' : ''}>${escapeHtml(draftText)}</textarea>
          <button class="composer-send-btn" id="send-btn" type="button" title="发送 (Enter)" aria-label="发送" ${busy || approvals.length > 0 || !config.keyConfigured ? 'disabled' : ''}>${svgIcon('arrowUp', 16)}</button>
        </div>
      </div>
      <div class="status-line">
        <span id="status-line-text" class="tabular-nums">${busy ? escapeHtml(busyText) : refreshFeedback ? escapeHtml(refreshFeedback) : '走本地 AI Studio REST API · 0 Antigravity 额度消耗'}</span>
        <span>${activeSession.agent_mode ? '只读自动执行 · 写操作需审批' : '纯对话模式'}</span>
      </div>
    </footer>

    ${settingsDrawerHtml}
  `;

  bindEvents();
  renderMentionChips();
  renderMentionPopover();
  const chatArea = document.getElementById('chat-area');
  if (chatArea) {
    chatArea.scrollTop = chatArea.scrollHeight;
  }
}

async function refreshStateData(): Promise<void> {
  if (busy) return;
  if (refreshFeedbackTimer !== null) {
    window.clearTimeout(refreshFeedbackTimer);
    refreshFeedbackTimer = null;
  }
  isRefreshing = true;
  refreshFeedback = '';
  const targetSessionId = currentState?.activeSession.session_id;
  const res = await callTool(
    'app_get_state',
    targetSessionId ? { session_id: targetSessionId } : {},
    '正在同步快照、会话与项目文件...',
  );
  if (res && !res.isError) {
    const ws = currentState?.activeSession.workspace_dir?.trim() || '';
    if (ws) {
      await loadWorkspaceFiles(ws, true);
    } else {
      cachedFilesDir = '';
      cachedFiles = [];
    }
    const snapCount = currentState?.snapshots?.length ?? 0;
    const projCount = currentState?.projects?.length ?? 0;
    const now = new Date();
    const hh = String(now.getHours()).padStart(2, '0');
    const mm = String(now.getMinutes()).padStart(2, '0');
    const ss = String(now.getSeconds()).padStart(2, '0');
    refreshFeedback = `已同步最新数据：${snapCount} 条快照 · ${projCount} 个项目 (${hh}:${mm}:${ss})`;
    refreshFeedbackTimer = window.setTimeout(() => {
      refreshFeedback = '';
      refreshFeedbackTimer = null;
      const el = document.getElementById('status-line-text');
      if (el && !busy) {
        el.textContent = '走本地 AI Studio REST API · 0 Antigravity 额度消耗';
      }
    }, 3500);
  }
  isRefreshing = false;
  render();
}

function bindEvents(): void {
  document.getElementById('refresh-btn')?.addEventListener('click', () => {
    void refreshStateData();
  });

  document.getElementById('open-settings-btn')?.addEventListener('click', () => {
    settingsOpen = true;
    testStatus = '';
    render();
  });

  document.getElementById('empty-open-settings')?.addEventListener('click', () => {
    settingsOpen = true;
    testStatus = '';
    render();
  });

  document.getElementById('close-settings-btn')?.addEventListener('click', () => {
    settingsOpen = false;
    render();
  });

  document.getElementById('settings-backdrop')?.addEventListener('click', (e) => {
    if (e.target === e.currentTarget) {
      settingsOpen = false;
      render();
    }
  });

  document.getElementById('model-select')?.addEventListener('change', (e) => {
    const val = (e.target as HTMLSelectElement).value;
    if (val === '__custom__') {
      customModelMode = true;
      customModelValue = currentState?.activeSession.model || '';
      render();
    } else {
      customModelMode = false;
      if (currentState) currentState.activeSession.model = val;
    }
  });

  document.getElementById('custom-model-input')?.addEventListener('input', (e) => {
    customModelValue = (e.target as HTMLInputElement).value;
  });

  document.getElementById('project-picker')?.addEventListener('change', (e) => {
    const chosen = (e.target as HTMLSelectElement).value;
    if (!chosen) return;
    if (currentState) currentState.activeSession.workspace_dir = chosen;
    const wsInp = document.getElementById('workspace-input') as HTMLInputElement | null;
    if (wsInp) wsInp.value = chosen;
    void loadWorkspaceFiles(chosen);
  });

  document.getElementById('workspace-input')?.addEventListener('change', (e) => {
    const val = (e.target as HTMLInputElement).value.trim();
    if (currentState) currentState.activeSession.workspace_dir = val;
    void loadWorkspaceFiles(val);
  });

  document.getElementById('session-select')?.addEventListener('change', (e) => {
    const sid = (e.target as HTMLSelectElement).value;
    pendingMentions = [];
    void callTool('app_get_state', { session_id: sid }, '切换会话中...');
  });

  document.getElementById('new-session-btn')?.addEventListener('click', () => {
    pendingMentions = [];
    void callTool(
      'app_create_session',
      {
        model: getSelectedModel(),
        workspace_dir: getWorkspaceInput(),
        agent_mode: getAgentModeInput(),
      },
      '创建新会话...',
    );
  });

  document.getElementById('del-session-btn')?.addEventListener('click', () => {
    if (!currentState) return;
    pendingMentions = [];
    void callTool('app_delete_session', { session_id: currentState.activeSession.session_id }, '删除会话中...');
  });

  document.querySelectorAll('[data-import-snap]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const snapId = btn.getAttribute('data-import-snap') || '';
      pendingMentions = [];
      void callTool(
        'app_create_session',
        { snapshot_id: snapId, model: getSelectedModel(), agent_mode: getAgentModeInput() },
        '正在导入快照并创建续聊会话...',
      );
    });
  });

  document.querySelectorAll('[data-del-snap]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const snapId = btn.getAttribute('data-del-snap') || '';
      void callTool('app_delete_snapshot', { snapshot_id: snapId }, '移除快照中...');
    });
  });

  const sendMessage = () => {
    if (!currentState || busy) return;
    const ta = document.getElementById('prompt-input') as HTMLTextAreaElement | null;
    const text = ta?.value.trim() || '';
    if (!text) return;
    const attached = [...pendingMentions];
    draftText = '';
    pendingMentions = [];
    mentionOpen = false;
    void callTool(
      'app_send_message',
      {
        session_id: currentState.activeSession.session_id,
        text,
        model: getSelectedModel(),
        workspace_dir: getWorkspaceInput(),
        agent_mode: getAgentModeInput(),
        mentions: attached,
      },
      '正在调用 Google AI Studio...',
    );
  };

  document.getElementById('send-btn')?.addEventListener('click', sendMessage);

  document.getElementById('at-mention-btn')?.addEventListener('click', () => {
    const ta = document.getElementById('prompt-input') as HTMLTextAreaElement | null;
    if (!ta) return;
    ta.focus();
    const pos = ta.selectionStart ?? ta.value.length;
    const before = ta.value.slice(0, pos);
    const needSpace = before.length > 0 && !/\s$/.test(before);
    const ins = (needSpace ? ' ' : '') + '@';
    const next = before + ins + ta.value.slice(pos);
    ta.value = next;
    draftText = next;
    const newPos = before.length + ins.length;
    ta.setSelectionRange(newPos, newPos);
    mentionOpen = true;
    mentionQuery = '';
    mentionTriggerStart = newPos - 1;
    mentionActiveIdx = 0;
    renderMentionPopover();
    const ws = getWorkspaceInput();
    if (ws) void loadWorkspaceFiles(ws);
  });

  const promptEl = document.getElementById('prompt-input') as HTMLTextAreaElement | null;
  const syncTextareaHeight = (el: HTMLTextAreaElement | null): void => {
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 132)}px`;
  };
  syncTextareaHeight(promptEl);
  promptEl?.addEventListener('input', () => {
    syncTextareaHeight(promptEl);
    draftText = promptEl.value;
    const cursor = promptEl.selectionStart ?? promptEl.value.length;
    const prefix = promptEl.value.slice(0, cursor);
    const match = /(?:^|\s)@([^\s@\n\r]*)$/.exec(prefix);
    if (match) {
      mentionOpen = true;
      mentionQuery = match[1] || '';
      mentionTriggerStart = prefix.lastIndexOf('@');
      mentionActiveIdx = 0;
      renderMentionPopover();
      const ws = getWorkspaceInput();
      if (ws && ws !== cachedFilesDir) {
        void loadWorkspaceFiles(ws);
      }
    } else if (mentionOpen) {
      mentionOpen = false;
      mentionQuery = '';
      mentionTriggerStart = -1;
      renderMentionPopover();
    }
  });

  promptEl?.addEventListener('keydown', (e) => {
    if (mentionOpen) {
      const options = getFilteredMentionOptions();
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        if (options.length > 0) {
          mentionActiveIdx = (mentionActiveIdx + 1) % options.length;
          renderMentionPopover();
        }
        return;
      }
      if (e.key === 'ArrowUp') {
        e.preventDefault();
        if (options.length > 0) {
          mentionActiveIdx = (mentionActiveIdx - 1 + options.length) % options.length;
          renderMentionPopover();
        }
        return;
      }
      if (e.key === 'Enter' || e.key === 'Tab') {
        if (options.length > 0) {
          e.preventDefault();
          selectMentionOption(options[mentionActiveIdx] || options[0]);
          return;
        }
      }
      if (e.key === 'Escape') {
        e.preventDefault();
        mentionOpen = false;
        renderMentionPopover();
        return;
      }
    }

    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  });

  document.querySelectorAll('[data-approve]').forEach((btn) => {
    btn.addEventListener('click', () => {
      if (!currentState) return;
      const callId = btn.getAttribute('data-approve') || '';
      void callTool(
        'app_resolve_approvals',
        {
          session_id: currentState.activeSession.session_id,
          decisions: [{ call_id: callId, approved: true }],
        },
        '正在执行批准的操作并继续...',
      );
    });
  });

  document.querySelectorAll('[data-reject]').forEach((btn) => {
    btn.addEventListener('click', () => {
      if (!currentState) return;
      const callId = btn.getAttribute('data-reject') || '';
      void callTool(
        'app_resolve_approvals',
        {
          session_id: currentState.activeSession.session_id,
          decisions: [{ call_id: callId, approved: false }],
        },
        '正在通知模型已拒绝...',
      );
    });
  });

  document.getElementById('approve-all-btn')?.addEventListener('click', () => {
    if (!currentState) return;
    const decisions = currentState.activeSession.pending_approvals.map((a) => ({
      call_id: a.call_id,
      approved: true,
    }));
    void callTool(
      'app_resolve_approvals',
      { session_id: currentState.activeSession.session_id, decisions },
      '正在批量批准并执行...',
    );
  });

  document.getElementById('reject-all-btn')?.addEventListener('click', () => {
    if (!currentState) return;
    const decisions = currentState.activeSession.pending_approvals.map((a) => ({
      call_id: a.call_id,
      approved: false,
    }));
    void callTool(
      'app_resolve_approvals',
      { session_id: currentState.activeSession.session_id, decisions },
      '正在批量拒绝...',
    );
  });

  document.getElementById('save-settings-btn')?.addEventListener('click', async () => {
    const keyInp = document.getElementById('cfg-api-key') as HTMLInputElement | null;
    const modelSel = document.getElementById('cfg-default-model') as HTMLSelectElement | null;
    const urlInp = document.getElementById('cfg-base-url') as HTMLInputElement | null;
    const agentChk = document.getElementById('cfg-agent-default') as HTMLInputElement | null;
    const payload: Record<string, unknown> = {
      default_model: modelSel?.value,
      base_url: urlInp?.value,
      agent_mode_default: agentChk?.checked,
    };
    const keyVal = keyInp?.value.trim() || '';
    if (keyVal) payload.api_key = keyVal;
    const res = await callTool('app_save_config', payload, '正在加密保存配置...');
    if (res && !res.isError) {
      testStatus = '配置已安全保存（DPAPI 加密）。';
      testOk = true;
      render();
    }
  });

  document.getElementById('test-conn-btn')?.addEventListener('click', async () => {
    const keyInp = document.getElementById('cfg-api-key') as HTMLInputElement | null;
    const urlInp = document.getElementById('cfg-base-url') as HTMLInputElement | null;
    const res = await callTool(
      'app_test_connection',
      { api_key: keyInp?.value.trim() || '', base_url: urlInp?.value.trim() || '' },
      '正在测试连接 Google AI Studio...',
    );
    if (res) {
      const sc = (res.structuredContent || {}) as { ok?: boolean; latency_ms?: number; models?: string[]; error?: string };
      testOk = Boolean(sc.ok);
      testStatus = sc.ok
        ? `连接成功！延迟 ${sc.latency_ms || 0} ms，发现 ${sc.models?.length || 0} 个可用模型。`
        : sc.error || '连接失败';
      render();
    }
  });

  document.getElementById('native-dialog-btn')?.addEventListener('click', () => {
    void callTool('app_open_key_dialog', {}, '正在打开系统加密弹窗...');
  });

  document.getElementById('clear-key-btn')?.addEventListener('click', async () => {
    await callTool('app_save_config', { clear_api_key: true }, '正在清除本地 Key...');
    testStatus = '已清除本地保存的 API Key。';
    testOk = true;
    render();
  });

  document.getElementById('open-aistudio-link')?.addEventListener('click', () => {
    void app.openLink({ url: 'https://aistudio.google.com/app/api-keys' });
  });
}

// Register handlers BEFORE connect()
app.ontoolinput = () => {
  if (!currentState) render();
};

app.ontoolresult = (result) => {
  applyResultState(result as any);
};

app.onhostcontextchanged = (ctx) => {
  if (ctx.theme) applyDocumentTheme(ctx.theme);
  if (ctx.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
};

async function init(): Promise<void> {
  render();
  await app.connect();
  const ctx = app.getHostContext();
  if (ctx?.theme) applyDocumentTheme(ctx.theme);
  if (ctx?.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
  const caps = app.getHostCapabilities();
  canOpenLinks = Boolean(caps?.openLinks);
  if (!currentState) {
    await callTool('app_get_state', {}, '加载本地状态...');
  } else {
    render();
  }
}

void init();
