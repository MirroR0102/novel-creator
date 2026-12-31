const state = {
  token: localStorage.getItem("token") || "",
  user: null,
  novels: [],
  registries: {},
  expandedId: "",
  novel: null,
  agentId: "main",
  filePath: "大纲.md",
  fileEditing: false,
  fileDraft: "",
  fileOriginal: "",
  fileMtime: 0,
  fileSaving: false,
  chapterPath: "",
  chapterEditing: false,
  chapterDraft: "",
  chapterOriginal: "",
  chapterMtime: 0,
  chapterAutosaved: false,
  chapterSaveTimer: null,
  chapterHistoryOpen: false,
  chapterHistoryPreview: "",
  studioTab: "characters",
  studioFocusIssue: "",
  view: "chat",
  settings: null,
  providers: [],
  sidebarOpen: false,
  filesOpen: false,
  error: "",
  pendingChats: {},
  chatPages: {},
  allowRegistration: true,
  pollTimer: null,
  viewWatchTimer: null,
  viewWatchSignature: "",
  chapterPollTimer: null,
  workbenchPollTimer: null,
  workbenchSig: "",
  roundtableSelected: "",
  roundtableData: null,
  roundtablePollTimer: null,
  roundtableSig: "",
  roundtableInterjectDraft: "",
  roundtableOpenedFromHistory: false,
};

const THEME_KEY = "theme";
const THEMES = [
  { id: "clear", name: "清冷", swatch: "#2f5f7a", color: "#f6f8fa" },
  { id: "warm", name: "暖纸", swatch: "#9c3f2f", color: "#f7f2e8" },
  { id: "forest", name: "森绿", swatch: "#2f6b52", color: "#f1f6f2" },
  { id: "dusk", name: "暮紫", swatch: "#5b4b8a", color: "#f4f2f8" },
  { id: "rose", name: "蔷薇", swatch: "#a34862", color: "#fbf2f4" },
  { id: "night", name: "深夜", swatch: "#10161d", color: "#10161d" },
];
const GEAR_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3.2"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1.08-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1.08 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.01a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51h.01a1.65 1.65 0 0 0 1.82.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.01a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1.08z"/></svg>';

function normalizeTheme(id) {
  return THEMES.some((item) => item.id === id) ? id : "clear";
}

function currentTheme() {
  return normalizeTheme(document.documentElement.dataset.theme);
}

function applyTheme(id) {
  const theme = normalizeTheme(id);
  document.documentElement.dataset.theme = theme;
  try {
    localStorage.setItem(THEME_KEY, theme);
  } catch {
    // 隐私模式下存不了时只影响下次打开是否记住，不影响当前切换。
  }
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", (THEMES.find((item) => item.id === theme) || THEMES[0]).color);
}

applyTheme(localStorage.getItem(THEME_KEY) || "clear");

const $ = (html) => {
  const box = document.createElement("div");
  box.innerHTML = html.trim();
  return box.firstElementChild;
};

function closeExistingModal(selector) {
  const existing = document.querySelector(selector);
  if (!existing) return;
  if (typeof existing._close === "function") existing._close();
  else existing.remove();
}

function confirmDialog({ title = "请确认", message = "", confirmText = "确定", cancelText = "取消", danger = false } = {}) {
  return new Promise((resolve) => {
    closeExistingModal("#confirm-dialog");
    const mask = $(
      `<div class="modal-mask" id="confirm-dialog" role="dialog" aria-modal="true" aria-label="${escapeHtml(title)}">
        <div class="modal-card stack confirm-card">
          <h3>${escapeHtml(title)}</h3>
          <p class="confirm-message">${escapeHtml(message)}</p>
          <div class="row confirm-actions">
            <button class="btn secondary" id="confirm-cancel" type="button">${escapeHtml(cancelText)}</button>
            <button class="btn ${danger ? "danger" : ""}" id="confirm-ok" type="button">${escapeHtml(confirmText)}</button>
          </div>
        </div>
      </div>`
    );
    document.body.appendChild(mask);
    const done = (value) => {
      document.removeEventListener("keydown", onKey);
      mask.remove();
      resolve(value);
    };
    const onKey = (event) => {
      if (event.key === "Escape") done(false);
      if (event.key === "Enter") done(true);
    };
    document.addEventListener("keydown", onKey);
    mask._close = () => done(false);
    mask.addEventListener("click", (event) => {
      if (event.target === mask) done(false);
    });
    mask.querySelector("#confirm-cancel").addEventListener("click", () => done(false));
    mask.querySelector("#confirm-ok").addEventListener("click", () => done(true));
    mask.querySelector("#confirm-ok").focus();
  });
}

const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;
// 章节正文的保存上限也是 2MB（后端 MAX_CHAPTER_BYTES）；超了就再也存不回去，导入时先拦住。
const MAX_CHAPTER_BYTES = 2 * 1024 * 1024;
const ALLOWED_IMPORT_SUFFIXES = [".txt", ".md", ".markdown", ".docx"];
const IMPORT_ACCEPT = ".txt,.md,.markdown,.docx,text/plain,text/markdown,application/vnd.openxmlformats-officedocument.wordprocessingml.document";
// 导出格式清单：以后加 epub 等格式，只要在这里追加一项，导出面板会自动多一个选项。
const EXPORT_FORMATS = [
  { id: "txt", label: "TXT（.txt）", ext: "txt" },
  { id: "md", label: "Markdown（.md）", ext: "md" },
  { id: "docx", label: "Word（.docx）", ext: "docx" },
  { id: "pdf", label: "PDF（.pdf）", ext: "pdf" },
];
// 这三份核心设定会被智能体整篇覆盖，后端为它们保留最近 10 个历史版本。
const SNAPSHOT_FILES = ["大纲.md", "世界观.md", "人物设定.md"];

function authHeaders(extra = {}) {
  const headers = { ...extra };
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  return headers;
}

function looksLikeHtml(value) {
  return typeof value === "string" && /<(?:!doctype|html|head|body)[\s>]/i.test(value);
}

function isGatewayStatus(status) {
  return status === 502 || status === 503 || status === 504;
}

function friendlyHttpMessage(status, data) {
  // 请求被 Nginx 拦下时返回的是 HTML 错误页（尤其 413），必须按状态码给出具体原因。
  if (status === 413) return "文件太大，被服务器拒绝（上限约 10MB）";
  if (isGatewayStatus(status)) return `服务暂时没有响应（HTTP ${status}），请稍后刷新查看。`;
  if (looksLikeHtml(data)) return `服务器返回了异常页面（HTTP ${status}），请稍后重试或联系管理员。`;
  const detail = data && data.detail ? data.detail : data;
  if (Array.isArray(detail)) {
    const first = detail[0] || {};
    const message = typeof first.msg === "string" ? first.msg : "";
    return message ? message.replace(/^Value error,\s*/, "") : "请求失败";
  }
  const message = typeof detail === "string" ? detail : (detail && detail.message) || "";
  if (looksLikeHtml(message)) return `服务器返回了异常页面（HTTP ${status}），请稍后重试或联系管理员。`;
  return message || "请求失败";
}

async function api(path, options = {}) {
  const response = await fetch(path, options);
  const contentType = response.headers.get("content-type") || "";
  const data = contentType.includes("application/json") ? await response.json() : await response.text();
  if (!response.ok) {
    const error = new Error(friendlyHttpMessage(response.status, data));
    error.status = response.status;
    error.gateway = isGatewayStatus(response.status) || looksLikeHtml(data);
    if (
      response.status === 401 &&
      state.token &&
      !path.startsWith("/api/auth/login") &&
      !path.startsWith("/api/auth/register")
    ) {
      // 令牌过期或改密后旧令牌失效：清理会话并回到登录页，避免页面反复报错。
      document.querySelectorAll(".modal-mask").forEach((node) => {
        if (typeof node._close === "function") node._close();
        else node.remove();
      });
      localStorage.removeItem("token");
      state.token = "";
      state.user = null;
      resetAppState();
      renderAuth();
      setError("登录已过期，请重新登录。");
      // 调用方 catch 里通常直接用 err.message 展示，这里统一成同一句，避免被后端文案覆盖。
      error.message = "登录已过期，请重新登录。";
      error.authExpired = true;
    }
    throw error;
  }
  return data;
}

function setError(message) {
  state.error = message || "";
  const node = document.querySelector("[data-error]");
  if (!node) return;
  node.textContent = state.error;
  // 错误节点在页面底部，手机视口里可能被挡住，出现错误时滚动到可见位置。
  if (state.error) node.scrollIntoView({ block: "nearest" });
}

function closeGearMenu() {
  const menu = document.querySelector("#gear-menu");
  if (!menu || menu.hidden) return;
  menu.hidden = true;
  const button = document.querySelector("#open-menu");
  if (button) {
    button.classList.remove("active");
    button.setAttribute("aria-expanded", "false");
  }
}

function hasModelKey() {
  return Boolean(state.settings && state.settings.api_key_masked);
}

function trialAvailable() {
  return Boolean(state.settings && state.settings.trial_available);
}

function usingTrial() {
  return Boolean(state.settings && state.settings.using_trial);
}

function trialQuotaExhausted() {
  if (!usingTrial()) return false;
  const settings = state.settings || {};
  return settings.trial_remaining_calls === 0 || settings.trial_remaining_chars === 0;
}

function canUseModel() {
  return hasModelKey() || (usingTrial() && !trialQuotaExhausted());
}

function trialSidebarText() {
  const settings = state.settings || {};
  if (trialQuotaExhausted()) return "今日试用额度已用完";
  const calls = settings.trial_daily_calls;
  const chars = settings.trial_daily_chars;
  if (typeof calls === "number" && typeof chars === "number") {
    return "可试用 " + calls + " 次、" + chars + " 字";
  }
  return "可试用服务器模型";
}

function trialLimitText() {
  const settings = state.settings || {};
  const calls = settings.trial_daily_calls;
  const chars = settings.trial_daily_chars;
  if (typeof calls === "number" && typeof chars === "number") {
    return "每人每天最多 " + calls + " 次、" + chars + " 字";
  }
  return "每人每天有次数和字数限制";
}

async function openSettingsView() {
  if (!(await confirmDiscardChapterEdit())) return;
  if (!(await confirmDiscardFileEdit())) return;
  closeGearMenu();
  resetChapterEdit();
  resetFileEdit();
  state.view = "settings";
  state.sidebarOpen = false;
  state.filesOpen = false;
  await renderShell();
}

async function boot() {
  document.addEventListener("click", (event) => {
    const menu = document.querySelector("#gear-menu");
    if (!menu || menu.hidden) return;
    if (event.target.closest && event.target.closest(".sidebar-foot")) return;
    closeGearMenu();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeGearMenu();
  });
  window.addEventListener("beforeunload", (event) => {
    if (!chapterEditDirty() && !fileEditDirty()) return;
    event.preventDefault();
    event.returnValue = "";
  });
  if ("serviceWorker" in navigator) {
    const hadController = Boolean(navigator.serviceWorker.controller);
    let refreshing = false;
    navigator.serviceWorker.addEventListener("controllerchange", () => {
      // 新版前端资源接管后自动刷新一次，避免旧标签页继续运行旧代码。
      if (!hadController || refreshing) return;
      refreshing = true;
      window.location.reload();
    });
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
  if (state.token) {
    try {
      state.user = await api("/api/auth/me", { headers: authHeaders() });
    } catch (err) {
      if (!state.token) return; // 401 已由 api() 清理并回到登录页
      // 网络或服务异常时保留登录状态，避免临时断网把用户踢回登录页。
      renderLoadError(err.message || "暂时无法连接服务，请检查网络后重试。");
      return;
    }
    try {
      await loadApp();
    } catch (err) {
      // 401 已由 api() 处理并切回登录页；只有登录状态仍在时才显示加载失败页。
      if (state.token) renderLoadError(err.message || "加载失败，请稍后重试。");
    }
    return;
  }
  await loadPublicConfig();
  renderAuth();
}

async function loadPublicConfig() {
  // 注册开关由后端控制：关掉后登录页不再显示注册入口。
  try {
    const config = await api("/api/auth/config");
    state.allowRegistration = config.allow_registration !== false;
  } catch {
    state.allowRegistration = true;
  }
}

function renderLoadError(message) {
  const app = document.getElementById("app");
  app.innerHTML = "";
  app.appendChild($(`
    <div class="auth-wrap">
      <div class="card stack">
        <h1 class="brand">小说生成助手</h1>
        <p class="muted auth-sub">暂时无法加载。</p>
        <div class="error" data-error>${escapeHtml(message || "请稍后重试")}</div>
        <button class="btn auth-submit" id="reload-app" type="button">重试</button>
      </div>
    </div>
  `));
  app.querySelector("#reload-app").addEventListener("click", () => window.location.reload());
}

function renderAuth(mode = "login") {
  const app = document.getElementById("app");
  app.innerHTML = "";
  const registering = mode === "register" && state.allowRegistration;
  app.appendChild($(`
    <div class="auth-wrap">
      <div class="card stack">
        <h1 class="brand">小说生成助手</h1>
        <p class="muted auth-sub">写下你的故事。</p>
        <div class="auth-switch" role="tablist" aria-label="登录或注册">
          <button class="auth-tab ${registering ? "" : "active"}" data-mode="login" type="button" role="tab" aria-selected="${registering ? "false" : "true"}">登录</button>
          ${state.allowRegistration ? `<button class="auth-tab ${registering ? "active" : ""}" data-mode="register" type="button" role="tab" aria-selected="${registering ? "true" : "false"}">注册</button>` : ""}
        </div>
        ${state.allowRegistration ? "" : '<p class="muted auth-sub">本站暂未开放注册，请使用已有账号登录。</p>'}
        <label>用户名<input id="username" autocomplete="username" placeholder="请输入用户名" /></label>
        <label>密码<input id="password" type="password" autocomplete="${registering ? "new-password" : "current-password"}" placeholder="${registering ? "至少 8 位" : "请输入密码"}" /></label>
        ${registering ? '<label>确认密码<input id="password-confirm" type="password" autocomplete="new-password" placeholder="请再次输入密码" /></label>' : ""}
        <button class="btn auth-submit" id="submit" type="button">${registering ? "注册并登录" : "登录"}</button>
        <div class="error" data-error></div>
      </div>
    </div>
  `));
  app.querySelectorAll("[data-mode]").forEach((btn) => btn.addEventListener("click", () => renderAuth(btn.dataset.mode)));
  const submit = async () => {
    try {
      const username = app.querySelector("#username").value.trim();
      const password = app.querySelector("#password").value;
      if (registering) {
        const confirmNode = app.querySelector("#password-confirm");
        if (!username || !password || !confirmNode.value) {
          setError("请填写用户名、密码和确认密码");
          return;
        }
        if (password.length < 8) {
          setError("密码至少 8 位");
          return;
        }
        if (new TextEncoder().encode(password).length > 72) {
          setError("密码过长，请控制在 72 个字节以内（约 24 个汉字）");
          return;
        }
        if (password !== confirmNode.value) {
          setError("两次输入的密码不一致");
          return;
        }
        await api("/api/auth/register", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ username, password }),
        });
      }
      const result = await api("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
      });
      state.token = result.access_token;
      localStorage.setItem("token", state.token);
      state.user = await api("/api/auth/me", { headers: authHeaders() });
      await loadApp();
    } catch (err) {
      setError(err.message);
    }
  };
  app.querySelector("#submit").addEventListener("click", submit);
  app.querySelectorAll("input").forEach((input) => {
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        submit();
      }
    });
  });
}

function resetAppState() {
  if (state.pollTimer) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
  if (state.viewWatchTimer) {
    clearInterval(state.viewWatchTimer);
    state.viewWatchTimer = null;
  }
  if (state.chapterPollTimer) {
    clearTimeout(state.chapterPollTimer);
    state.chapterPollTimer = null;
  }
  if (state.workbenchPollTimer) {
    clearTimeout(state.workbenchPollTimer);
    state.workbenchPollTimer = null;
  }
  state.workbenchSig = "";
  if (state.roundtablePollTimer) {
    clearTimeout(state.roundtablePollTimer);
    state.roundtablePollTimer = null;
  }
  state.roundtableSelected = "";
  state.roundtableData = null;
  state.roundtableSig = "";
  state.roundtableInterjectDraft = "";
  state.roundtableOpenedFromHistory = false;
  state.novels = [];
  state.registries = {};
  state.expandedId = "";
  state.novel = null;
  state.agentId = "main";
  state.filePath = "大纲.md";
  state.fileEditing = false;
  state.fileDraft = "";
  state.fileOriginal = "";
  state.fileMtime = 0;
  state.fileSaving = false;
  state.chapterPath = "";
  state.chapterEditing = false;
  state.chapterDraft = "";
  state.chapterOriginal = "";
  state.chapterMtime = 0;
  state.chapterAutosaved = false;
  if (state.chapterSaveTimer) {
    clearTimeout(state.chapterSaveTimer);
    state.chapterSaveTimer = null;
  }
  state.chapterHistoryOpen = false;
  state.chapterHistoryPreview = "";
  document.body.classList.remove("focus-mode");
  state.studioTab = "characters";
  state.studioFocusIssue = "";
  state.view = "chat";
  state.settings = null;
  state.providers = [];
  state.sidebarOpen = false;
  state.filesOpen = false;
  state.error = "";
  state.pendingChats = {};
  state.chatPages = {};
  state.viewWatchSignature = "";
}

async function loadApp() {
  // 换账号或重新进入时先清掉上一个会话的小说、对话与章节状态，避免顶栏残留旧内容。
  resetAppState();
  state.novels = await api("/api/novels", { headers: authHeaders() });
  state.settings = await api("/api/llm/settings", { headers: authHeaders() });
  if (!state.novel && state.novels[0]) {
    await selectNovel(state.novels[0].id, "main", false);
  }
  await renderShell();
}

async function selectNovel(novelId, agentId = "main", rerender = true) {
  if (!(await confirmDiscardChapterEdit())) return false;
  if (!(await confirmDiscardFileEdit())) return false;
  resetChapterEdit();
  resetFileEdit();
  state.novel = state.novels.find((item) => item.id === novelId) || await api(`/api/novels/${novelId}`, { headers: authHeaders() });
  state.registries[novelId] = await api(`/api/novels/${novelId}/agents`, { headers: authHeaders() });
  state.expandedId = novelId;
  state.agentId = agentId;
  state.chapterPath = "";
  state.view = "chat";
  state.sidebarOpen = false;
  state.filesOpen = false;
  if (rerender) await renderShell();
  return true;
}

async function renderShell() {
  stopWorkbenchPolling();
  stopRoundtablePolling();
  const app = document.getElementById("app");
  app.innerHTML = "";
  const showFiles = state.view === "files" && Boolean(state.novel);
  if (!showFiles) state.filesOpen = false;
  const drawerOpen = state.sidebarOpen || (showFiles && state.filesOpen);
  app.appendChild($(`
    <div class="shell ${showFiles ? "with-files" : ""}">
      ${drawerOpen ? '<button type="button" class="drawer-mask" id="drawer-mask" aria-label="关闭侧栏"></button>' : ""}
      <aside class="sidebar ${state.sidebarOpen ? "open" : ""}" id="sidebar"></aside>
      ${showFiles ? `<aside class="file-rail ${state.filesOpen ? "open" : ""}" id="file-rail"></aside>` : ""}
      <main class="main" id="main"></main>
    </div>
  `));
  const mask = app.querySelector("#drawer-mask");
  if (mask) {
    mask.addEventListener("click", async () => {
      state.sidebarOpen = false;
      state.filesOpen = false;
      await renderShell();
    });
  }
  renderSidebar(app.querySelector("#sidebar"));
  await renderMain(app.querySelector("#main"));
}

function renderSidebar(sidebar) {
  sidebar.innerHTML = `
    <div class="sidebar-head">
      <h1>小说生成助手</h1>
    </div>
    <div class="novel-create">
      <input id="new-title" placeholder="新小说标题" />
      <button class="btn secondary small" id="create-novel" type="button">新建</button>
    </div>
    <div class="agent-tree" id="agent-tree"></div>
    <div class="sidebar-foot">
      ${usingTrial() ? `<div class="trial-quota" id="trial-quota">${trialSidebarText()}</div>` : ""}
      <div class="gear-menu" id="gear-menu" hidden>
        <button class="gear-item" id="open-theme" type="button">外观主题</button>
        <button class="gear-item" id="open-settings" type="button">模型设置</button>
        <button class="gear-item" id="open-market" type="button">市场</button>
        ${state.user && state.user.is_admin ? '<button class="gear-item" id="open-review" type="button">审核</button>' : ""}
        <button class="gear-item" id="open-password" type="button">修改密码</button>
        <div class="gear-sep"></div>
        <button class="gear-item danger" id="logout" type="button">退出</button>
      </div>
      <div class="acct-row">
        <span class="acct-name">${escapeHtml(state.user.username)}</span>
        <button class="gear-btn" id="open-menu" type="button" aria-label="设置菜单" aria-haspopup="true" aria-expanded="false">${GEAR_ICON}</button>
      </div>
    </div>
  `;
  const tree = sidebar.querySelector("#agent-tree");
  if (!state.novels.length) {
    tree.innerHTML = `<p class="muted" style="padding:8px 12px">还没有小说，先新建一本。</p>`;
  }
  state.novels.forEach((novel) => {
    const block = document.createElement("div");
    block.className = "novel-block";
    const open = state.expandedId === novel.id;
    const row = document.createElement("div");
    row.className = "novel-row";
    row.appendChild($(`
      <button class="novel-toggle ${open ? "open" : ""}" data-novel="${novel.id}" type="button">
        <span>${escapeHtml(novel.title)}</span>
        <span>${open ? "▾" : "▸"}</span>
      </button>
    `));
    const del = document.createElement("button");
    del.className = "novel-delete";
    del.type = "button";
    del.dataset.deleteNovel = novel.id;
    del.textContent = "删除";
    del.title = "删除这本小说";
    del.addEventListener("click", (event) => {
      event.stopPropagation();
      deleteNovel(novel.id);
    });
    row.appendChild(del);
    block.appendChild(row);
    const sub = document.createElement("div");
    sub.className = `sub-list ${open ? "open" : ""}`;
    if (open) {
      sub.appendChild($('<div class="group-label">对话</div>'));
      const registry = state.registries[novel.id] || { agents: [] };
      const agents = [{ id: "main", name: "主智能体" }, ...(registry.agents || [])];
      agents.forEach((agent) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = `agent-item ${state.novel && state.novel.id === novel.id && state.agentId === agent.id && state.view === "chat" ? "active" : ""}`;
        btn.textContent = agent.name;
        btn.addEventListener("click", () => selectNovel(novel.id, agent.id));
        sub.appendChild(btn);
      });
      sub.appendChild($('<div class="group-label">页面</div>'));
      const workbenchBtn = document.createElement("button");
      workbenchBtn.type = "button";
      workbenchBtn.className = `agent-item ${state.novel && state.novel.id === novel.id && state.view === "workbench" ? "active" : ""}`;
      workbenchBtn.textContent = "工作台";
      workbenchBtn.addEventListener("click", async () => {
        if (!(await selectNovel(novel.id, state.agentId, false))) return;
        state.view = "workbench";
        await renderShell();
      });
      sub.appendChild(workbenchBtn);
      const studioBtn = document.createElement("button");
      studioBtn.type = "button";
      studioBtn.className = `agent-item ${state.novel && state.novel.id === novel.id && state.view === "studio" ? "active" : ""}`;
      studioBtn.textContent = "设定中心";
      studioBtn.addEventListener("click", async () => {
        if (!(await selectNovel(novel.id, state.agentId, false))) return;
        state.view = "studio";
        await renderShell();
      });
      sub.appendChild(studioBtn);
      const roundtableBtn = document.createElement("button");
      roundtableBtn.type = "button";
      roundtableBtn.className = `agent-item ${state.novel && state.novel.id === novel.id && state.view === "roundtable" ? "active" : ""}`;
      roundtableBtn.textContent = "圆桌会议";
      roundtableBtn.addEventListener("click", async () => {
        if (!(await selectNovel(novel.id, state.agentId, false))) return;
        state.view = "roundtable";
        state.roundtableSelected = "";
        state.roundtableOpenedFromHistory = false;
        await renderShell();
      });
      sub.appendChild(roundtableBtn);
      const chaptersBtn = document.createElement("button");
      chaptersBtn.type = "button";
      chaptersBtn.className = `agent-item ${state.novel && state.novel.id === novel.id && state.view === "chapters" ? "active" : ""}`;
      chaptersBtn.textContent = "章节";
      chaptersBtn.addEventListener("click", async () => {
        if (!(await selectNovel(novel.id, state.agentId, false))) return;
        state.view = "chapters";
        state.chapterPath = "";
        state.chapterHistoryOpen = false;
        state.chapterHistoryPreview = "";
        await renderShell();
      });
      sub.appendChild(chaptersBtn);
      const filesBtn = document.createElement("button");
      filesBtn.type = "button";
      filesBtn.className = `agent-item ${state.novel && state.novel.id === novel.id && state.view === "files" ? "active" : ""}`;
      filesBtn.textContent = "共享资料";
      filesBtn.addEventListener("click", async () => {
        if (!(await selectNovel(novel.id, state.agentId, false))) return;
        state.view = "files";
        await renderShell();
      });
      sub.appendChild(filesBtn);
      const customBtn = document.createElement("button");
      customBtn.type = "button";
      customBtn.className = `agent-item ${state.novel && state.novel.id === novel.id && state.view === "custom" ? "active" : ""}`;
      customBtn.textContent = "自建子智能体";
      customBtn.addEventListener("click", async () => {
        if (!(await selectNovel(novel.id, state.agentId, false))) return;
        state.view = "custom";
        await renderShell();
      });
      sub.appendChild(customBtn);
    }
    block.appendChild(sub);
    tree.appendChild(block);
  });
  sidebar.querySelectorAll("[data-novel]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const novelId = btn.dataset.novel;
      if (state.expandedId === novelId) {
        state.expandedId = "";
        await renderShell();
        return;
      }
      await selectNovel(novelId, "main");
    });
  });
  const menu = sidebar.querySelector("#gear-menu");
  const menuBtn = sidebar.querySelector("#open-menu");
  menuBtn.addEventListener("click", (event) => {
    event.stopPropagation();
    const opening = menu.hidden;
    menu.hidden = !opening;
    menuBtn.classList.toggle("active", opening);
    menuBtn.setAttribute("aria-expanded", String(opening));
  });
  sidebar.querySelector("#logout").addEventListener("click", async () => {
    if (!(await confirmDiscardChapterEdit())) return;
    if (!(await confirmDiscardFileEdit())) return;
    closeGearMenu();
    resetAppState();
    state.user = null;
    localStorage.removeItem("token");
    state.token = "";
    renderAuth();
  });
  sidebar.querySelector("#create-novel").addEventListener("click", createNovel);
  sidebar.querySelector("#open-settings").addEventListener("click", openSettingsView);
  sidebar.querySelector("#open-market").addEventListener("click", async () => {
    closeGearMenu();
    state.view = "market";
    await renderShell();
  });
  const reviewBtn = sidebar.querySelector("#open-review");
  if (reviewBtn) reviewBtn.addEventListener("click", async () => {
    closeGearMenu();
    state.view = "review";
    await renderShell();
  });
  sidebar.querySelector("#open-theme").addEventListener("click", () => {
    closeGearMenu();
    openThemeDialog();
  });
  sidebar.querySelector("#open-password").addEventListener("click", () => {
    closeGearMenu();
    openPasswordDialog();
  });
}

function openThemeDialog() {
  closeExistingModal("#theme-dialog");
  const activeTheme = currentTheme();
  const themeButtons = THEMES.map((item) => `<button type="button" class="tpick ${item.id === activeTheme ? "active" : ""}" data-theme-choice="${item.id}"><i style="background:${item.swatch}"></i>${escapeHtml(item.name)}</button>`).join("");
  const mask = $(
    `<div class="modal-mask" id="theme-dialog" role="dialog" aria-modal="true" aria-label="外观主题">
      <div class="modal-card stack">
        <h3>外观主题</h3>
        <div class="theme-pills" id="theme-pills">${themeButtons}</div>
        <div class="row modal-actions">
          <button class="btn secondary" id="theme-close" type="button">关闭</button>
        </div>
      </div>
    </div>`
  );
  document.body.appendChild(mask);
  const onKey = (event) => {
    if (event.key === "Escape") close();
  };
  const close = () => {
    document.removeEventListener("keydown", onKey);
    mask.remove();
  };
  mask._close = close;
  document.addEventListener("keydown", onKey);
  mask.addEventListener("click", (event) => {
    if (event.target === mask) close();
  });
  mask.querySelectorAll("[data-theme-choice]").forEach((btn) => {
    btn.addEventListener("click", () => {
      applyTheme(btn.dataset.themeChoice);
      mask.querySelectorAll("[data-theme-choice]").forEach((item) => item.classList.toggle("active", item === btn));
    });
  });
  mask.querySelector("#theme-close").addEventListener("click", close);
}

function openPasswordDialog() {
  closeExistingModal("#password-dialog");
  const mask = $(
    `<div class="modal-mask" id="password-dialog" role="dialog" aria-modal="true" aria-label="修改密码">
      <div class="modal-card stack">
        <h3>修改密码</h3>
        <label>当前密码<input id="pw-current" type="password" autocomplete="current-password" /></label>
        <label>新密码<input id="pw-new" type="password" autocomplete="new-password" placeholder="至少 8 位" /></label>
        <label>确认新密码<input id="pw-confirm" type="password" autocomplete="new-password" /></label>
        <div class="error" data-pw-error></div>
        <div class="row modal-actions">
          <button class="btn secondary" id="pw-cancel" type="button">取消</button>
          <button class="btn" id="pw-save" type="button">保存</button>
        </div>
      </div>
    </div>`
  );
  document.body.appendChild(mask);
  const onKey = (event) => {
    if (event.key === "Escape") close();
  };
  const close = () => {
    document.removeEventListener("keydown", onKey);
    mask.remove();
  };
  mask._close = close;
  document.addEventListener("keydown", onKey);
  mask.addEventListener("click", (event) => {
    if (event.target === mask) close();
  });
  mask.querySelector("#pw-cancel").addEventListener("click", close);
  const errorNode = mask.querySelector("[data-pw-error]");
  const showError = (message) => {
    errorNode.textContent = message || "";
  };
  const saveButton = mask.querySelector("#pw-save");
  saveButton.addEventListener("click", async () => {
    const currentPassword = mask.querySelector("#pw-current").value;
    const newPassword = mask.querySelector("#pw-new").value;
    const confirmPassword = mask.querySelector("#pw-confirm").value;
    showError("");
    if (!currentPassword || !newPassword) {
      showError("请填写当前密码和新密码");
      return;
    }
    if (newPassword.length < 8) {
      showError("新密码至少 8 位");
      return;
    }
    if (new TextEncoder().encode(newPassword).length > 72) {
      showError("新密码过长，请控制在 72 个字节以内（约 24 个汉字）");
      return;
    }
    if (newPassword !== confirmPassword) {
      showError("两次输入的新密码不一致");
      return;
    }
    saveButton.disabled = true;
    try {
      const result = await api("/api/auth/change-password", {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
      });
      state.token = result.access_token;
      localStorage.setItem("token", state.token);
      mask.querySelector(".modal-card").innerHTML = `
        <h3>修改密码</h3>
        <p class="muted">密码已修改，其他设备上的登录已失效。</p>
        <div class="row modal-actions"><button class="btn" id="pw-done" type="button">知道了</button></div>
      `;
      mask.querySelector("#pw-done").addEventListener("click", close);
    } catch (err) {
      showError(err.message);
      saveButton.disabled = false;
    }
  });
}


async function deleteNovel(novelId) {
  const novel = state.novels.find((item) => item.id === novelId);
  if (!novel) return;
  const deletingCurrent = Boolean(state.novel && state.novel.id === novelId);
  if (deletingCurrent && !(await confirmDiscardChapterEdit())) return;
  if (deletingCurrent && !(await confirmDiscardFileEdit())) return;
  const ok = await confirmDialog({
    title: "删除小说",
    message: `确定删除小说「${novel.title}」吗？删除后，这本小说的共享资料、对话记录和子智能体都会一起删除，且不能恢复。`,
    confirmText: "删除",
    cancelText: "取消",
    danger: true,
  });
  if (!ok) return;
  try {
    await api(`/api/novels/${novelId}`, { method: "DELETE", headers: authHeaders() });
    state.novels = await api("/api/novels", { headers: authHeaders() });
    delete state.registries[novelId];
    Object.keys(state.pendingChats).forEach((key) => {
      if (key.startsWith(`${novelId}:`)) delete state.pendingChats[key];
    });
    Object.keys(state.chatPages).forEach((key) => {
      if (key.startsWith(`${novelId}:`)) delete state.chatPages[key];
    });
    if (state.novel && state.novel.id === novelId) {
      resetChapterEdit();
      state.novel = null;
      state.agentId = "main";
      state.view = "chat";
      state.expandedId = "";
      if (state.novels[0]) {
        await selectNovel(state.novels[0].id, "main", false);
      }
    } else if (state.expandedId === novelId) {
      state.expandedId = state.novel ? state.novel.id : "";
    }
    await renderShell();
  } catch (err) {
    setError(err.message);
  }
}

async function createNovel() {
  try {
    const title = document.querySelector("#new-title").value.trim();
    const novel = await api("/api/novels", {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ title }),
    });
    state.novels = await api("/api/novels", { headers: authHeaders() });
    await selectNovel(novel.id, "main");
  } catch (err) {
    setError(err.message);
  }
}

async function renderMain(main) {
  const parts = titleParts();
  main.innerHTML = `
    <div class="chat-head${state.view === "files" && state.novel ? " files-head" : ""}">
      <div class="row head-left">
        <button class="btn ghost mobile-bar" id="open-sidebar" type="button">智能体</button>
        ${state.view === "files" && state.novel ? '<button class="btn ghost files-toggle" id="open-files" type="button">文件</button>' : ""}
        <div class="head-titles">
          ${parts.crumb ? `<div class="head-crumb">${escapeHtml(parts.crumb)}</div>` : ""}
          <h2>${escapeHtml(parts.title)}</h2>
        </div>
      </div>
      <div class="row" id="head-actions"></div>
    </div>
    <div class="chat-body" id="chat-body"></div>
    <div class="composer-wrap ${state.view === "chat" && state.novel ? "" : "hidden"}" id="composer-wrap">
      ${modelTipHtml()}
      <div class="composer">
        <textarea id="chat-input" placeholder="输入你想说的话"></textarea>
        <div class="composer-foot">
          <span class="composer-hint">Enter 发送 · Shift+Enter 换行</span>
          <span class="composer-actions">
            <button class="btn secondary" id="stop-chat" type="button" hidden>停止</button>
            <button class="btn" id="send-chat" type="button">发送</button>
          </span>
        </div>
      </div>
    </div>
    <div class="composer-wrap">
      <div class="error" data-error></div>
    </div>
  `;
  const openBtn = main.querySelector("#open-sidebar");
  if (openBtn) {
    openBtn.addEventListener("click", async () => {
      state.filesOpen = false;
      state.sidebarOpen = !state.sidebarOpen;
      await renderShell();
    });
  }
  const filesBtn = main.querySelector("#open-files");
  if (filesBtn) {
    filesBtn.addEventListener("click", async () => {
      state.sidebarOpen = false;
      state.filesOpen = !state.filesOpen;
      await renderShell();
    });
  }
  const goSettings = main.querySelector("#go-settings");
  if (goSettings) goSettings.addEventListener("click", openSettingsView);
  if (state.view === "settings" || state.view === "market" || state.view === "review") {
    const actions = main.querySelector("#head-actions");
    actions.innerHTML = `<button class="btn secondary small" id="settings-back" type="button">← 返回</button>`;
    actions.querySelector("#settings-back").addEventListener("click", async () => {
      state.view = "chat";
      await renderShell();
    });
  }
  if (state.view === "settings") await renderSettings(main.querySelector("#chat-body"));
  else if (state.view === "market") await renderMarket(main.querySelector("#chat-body"));
  else if (state.view === "review") await renderReview(main.querySelector("#chat-body"));
  else if (!state.novel) renderWelcome(main.querySelector("#chat-body"));
  else if (state.view === "files") await renderFiles(main);
  else if (state.view === "chapters") await renderChapters(main);
  else if (state.view === "workbench") await renderWorkbench(main.querySelector("#chat-body"));
  else if (state.view === "studio") await renderStudio(main.querySelector("#chat-body"));
  else if (state.view === "roundtable") await renderRoundtable(main.querySelector("#chat-body"));
  else if (state.view === "custom") await renderCustom(main.querySelector("#chat-body"));
  else await renderChat(main.querySelector("#chat-body"));
}

function modelTipHtml() {
  if (hasModelKey() && !usingTrial()) return "";
  if (usingTrial() && trialQuotaExhausted()) {
    return `<div class="model-tip" id="model-tip">
      <span>今日试用额度已用完，请在「模型设置」中改用自己的 API Key。</span>
      <button class="btn small" id="go-settings" type="button">去配置</button>
    </div>`;
  }
  if (usingTrial()) {
    const settings = state.settings || {};
    const leftCalls = settings.trial_remaining_calls;
    const leftChars = settings.trial_remaining_chars;
    const left = (typeof leftCalls === "number" && typeof leftChars === "number")
      ? "今天还可试用 " + leftCalls + " 次、" + leftChars + " 字。"
      : "";
    return `<div class="model-tip" id="model-tip">
      <span>可以先试用服务器提供的智谱 GLM-4.7-Flash，不用填写 API Key。${trialLimitText()}。${left}额度用完后请填写自己的 API Key。</span>
      <button class="btn small" id="go-settings" type="button">去配置</button>
    </div>`;
  }
  return `<div class="model-tip" id="model-tip">
    <span>还没有配置大模型，暂时无法发送消息。</span>
    <button class="btn small" id="go-settings" type="button">去配置</button>
  </div>`;
}

function renderWelcome(body) {
  const hasKey = hasModelKey();
  const trial = usingTrial();
  body.innerHTML = `
    <div class="welcome">
      <h2>欢迎使用小说生成助手</h2>
      <p class="welcome-sub">三步开始你的第一本小说。</p>
      <ol class="welcome-steps">
        <li class="welcome-step ${hasKey || trial ? "done" : ""}">
          <span class="welcome-step-no">${hasKey || trial ? "✓" : "1"}</span>
          <div class="welcome-step-body">
            <div class="welcome-step-title">配置大模型 ${hasKey ? '<span class="welcome-step-ok">已配置</span>' : (trial ? '<span class="welcome-step-ok">可试用</span>' : "")}</div>
            <div class="welcome-step-desc">${trial ? "可以先试用服务器提供的智谱 GLM-4.7-Flash，不用填写 API Key。" + trialLimitText() + "。也可以填写自己的 API Key。" : "填写你的 API Key 并选一个模型，之后的写作都由它完成。"}</div>
            ${hasKey ? "" : '<div class="welcome-step-action"><button class="btn" id="welcome-settings" type="button">去配置</button></div>'}
          </div>
        </li>
        <li class="welcome-step">
          <span class="welcome-step-no">2</span>
          <div class="welcome-step-body">
            <div class="welcome-step-title">新建小说</div>
            <div class="welcome-step-desc">起一个书名，系统会自动初始化共享资料和基础子智能体。</div>
            <div class="welcome-create">
              <input id="welcome-title" placeholder="例如：雾港来信" maxlength="80" />
              <button class="btn" id="welcome-create" type="button">创建小说</button>
            </div>
          </div>
        </li>
        <li class="welcome-step">
          <span class="welcome-step-no">3</span>
          <div class="welcome-step-body">
            <div class="welcome-step-title">和主智能体说第一句话</div>
            <div class="welcome-step-desc">告诉它你想写什么，它会安排子智能体写大纲、设定和章节。</div>
          </div>
        </li>
      </ol>
    </div>
  `;
  const go = body.querySelector("#welcome-settings");
  if (go) go.addEventListener("click", openSettingsView);
  const input = body.querySelector("#welcome-title");
  const create = body.querySelector("#welcome-create");
  const submit = async () => {
    const title = input.value.trim();
    if (!title) {
      setError("请先填写小说标题");
      input.focus();
      return;
    }
    create.disabled = true;
    try {
      const novel = await api("/api/novels", {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ title }),
      });
      state.novels = await api("/api/novels", { headers: authHeaders() });
      setError("");
      await selectNovel(novel.id, "main");
    } catch (err) {
      create.disabled = false;
      setError(err.message);
    }
  };
  create.addEventListener("click", submit);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") submit();
  });
}

const AGENT_INTROS = {
  main: {
    greeting: "我是这本书的主智能体，负责统筹整本小说的创作。你可以直接告诉我你想写什么，我会拆解任务并安排合适的子智能体去做。",
    tasks: [
      "调度大纲、世界观、人物设定、分章节写作、审稿等子智能体",
      "安排分章节写作，按大纲逐章推进正文",
      "读写共享资料（大纲、世界观、人物设定、改动记录）和章节文件",
    ],
  },
  outline: {
    greeting: "我是大纲子智能体，负责全书的骨架。",
    tasks: [
      "编写全书大纲、主线冲突和分章安排",
      "根据已有世界观和人物设定调整章节结构，并写回大纲文件",
    ],
  },
  world: {
    greeting: "我是世界观子智能体，负责故事发生的世界。",
    tasks: [
      "设计时代背景、地理、势力和规则",
      "补充重要场所与设定细节，并写回世界观文件",
    ],
  },
  characters: {
    greeting: "我是人物设定子智能体，负责故事里的人。",
    tasks: [
      "设计主要人物的身份、性格、关系和动机",
      "梳理人物成长线，并写回人物设定文件",
    ],
  },
  chapters: {
    greeting: "我是分章节写作子智能体，负责把大纲写成正文。",
    tasks: [
      "按大纲撰写下一章或指定章节的正文",
      "按要求修改已有章节，并写回对应章节文件",
    ],
  },
  review: {
    greeting: "我是审稿子智能体，负责检查书稿里的问题。",
    tasks: [
      "检查前后矛盾、人物不一致和文字问题",
      "指出问题的位置和原因，需要时直接修正并记录改动",
    ],
  },
};

function currentAgentMeta() {
  const registry = (state.novel && state.registries[state.novel.id]) || {};
  if (state.agentId === "main") return registry.main || { name: "小说主智能体", role: "统筹本书创作" };
  return (registry.agents || []).find((item) => item.id === state.agentId) || { name: "智能体", role: "" };
}

function agentIntroHtml() {
  const meta = currentAgentMeta();
  const preset = AGENT_INTROS[state.agentId] || {};
  const name = meta.name || "智能体";
  const role = meta.role || "";
  const greeting = preset.greeting || `我是${name}${role ? `，${role}` : ""}。`;
  const tasks = preset.tasks || [];
  return `
    <div class="agent-intro" id="agent-intro">
      <div class="agent-intro-head">
        <span class="agent-intro-name">${escapeHtml(name)}</span>
        ${role ? `<span class="agent-intro-role">${escapeHtml(role)}</span>` : ""}
      </div>
      <p class="agent-intro-text">${escapeHtml(greeting)}</p>
      ${tasks.length ? `<ul class="agent-intro-tasks">${tasks.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>` : ""}
      <p class="agent-intro-foot">直接在下方的输入框里说出你的需求，就可以开始了。</p>
    </div>
  `;
}

function titleParts() {
  if (state.view === "settings") return { crumb: "", title: "模型设置" };
  if (state.view === "market") return { crumb: "", title: "市场" };
  if (state.view === "review") return { crumb: "", title: "审核" };
  if (!state.novel) return { crumb: "", title: "开始使用" };
  const novelTitle = state.novel.title;
  if (state.view === "workbench") return { crumb: novelTitle, title: "工作台" };
  if (state.view === "studio") return { crumb: novelTitle, title: "设定中心" };
  if (state.view === "roundtable") return { crumb: novelTitle, title: "圆桌会议" };
  if (state.view === "chapters") return { crumb: novelTitle, title: "章节" };
  if (state.view === "files") return { crumb: novelTitle, title: "共享资料" };
  if (state.view === "custom") return { crumb: novelTitle, title: "自建子智能体" };
  const registry = state.registries[state.novel.id] || { agents: [] };
  const agent = state.agentId === "main" ? "主智能体" : ((registry.agents || []).find((item) => item.id === state.agentId) || {}).name;
  return { crumb: novelTitle, title: agent || "智能体" };
}

function currentTitle() {
  const parts = titleParts();
  return [parts.crumb, parts.title].filter(Boolean).join(" · ");
}

function chatKey(novelId, agentId) {
  return `${novelId}:${agentId}`;
}

function currentChatKey() {
  if (!state.novel) return "";
  return chatKey(state.novel.id, state.agentId);
}

function pendingForCurrent() {
  return state.pendingChats[currentChatKey()] || null;
}

// 对话记录只增不减：默认只取最近一页，向上翻历史时再按 before 追加更早的一页。
const CHAT_PAGE_SIZE = 200;

function chatPage(key) {
  if (!state.chatPages[key]) state.chatPages[key] = { messages: [], start: 0, total: 0 };
  return state.chatPages[key];
}

function mergeChatTail(cache, history) {
  const incoming = history.messages || [];
  const total = typeof history.total === "number" ? history.total : (history.start || 0) + incoming.length;
  const tailStart = typeof history.start === "number" ? history.start : Math.max(0, total - incoming.length);
  if (!cache.messages.length || tailStart < cache.start) {
    cache.messages = incoming.slice();
    cache.start = tailStart;
  } else {
    // 保留已经向上翻出来的更早消息，只用新的尾部窗口替换末尾。
    const prefix = cache.messages.slice(0, Math.max(0, tailStart - cache.start));
    cache.messages = prefix.concat(incoming);
    cache.start = tailStart - prefix.length;
  }
  cache.total = total;
  return cache;
}

async function fetchChatTail(novelId, agentId) {
  const key = chatKey(novelId, agentId);
  const history = await api(`/api/novels/${novelId}/chat/${agentId}?limit=${CHAT_PAGE_SIZE}`, {
    headers: authHeaders(),
  });
  const cache = mergeChatTail(chatPage(key), history);
  return { ...history, messages: cache.messages, start: cache.start, total: cache.total };
}

async function fetchChatOlder(novelId, agentId) {
  const key = chatKey(novelId, agentId);
  const cache = chatPage(key);
  if (cache.start <= 0) return null;
  const history = await api(`/api/novels/${novelId}/chat/${agentId}?limit=${CHAT_PAGE_SIZE}&before=${cache.start}`, {
    headers: authHeaders(),
  });
  const incoming = history.messages || [];
  cache.messages = incoming.concat(cache.messages);
  cache.start = typeof history.start === "number" ? history.start : Math.max(0, cache.start - incoming.length);
  if (typeof history.total === "number") cache.total = history.total;
  return { ...history, messages: cache.messages, start: cache.start, total: cache.total };
}

function turnMessages(messages, pending) {
  const list = messages || [];
  if (pending && pending.turnId) {
    return list.filter((item) => item.turn_id === pending.turnId);
  }
  if (pending && typeof pending.beforeCount === "number") {
    return list.slice(pending.beforeCount);
  }
  return [];
}

function historyHasUserMessage(messages, pending) {
  if (!pending) return false;
  return turnMessages(messages, pending).some((item) => item.role === "user" && item.content === pending.message);
}

function historyHasAssistantReply(messages, pending) {
  if (!pending) return false;
  const tail = turnMessages(messages, pending);
  const userIndex = tail.findIndex((item) => item.role === "user");
  if (userIndex < 0) {
    return Boolean(pending.turnId) && tail.some((item) => isFinalAssistant(item));
  }
  return tail.slice(userIndex + 1).some((item) => isFinalAssistant(item));
}

function appendChatBubble(log, item) {
  const bubble = document.createElement("div");
  const isUser = item.role === "user";
  const isSub = !isUser && item.kind === "subagent";
  const isDelegated = isUser && item.kind === "delegated";
  bubble.className = `bubble ${isUser ? "user" : "assistant"}${isSub ? " subagent" : ""}${isDelegated ? " delegated" : ""}`;
  if (isSub && item.agent_name) {
    const label = document.createElement("div");
    label.className = "bubble-label";
    label.textContent = item.agent_name;
    bubble.appendChild(label);
  }
  if (isDelegated) {
    const label = document.createElement("div");
    label.className = "bubble-label";
    label.textContent = "主智能体转交的用户原话";
    bubble.appendChild(label);
  }
  const body = document.createElement("div");
  fillMarkdown(body, item.content || "");
  bubble.appendChild(body);
  log.appendChild(bubble);
  return bubble;
}

function filterLegacyRewriteMessages(messages) {
  // 旧版选区改稿曾写入审稿对话；只隐藏能明确识别的改稿请求和仅含 replacement 的 JSON 结果。
  const LEGACY = "编辑器选区改稿";
  const hide = new Set();
  for (let i = 0; i < messages.length; i++) {
    const item = messages[i];
    if (!item || item.role !== "user" || item.content !== LEGACY) continue;
    hide.add(i);
    const next = messages[i + 1];
    if (!next || next.role !== "assistant") continue;
    if (item.turn_id && next.turn_id && item.turn_id !== next.turn_id) continue;
    try {
      const parsed = JSON.parse(next.content || "");
      if (parsed && typeof parsed === "object" && Object.keys(parsed).length === 1 && typeof parsed.replacement === "string") {
        hide.add(i + 1);
      }
    } catch (err) {
      // 不是 JSON 结果就只隐藏用户那一条。
    }
  }
  return messages.filter((_, index) => !hide.has(index));
}

function paintChatLog(body, history, { keepPosition = false } = {}) {
  const pending = pendingForCurrent();
  const messages = history.messages || [];
  const previousHeight = body.scrollHeight;
  const previousTop = body.scrollTop;
  body.innerHTML = `<div class="chat-log" id="chat-log"></div>`;
  const log = body.querySelector("#chat-log");
  if (history.start > 0) {
    const more = document.createElement("button");
    more.type = "button";
    more.className = "btn secondary small chat-more";
    more.textContent = `加载更早的消息（还有 ${history.start} 条）`;
    more.addEventListener("click", async () => {
      more.disabled = true;
      const novelId = state.novel && state.novel.id;
      const agentId = state.agentId;
      if (!novelId) return;
      try {
        const merged = await fetchChatOlder(novelId, agentId);
        if (!merged) return;
        if (!state.novel || state.novel.id !== novelId || state.agentId !== agentId || state.view !== "chat") return;
        paintChatLog(body, merged, { keepPosition: true });
        syncSendButton();
      } catch (err) {
        more.disabled = false;
        setError(err.message);
      }
    });
    log.appendChild(more);
  }
  const showOptimistic = pending && !historyHasUserMessage(messages, pending);
  if (!messages.length && !showOptimistic) {
    log.innerHTML = agentIntroHtml();
  }
  (state.agentId === "review" ? filterLegacyRewriteMessages(messages) : messages).forEach((item) => appendChatBubble(log, item));
  if (showOptimistic) {
    appendChatBubble(log, { role: "user", content: pending.message });
  }
  const running = pending || history.status === "running";
  if (running && !historyHasAssistantReply(messages, pending || { message: "", turnId: history.turn_id })) {
    const bubble = document.createElement("div");
    bubble.className = "bubble assistant pending";
    bubble.id = "stream-bubble";
    if (pending && pending.streamText) {
      bubble.classList.add("streaming");
      fillMarkdown(bubble, pending.streamText);
    } else {
      bubble.textContent = (pending && pending.progress) || history.progress || "正在生成…";
    }
    log.appendChild(bubble);
  } else if (history.status === "interrupted" && !pending) {
    const bubble = document.createElement("div");
    bubble.className = "bubble assistant pending";
    bubble.textContent = history.progress || "生成可能已中断，请重新发送。";
    log.appendChild(bubble);
  } else if (history.status === "error" && !pending) {
    const bubble = document.createElement("div");
    bubble.className = "bubble assistant pending failed";
    bubble.textContent = `生成失败：${history.error || "请稍后重试"}`;
    log.appendChild(bubble);
  }
  if (keepPosition) {
    // 向上翻历史时保持原来的阅读位置，不要跳回最底部。
    body.scrollTop = body.scrollHeight - previousHeight + previousTop;
  } else {
    body.scrollTop = body.scrollHeight;
  }
}

function syncSendButton() {
  const pending = pendingForCurrent();
  const send = document.querySelector("#send-chat");
  if (send) send.disabled = Boolean(pending);
  const stop = document.querySelector("#stop-chat");
  if (!stop) return;
  stop.hidden = !pending;
  stop.disabled = Boolean(pending && pending.stopping);
  stop.textContent = pending && pending.stopping ? "停止中…" : "停止";
}

async function stopChat() {
  const pending = pendingForCurrent();
  if (!pending || pending.stopping || !state.novel) return;
  const novelId = pending.novelId;
  const agentId = pending.agentId;
  pending.stopping = true;
  syncSendButton();
  setError("正在停止…");
  let turnId = pending.turnId;
  if (!turnId) {
    // 发送接口还没返回 turn_id 时，先读一次对话记录拿到当前轮次编号。
    try {
      const current = await fetchChatTail(novelId, agentId);
      turnId = current.turn_id || "";
      if (turnId) pending.turnId = turnId;
    } catch {
      // 读不到时按下面的提示处理。
    }
  }
  if (!turnId) {
    pending.stopping = false;
    syncSendButton();
    setError("这一轮还没开始生成，请稍后再试。");
    return;
  }
  try {
    await api(`/api/novels/${novelId}/chat/${agentId}/stop`, {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ turn_id: turnId }),
    });
  } catch (err) {
    pending.stopping = false;
    syncSendButton();
    setError(err.message);
  }
}

function parseSseChunk(chunk) {
  const lines = chunk.split("\n");
  const dataLines = [];
  for (const rawLine of lines) {
    const line = rawLine.replace(/\r$/, "");
    if (!line || line.startsWith(":")) continue;
    if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
  }
  if (!dataLines.length) return null;
  try {
    return JSON.parse(dataLines.join("\n"));
  } catch {
    return null;
  }
}

function stopStream(pending) {
  if (!pending) return;
  if (pending.streamAbort) {
    try {
      pending.streamAbort.abort();
    } catch {
      // 已经结束的流忽略
    }
    pending.streamAbort = null;
  }
  pending.streaming = false;
}

function updateStreamingBubble(pending) {
  const body = document.querySelector("#chat-body");
  if (!body) return;
  const bubble = body.querySelector("#stream-bubble");
  if (!bubble) return;
  if (pending.streamText) {
    bubble.classList.add("streaming");
    fillMarkdown(bubble, pending.streamText);
  } else {
    bubble.classList.remove("streaming", "md-body");
    bubble.textContent = pending.progress || "正在生成…";
  }
  body.scrollTop = body.scrollHeight;
}

function appendSubagentBubble(agentName, content) {
  const body = document.querySelector("#chat-body");
  if (!body) return;
  const log = body.querySelector("#chat-log");
  if (!log) return;
  appendChatBubble(log, { role: "assistant", kind: "subagent", agent_name: agentName, content: content || "" });
  const pendingBubble = log.querySelector("#stream-bubble");
  if (pendingBubble) log.appendChild(pendingBubble);
  body.scrollTop = body.scrollHeight;
}

function refreshChatView(novelId, agentId) {
  if (!state.novel || state.novel.id !== novelId || state.agentId !== agentId || state.view !== "chat") return;
  const body = document.querySelector("#chat-body");
  if (!body) return;
  fetchChatTail(novelId, agentId)
    .then((history) => {
      if (!state.novel || state.novel.id !== novelId || state.agentId !== agentId || state.view !== "chat") return;
      state.viewWatchSignature = historySignature(history);
      paintChatLog(body, history);
      syncSendButton();
    })
    .catch(() => {});
}

function handleStreamEvent(key, pending, event) {
  const current = state.pendingChats[key];
  // 已经结束或被新一轮替换的旧连接发来的事件直接忽略。
  if (!current || current !== pending || !event) return;
  const viewing = state.novel && state.novel.id === pending.novelId && state.agentId === pending.agentId && state.view === "chat";
  if (event.type === "snapshot") {
    if (event.turn_id) current.turnId = event.turn_id;
    if (event.progress) current.progress = event.progress;
    if (event.partial) current.streamText = event.partial;
    if (viewing) {
      // 重新拉一次对话记录，补上订阅前已经写入的子智能体中间回复。
      refreshChatView(pending.novelId, pending.agentId);
      updateStreamingBubble(current);
    }
    return;
  }
  if (event.type === "progress") {
    if (event.text) current.progress = event.text;
    if (viewing) updateStreamingBubble(current);
    return;
  }
  if (event.type === "delta") {
    if (event.text) current.streamText = (current.streamText || "") + event.text;
    if (viewing) updateStreamingBubble(current);
    return;
  }
  if (event.type === "subagent") {
    if (viewing) appendSubagentBubble(event.agent_name, event.content);
    return;
  }
  if (event.type === "done") {
    stopStream(current);
    delete state.pendingChats[key];
    stopPollingIfIdle();
    if (viewing) {
      refreshChatView(pending.novelId, pending.agentId);
      setError("");
    }
    syncSendButton();
    return;
  }
  if (event.type === "error") {
    stopStream(current);
    delete state.pendingChats[key];
    stopPollingIfIdle();
    if (viewing) {
      refreshChatView(pending.novelId, pending.agentId);
      setError(event.message || "生成失败，请稍后重试");
    }
    syncSendButton();
    return;
  }
  if (event.type === "cancelled") {
    stopStream(current);
    delete state.pendingChats[key];
    stopPollingIfIdle();
    if (viewing) {
      refreshChatView(pending.novelId, pending.agentId);
      setError("已停止生成，可以重新发送。");
    }
    syncSendButton();
    return;
  }
  if (event.type === "idle") {
    // 没有正在生成的轮次（已经结束或服务重启过）：交给轮询读对话记录来收尾。
    stopStream(current);
    ensurePolling();
    pollPendingChats().catch(() => {});
  }
}

function openChatStream(novelId, agentId, key) {
  const pending = state.pendingChats[key];
  if (!pending || pending.streaming) return;
  if (typeof fetch !== "function" || !window.ReadableStream || !window.TextDecoder) return;
  pending.streaming = true;
  pending.streamText = pending.streamText || "";
  const controller = new AbortController();
  pending.streamAbort = controller;
  const url = `/api/novels/${novelId}/chat/${agentId}/stream`;
  fetch(url, { headers: authHeaders(), signal: controller.signal })
    .then(async (response) => {
      const contentType = response.headers.get("content-type") || "";
      if (!response.ok || !contentType.includes("text/event-stream") || !response.body) {
        throw new Error("stream unavailable");
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let index;
        while ((index = buffer.indexOf("\n\n")) >= 0) {
          const chunk = buffer.slice(0, index);
          buffer = buffer.slice(index + 2);
          const event = parseSseChunk(chunk);
          if (event) handleStreamEvent(key, pending, event);
        }
      }
      const current = state.pendingChats[key];
      if (current === pending && pending.streaming) {
        // 连接正常关闭却没收到结束事件，改用轮询兜底。
        pending.streaming = false;
        ensurePolling();
      }
    })
    .catch(() => {
      const current = state.pendingChats[key];
      if (current === pending && pending.streaming) {
        pending.streaming = false;
        ensurePolling();
      }
    });
}

function pendingNeedsPolling() {
  return Object.values(state.pendingChats).some((pending) => !pending.streaming);
}

function historySignature(history) {
  const messages = history.messages || [];
  const last = messages.length ? messages[messages.length - 1] : null;
  const count = typeof history.total === "number" ? history.total : messages.length;
  return [count, last ? last.time : "", history.status || "", history.progress || "", history.turn_id || "", history.error || ""].join("|");
}

function ensureViewWatch() {
  if (state.viewWatchTimer) return;
  state.viewWatchTimer = setInterval(() => {
    watchCurrentChat().catch(() => {});
  }, 1500);
}

async function watchCurrentChat() {
  // 即使用户没有在这个对话里发送，也要发现主智能体转交过来、正在运行的一轮。
  if (!state.novel || state.view !== "chat" || !state.token) return;
  const novelId = state.novel.id;
  const agentId = state.agentId;
  const key = chatKey(novelId, agentId);
  if (state.pendingChats[key]) return;
  let history;
  try {
    history = await fetchChatTail(novelId, agentId);
  } catch {
    return;
  }
  if (!state.novel || state.novel.id !== novelId || state.agentId !== agentId || state.view !== "chat") return;
  if (state.pendingChats[key]) return;
  if (history.status === "running") {
    const lastUser = [...(history.messages || [])].reverse().find((item) => item.role === "user");
    state.pendingChats[key] = {
      novelId,
      agentId,
      message: lastUser ? lastUser.content : "",
      turnId: history.turn_id || (lastUser && lastUser.turn_id) || "",
      progress: history.progress || "正在生成…",
      notice: "",
      streamText: "",
      delegated: Boolean(lastUser && lastUser.kind === "delegated"),
    };
    openChatStream(novelId, agentId, key);
    ensurePolling();
  }
  const signature = historySignature(history);
  if (signature === state.viewWatchSignature) return;
  state.viewWatchSignature = signature;
  const body = document.querySelector("#chat-body");
  if (body) paintChatLog(body, history);
  syncSendButton();
}

async function renderChat(body) {
  const history = await fetchChatTail(state.novel.id, state.agentId);
  // 等待接口期间页面可能已切换或重新渲染，旧容器作废时直接放弃。
  if (!body.isConnected || !state.novel || state.view !== "chat") return;
  const key = currentChatKey();
  if (history.status === "running" && !state.pendingChats[key]) {
    const lastUser = [...(history.messages || [])].reverse().find((item) => item.role === "user");
    state.pendingChats[key] = {
      novelId: state.novel.id,
      agentId: state.agentId,
      message: lastUser ? lastUser.content : "",
      turnId: history.turn_id || (lastUser && lastUser.turn_id) || "",
      progress: history.progress || "正在生成…",
      notice: "",
      streamText: "",
    };
    openChatStream(state.novel.id, state.agentId, key);
    ensurePolling();
  }
  const pending = state.pendingChats[key];
  if (pending && historyHasAssistantReply(history.messages, pending)) {
    delete state.pendingChats[key];
  }
  state.viewWatchSignature = historySignature(history);
  paintChatLog(body, history);
  ensureViewWatch();
  const send = document.querySelector("#send-chat");
  const stop = document.querySelector("#stop-chat");
  const input = document.querySelector("#chat-input");
  send.addEventListener("click", sendChat);
  if (stop) stop.addEventListener("click", stopChat);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      sendChat();
    }
  });
  syncSendButton();
  if (pendingForCurrent() && pendingForCurrent().notice) setError(pendingForCurrent().notice);
}

function ensurePolling() {
  if (state.pollTimer) return;
  if (!pendingNeedsPolling()) return;
  state.pollTimer = setInterval(() => {
    pollPendingChats().catch(() => {});
  }, 1500);
}

function stopPollingIfIdle() {
  if (pendingNeedsPolling()) return;
  if (state.pollTimer) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
}

async function pollPendingChats() {
  const entries = Object.entries(state.pendingChats);
  for (const [key, pending] of entries) {
    if (pending.streaming) continue;
    let history;
    try {
      history = await fetchChatTail(pending.novelId, pending.agentId);
    } catch {
      continue;
    }
    if (history.status === "running" && history.turn_id) pending.turnId = history.turn_id;
    if (history.progress && history.status === "running") pending.progress = history.progress;
    const replied = historyHasAssistantReply(history.messages, pending);
    const failed = history.status === "error" && Boolean(history.turn_id) && (
      (pending.turnId && history.turn_id === pending.turnId) ||
      (typeof pending.beforeCount === "number" && history.turn_id !== pending.previousTurnId)
    );
    const interrupted = history.status === "interrupted";
    const cancelled = history.status === "cancelled";
    if (replied || failed || interrupted || cancelled) {
      delete state.pendingChats[key];
      if (failed && history.error) pending.notice = history.error;
      if (interrupted) pending.notice = history.progress || "生成可能已中断，请重新发送。";
      if (cancelled) pending.notice = "已停止生成，可以重新发送。";
    }
    const viewing = state.novel && state.novel.id === pending.novelId && state.agentId === pending.agentId && state.view === "chat";
    if (viewing) {
      const body = document.querySelector("#chat-body");
      if (body) paintChatLog(body, history);
      syncSendButton();
      if (failed && history.error) setError(history.error);
      else if (interrupted) setError(history.progress || "生成可能已中断，请重新发送。");
      else if (cancelled) setError("已停止生成，可以重新发送。");
      else if (replied) setError("");
      else if (pending.notice && state.pendingChats[key]) setError(pending.notice);
    }
  }
  stopPollingIfIdle();
}

function showPendingLocally(message) {
  const body = document.querySelector("#chat-body");
  if (!body) return;
  const log = body.querySelector("#chat-log") || body;
  const empty = log.querySelector(".agent-intro, .empty");
  if (empty) empty.remove();
  if (!body.querySelector("#chat-log")) {
    body.innerHTML = `<div class="chat-log" id="chat-log"></div>`;
  }
  const target = body.querySelector("#chat-log");
  appendChatBubble(target, { role: "user", content: message });
  const pending = document.createElement("div");
  pending.className = "bubble assistant pending";
  pending.id = "stream-bubble";
  pending.textContent = "正在生成…";
  target.appendChild(pending);
  body.scrollTop = body.scrollHeight;
}

async function sendChat() {
  const input = document.querySelector("#chat-input");
  const message = input.value.trim();
  if (!message || !state.novel) return;
  if (!canUseModel()) {
    if (usingTrial() && trialQuotaExhausted()) {
      setError("今日试用额度已用完，请在「模型设置」中填写自己的 API Key。");
    } else {
      setError("还没有配置大模型，请先点击上方「去配置」填写 API Key。");
    }
    return;
  }
  const key = currentChatKey();
  if (state.pendingChats[key]) return;
  const novelId = state.novel.id;
  const agentId = state.agentId;
  state.pendingChats[key] = {
    novelId,
    agentId,
    message,
    turnId: "",
    previousTurnId: "",
    beforeCount: null,
    progress: "正在生成…",
    notice: "",
    streamText: "",
  };
  input.value = "";
  setError("");
  showPendingLocally(message);
  syncSendButton();
  try {
    const before = await fetchChatTail(novelId, agentId);
    if (state.pendingChats[key]) {
      state.pendingChats[key].beforeCount = (before.messages || []).length;
      state.pendingChats[key].previousTurnId = before.turn_id || "";
    }
  } catch {
    // 读不到发送前的记录时，仍继续提交，完成后再靠本次返回或刷新显示。
  }
  try {
    const result = await api(`/api/novels/${novelId}/chat`, {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ agent_id: agentId, message }),
    });
    // 后台生成：发送接口只表示已接收。接着用 SSE 接收进度和逐段回复，失败时回退轮询。
    if (result && result.turn_id && state.pendingChats[key]) state.pendingChats[key].turnId = result.turn_id;
    openChatStream(novelId, agentId, key);
    ensurePolling();
  } catch (err) {
    const gateway = err.gateway || err.name === "TypeError";
    if (gateway) {
      const pending = state.pendingChats[key];
      if (pending) {
        pending.notice = "正在生成，页面等待超时了。后台可能仍在继续，完成后会显示回复；也可以稍后刷新查看。";
        if (state.novel && state.novel.id === novelId && state.agentId === agentId && state.view === "chat") {
          setError(pending.notice);
        }
      }
      openChatStream(novelId, agentId, key);
      ensurePolling();
      return;
    }
    stopStream(state.pendingChats[key]);
    delete state.pendingChats[key];
    stopPollingIfIdle();
    if (state.novel && state.novel.id === novelId && state.agentId === agentId && state.view === "chat") {
      await renderShell();
      setError(err.status === 409 ? (err.message || "这个对话正在生成中，请等当前回复完成后再发送。") : err.message);
      const again = document.querySelector("#chat-input");
      if (again && !again.value) again.value = message;
    }
  }
}

function formatNumber(value) {
  return Number(value || 0).toLocaleString("zh-CN");
}

function encodePath(path) {
  return String(path || "").split("/").map(encodeURIComponent).join("/");
}

async function startChapterCardTask(number, action, revision = "") {
  const novelId = state.novel.id;
  const suffix = action === "generate" ? "" : `/${action}`;
  const result = await api(`/api/novels/${novelId}/studio/chapters/${number}/card${suffix}`, {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: action === "generate" ? undefined : JSON.stringify({ revision }),
  });
  const agentId = "chapters";
  const key = chatKey(novelId, agentId);
  state.agentId = agentId;
  state.view = "chat";
  state.chapterPath = "";
  state.pendingChats[key] = { novelId, agentId, message: result.message || "", turnId: result.turn_id,
    progress: "正在处理章节卡…", notice: "", streamText: "" };
  await renderShell();
  openChatStream(novelId, agentId, key);
  ensurePolling();
}

const CARD_STATUS_LABELS = {
  planned: "待确认", confirmed: "待写", draft: "初稿（未审稿）",
  backfill_pending: "核对中", backfill_failed: "核对未完成", reviewed: "已审稿",
};
const CARD_PILL_STATUS = {
  planned: "planned", confirmed: "planned", draft: "draft",
  backfill_pending: "warn", backfill_failed: "warn", reviewed: "reviewed", written: "written",
};

function chapterStatusMeta(status) {
  const pill = CARD_PILL_STATUS[status] || "planned";
  return { pill, label: CARD_STATUS_LABELS[status] || CHAPTER_STATUS_LABELS[status] || status || "未写" };
}

function chapterCardEffectiveStatus(card) {
  if (card.stale && card.status !== "backfill_failed" && card.status !== "backfill_pending") {
    return "backfill_pending";
  }
  return card.status;
}

function cardDisplayStatus(card, hasBody) {
  if (!card) return "written";
  // 已有正文但卡片还停在计划状态（例如用户直接手写），按初稿展示。
  if (hasBody && (card.status === "planned" || card.status === "confirmed")) return "draft";
  return card.status;
}

function chapterCardHtml(card, options = {}) {
  const line = (label, value) => `<p><b>${label}：</b>${escapeHtml(Array.isArray(value) ? value.join("；") : String(value || "暂无"))}</p>`;
  const actual = card.backfill;
  const effective = options.hasBody && (card.status === "planned" || card.status === "confirmed")
    ? "draft" : chapterCardEffectiveStatus(card);
  const meta = chapterStatusMeta(effective);
  const staleNote = card.status === "backfill_pending" || (card.stale && card.status !== "backfill_failed")
    ? '<span class="chapter-card-stale">正在自动核对正文…</span>'
    : "";
  const canWrite = card.status === "planned" || card.status === "confirmed";
  const canRetry = card.status === "backfill_failed";
  const actionButton = canWrite || canRetry
    ? `<button class="btn secondary" type="button" data-card-action="${escapeHtml(card.revision || "")}" data-card-number="${card.chapter}">${canRetry ? "重新核对" : "确认卡片后开始写作"}</button>`
    : "";
  const actualHtml = actual
    ? line("目标达成", actual.goal_outcome || actual.summary) + line("冲突结果", actual.conflict_outcome)
      + line("伏笔状态", actual.foreshadowing_outcome) + line("实际字数", actual.words)
    : `<p class="muted">${meta.label === "核对中" ? "正在自动核对…" : "尚未核对"}</p>`;
  return `<details class="progress-card chapter-writing-card"${options.open ? " open" : ""}>
    <summary class="chapter-card-summary">
      <span class="chapter-card-title">第${card.chapter}章写作卡 · ${escapeHtml(card.title)}</span>
      ${statusPill(meta.pill, meta.label)}
      ${staleNote}
    </summary>
    <div class="chapter-card-body">
      <div class="chapter-card-cols">
        <div class="chapter-card-col">
          <h4>${card.plan_source === "retrospective" ? "已有正文后的对照计划" : "写前计划"}</h4>
          ${line("目标字数", card.target_words)}${line("目标", card.goal)}${line("冲突", card.conflict)}
          ${line("人物", card.characters)}${line("伏笔", card.foreshadowing)}${line("关键场景", card.scenes)}
        </div>
        <div class="chapter-card-col">
          <h4>计划核对</h4>
          ${actualHtml}
        </div>
      </div>
      ${card.error ? `<p class="error">${escapeHtml(card.error)}</p>` : ""}
      ${actionButton}
    </div>
  </details>`;
}

function bindChapterCards(root, cards, chapters) {
  root.querySelectorAll("[data-card-action]").forEach((btn) => {
    const card = cards.find((item) => item.chapter === Number(btn.dataset.cardNumber));
    if (!card) return;
    const exists = chapters.some((item) => item.path === card.filename);
    if (!exists) {
      btn.textContent = "确认卡片后开始写作";
      btn.addEventListener("click", async () => {
        if (!await confirmDialog({ title: "确认卡片后开始写作",
          message: "确认以上写前计划？确认后将按卡片写作，写完后会自动核对实际结果。",
          confirmText: "确认并开始写作", cancelText: "取消" })) return;
        btn.disabled = true;
        try { await startChapterCardTask(card.chapter, "write", card.revision); }
        catch (err) { btn.disabled = false; setError(err.message); }
      });
      return;
    }
    if (card.status !== "backfill_failed") {
      btn.remove();
      return;
    }
    btn.textContent = "重新核对";
    btn.addEventListener("click", async () => {
      if (!await confirmDialog({ title: "重新核对",
        message: "AI 将重新核对当前正文与写前计划，更新目标达成、冲突结果与伏笔状态。",
        confirmText: "重新核对", cancelText: "取消" })) return;
      btn.disabled = true;
      try { await startChapterCardTask(card.chapter, "backfill", card.revision); }
      catch (err) { btn.disabled = false; setError(err.message); }
    });
  });
}

function stopChapterPolling() {
  if (state.chapterPollTimer) {
    clearTimeout(state.chapterPollTimer);
    state.chapterPollTimer = null;
  }
}

function chapterCardsPending(cards) {
  return (cards || []).some((card) => card.status === "backfill_pending"
    || (card.stale && card.status !== "backfill_failed"));
}

function scheduleChapterRefresh(info) {
  stopChapterPolling();
  if (!chapterCardsPending(info && info.cards)) return;
  const novelId = state.novel && state.novel.id;
  if (!novelId || state.view !== "chapters") return;
  state.chapterPollTimer = setTimeout(async () => {
    state.chapterPollTimer = null;
    if (!state.novel || state.novel.id !== novelId || state.view !== "chapters") return;
    let fresh;
    try {
      fresh = await api(`/api/novels/${novelId}/chapters`, { headers: authHeaders() });
    } catch {
      return;
    }
    if (!state.novel || state.novel.id !== novelId || state.view !== "chapters") return;
    if (state.chapterEditing || state.chapterHistoryOpen) {
      scheduleChapterRefresh(fresh);
      return;
    }
    if (state.chapterPath) {
      const chapter = (fresh.chapters || []).find((item) => item.path === state.chapterPath);
      const card = (chapter && chapter.card)
        || (fresh.cards || []).find((item) => item.filename === state.chapterPath) || null;
      const holder = document.querySelector("#reader-card");
      if (holder && card) {
        const details = holder.querySelector("details");
        const open = details ? details.open : !chapter;
        holder.innerHTML = chapterCardHtml(card, { open, hasBody: Boolean(chapter) });
        bindChapterCards(holder, fresh.cards || [], fresh.chapters || []);
      }
      scheduleChapterRefresh(fresh);
      return;
    }
    await renderShell();
  }, 2000);
}

function chapterRows(info) {
  const chapters = info.chapters || [];
  const cards = info.cards || [];
  const byPath = {};
  cards.forEach((card) => { if (card.filename) byPath[card.filename] = card; });
  const rows = chapters.map((chapter) => ({
    number: chapter.number,
    path: chapter.path,
    title: chapter.title,
    name: chapter.name,
    words: chapter.words,
    updated_at: chapter.updated_at,
    hasFile: true,
    card: chapter.card || byPath[chapter.path] || cards.find((card) => card.chapter === chapter.number) || null,
  }));
  const paths = new Set(chapters.map((chapter) => chapter.path));
  cards.forEach((card) => {
    if (card.filename && paths.has(card.filename)) return;
    rows.push({
      number: card.chapter,
      path: card.filename,
      title: `第${card.chapter}章 ${card.title}`,
      name: `第${card.chapter}章`,
      words: 0,
      updated_at: "",
      hasFile: false,
      card,
    });
  });
  rows.sort((a, b) => {
    const na = typeof a.number === "number" ? a.number : Number.MAX_SAFE_INTEGER;
    const nb = typeof b.number === "number" ? b.number : Number.MAX_SAFE_INTEGER;
    return na - nb || String(a.title).localeCompare(String(b.title), "zh-CN");
  });
  return rows;
}

function openTextPromptDialog({ id, title, label, value = "", placeholder = "", confirmText = "确定", maxLength = 120, onSubmit }) {
  closeExistingModal(`#${id}`);
  const mask = $(
    `<div class="modal-mask" id="${escapeHtml(id)}" role="dialog" aria-modal="true" aria-label="${escapeHtml(title)}">
      <div class="modal-card stack">
        <h3>${escapeHtml(title)}</h3>
        <label class="field-label">${escapeHtml(label)}
          <input id="${escapeHtml(id)}-input" type="text" maxlength="${maxLength}" value="${escapeHtml(value)}" placeholder="${escapeHtml(placeholder)}" />
        </label>
        <div class="error" data-dialog-error></div>
        <div class="row modal-actions">
          <button class="btn secondary" id="${escapeHtml(id)}-cancel" type="button">取消</button>
          <button class="btn" id="${escapeHtml(id)}-ok" type="button">${escapeHtml(confirmText)}</button>
        </div>
      </div>
    </div>`
  );
  document.body.appendChild(mask);
  const input = mask.querySelector(`#${id}-input`);
  const okBtn = mask.querySelector(`#${id}-ok`);
  const errNode = mask.querySelector("[data-dialog-error]");
  const onKey = (event) => {
    if (event.key === "Escape") close();
    if (event.key === "Enter" && document.activeElement === input) {
      event.preventDefault();
      void submit();
    }
  };
  const close = () => {
    document.removeEventListener("keydown", onKey);
    mask.remove();
  };
  const submit = async () => {
    if (okBtn.disabled) return;
    okBtn.disabled = true;
    errNode.textContent = "";
    try {
      await onSubmit(input.value.trim());
      close();
    } catch (err) {
      if (!mask.isConnected) return;
      errNode.textContent = err.message || "操作失败";
      okBtn.disabled = false;
    }
  };
  mask._close = close;
  document.addEventListener("keydown", onKey);
  mask.addEventListener("click", (event) => {
    if (event.target === mask) close();
  });
  mask.querySelector(`#${id}-cancel`).addEventListener("click", close);
  okBtn.addEventListener("click", () => { void submit(); });
  input.focus();
  input.select();
}

function openChapterCreateDialog() {
  const novelId = state.novel && state.novel.id;
  if (!novelId) return;
  openTextPromptDialog({
    id: "chapter-create-dialog",
    title: "新建章节",
    label: "章节标题（可留空，默认「第N章」）",
    placeholder: "例如：启程",
    confirmText: "创建并开始写作",
    onSubmit: async (title) => {
      const result = await api(`/api/novels/${novelId}/chapters`, {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ title }),
      });
      if (!state.novel || state.novel.id !== novelId) return;
      state.chapterPath = result.chapter.path;
      state.chapterEditing = true;
      state.chapterDraft = result.content;
      state.chapterOriginal = result.content;
      state.chapterMtime = typeof result.chapter.mtime === "number" ? result.chapter.mtime : 0;
      state.chapterAutosaved = false;
      state.chapterHistoryOpen = false;
      state.chapterHistoryPreview = "";
      await renderShell();
      showToast(`已新建${result.chapter.title || result.chapter.name}`);
    },
  });
}

function openChapterRenameDialog(chapter) {
  const novelId = state.novel && state.novel.id;
  if (!novelId || !chapter) return;
  openTextPromptDialog({
    id: "chapter-rename-dialog",
    title: "重命名章节",
    label: "章节标题",
    value: chapter.title || chapter.name,
    confirmText: "保存标题",
    onSubmit: async (title) => {
      if (!title) throw new Error("章节标题不能为空");
      await api(`/api/novels/${novelId}/chapters/rename`, {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ path: chapter.path, title, base_mtime: chapter.mtime }),
      });
      if (!state.novel || state.novel.id !== novelId) return;
      await renderShell();
      showToast("章节标题已更新");
    },
  });
}

async function deleteChapterFile(chapter, card) {
  const novelId = state.novel && state.novel.id;
  if (!novelId || !chapter) return;
  const ok = await confirmDialog({
    title: "删除章节",
    message: `确定删除「${chapter.title || chapter.name}」吗？正文${card ? "和这一章的写作卡" : ""}会一起删除，历史版本仍会保留，重新创建同名章节后可找回。`,
    confirmText: "删除",
    cancelText: "取消",
    danger: true,
  });
  if (!ok) return;
  try {
    const query = `path=${encodeURIComponent(chapter.path)}${typeof chapter.mtime === "number" ? `&base_mtime=${encodeURIComponent(String(chapter.mtime))}` : ""}`;
    await api(`/api/novels/${novelId}/chapters?${query}`, { method: "DELETE", headers: authHeaders() });
    if (!state.novel || state.novel.id !== novelId) return;
    resetChapterEdit();
    state.chapterPath = "";
    await renderShell();
    showToast(`已删除${chapter.title || chapter.name}`);
  } catch (err) {
    setError(err.message);
  }
}

async function renderChapters(main) {
  const info = await api(`/api/novels/${state.novel.id}/chapters`, { headers: authHeaders() });
  if (!main.isConnected) return;
  const body = main.querySelector("#chat-body");
  const actions = main.querySelector("#head-actions");
  actions.innerHTML = "";
  if (state.chapterPath) {
    if (state.chapterEditing) {
      renderChapterEditor(body, info, state.chapterPath);
    } else if (state.chapterHistoryOpen) {
      await renderChapterHistory(body, info, state.chapterPath);
    } else {
      await renderChapterReader(body, info, state.chapterPath);
    }
    if (!state.chapterEditing && !state.chapterHistoryOpen) scheduleChapterRefresh(info);
    return;
  }
  const rows = chapterRows(info);
  const plannedRows = rows.filter((row) => !row.hasFile).length;
  const nextCard = (info.cards || []).find((card) => card.chapter === info.next_number);
  if (nextCard) {
    actions.innerHTML = `<button class="btn secondary" id="new-chapter" type="button">新建章节</button><button class="btn" id="open-next-card" type="button">查看第${info.next_number}章写作卡</button>`;
  } else {
    actions.innerHTML = `<button class="btn secondary" id="new-chapter" type="button">新建章节</button><button class="btn" id="continue-next" type="button">续写${escapeHtml(info.next_title)}</button><button class="btn secondary" id="generate-card" type="button">生成第${info.next_number}章写作卡</button>`;
  }
  const target = info.target_words || 0;
  const percent = target > 0 ? Math.min(100, Math.round((info.total_words / target) * 100)) : 0;
  const progressText = target > 0
    ? `${formatNumber(info.total_words)} / ${formatNumber(target)} 字`
    : `${formatNumber(info.total_words)} 字`;
  body.innerHTML = `
    <div class="panel-page chapters-page">
      <section class="progress-card">
        <div class="progress-head">
          <div class="progress-title">写作进度</div>
          <div class="progress-num" id="progress-num">${progressText}</div>
        </div>
        <div class="progress-track"><div class="progress-fill" id="progress-fill" style="width:${percent}%"></div></div>
        <div class="progress-bottom">
          <div class="progress-meta muted">
            ${target > 0 ? `已完成 ${percent}%，共 ${info.count} 章，距目标还差 ${formatNumber(Math.max(0, target - info.total_words))} 字` : `共 ${info.count} 章，设置目标字数后可查看完成进度`}
          </div>
          <form class="target-form" id="target-form">
            <label class="inline-label">目标字数
              <input id="target-words" type="number" min="0" max="10000000" step="1000" value="${target || ""}" placeholder="例如 100000" />
            </label>
            <button class="btn secondary" type="submit">保存目标</button>
          </form>
        </div>
      </section>
      <div class="list-title">
        <span>章节 · 共 ${rows.length} 章${plannedRows ? `（${plannedRows} 章待写）` : ""}</span>
        <span class="muted">每章的计划、状态与正文都在同一条里，点击查看详情。</span>
      </div>
      <div class="chapter-list" id="chapter-list"></div>
    </div>
  `;
  const list = body.querySelector("#chapter-list");
  if (!rows.length) {
    list.innerHTML = `<div class="empty chapter-empty">还没有章节。点击右上角「新建章节」自己开始写，或点「续写${escapeHtml(info.next_title)}」让写作智能体写第一章，也可以在对话里让主智能体安排分章节写作。</div>`;
  } else {
    rows.forEach((row) => {
      const meta = row.hasFile
        ? `${row.name} · ${formatNumber(row.words)} 字 · ${row.updated_at}`
        : `待写 · 目标 ${formatNumber(row.card && row.card.target_words)} 字`;
      const pill = chapterStatusMeta(cardDisplayStatus(row.card, row.hasFile));
      const goal = !row.hasFile && row.card && row.card.goal
        ? `<span class="chapter-item-goal">${escapeHtml(row.card.goal)}</span>` : "";
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `chapter-item${row.hasFile ? "" : " is-planned"}`;
      btn.innerHTML = `
        <span class="chapter-item-main">
          <span class="chapter-item-title">${escapeHtml(row.title)}</span>
          <span class="chapter-item-meta">${escapeHtml(meta)}</span>
          ${goal}
        </span>
        <span class="chapter-item-side">${statusPill(pill.pill, pill.label)}<span class="chapter-item-arrow">›</span></span>
      `;
      btn.addEventListener("click", async () => {
        state.chapterPath = row.path;
        state.chapterHistoryOpen = false;
        state.chapterHistoryPreview = "";
        await renderShell();
      });
      list.appendChild(btn);
    });
  }
  body.querySelector("#target-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const raw = body.querySelector("#target-words").value.trim();
    const value = raw === "" ? 0 : Number(raw);
    if (!Number.isInteger(value) || value < 0 || value > 10000000) {
      setError("目标字数需为 0 到 10000000 之间的整数");
      return;
    }
    try {
      await api(`/api/novels/${state.novel.id}/chapters/settings`, {
        method: "PUT",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ target_words: value }),
      });
      setError("");
      await renderShell();
    } catch (err) {
      setError(err.message);
    }
  });
  const openNext = actions.querySelector("#open-next-card");
  if (openNext) {
    openNext.addEventListener("click", async () => {
      state.chapterPath = nextCard.filename;
      state.chapterHistoryOpen = false;
      state.chapterHistoryPreview = "";
      await renderShell();
    });
  }
  const generateBtn = actions.querySelector("#generate-card");
  if (generateBtn) {
    generateBtn.addEventListener("click", async () => {
      generateBtn.disabled = true;
      try { await startChapterCardTask(info.next_number, "generate"); }
      catch (err) { generateBtn.disabled = false; setError(err.message); }
    });
  }
  const newChapterBtn = actions.querySelector("#new-chapter");
  if (newChapterBtn) newChapterBtn.addEventListener("click", openChapterCreateDialog);
  const continueBtn = actions.querySelector("#continue-next");
  scheduleChapterRefresh(info);
  if (!continueBtn) return;
  continueBtn.addEventListener("click", async () => {
    continueBtn.disabled = true;
    try {
      const result = await api(`/api/novels/${state.novel.id}/chapters/next`, {
        method: "POST",
        headers: authHeaders(),
      });
      const novelId = state.novel.id;
      const agentId = result.agent_id || "chapters";
      const key = chatKey(novelId, agentId);
      state.agentId = agentId;
      state.view = "chat";
      state.chapterPath = "";
      state.pendingChats[key] = {
        novelId,
        agentId,
        message: result.message || "",
        turnId: result.turn_id || "",
        progress: `正在续写${result.chapter || "下一章"}…`,
        notice: "",
        streamText: "",
      };
      await renderShell();
      openChatStream(novelId, agentId, key);
      ensurePolling();
    } catch (err) {
      continueBtn.disabled = false;
      setError(err.message);
    }
  });
}

async function renderChapterReader(body, info, path) {
  const chapter = (info.chapters || []).find((item) => item.path === path);
  const card = chapter && chapter.card
    ? chapter.card
    : (info.cards || []).find((item) => item.filename === path) || null;
  const heading = chapter ? chapter.title : (card ? `第${card.chapter}章 ${card.title}` : "");
  body.innerHTML = `
    <div class="panel-page chapters-page reader-page">
      <div class="chapter-reader-head row">
        <button class="btn secondary" id="back-chapters" type="button">← 返回章节列表</button>
        <span class="chapter-reader-title">${escapeHtml(heading)}</span>
        <div class="tool-right">
          <button class="btn ghost" id="download-chapter" type="button">下载本章</button>
          <button class="btn ghost" id="history-chapter" type="button" disabled>历史</button>
          <button class="btn ghost" id="rename-chapter" type="button"${chapter ? "" : " hidden"}>重命名</button>
          <button class="btn ghost danger-ghost" id="delete-chapter" type="button"${chapter ? "" : " hidden"}>删除</button>
          <button class="btn" id="edit-chapter" type="button" disabled>编辑</button>
        </div>
      </div>
      <div id="reader-card">${card ? chapterCardHtml(card, { open: !chapter, hasBody: Boolean(chapter) }) : ""}</div>
      ${chapter && !card && chapter.number ? '<button class="btn secondary" id="reader-generate-card" type="button">为本章生成对照卡</button>' : ""}
      <article class="file-article md-body" id="chapter-reader">正在读取…</article>
      <div class="error" data-error></div>
    </div>
  `;
  body.querySelector("#back-chapters").addEventListener("click", async () => {
    state.chapterPath = "";
    state.chapterHistoryOpen = false;
    state.chapterHistoryPreview = "";
    await renderShell();
  });
  const downloadBtn = body.querySelector("#download-chapter");
  const editBtn = body.querySelector("#edit-chapter");
  const historyBtn = body.querySelector("#history-chapter");
  const reader = body.querySelector("#chapter-reader");
  bindChapterCards(body, info.cards || [], info.chapters || []);
  if (!chapter && !card) {
    reader.textContent = "章节不存在或已被删除。";
    return;
  }
  const readerGenerate = body.querySelector("#reader-generate-card");
  if (readerGenerate) readerGenerate.addEventListener("click", async () => {
    readerGenerate.disabled = true;
    try { await startChapterCardTask(chapter.number, "generate"); }
    catch (err) { readerGenerate.disabled = false; setError(err.message); }
  });
  if (!chapter) {
    reader.innerHTML = `<div class="empty chapter-empty">这一章还没有正文。确认写作卡后开始写作，写完后正文会显示在这里。</div>`;
    return;
  }
  downloadBtn.addEventListener("click", () => downloadChapter(chapter));
  const renameBtn = body.querySelector("#rename-chapter");
  const deleteBtn = body.querySelector("#delete-chapter");
  if (renameBtn) renameBtn.addEventListener("click", () => openChapterRenameDialog(chapter));
  if (deleteBtn) deleteBtn.addEventListener("click", () => deleteChapterFile(chapter, card));
  historyBtn.disabled = false;
  historyBtn.addEventListener("click", async () => {
    state.chapterHistoryOpen = true;
    state.chapterHistoryPreview = "";
    await renderShell();
  });
  let rawContent = "";
  try {
    const file = await api(`/api/novels/${state.novel.id}/files/${encodePath(path)}`, { headers: authHeaders() });
    if (!reader.isConnected) return;
    rawContent = file.content || "";
    fillMarkdown(reader, rawContent);
  } catch (err) {
    if (!reader.isConnected) return;
    reader.textContent = err.message || "读取章节失败";
    return;
  }
  editBtn.disabled = false;
  editBtn.addEventListener("click", async () => {
    const novelId = state.novel.id;
    const local = readLocalDraft(novelId, path);
    let draft = rawContent;
    if (local && local.content !== rawContent && local.original === rawContent) {
      const restore = await confirmDialog({
        title: "恢复未保存的草稿",
        message: "检测到上次离开编辑时还有未保存到服务器的草稿，要恢复吗？",
        confirmText: "恢复草稿",
        cancelText: "丢弃草稿",
      });
      if (restore) draft = local.content;
      else clearLocalDraft(novelId, path);
    } else if (local) {
      clearLocalDraft(novelId, path);
    }
    if (!state.novel || state.novel.id !== novelId || state.chapterPath !== path) return;
    state.chapterEditing = true;
    state.chapterDraft = draft;
    state.chapterOriginal = rawContent;
    state.chapterMtime = typeof chapter.mtime === "number" ? chapter.mtime : 0;
    state.chapterAutosaved = false;
    await renderShell();
  });
}

function chapterEditDirty() {
  return state.chapterEditing && state.chapterDraft !== state.chapterOriginal;
}

async function confirmDiscardChapterEdit() {
  if (!state.chapterEditing) return true;
  if (chapterEditDirty()) {
    const ok = await confirmDialog({
      title: "放弃修改",
      message: "章节还有未保存的修改，确定放弃吗？",
      confirmText: "放弃修改",
      cancelText: "继续编辑",
      danger: true,
    });
    if (!ok) return false;
    clearLocalDraft(state.novel && state.novel.id, state.chapterPath);
    return true;
  }
  // 已自动保存但还没触发写作卡核对：离开前用一次普通保存收尾，让核对跟上最新正文。
  if (state.chapterAutosaved) await flushChapterCheck();
  return true;
}

async function flushChapterCheck() {
  const novelId = state.novel && state.novel.id;
  const path = state.chapterPath;
  if (!novelId || !path || !state.chapterEditing) return;
  try {
    await api(`/api/novels/${novelId}/chapters/content`, {
      method: "PUT",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({
        path,
        content: state.chapterDraft,
        base_mtime: state.chapterMtime,
        base_content: state.chapterOriginal,
        autosave: false,
      }),
    });
  } catch {
    // 收尾触发核对失败不影响离开编辑，下次保存会再次触发。
  }
  state.chapterAutosaved = false;
}

function resetChapterEdit() {
  if (state.chapterSaveTimer) {
    clearTimeout(state.chapterSaveTimer);
    state.chapterSaveTimer = null;
  }
  state.chapterEditing = false;
  state.chapterDraft = "";
  state.chapterOriginal = "";
  state.chapterMtime = 0;
  state.chapterAutosaved = false;
  state.chapterHistoryOpen = false;
  state.chapterHistoryPreview = "";
  document.body.classList.remove("focus-mode");
}

const EDITOR_PREFS_KEY = "editor-prefs";
const EDITOR_PREF_DEFAULTS = { fontSize: 17, lineHeight: 1.9, paper: "theme" };
const EDITOR_FONT_SIZES = [15, 16, 17, 18, 20, 22];
const EDITOR_LINE_HEIGHTS = [1.6, 1.8, 1.9, 2.0, 2.2];
const EDITOR_PAPERS = ["theme", "paper", "white", "night"];

function readEditorPrefs() {
  try {
    const raw = JSON.parse(localStorage.getItem(EDITOR_PREFS_KEY) || "{}");
    return {
      fontSize: EDITOR_FONT_SIZES.includes(Number(raw.fontSize)) ? Number(raw.fontSize) : EDITOR_PREF_DEFAULTS.fontSize,
      lineHeight: EDITOR_LINE_HEIGHTS.includes(Number(raw.lineHeight)) ? Number(raw.lineHeight) : EDITOR_PREF_DEFAULTS.lineHeight,
      paper: EDITOR_PAPERS.includes(raw.paper) ? raw.paper : EDITOR_PREF_DEFAULTS.paper,
    };
  } catch {
    return { ...EDITOR_PREF_DEFAULTS };
  }
}

function writeEditorPrefs(prefs) {
  try {
    localStorage.setItem(EDITOR_PREFS_KEY, JSON.stringify(prefs));
  } catch {
    // 隐私模式等无法写入时，只在本次编辑生效。
  }
}

function applyEditorPrefs(wrap, prefs) {
  if (!wrap) return;
  const host = wrap.closest(".editor-main") || wrap;
  host.style.setProperty("--ed-size", `${prefs.fontSize}px`);
  host.style.setProperty("--ed-line", String(prefs.lineHeight));
  wrap.style.setProperty("--ed-size", `${prefs.fontSize}px`);
  wrap.style.setProperty("--ed-line", String(prefs.lineHeight));
  wrap.classList.remove("paper-paper", "paper-white", "paper-night");
  if (prefs.paper !== "theme") wrap.classList.add(`paper-${prefs.paper}`);
}

function draftStorageKey(novelId, path) {
  return `chapter-draft:${novelId || ""}:${path || ""}`;
}

function readLocalDraft(novelId, path) {
  if (!novelId || !path) return null;
  try {
    const raw = JSON.parse(localStorage.getItem(draftStorageKey(novelId, path)) || "null");
    if (!raw || typeof raw.content !== "string" || typeof raw.original !== "string") return null;
    return raw;
  } catch {
    return null;
  }
}

function writeLocalDraft(novelId, path, content, original, mtime) {
  if (!novelId || !path) return;
  try {
    localStorage.setItem(draftStorageKey(novelId, path), JSON.stringify({ content, original, mtime, savedAt: Date.now() }));
  } catch {
    // 本地草稿只是兜底，存不下时不影响编辑与服务器自动保存。
  }
}

function clearLocalDraft(novelId, path) {
  if (!novelId || !path) return;
  try {
    localStorage.removeItem(draftStorageKey(novelId, path));
  } catch {
    // 忽略存储异常
  }
}

function splitChapterContent(content) {
  const text = String(content || "");
  const lines = text.split(/\r?\n/);
  const index = lines.findIndex((line) => line.trim().startsWith("# "));
  if (index < 0) return { title: "", body: text };
  const title = lines[index].trim().slice(2).trim();
  const body = lines.slice(index + 1).join("\n").replace(/^\n+/, "");
  return { title, body };
}

function composeChapterContent(title, body) {
  const cleanedTitle = String(title || "").trim().replace(/\s+/g, " ");
  const cleanedBody = String(body || "").replace(/^\n+/, "");
  return (cleanedTitle ? `# ${cleanedTitle}\n\n` : "") + cleanedBody;
}

function countDraftWords(text) {
  const cjk = (text.match(/[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]/g) || []).length;
  const words = (text.match(/[A-Za-z0-9]+/g) || []).length;
  return cjk + words;
}

function showToast(message) {
  document.getElementById("toast")?.remove();
  const node = document.createElement("div");
  node.id = "toast";
  node.className = "toast";
  node.textContent = message;
  document.body.appendChild(node);
  setTimeout(() => node.remove(), 2400);
}

function splitHistoryUnits(text, byLine) {
  const raw = String(text || "").replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  if (!raw) return [];
  const re = byLine ? /\n+|[^\n]+/g : /\n+|[^\n。！？!?；;]+[。！？!?；;]*[”’」』）)\]]*/g;
  const units = [];
  let last = 0;
  let match;
  while ((match = re.exec(raw)) !== null) {
    if (match[0] === "") {
      re.lastIndex += 1;
      continue;
    }
    if (match.index > last) units.push(raw.slice(last, match.index));
    units.push(match[0]);
    last = match.index + match[0].length;
  }
  if (last < raw.length) units.push(raw.slice(last));
  return units;
}

function diffHistoryUnits(before, after, maxDistance) {
  const n = before.length;
  const m = after.length;
  if (!n && !m) return [];
  if (!n) return after.map((text) => ({ type: "add", text }));
  if (!m) return before.map((text) => ({ type: "del", text }));
  const max = n + m;
  const limit = Math.min(max, maxDistance);
  const offset = max;
  let v = new Int32Array(2 * max + 1);
  const trace = [];
  let found = -1;
  for (let d = 0; d <= limit; d += 1) {
    trace.push(v.slice());
    for (let k = -d; k <= d; k += 2) {
      let x;
      if (k === -d || (k !== d && v[offset + k - 1] < v[offset + k + 1])) {
        x = v[offset + k + 1];
      } else {
        x = v[offset + k - 1] + 1;
      }
      let y = x - k;
      while (x < n && y < m && before[x] === after[y]) {
        x += 1;
        y += 1;
      }
      v[offset + k] = x;
      if (x >= n && y >= m) {
        found = d;
        break;
      }
    }
    if (found >= 0) break;
  }
  if (found < 0) return null;
  const ops = [];
  let x = n;
  let y = m;
  for (let d = found; d >= 0; d -= 1) {
    const prev = trace[d];
    const k = x - y;
    let prevK;
    if (k === -d || (k !== d && prev[offset + k - 1] < prev[offset + k + 1])) {
      prevK = k + 1;
    } else {
      prevK = k - 1;
    }
    const prevX = d === 0 ? 0 : prev[offset + prevK];
    const prevY = prevX - prevK;
    while (x > prevX && y > prevY) {
      ops.push({ type: "equal", text: before[x - 1] });
      x -= 1;
      y -= 1;
    }
    if (d > 0) {
      if (x === prevX) {
        ops.push({ type: "add", text: after[y - 1] });
        y -= 1;
      } else {
        ops.push({ type: "del", text: before[x - 1] });
        x -= 1;
      }
    }
    x = prevX;
    y = prevY;
  }
  ops.reverse();
  return ops;
}

function compareHistoryWithCurrent(currentText, historyText) {
  const current = String(currentText || "").replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  const history = String(historyText || "").replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  if (current === history) return { same: true, ops: [], added: 0, removed: 0, level: "sentence" };
  let level = "sentence";
  let before = splitHistoryUnits(current, false);
  let after = splitHistoryUnits(history, false);
  let ops = null;
  if (before.length + after.length <= 8000) {
    ops = diffHistoryUnits(before, after, 1200);
  }
  if (!ops) {
    level = "paragraph";
    before = splitHistoryUnits(current, true);
    after = splitHistoryUnits(history, true);
    ops = diffHistoryUnits(before, after, 1600);
  }
  if (!ops) {
    level = "block";
    ops = [];
    if (current) ops.push({ type: "del", text: current });
    if (history) ops.push({ type: "add", text: history });
  }
  const meaningful = (text) => /\S/.test(text);
  const added = ops.filter((op) => op.type === "add" && meaningful(op.text)).length;
  const removed = ops.filter((op) => op.type === "del" && meaningful(op.text)).length;
  return { same: false, ops, added, removed, level };
}

function renderHistoryDiff(ops) {
  return ops.map((op) => {
    const html = escapeHtml(op.text).replace(/\n/g, "<br>");
    if (op.type === "add") return `<ins class="diff-add">${html}</ins>`;
    if (op.type === "del") return `<del class="diff-del">${html}</del>`;
    return `<span class="diff-same">${html}</span>`;
  }).join("");
}

function historyCompareNote(result) {
  if (result.same) return "这一版和当前内容相同，恢复不会改变正文。";
  const unit = result.level === "sentence" ? "句" : "段";
  const parts = [];
  if (result.added) parts.push(`增加 ${result.added} ${unit}`);
  if (result.removed) parts.push(`删除 ${result.removed} ${unit}`);
  const change = parts.length ? parts.join("，") : "只有空白或换行不同";
  const levelNote = result.level === "paragraph"
    ? "内容较长，这里按段落标出差异。"
    : result.level === "block"
      ? "差异较大，这里按整篇标出恢复后会替换的内容。"
      : "";
  return `对照当前内容。若恢复这一版，相对当前内容会${change}。绿色是恢复后会写回的内容，红色删除线是恢复后会去掉的内容。${levelNote}`;
}

function bindHistoryCompare(pane, preview, note, toggle) {
  let mode = "compare";
  let loaded = null;
  const buttons = toggle ? Array.from(toggle.querySelectorAll("[data-history-view]")) : [];
  const paint = () => {
    if (!loaded) return;
    buttons.forEach((button) => {
      button.classList.toggle("active", button.dataset.historyView === mode);
    });
    if (mode === "version" || loaded.currentError) {
      if (note) {
        note.hidden = !loaded.currentError;
        note.textContent = loaded.currentError ? "当前内容读取失败，下面只显示这一版历史全文。" : "";
      }
      if (toggle) toggle.hidden = true;
      preview.classList.remove("history-diff");
      fillMarkdown(preview, loaded.historyText);
      return;
    }
    if (toggle) toggle.hidden = false;
    const result = compareHistoryWithCurrent(loaded.currentText, loaded.historyText);
    if (note) {
      note.hidden = false;
      note.textContent = historyCompareNote(result);
    }
    if (result.same) {
      preview.classList.remove("history-diff");
      fillMarkdown(preview, loaded.historyText);
      return;
    }
    preview.classList.add("history-diff");
    preview.innerHTML = renderHistoryDiff(result.ops);
  };
  buttons.forEach((button) => {
    button.addEventListener("click", () => {
      mode = button.dataset.historyView === "version" ? "version" : "compare";
      paint();
    });
  });
  return {
    show(historyText, currentText, currentError) {
      loaded = { historyText: historyText || "", currentText: currentText || "", currentError: currentError || "" };
      paint();
    },
    clear() {
      loaded = null;
      if (note) {
        note.hidden = true;
        note.textContent = "";
      }
      if (toggle) toggle.hidden = true;
    },
  };
}

async function readCurrentFileText(path) {
  const file = await api(`/api/novels/${state.novel.id}/files/${encodePath(path)}`, { headers: authHeaders() });
  return file.content || "";
}

async function renderChapterHistory(body, info, path) {
  const chapter = (info.chapters || []).find((item) => item.path === path);
  if (!chapter) {
    body.innerHTML = `
      <div class="panel-page chapters-page reader-page">
        <div class="chapter-reader-head row">
          <button class="btn secondary" id="back-reader" type="button">← 返回阅读</button>
        </div>
        <div class="empty chapter-empty">章节不存在或已被删除。</div>
      </div>
    `;
    body.querySelector("#back-reader").addEventListener("click", async () => {
      state.chapterHistoryOpen = false;
      state.chapterPath = "";
      await renderShell();
    });
    return;
  }
  let versions = [];
  let loadError = "";
  try {
    const data = await api(`/api/novels/${state.novel.id}/chapters/history?path=${encodeURIComponent(path)}`, { headers: authHeaders() });
    if (!body.isConnected) return;
    versions = data.versions || [];
  } catch (err) {
    if (!body.isConnected) return;
    loadError = err.message || "读取历史版本失败";
  }
  body.innerHTML = `
    <div class="panel-page chapters-page history-page">
      <div class="chapter-reader-head row">
        <button class="btn secondary" id="back-reader" type="button">← 返回阅读</button>
        <span class="muted">每章保留最近 10 个历史版本</span>
      </div>
      <div class="history-cols">
        <div class="history-list" id="history-list"></div>
        <div class="history-pane" id="history-pane">
          <div class="hist-pane-head">
            <div class="hist-pane-meta" id="history-meta"></div>
            <div class="hist-pane-actions">
              <div class="history-view-toggle" id="history-view-toggle" hidden>
                <button class="btn ghost small" type="button" data-history-view="compare">对照当前</button>
                <button class="btn ghost small" type="button" data-history-view="version">只看这一版</button>
              </div>
              <button class="btn secondary" id="restore-version" type="button" disabled>恢复此版本</button>
            </div>
          </div>
          <p class="history-compare-note" id="history-compare-note" hidden></p>
          <article class="file-article md-body history-preview" id="history-preview"><p class="muted">从左侧选择一个历史版本，对照当前内容查看差异。</p></article>
        </div>
      </div>
      <div class="error" data-error>${escapeHtml(loadError)}</div>
    </div>
  `;
  body.querySelector("#back-reader").addEventListener("click", async () => {
    state.chapterHistoryOpen = false;
    state.chapterHistoryPreview = "";
    await renderShell();
  });
  const list = body.querySelector("#history-list");
  const pane = body.querySelector("#history-pane");
  const preview = body.querySelector("#history-preview");
  const meta = body.querySelector("#history-meta");
  const restoreBtn = body.querySelector("#restore-version");
  const errorNode = body.querySelector("[data-error]");
  const compare = bindHistoryCompare(
    pane,
    preview,
    body.querySelector("#history-compare-note"),
    body.querySelector("#history-view-toggle")
  );
  if (!versions.length) {
    list.innerHTML = `<div class="empty chapter-empty">${loadError ? "历史版本读取失败。" : "这一章还没有历史版本。每次手动编辑、智能体写入或恢复前，旧内容都会自动保存在这里。"}</div>`;
    pane.hidden = true;
    return;
  }
  let selected = null;
  const selectVersion = async (version, item) => {
    selected = version;
    list.querySelectorAll(".history-item").forEach((node) => node.classList.toggle("selected", node === item));
    restoreBtn.disabled = true;
    errorNode.textContent = "";
    meta.textContent = "正在读取…";
    compare.clear();
    preview.classList.remove("history-diff");
    preview.innerHTML = '<p class="muted">正在读取…</p>';
    try {
      const detail = await api(
        `/api/novels/${state.novel.id}/chapters/history/${encodeURIComponent(version.id)}?path=${encodeURIComponent(path)}`,
        { headers: authHeaders() }
      );
      let currentText = "";
      let currentError = "";
      try {
        currentText = await readCurrentFileText(path);
      } catch (err) {
        currentError = err.message || "当前内容读取失败";
      }
      if (selected !== version || !preview.isConnected) return;
      meta.textContent = `${version.created_at} · ${version.source_label} · ${formatNumber(version.words)} 字`;
      compare.show(detail.content || "", currentText, currentError);
      restoreBtn.disabled = false;
    } catch (err) {
      if (selected !== version || !preview.isConnected) return;
      meta.textContent = "";
      preview.innerHTML = '<p class="muted">读取历史版本失败。</p>';
      errorNode.textContent = err.message || "读取历史版本失败";
    }
  };
  const restoreVersion = async () => {
    const version = selected;
    if (!version) return;
    const first = await confirmDialog({
      title: "恢复历史版本",
      message: `确定把这一章恢复到 ${version.created_at}（${version.source_label}，${formatNumber(version.words)} 字）的版本吗？当前内容会先保存到历史记录。`,
      confirmText: "下一步",
      cancelText: "取消",
    });
    if (!first) return;
    const second = await confirmDialog({
      title: "再次确认恢复",
      message: `恢复后，当前章节正文会被 ${version.created_at} 的版本覆盖。确定继续吗？`,
      confirmText: "确认恢复",
      cancelText: "再想想",
      danger: true,
    });
    if (!second) return;
    if (!restoreBtn.isConnected) return;
    restoreBtn.disabled = true;
    errorNode.textContent = "";
    try {
      const result = await api(
        `/api/novels/${state.novel.id}/chapters/history/${encodeURIComponent(version.id)}/restore`,
        {
          method: "POST",
          headers: authHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({ path, base_mtime: typeof chapter.mtime === "number" ? chapter.mtime : 0 }),
        }
      );
      resetChapterEdit();
      await renderShell();
      showToast(`已恢复到 ${version.created_at} 的版本，共 ${formatNumber(result.chapter.words)} 字`);
    } catch (err) {
      restoreBtn.disabled = false;
      errorNode.textContent = err.message || "恢复失败";
    }
  };
  restoreBtn.addEventListener("click", restoreVersion);
  versions.forEach((version, index) => {
    const item = document.createElement("button");
    item.type = "button";
    item.className = "history-item";
    item.innerHTML = `
      <span class="history-item-main">
        <span class="history-item-title">${escapeHtml(version.title || chapter.title)}</span>
        <span class="history-item-meta">
          <span class="history-tag">${escapeHtml(version.source_label)}</span>
          <span>${escapeHtml(version.created_at)}</span>
          <span>${formatNumber(version.words)} 字</span>
        </span>
      </span>
    `;
    item.addEventListener("click", () => selectVersion(version, item));
    list.appendChild(item);
    if (index === 0) selectVersion(version, item);
  });
}
function renderChapterEditor(body, info, path) {
  const chapter = (info.chapters || []).find((item) => item.path === path);
  if (!chapter) {
    body.innerHTML = `
      <div class="panel-page chapters-page">
        <div class="chapter-reader-head row">
          <button class="btn secondary" id="cancel-edit" type="button">← 返回章节列表</button>
        </div>
        <div class="empty chapter-empty">章节不存在或已被删除。</div>
      </div>
    `;
    body.querySelector("#cancel-edit").addEventListener("click", async () => {
      resetChapterEdit();
      state.chapterPath = "";
      await renderShell();
    });
    return;
  }
  const novelId = state.novel.id;
  const split = splitChapterContent(state.chapterDraft);
  const prefs = readEditorPrefs();
  const optionsHtml = (values, current, label) => values
    .map((value) => `<option value="${value}"${Number(value) === Number(current) ? " selected" : ""}>${escapeHtml(label(value))}</option>`)
    .join("");
  body.innerHTML = `
    <div class="panel-page chapters-page reader-page editor-page">
      <div class="chapter-reader-head row editor-toolbar">
        <button class="btn secondary" id="cancel-edit" type="button">完成</button>
        <span class="editor-save-state" id="editor-save-state" role="status"></span>
        <div class="tool-right">
          <button class="btn ghost" id="focus-toggle" type="button" aria-pressed="false">专注模式</button>
          <button class="btn ghost" id="editor-prefs-toggle" type="button" aria-expanded="false">排版</button>
          <button class="btn" id="save-chapter" type="button">保存</button>
        </div>
      </div>
      <div class="editor-prefs" id="editor-prefs" hidden>
        <label class="inline-label">字号
          <select id="ed-font-size">${optionsHtml(EDITOR_FONT_SIZES, prefs.fontSize, (value) => `${value}px`)}</select>
        </label>
        <label class="inline-label">行距
          <select id="ed-line-height">${optionsHtml(EDITOR_LINE_HEIGHTS, prefs.lineHeight, (value) => Number(value).toFixed(1))}</select>
        </label>
        <div class="editor-paper" id="ed-paper">
          <span class="inline-label">底色</span>
          ${[["theme", "跟随主题"], ["paper", "米黄"], ["white", "纯白"], ["night", "夜间"]]
            .map(([id, label]) => `<button class="tpick${prefs.paper === id ? " active" : ""}" type="button" data-ed-paper="${id}">${label}</button>`)
            .join("")}
        </div>
      </div>
      <div class="editor-workspace">
        <div class="editor-main">
          <input id="chapter-title-input" class="chapter-title-input" type="text" maxlength="120" value="${escapeHtml(split.title || chapter.name)}" placeholder="章节标题，例如：第1章 启程" aria-label="章节标题" />
          <div class="writing-toolbar" id="writing-toolbar" role="toolbar" aria-label="写作工具">
            <button type="button" class="btn ghost small" data-md="bold" title="加粗（Markdown）">加粗</button>
            <button type="button" class="btn ghost small" data-md="italic" title="斜体（Markdown）">斜体</button>
            <button type="button" class="btn ghost small" data-md="heading" title="插入二级标题">标题</button>
            <button type="button" class="btn ghost small" data-md="hr" title="插入分隔线">分隔线</button>
            <button type="button" class="btn ghost small" data-md="quote" title="插入引用">引用</button>
            <span class="toolbar-sep" aria-hidden="true"></span>
            <button type="button" class="btn ghost small" id="find-toggle" aria-expanded="false">查找</button>
            <button type="button" class="btn ghost small" id="visual-toggle" aria-pressed="true">源码</button>
          </div>
          <div class="editor-findbar" id="editor-findbar" hidden>
            <input id="find-input" type="search" placeholder="查找…" aria-label="查找" />
            <input id="replace-input" type="search" placeholder="替换为…" aria-label="替换为" />
            <button type="button" class="btn secondary small" id="find-next">下一个</button>
            <button type="button" class="btn secondary small" id="replace-one">替换</button>
            <button type="button" class="btn secondary small" id="replace-all">全部替换</button>
            <span class="muted" id="find-count"></span>
          </div>
          <div class="chapter-editor" id="chapter-editor-wrap">
            <div class="editor-scroll" id="editor-scroll">
              <textarea id="chapter-editor" class="chapter-source" spellcheck="false" placeholder="章节正文…" hidden></textarea>
              <div id="chapter-visual" class="chapter-visual" contenteditable="true" role="textbox" aria-multiline="true" aria-label="章节正文" spellcheck="false"></div>
            </div>
          </div>
          <div class="chapter-editor-meta muted">
            <span id="editor-words"></span>
            <span>正文会自动保存到 ${escapeHtml(chapter.name)}.md；手动保存或完成编辑后更新字数、进度与写作卡核对。</span>
          </div>
          <div class="error" data-error></div>
        </div>

        <aside class="rewrite-panel" aria-label="选区改稿">
          <h3 class="rewrite-title">选区改稿</h3>
          <p class="muted">在正文中选中文字，再输入改稿要求。采纳只修改草稿，保存后进入既有版本历史。</p>
          <textarea id="rewrite-instruction" maxlength="2000" rows="3" placeholder="例如：保留情节，加强动作描写"></textarea>
          <div class="row rewrite-actions">
            <button class="btn secondary" id="rewrite-start" type="button">改写选区</button>
            <button class="btn secondary" id="rewrite-stop" type="button" disabled>停止生成</button>
            <button class="btn secondary" id="rewrite-discard" type="button">放弃建议</button>
            <button class="btn" id="rewrite-accept" type="button" disabled>采纳到草稿</button>
          </div>
          <p id="rewrite-status" role="status"></p>
          <div class="rewrite-comparison" hidden>
            <section><h4>原文</h4><pre id="rewrite-original"></pre></section>
            <section><h4>改稿建议</h4><pre id="rewrite-result"></pre></section>
          </div>
        </aside>
      </div>
    </div>
  `;

  const page = body.querySelector(".editor-page");
  const editor = body.querySelector("#chapter-editor");
  const titleInput = body.querySelector("#chapter-title-input");
  const wordsNode = body.querySelector("#editor-words");
  const saveBtn = body.querySelector("#save-chapter");
  const saveState = body.querySelector("#editor-save-state");
  const rewriteStart = body.querySelector("#rewrite-start");
  const wrap = body.querySelector("#chapter-editor-wrap");
  const prefsPanel = body.querySelector("#editor-prefs");
  const prefsToggle = body.querySelector("#editor-prefs-toggle");
  const focusBtn = body.querySelector("#focus-toggle");
  const AUTOSAVE_DELAY_MS = 3000;
  let saving = false;
  let autosavePaused = false;
  const current = () => editor.isConnected && state.novel?.id === novelId && state.chapterPath === path && state.chapterEditing;
  const setSaveState = (text) => { if (saveState) saveState.textContent = text; };
  const updateWords = () => {
    const target = chapter.card && chapter.card.target_words ? ` · 本章目标 ${formatNumber(chapter.card.target_words)} 字` : "";
    wordsNode.textContent = `当前 ${formatNumber(countDraftWords(state.chapterDraft))} 字${target}`;
  };
  const syncDraft = () => { state.chapterDraft = composeChapterContent(titleInput.value, editor.value); };
  editor.value = split.body;
  bindWritingToolbar(body, editor);
  setupVisualChapterEditor(body, editor);
  const rewrite = bindSelectionRewrite(body, editor, path, saveBtn, updateWords) || {};
  const rewriteRunning = () => Boolean(rewrite.isRunning && rewrite.isRunning());
  const applyPrefs = () => {
    const currentPrefs = readEditorPrefs();
    applyEditorPrefs(wrap, currentPrefs);
    body.querySelectorAll("[data-ed-paper]").forEach((btn) => btn.classList.toggle("active", btn.dataset.edPaper === currentPrefs.paper));
  };
  applyPrefs();
  prefsToggle.addEventListener("click", () => {
    prefsPanel.hidden = !prefsPanel.hidden;
    prefsToggle.setAttribute("aria-expanded", String(!prefsPanel.hidden));
  });
  body.querySelector("#ed-font-size").addEventListener("change", (event) => {
    const next = readEditorPrefs();
    next.fontSize = Number(event.target.value) || EDITOR_PREF_DEFAULTS.fontSize;
    writeEditorPrefs(next);
    applyPrefs();
  });
  body.querySelector("#ed-line-height").addEventListener("change", (event) => {
    const next = readEditorPrefs();
    next.lineHeight = Number(event.target.value) || EDITOR_PREF_DEFAULTS.lineHeight;
    writeEditorPrefs(next);
    applyPrefs();
  });
  body.querySelectorAll("[data-ed-paper]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const next = readEditorPrefs();
      next.paper = btn.dataset.edPaper;
      writeEditorPrefs(next);
      applyPrefs();
    });
  });
  const syncFocus = () => {
    const on = document.body.classList.contains("focus-mode");
    focusBtn.textContent = on ? "退出专注" : "专注模式";
    focusBtn.setAttribute("aria-pressed", String(on));
  };
  focusBtn.addEventListener("click", () => {
    document.body.classList.toggle("focus-mode");
    syncFocus();
  });
  syncFocus();
  page.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && !event.altKey && (event.key === "s" || event.key === "S")) {
      event.preventDefault();
      if (!saveBtn.disabled && !editor.disabled) {
        setError("");
        void saveChapter({ autosave: false });
      }
      return;
    }
    if (event.key === "Escape" && document.body.classList.contains("focus-mode") && !document.querySelector(".modal-mask")) {
      event.preventDefault();
      document.body.classList.remove("focus-mode");
      syncFocus();
    }
  });
  function scheduleAutosave(delay = AUTOSAVE_DELAY_MS) {
    if (state.chapterSaveTimer) clearTimeout(state.chapterSaveTimer);
    state.chapterSaveTimer = setTimeout(() => {
      state.chapterSaveTimer = null;
      void autosaveNow();
    }, delay);
  }
  async function autosaveNow() {
    if (autosavePaused || !current()) return;
    if (state.chapterDraft === state.chapterOriginal) return;
    const ok = await saveChapter({ autosave: true });
    if (ok && !autosavePaused && current() && state.chapterDraft !== state.chapterOriginal) scheduleAutosave();
  }
  async function saveChapter({ autosave = false, force = false } = {}) {
    if (!current()) return false;
    if (saving || saveBtn.disabled || editor.disabled) return false;
    if (state.chapterDraft === state.chapterOriginal && !force) return true;
    const content = state.chapterDraft;
    const baseOriginal = state.chapterOriginal;
    const baseMtime = state.chapterMtime;
    saving = true;
    saveBtn.disabled = true;
    if (!autosave) rewriteStart.disabled = true;
    setSaveState(autosave ? "正在自动保存…" : "正在保存…");
    try {
      const result = await api(`/api/novels/${novelId}/chapters/content`, {
        method: "PUT",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ path, content, base_mtime: baseMtime, base_content: baseOriginal, autosave }),
      });
      if (!current()) return true;
      state.chapterOriginal = content;
      if (result && result.chapter && typeof result.chapter.mtime === "number") state.chapterMtime = result.chapter.mtime;
      clearLocalDraft(novelId, path);
      if (autosave) {
        state.chapterAutosaved = true;
        const now = new Date();
        setSaveState(`已自动保存 ${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`);
      } else {
        state.chapterAutosaved = false;
        setError("");
        setSaveState("已保存");
        if (!force) showToast(`已保存，共 ${formatNumber(result.chapter.words)} 字`);
      }
      updateWords();
      return true;
    } catch (err) {
      if (!current()) return false;
      if (autosave) {
        if (err.status === 409) {
          autosavePaused = true;
          setSaveState("自动保存已暂停：正文已在别处更新");
          setError(`${err.message} 草稿已保存在本机，可复制后刷新页面。`);
        } else {
          setSaveState("自动保存失败，稍后重试");
          scheduleAutosave(8000);
        }
      } else {
        setSaveState("保存失败");
        setError(err.message);
      }
      return false;
    } finally {
      saving = false;
      if (current()) {
        saveBtn.disabled = rewriteRunning();
        if (!autosave) rewriteStart.disabled = rewriteRunning();
      }
    }
  }
  const persistLocal = () => {
    if (state.chapterDraft === state.chapterOriginal) return;
    writeLocalDraft(novelId, path, state.chapterDraft, state.chapterOriginal, state.chapterMtime);
  };
  const onEdit = () => {
    syncDraft();
    updateWords();
    persistLocal();
    if (state.chapterDraft !== state.chapterOriginal) {
      if (!autosavePaused) {
        setSaveState("有未保存修改");
        scheduleAutosave();
      }
    } else {
      setSaveState("");
    }
  };
  titleInput.addEventListener("input", onEdit);
  editor.addEventListener("input", onEdit);
  updateWords();
  if (state.chapterDraft !== state.chapterOriginal) setSaveState("有未保存修改");
  const finishEdit = async () => {
    if (state.chapterSaveTimer) {
      clearTimeout(state.chapterSaveTimer);
      state.chapterSaveTimer = null;
    }
    if (chapterEditDirty()) {
      setError("");
      const saved = rewriteRunning() ? false : await saveChapter({ autosave: false });
      if (!saved) {
        if (!current()) return;
        const discard = await confirmDialog({
          title: "保存失败",
          message: "当前无法保存到服务器，仍要离开编辑吗？未保存的草稿已保留在本机，下次打开编辑时可以恢复。",
          confirmText: "放弃修改",
          cancelText: "继续编辑",
          danger: true,
        });
        if (!discard) return;
      }
    } else if (state.chapterAutosaved) {
      await flushChapterCheck();
    }
    if (!current()) return;
    resetChapterEdit();
    await renderShell();
  };
  body.querySelector("#cancel-edit").addEventListener("click", () => { void finishEdit(); });
  saveBtn.addEventListener("click", () => {
    setError("");
    void saveChapter({ autosave: false });
  });
}


function escapeEditorHtml(text) {
  return String(text).replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  }[ch]));
}

function inlineMarkdownToHtml(text) {
  let out = "";
  let i = 0;
  const source = String(text || "");
  while (i < source.length) {
    if (source.startsWith("**", i)) {
      const end = source.indexOf("**", i + 2);
      if (end > i + 2) {
        out += `<strong>${inlineMarkdownToHtml(source.slice(i + 2, end))}</strong>`;
        i = end + 2;
        continue;
      }
    }
    if (source[i] === "*" && source[i + 1] !== "*") {
      const end = source.indexOf("*", i + 1);
      if (end > i + 1 && source[end + 1] !== "*") {
        out += `<em>${inlineMarkdownToHtml(source.slice(i + 1, end))}</em>`;
        i = end + 1;
        continue;
      }
    }
    out += escapeEditorHtml(source[i]);
    i += 1;
  }
  return out;
}

function markdownToVisualHtml(markdown) {
  const lines = String(markdown || "").split("\n");
  return lines.map((line) => {
    if (/^\s*---\s*$/.test(line)) return '<hr data-md="hr">';
    const heading = line.match(/^(#{1,3})\s+(.*)$/);
    if (heading) {
      const level = heading[1].length;
      return `<h${level} data-level="${level}">${inlineMarkdownToHtml(heading[2])}</h${level}>`;
    }
    if (line.startsWith("> ")) return `<blockquote>${inlineMarkdownToHtml(line.slice(2))}</blockquote>`;
    if (line.startsWith(">")) return `<blockquote>${inlineMarkdownToHtml(line.slice(1))}</blockquote>`;
    if (line === "") return "<p><br></p>";
    return `<p>${inlineMarkdownToHtml(line)}</p>`;
  }).join("");
}

function inlineHtmlToMarkdown(node) {
  if (node.nodeType === Node.TEXT_NODE) return String(node.nodeValue || "").replace(/\u00a0/g, " ");
  if (node.nodeType !== Node.ELEMENT_NODE) return "";
  const tag = node.tagName.toLowerCase();
  if (tag === "br") {
    const parent = node.parentElement;
    if (parent && parent.childNodes.length === 1) return "";
    return "\n";
  }
  const inner = Array.from(node.childNodes).map(inlineHtmlToMarkdown).join("");
  if (tag === "strong" || tag === "b") return inner ? `**${inner}**` : "";
  if (tag === "em" || tag === "i") return inner ? `*${inner}*` : "";
  return inner;
}

function visualHtmlToMarkdown(root) {
  const blocks = [];
  const children = Array.from(root.childNodes);
  if (!children.length) return "";
  children.forEach((node) => {
    if (node.nodeType === Node.TEXT_NODE) {
      const text = String(node.nodeValue || "").replace(/\u00a0/g, " ");
      if (text) blocks.push(text);
      return;
    }
    if (node.nodeType !== Node.ELEMENT_NODE) return;
    const tag = node.tagName.toLowerCase();
    if (tag === "hr") {
      blocks.push("---");
      return;
    }
    if (tag === "br") {
      blocks.push("");
      return;
    }
    const text = inlineHtmlToMarkdown(node);
    if (/^h[1-3]$/.test(tag)) {
      const level = Number(node.dataset.level || tag[1]);
      blocks.push(`${"#".repeat(level)} ${text}`);
      return;
    }
    if (tag === "blockquote") {
      blocks.push(`> ${text}`);
      return;
    }
    blocks.push(text);
  });
  return blocks.join("\n");
}

function visibleOffsetIn(root, node, offset) {
  if (!node) return 0;
  let count = 0;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  let current = walker.nextNode();
  while (current) {
    if (current === node) return count + offset;
    count += current.nodeValue.length;
    current = walker.nextNode();
  }
  if (node.nodeType === Node.ELEMENT_NODE) {
    const children = Array.from(node.childNodes);
    const anchor = children[offset] || null;
    if (!anchor) {
      if (node === root) return root.innerText ? root.innerText.replace(/\n/g, "").length : count;
      return count;
    }
    if (anchor.nodeType === Node.TEXT_NODE) {
      return visibleOffsetIn(root, anchor, 0);
    }
    return visibleOffsetIn(root, anchor, 0);
  }
  return count;
}

function markdownOffsetAt(root, targetNode, targetOffset) {
  let md = 0;
  let found = false;
  const blocks = Array.from(root.childNodes);
  const visit = (node) => {
    if (found) return;
    if (node === targetNode && node.nodeType === Node.TEXT_NODE) {
      md += targetOffset;
      found = true;
      return;
    }
    if (node.nodeType === Node.TEXT_NODE) {
      md += String(node.nodeValue || "").replace(/\u00a0/g, " ").length;
      return;
    }
    if (node.nodeType !== Node.ELEMENT_NODE) return;
    const tag = node.tagName.toLowerCase();
    if (tag === "br") return;
    if (node === targetNode) {
      const children = Array.from(node.childNodes);
      const marker = (tag === "strong" || tag === "b") ? 2 : (tag === "em" || tag === "i") ? 1 : 0;
      md += marker;
      for (let i = 0; i < targetOffset && i < children.length; i += 1) visit(children[i]);
      found = true;
      return;
    }
    const marker = (tag === "strong" || tag === "b") ? 2 : (tag === "em" || tag === "i") ? 1 : 0;
    md += marker;
    for (const child of Array.from(node.childNodes)) visit(child);
    if (!found) md += marker;
  };
  if (targetNode === root) {
    for (let index = 0; index < targetOffset && index < blocks.length; index += 1) {
      if (index > 0) md += 1;
      const node = blocks[index];
      if (index > 0) {
        // newline already counted by the separator before this block when index > 0
      }
      visit(node);
    }
    if (targetOffset > 0) {
      // separators: one newline before each block after the first, included when visiting later blocks
    }
    found = true;
    return md;
  }
  for (let index = 0; index < blocks.length; index += 1) {
    if (index > 0) md += 1;
    const node = blocks[index];
    if (node.nodeType === Node.TEXT_NODE) {
      visit(node);
    } else if (node.nodeType === Node.ELEMENT_NODE) {
      const tag = node.tagName.toLowerCase();
      if (tag === "hr") {
        if (node === targetNode) { found = true; return md; }
        md += 3;
        continue;
      }
      if (/^h[1-3]$/.test(tag)) md += Number(node.dataset.level || tag[1]) + 1;
      else if (tag === "blockquote") md += 2;
      visit(node);
    }
    if (found) return md;
  }
  return md;
}

function syncVisualSelectionToTextarea(visual, editor) {
  const selection = window.getSelection();
  if (!selection || selection.rangeCount === 0) return;
  if (!visual.contains(selection.anchorNode) || !visual.contains(selection.focusNode)) return;
  const anchorMd = markdownOffsetAt(visual, selection.anchorNode, selection.anchorOffset);
  const focusMd = markdownOffsetAt(visual, selection.focusNode, selection.focusOffset);
  editor.selectionStart = Math.min(anchorMd, focusMd);
  editor.selectionEnd = Math.max(anchorMd, focusMd);
  visual._lastSelection = { start: editor.selectionStart, end: editor.selectionEnd };
}

function setupVisualChapterEditor(body, editor) {
  const visual = body.querySelector("#chapter-visual");
  const toggle = body.querySelector("#visual-toggle");
  if (!visual || !editor) return;
  let visualMode = true;
  let syncing = false;
  const renderVisual = () => {
    visual.innerHTML = markdownToVisualHtml(editor.value);
  };
  const pushVisualToTextarea = () => {
    const next = visualHtmlToMarkdown(visual);
    if (editor.value === next) return;
    syncing = true;
    editor.value = next;
    editor.dispatchEvent(new Event("input", { bubbles: true }));
    syncing = false;
  };
  const showMode = () => {
    visual.hidden = !visualMode;
    editor.hidden = visualMode;
    editor.classList.toggle("source-hidden", visualMode);
    if (toggle) {
      toggle.textContent = visualMode ? "源码" : "稿纸";
      toggle.setAttribute("aria-pressed", String(visualMode));
    }
  };
  renderVisual();
  showMode();
  visual.addEventListener("input", () => {
    pushVisualToTextarea();
    syncVisualSelectionToTextarea(visual, editor);
  });
  visual.addEventListener("keyup", () => syncVisualSelectionToTextarea(visual, editor));
  visual.addEventListener("mouseup", () => syncVisualSelectionToTextarea(visual, editor));
  visual.addEventListener("paste", (event) => {
    event.preventDefault();
    const text = (event.clipboardData || window.clipboardData).getData("text/plain");
    document.execCommand("insertText", false, text);
  });
  editor.addEventListener("input", () => {
    if (syncing || visualMode) return;
    renderVisual();
  });
  if (toggle) {
    toggle.addEventListener("click", () => {
      if (visualMode) pushVisualToTextarea();
      else renderVisual();
      visualMode = !visualMode;
      showMode();
      if (visualMode) visual.focus();
      else editor.focus();
    });
  }
  body.querySelector("#writing-toolbar")?.addEventListener("mousedown", (event) => {
    if (event.target.closest("button")) event.preventDefault();
  });
  visual._applyFormat = (action) => {
    visual.focus();
    if (action === "bold") document.execCommand("bold");
    else if (action === "italic") document.execCommand("italic");
    else if (action === "heading") document.execCommand("formatBlock", false, "h2");
    else if (action === "quote") document.execCommand("formatBlock", false, "blockquote");
    else if (action === "hr") document.execCommand("insertHorizontalRule");
    const heading = visual.querySelector("h2:not([data-level])");
    if (heading) heading.dataset.level = "2";
    pushVisualToTextarea();
    syncVisualSelectionToTextarea(visual, editor);
  };
  visual._isVisualMode = () => visualMode;
  visual._refreshFromSource = () => {
    if (visualMode) renderVisual();
  };
  return visual;
}

function bindWritingToolbar(body, editor) {
  const toolbar = body.querySelector("#writing-toolbar");
  const findbar = body.querySelector("#editor-findbar");
  if (!toolbar || !editor) return;
  const wrapSelection = (before, after = before) => {
    const start = editor.selectionStart;
    const end = editor.selectionEnd;
    const value = editor.value;
    const selected = value.slice(start, end);
    editor.value = value.slice(0, start) + before + selected + after + value.slice(end);
    const cursor = start + before.length + selected.length + after.length;
    editor.focus();
    if (selected) {
      editor.selectionStart = start;
      editor.selectionEnd = cursor;
    } else {
      editor.selectionStart = editor.selectionEnd = start + before.length;
    }
    editor.dispatchEvent(new Event("input", { bubbles: true }));
  };
  const insertLine = (prefix) => {
    const start = editor.selectionStart;
    const value = editor.value;
    const lineStart = value.lastIndexOf("\n", Math.max(0, start - 1)) + 1;
    editor.value = value.slice(0, lineStart) + prefix + value.slice(lineStart);
    editor.focus();
    editor.selectionStart = editor.selectionEnd = start + prefix.length;
    editor.dispatchEvent(new Event("input", { bubbles: true }));
  };
  toolbar.addEventListener("click", (event) => {
    const btn = event.target.closest("[data-md]");
    if (!btn || editor.disabled) return;
    const action = btn.getAttribute("data-md");
    const visual = body.querySelector("#chapter-visual");
    if (visual && visual._isVisualMode && visual._isVisualMode() && visual._applyFormat) {
      visual._applyFormat(action);
      return;
    }
    if (action === "bold") wrapSelection("**");
    else if (action === "italic") wrapSelection("*");
    else if (action === "heading") insertLine("## ");
    else if (action === "hr") wrapSelection("\n\n---\n\n", "");
    else if (action === "quote") insertLine("> ");
  });
  const findToggle = body.querySelector("#find-toggle");
  const findInput = body.querySelector("#find-input");
  const replaceInput = body.querySelector("#replace-input");
  const findCount = body.querySelector("#find-count");
  let lastFind = "";
  const updateCount = () => {
    const q = (findInput.value || "");
    if (!q) { findCount.textContent = ""; return; }
    let count = 0;
    let from = 0;
    const hay = editor.value;
    while (q && from <= hay.length) {
      const at = hay.indexOf(q, from);
      if (at < 0) break;
      count += 1;
      from = at + Math.max(q.length, 1);
      if (count > 999) break;
    }
    findCount.textContent = count ? ("共 " + count + " 处") : "无匹配";
  };
  const findNext = () => {
    const q = findInput.value || "";
    if (!q) return;
    const hay = editor.value;
    const from = editor.selectionEnd === editor.selectionStart && lastFind === q
      ? editor.selectionEnd
      : editor.selectionEnd;
    let at = hay.indexOf(q, from);
    if (at < 0) at = hay.indexOf(q, 0);
    if (at < 0) { findCount.textContent = "无匹配"; return; }
    editor.focus();
    editor.selectionStart = at;
    editor.selectionEnd = at + q.length;
    lastFind = q;
    updateCount();
  };
  findToggle.addEventListener("click", () => {
    const open = findbar.hidden;
    findbar.hidden = !open;
    findToggle.setAttribute("aria-expanded", open ? "true" : "false");
    if (open) { findInput.focus(); updateCount(); }
  });
  body.querySelector("#find-next").addEventListener("click", findNext);
  findInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") { event.preventDefault(); findNext(); }
  });
  findInput.addEventListener("input", updateCount);
  body.querySelector("#replace-one").addEventListener("click", () => {
    const q = findInput.value || "";
    if (!q || editor.disabled) return;
    const start = editor.selectionStart;
    const end = editor.selectionEnd;
    if (editor.value.slice(start, end) !== q) { findNext(); return; }
    const replacement = replaceInput.value || "";
    editor.value = editor.value.slice(0, start) + replacement + editor.value.slice(end);
    editor.selectionStart = start;
    editor.selectionEnd = start + replacement.length;
    editor.dispatchEvent(new Event("input", { bubbles: true }));
    const visualOne = body.querySelector("#chapter-visual");
    if (visualOne && visualOne._refreshFromSource) visualOne._refreshFromSource();
    updateCount();
  });
  body.querySelector("#replace-all").addEventListener("click", () => {
    const q = findInput.value || "";
    if (!q || editor.disabled) return;
    const replacement = replaceInput.value || "";
    if (!editor.value.includes(q)) { findCount.textContent = "无匹配"; return; }
    editor.value = editor.value.split(q).join(replacement);
    editor.dispatchEvent(new Event("input", { bubbles: true }));
    const visualAll = body.querySelector("#chapter-visual");
    if (visualAll && visualAll._refreshFromSource) visualAll._refreshFromSource();
    updateCount();
  });
}

function bindSelectionRewrite(body, editor, path, saveBtn, updateWords) {
  const base = `/api/novels/${state.novel.id}`;
  const novelId = state.novel.id;
  const startBtn = body.querySelector("#rewrite-start");
  const stopBtn = body.querySelector("#rewrite-stop");
  const acceptBtn = body.querySelector("#rewrite-accept");
  const status = body.querySelector("#rewrite-status");
  const comparison = body.querySelector(".rewrite-comparison");
  let revision = 0;
  let suggestion = null;
  let running = false;
  let turnId = "";
  const current = () => editor.isConnected && state.novel?.id === novelId && state.chapterPath === path && state.chapterEditing;
  const titleInput = body.querySelector("#chapter-title-input");
  const hasTitleInput = Boolean(titleInput && titleInput.isConnected);
  const fullDraft = () => (hasTitleInput ? composeChapterContent(titleInput.value, editor.value) : editor.value);
  const syncDraft = () => { state.chapterDraft = fullDraft(); };
  const invalidate = () => { revision++; suggestion = null; acceptBtn.disabled = true; };
  editor.addEventListener("input", invalidate);
  if (hasTitleInput) titleInput.addEventListener("input", invalidate);
  editor.addEventListener("select", () => {
    if (suggestion && (editor.selectionStart !== suggestion.start || editor.selectionEnd !== suggestion.end)) {
      invalidate();
      status.textContent = "选区已变化，请重新生成建议。";
    }
  });
  body.querySelector("#rewrite-discard").addEventListener("click", () => {
    invalidate();
    comparison.hidden = true;
    status.textContent = "已放弃建议，正文未变。";
  });
  stopBtn.addEventListener("click", async () => {
    if (!turnId) return;
    stopBtn.disabled = true;
    try {
      await api(`${base}/chapters/rewrite/stop`, {
        method: "POST", headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ turn_id: turnId }),
      });
    } catch (err) { if (current()) status.textContent = err.message; }
  });
  acceptBtn.addEventListener("click", () => {
    if (editor.disabled) return;
    const item = suggestion;
    if (!current() || !item || item.revision !== revision || editor.value !== item.draft ||
        editor.selectionStart !== item.start || editor.selectionEnd !== item.end) {
      invalidate();
      status.textContent = "正文或选区已变化，请重新生成建议。";
      return;
    }
    editor.value = item.draft.slice(0, item.start) + item.replacement + item.draft.slice(item.end);
    const visualAccepted = body.querySelector("#chapter-visual");
    if (visualAccepted && visualAccepted._refreshFromSource) visualAccepted._refreshFromSource();
    syncDraft();
    invalidate();
    comparison.hidden = true;
    updateWords();
    status.textContent = "已仅替换所选段落；请保存修改。";
  });
  startBtn.addEventListener("mousedown", (event) => event.preventDefault());
  acceptBtn.addEventListener("mousedown", (event) => event.preventDefault());
  startBtn.addEventListener("click", async () => {
    if (running || !current()) return;
    const visualNow = body.querySelector("#chapter-visual");
    if (visualNow && visualNow._isVisualMode && visualNow._isVisualMode()) {
      const selection = window.getSelection();
      if (selection && selection.anchorNode && visualNow.contains(selection.anchorNode)) {
        syncVisualSelectionToTextarea(visualNow, editor);
      } else if (visualNow._lastSelection) {
        editor.selectionStart = visualNow._lastSelection.start;
        editor.selectionEnd = visualNow._lastSelection.end;
      }
    }
    const start = editor.selectionStart;
    const end = editor.selectionEnd;
    const bodyDraft = editor.value;
    const draft = fullDraft();
    const prefix = draft.slice(0, draft.length - bodyDraft.length);
    const startCp = Array.from(prefix).length + Array.from(bodyDraft.slice(0, start)).length;
    const endCp = Array.from(prefix).length + Array.from(bodyDraft.slice(0, end)).length;
    const instruction = body.querySelector("#rewrite-instruction").value.trim();
    if (!instruction || !bodyDraft.slice(start, end).trim() || Array.from(bodyDraft.slice(start, end)).length > 12000) {
      status.textContent = "请先选中 1 至 12000 字正文，并填写改稿要求。";
      return;
    }
    invalidate();
    const capturedRevision = revision;
    running = true;
    startBtn.disabled = saveBtn.disabled = true;
    comparison.hidden = true;
    status.textContent = "正在提交改稿任务…";
    let monitor;
    try {
      const task = await api(`${base}/chapters/rewrite`, {
        method: "POST", headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ path, content: draft, original: state.chapterOriginal,
          base_mtime: state.chapterMtime, start: startCp,
          end: endCp, instruction }),
      });
      turnId = task.turn_id;
      if (!current()) return;
      stopBtn.disabled = false;
      monitor = setInterval(() => { if (!current()) { /* leave */ } }, 500);
      const deadline = Date.now() + 30 * 60 * 1000;
      while (current() && Date.now() < deadline) {
        const stateResp = await api(`${base}/chapters/rewrite/status`, { headers: authHeaders() });
        if (!current()) return;
        if (stateResp.turn_id && stateResp.turn_id !== turnId && stateResp.status === "running") {
          await new Promise((resolve) => setTimeout(resolve, 800));
          continue;
        }
        if (stateResp.status === "done" && stateResp.turn_id === turnId) {
          const result = stateResp.result || {};
          if (typeof result.replacement !== "string") throw new Error("改稿结果无效，请重试。");
          if (revision !== capturedRevision || fullDraft() !== draft || editor.selectionStart !== start || editor.selectionEnd !== end) {
            status.textContent = "正文或选区已变化，旧建议不会被采纳；请重新生成。";
            return;
          }
          suggestion = { start, end, draft: bodyDraft, replacement: result.replacement, revision };
          body.querySelector("#rewrite-original").textContent = bodyDraft.slice(start, end);
          body.querySelector("#rewrite-result").textContent = result.replacement;
          comparison.hidden = false;
          acceptBtn.disabled = false;
          status.textContent = "请对比原文与改稿，可采纳或放弃。";
          return;
        }
        if (stateResp.status === "cancelled" && stateResp.turn_id === turnId) {
          status.textContent = "已停止生成。";
          return;
        }
        if (stateResp.status === "error" && stateResp.turn_id === turnId) {
          throw new Error(stateResp.error || "改稿失败，请重试。");
        }
        if (stateResp.status === "interrupted" && stateResp.turn_id === turnId) {
          throw new Error(stateResp.progress || "生成可能已中断，请重试。");
        }
        if (stateResp.status === "running") {
          status.textContent = stateResp.progress || "正在生成改稿建议…";
        }
        await new Promise((resolve) => setTimeout(resolve, 1000));
      }
      if (current()) throw new Error("等待超时，正文未变，请稍后重试。");
    } catch (err) {
      if (current()) status.textContent = `${err.message} 正文已保留，可重试。`;
    } finally {
      clearInterval(monitor);
      running = false;
      turnId = "";
      if (current()) { startBtn.disabled = saveBtn.disabled = false; stopBtn.disabled = true; }
    }
  });
  return { isRunning: () => running };
}


async function downloadChapter(chapter) {
  try {
    await runExport("txt", chapter.path, chapter.name);
  } catch (err) {
    setError(err.message);
  }
}

function fileEditDirty() {
  return state.fileEditing && state.fileDraft !== state.fileOriginal;
}

function resetFileEdit() {
  state.fileEditing = false;
  state.fileDraft = "";
  state.fileOriginal = "";
  state.fileMtime = 0;
  state.fileSaving = false;
}

async function confirmDiscardFileEdit() {
  if (!fileEditDirty()) return true;
  const ok = await confirmDialog({
    title: "放弃修改",
    message: `「${state.filePath}」还有未保存的修改，确定放弃吗？`,
    confirmText: "放弃修改",
    cancelText: "继续编辑",
    danger: true,
  });
  if (!ok) return false;
  resetFileEdit();
  return true;
}

async function enterFileEdit() {
  const novelId = state.novel && state.novel.id;
  const path = state.filePath;
  if (!novelId || !path) return;
  try {
    const file = await api(`/api/novels/${novelId}/files/${encodePath(path)}`, { headers: authHeaders() });
    if (!state.novel || state.novel.id !== novelId || state.filePath !== path) return;
    state.fileEditing = true;
    state.fileDraft = file.content || "";
    state.fileOriginal = file.content || "";
    state.fileMtime = typeof file.mtime === "number" ? file.mtime : 0;
    state.fileSaving = false;
    await renderShell();
  } catch (err) {
    setError(err.message);
  }
}

async function saveSharedFile() {
  const novelId = state.novel && state.novel.id;
  const path = state.filePath;
  if (!novelId || !path || !state.fileEditing || state.fileSaving) return false;
  if (state.fileDraft === state.fileOriginal) return true;
  const content = state.fileDraft;
  const baseMtime = state.fileMtime;
  state.fileSaving = true;
  const stateNode = document.querySelector("#file-save-state");
  const saveBtn = document.querySelector("#save-file");
  if (stateNode) stateNode.textContent = "正在保存…";
  if (saveBtn) saveBtn.disabled = true;
  try {
    const result = await api(`/api/novels/${novelId}/files/${encodePath(path)}`, {
      method: "PUT",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ content, summary: `手动编辑 ${path}`, base_mtime: baseMtime }),
    });
    if (!state.fileEditing || state.filePath !== path) return true;
    state.fileOriginal = content;
    if (result && typeof result.mtime === "number") state.fileMtime = result.mtime;
    if (stateNode) stateNode.textContent = "已保存";
    showToast(`已保存「${path}」`);
    return true;
  } catch (err) {
    if (state.fileEditing && state.filePath === path) {
      if (stateNode) stateNode.textContent = "保存失败";
      setError(err.message);
    }
    return false;
  } finally {
    if (state.fileEditing && state.filePath === path) {
      state.fileSaving = false;
      if (saveBtn && saveBtn.isConnected) saveBtn.disabled = false;
    }
  }
}

async function finishFileEdit() {
  if (state.fileSaving) return;
  if (fileEditDirty()) {
    setError("");
    const saved = await saveSharedFile();
    if (!saved) {
      const discard = await confirmDialog({
        title: "保存失败",
        message: "当前无法保存到服务器，仍要离开编辑吗？未保存的修改会丢失。",
        confirmText: "放弃修改",
        cancelText: "继续编辑",
        danger: true,
      });
      if (!discard) return;
    }
  }
  resetFileEdit();
  await renderShell();
}

async function renderFiles(main) {
  const shared = await api(`/api/novels/${state.novel.id}/shared`, { headers: authHeaders() });
  if (!main.isConnected) return;
  const files = Object.keys(shared.files);
  if (!files.includes(state.filePath)) state.filePath = files[0] || "大纲.md";
  const body = main.querySelector("#chat-body");
  const actions = main.querySelector("#head-actions");
  const canHistory = SNAPSHOT_FILES.includes(state.filePath);
  // 只有大纲、世界观、人物设定可以在线编辑；改动记录、章节目录与章节正文各有入口。
  const canEdit = canHistory;
  if (state.fileEditing && !canEdit) resetFileEdit();
  if (state.fileEditing) {
    actions.innerHTML = "";
  } else {
    actions.innerHTML = `
      ${canEdit ? '<button class="btn small" id="edit-file" type="button">编辑</button>' : ""}
      <label class="btn secondary small">上传文件<input id="import-file" type="file" accept="${IMPORT_ACCEPT}" hidden /></label>
      ${canHistory ? '<button class="btn secondary small" id="file-history" type="button">历史</button>' : ""}
      <button class="btn secondary small" id="export-open" type="button">导出</button>
    `;
    actions.querySelector("#import-file").addEventListener("change", importSharedFile);
    actions.querySelector("#export-open").addEventListener("click", openExportDialog);
    const historyBtn = actions.querySelector("#file-history");
    if (historyBtn) historyBtn.addEventListener("click", () => openFileHistoryDialog(state.filePath));
    const editBtn = actions.querySelector("#edit-file");
    if (editBtn) editBtn.addEventListener("click", () => { void enterFileEdit(); });
  }

  const rail = document.querySelector("#file-rail");
  if (rail) {
    rail.innerHTML = `
      <div class="file-rail-head"><span>共享资料</span><span class="muted">${files.length} 个文件</span></div>
      <div class="file-rail-list" id="file-rail-list"></div>
    `;
    const list = rail.querySelector("#file-rail-list");
    files.forEach((path) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `file-rail-item ${path === state.filePath ? "active" : ""}`;
      btn.textContent = path;
      btn.addEventListener("click", async () => {
        if (path === state.filePath) {
          state.filesOpen = false;
          return;
        }
        if (!(await confirmDiscardFileEdit())) return;
        resetFileEdit();
        state.filePath = path;
        state.filesOpen = false;
        await renderShell();
      });
      list.appendChild(btn);
    });
  }

  if (state.fileEditing) {
    body.innerHTML = `
      <div class="panel-page files-page">
        <div class="error" data-error></div>
        <div class="chapter-reader-head row editor-toolbar">
          <button class="btn secondary" id="finish-file-edit" type="button">完成</button>
          <span class="editor-save-state" id="file-save-state" role="status"></span>
          <div class="tool-right">
            <span class="muted" id="file-editor-words"></span>
            <button class="btn" id="save-file" type="button">保存</button>
          </div>
        </div>
        <div class="chapter-editor" id="file-editor-wrap">
          <textarea id="file-editor" spellcheck="false" placeholder="在这里编辑共享资料…"></textarea>
          <div class="chapter-editor-meta muted">
            <span>保存后写入改动记录${canHistory ? "，旧内容进入历史版本" : ""}；字数、设定中心与智能体上下文都会使用最新内容。</span>
          </div>
        </div>
      </div>
    `;
    const editor = body.querySelector("#file-editor");
    const wrap = body.querySelector("#file-editor-wrap");
    const wordsNode = body.querySelector("#file-editor-words");
    const stateNode = body.querySelector("#file-save-state");
    const saveBtn = body.querySelector("#save-file");
    editor.value = state.fileDraft;
    applyEditorPrefs(wrap, readEditorPrefs());
    const syncWords = () => {
      wordsNode.textContent = `${formatNumber(countDraftWords(state.fileDraft))} 字`;
    };
    const save = async () => {
      setError("");
      const ok = await saveSharedFile();
      if (ok) syncWords();
    };
    editor.addEventListener("input", () => {
      state.fileDraft = editor.value;
      syncWords();
      if (stateNode) stateNode.textContent = state.fileDraft === state.fileOriginal ? "" : "有未保存修改";
    });
    syncWords();
    if (state.fileDraft !== state.fileOriginal && stateNode) stateNode.textContent = "有未保存修改";
    saveBtn.addEventListener("click", () => { void save(); });
    body.querySelector("#finish-file-edit").addEventListener("click", () => { void finishFileEdit(); });
    body.querySelector(".files-page").addEventListener("keydown", (event) => {
      if ((event.ctrlKey || event.metaKey) && !event.altKey && (event.key === "s" || event.key === "S")) {
        event.preventDefault();
        void save();
      }
    });
    editor.focus();
    return;
  }

  body.innerHTML = `
    <div class="panel-page">
      <div class="error" data-error></div>
      <article class="file-article md-body" id="file-article"></article>
      <div class="file-actions row">
        <span class="muted">大纲、世界观、人物设定可在页面内直接编辑并保留历史版本；章节请到「章节」页编辑。上传支持 txt / md / docx，共享资料单个不超过 10MB，章节文件不超过 2MB。</span>
      </div>
    </div>
  `;
  fillMarkdown(body.querySelector("#file-article"), shared.files[state.filePath] || "");
}

function formatUploadSize(bytes) {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)}MB`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)}KB`;
  return `${bytes} 字节`;
}

async function importSharedFile(event) {
  const input = event.target;
  const file = input.files[0];
  if (!file) return;
  input.value = "";
  // 导入失败必须当场说清是哪个文件、什么原因，同时写进页面错误行和 toast，避免静默失败。
  const fail = (reason) => {
    const message = `导入「${file.name}」失败：${reason}`;
    setError(message);
    showToast(message);
  };
  const match = file.name.match(/\.[^.]+$/);
  const suffix = match ? match[0].toLowerCase() : "";
  if (!ALLOWED_IMPORT_SUFFIXES.includes(suffix)) {
    fail(`不支持${suffix ? `「${suffix}」后缀` : "没有后缀的文件"}，只能导入 txt、md、docx`);
    return;
  }
  if (file.size === 0) {
    fail("文件是空的，没有可导入的内容");
    return;
  }
  const target = state.filePath === "改动记录.md" ? "大纲.md" : state.filePath;
  // 章节文件的上限是 2MB（超过就再也保存不了，也不能记历史），共享资料仍是 10MB。
  const isChapter = target.startsWith("章节/");
  const limit = isChapter ? MAX_CHAPTER_BYTES : MAX_UPLOAD_BYTES;
  if (file.size > limit) {
    fail(
      isChapter
        ? `该章节文件超过 ${formatUploadSize(limit)}，请拆分后导入`
        : `文件 ${formatUploadSize(file.size)}，超过 10MB 上限，请拆分后再上传`
    );
    return;
  }
  const ok = await confirmDialog({
    title: "覆盖导入",
    message: `上传的文件会替换「${target}」当前的全部内容，原内容会先保存为该文件的历史版本。确定继续吗？`,
    confirmText: "覆盖导入",
    cancelText: "取消",
    danger: true,
  });
  if (!ok) return;
  const form = new FormData();
  form.append("target", target);
  form.append("file", file);
  // 页面当前看到的版本：已存在的文件带上 mtime，后端才能发现导入期间的冲突。
  // 共享资料列表不带修改时间，导入前重新读取目标文件当前版本，避免漏传后被拒绝。
  let knownMtime = null;
  try {
    const currentFile = await api(`/api/novels/${state.novel.id}/files/${encodePath(target)}`, { headers: authHeaders() });
    if (currentFile && typeof currentFile.mtime === "number") knownMtime = currentFile.mtime;
  } catch (err) {
    if (err.authExpired) {
      fail("登录已过期，请重新登录后再上传一次");
      return;
    }
    // 目标还不存在时可以不带版本，直接导入。
  }
  if (typeof knownMtime === "number") form.append("base_mtime", String(knownMtime));
  try {
    await api(`/api/novels/${state.novel.id}/import`, {
      method: "POST",
      headers: authHeaders(),
      body: form,
    });
    await renderShell();
    setError("");
    showToast(`已把「${file.name}」导入到「${target}」`);
  } catch (err) {
    if (err.authExpired) {
      fail("登录已过期，请重新登录后再上传一次");
      return;
    }
    fail(err.message || "未知原因");
  }
}

const EXPORT_TIMEOUT_MS = 120000;

function exportFormatShort(item) {
  return item.label.replace(/（.*?）$/, "");
}

async function openExportDialog() {
  closeExistingModal("#export-dialog");
  // 先立刻把弹窗放出来，章节列表回来再填：点「导出」不能像没反应。
  const mask = $(
    `<div class="modal-mask" id="export-dialog" role="dialog" aria-modal="true" aria-label="导出小说">
      <div class="modal-card stack">
        <h3>导出小说</h3>
        <div class="stack">
          <label>格式
            <select id="export-format">
              ${EXPORT_FORMATS.map((item) => `<option value="${item.id}">${escapeHtml(item.label)}</option>`).join("")}
            </select>
          </label>
          <label>导出内容
            <select id="export-scope">
              <option value="">整本小说</option>
            </select>
          </label>
          <p class="muted export-scope-hint" data-scope-hint>正在加载章节列表…</p>
        </div>
        <div class="export-status" data-status hidden>
          <span data-status-text></span>
          <div class="export-progress-track" hidden data-progress-track>
            <div class="export-progress-bar" data-progress-bar style="width:0%"></div>
          </div>
          <p class="muted" data-progress-detail hidden></p>
        </div>
        <div class="error" data-error></div>
        <div class="row modal-actions">
          <button class="btn secondary" id="export-cancel" type="button">取消</button>
          <button class="btn" id="export-start" type="button">开始导出</button>
        </div>
      </div>
    </div>`
  );
  document.body.appendChild(mask);
  const formatSelect = mask.querySelector("#export-format");
  const scopeSelect = mask.querySelector("#export-scope");
  const scopeHint = mask.querySelector("[data-scope-hint]");
  const startBtn = mask.querySelector("#export-start");
  const errorNode = mask.querySelector("[data-error]");
  const statusNode = mask.querySelector("[data-status]");
  const statusText = mask.querySelector("[data-status-text]");
  let closed = false;
  let controller = null;
  const onKey = (event) => {
    if (event.key === "Escape") close();
  };
  // 取消只有一个入口：按钮、Esc、点遮罩都走这里，进行中的请求立刻中止。
  let exportJobId = "";
  let cancelRequested = false;
  const close = () => {
    if (closed) return;
    closed = true;
    document.removeEventListener("keydown", onKey);
    cancelRequested = true;
    if (controller) {
      controller.abort();
      controller = null;
    }
    // 页面明确取消时通知服务端停止生成；网络抖动不走这条路径。
    if (exportJobId) {
      api(`/api/novels/${state.novel.id}/export/${exportJobId}/cancel`, {
        method: "POST",
        headers: authHeaders(),
      }).catch(() => {});
    }
    mask.remove();
  };
  mask._close = close;
  document.addEventListener("keydown", onKey);
  mask.addEventListener("click", (event) => {
    if (event.target === mask) close();
  });
  mask.querySelector("#export-cancel").addEventListener("click", close);

  try {
    const info = await api(`/api/novels/${state.novel.id}/chapters`, { headers: authHeaders() });
    if (closed) return;
    const chapters = info.chapters || [];
    scopeSelect.insertAdjacentHTML(
      "beforeend",
      chapters
        .map(
          (chapter) =>
            `<option value="${escapeHtml(chapter.path)}" data-label="${escapeHtml(chapter.name)}">${escapeHtml(chapter.name)}</option>`
        )
        .join("")
    );
    if (chapters.length) {
      scopeHint.hidden = true;
    } else {
      scopeHint.textContent = "还没有章节，可以导出整本小说。";
    }
  } catch (err) {
    if (closed) return;
    // 章节列表失败不影响导出整本。
    scopeHint.hidden = false;
    scopeHint.textContent = "章节列表没加载出来，仍可导出整本小说。";
  }

    const progressTrack = mask.querySelector("[data-progress-track]");
  const progressBar = mask.querySelector("[data-progress-bar]");
  const progressDetail = mask.querySelector("[data-progress-detail]");
  startBtn.addEventListener("click", async () => {
    if (controller) return;
    const part = scopeSelect.value;
    const label = part ? scopeSelect.selectedOptions[0].dataset.label : "";
    const item = EXPORT_FORMATS.find((entry) => entry.id === formatSelect.value) || EXPORT_FORMATS[0];
    errorNode.textContent = "";
    startBtn.disabled = true;
    cancelRequested = false;
    exportJobId = "";
    statusText.textContent = `正在生成 ${exportFormatShort(item)}…`;
    statusNode.hidden = false;
    progressTrack.hidden = false;
    progressDetail.hidden = false;
    progressBar.style.width = "0%";
    progressDetail.textContent = "已处理 0 行";
    controller = new AbortController();
    try {
      await runExport(item.id, part, label, {
        shouldCancel: () => cancelRequested || closed,
        onJob: (jobId) => { exportJobId = jobId; },
        onProgress: (progress) => {
          if (!statusNode.isConnected) return;
          const percent = Math.max(0, Math.min(100, Number(progress.percent) || 0));
          progressBar.style.width = `${percent}%`;
          statusText.textContent = progress.message || `正在生成 ${exportFormatShort(item)}…`;
          if (progress.total_units) {
            progressDetail.textContent = `已处理 ${progress.done_units || 0}/${progress.total_units} 行（${percent}%）`;
          } else {
            progressDetail.textContent = progress.message || `进度 ${percent}%`;
          }
        },
      });
      controller = null;
      exportJobId = "";
      statusNode.hidden = true;
      close();
      showToast("已开始下载，请查看浏览器的下载记录");
    } catch (err) {
      if (closed || (err && err.name === "AbortError")) return;
      controller = null;
      statusNode.hidden = true;
      startBtn.disabled = false;
      const message = err.message || "导出失败";
      if (errorNode.isConnected) errorNode.textContent = message;
      else setError(message);
    }
  });
}

async function runExport(format, part, label, { onProgress = null, onJob = null, shouldCancel = null } = {}) {
  const item = EXPORT_FORMATS.find((entry) => entry.id === format) || EXPORT_FORMATS[0];
  const params = new URLSearchParams({ format: item.id });
  if (part) params.set("part", part);
  const started = await api(`/api/novels/${state.novel.id}/export?${params.toString()}`, {
    method: "POST",
    headers: authHeaders(),
  });
  const jobId = started.job_id;
  if (onJob) onJob(jobId);
  const deadline = Date.now() + EXPORT_TIMEOUT_MS;
  while (Date.now() < deadline) {
    if (shouldCancel && shouldCancel()) {
      try {
        await api(`/api/novels/${state.novel.id}/export/${jobId}/cancel`, {
          method: "POST",
          headers: authHeaders(),
        });
      } catch (err) {
        // 取消请求失败也继续结束本地等待。
      }
      const err = new Error("已取消导出");
      err.name = "AbortError";
      throw err;
    }
    const progress = await api(`/api/novels/${state.novel.id}/export/${jobId}/status`, {
      headers: authHeaders(),
    });
    if (onProgress) onProgress(progress);
    if (progress.status === "done" && progress.download_ready) {
      const response = await fetch(`/api/novels/${state.novel.id}/export/${jobId}/download`, {
        headers: authHeaders(),
      });
      if (!response.ok) {
        let message = "下载导出文件失败，请稍后重试";
        try {
          const payload = await response.json();
          const detail = payload && payload.detail;
          if (typeof detail === "string" && detail) message = detail;
        } catch (err) {}
        throw new Error(message);
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      const suffix = part ? ` · ${label || part.split("/").pop().replace(/\.md$/, "")}` : "";
      link.href = url;
      link.download = `${state.novel.title}${suffix}.${item.ext}`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 10000);
      return progress;
    }
    if (progress.status === "cancelled") {
      const err = new Error("已取消导出");
      err.name = "AbortError";
      throw err;
    }
    if (progress.status === "error" || progress.status === "failed") {
      throw new Error(progress.error || "导出失败，请稍后重试");
    }
    await new Promise((resolve) => setTimeout(resolve, 800));
  }
  throw new Error(`导出超时（超过 ${EXPORT_TIMEOUT_MS / 1000} 秒），请稍后重试`);
}

function openFileHistoryDialog(path) {
  closeExistingModal("#file-history-dialog");
  const fileName = path.split("/").pop();
  const mask = $(
    `<div class="modal-mask" id="file-history-dialog" role="dialog" aria-modal="true" aria-label="${escapeHtml(fileName)} 历史版本">
      <div class="modal-card stack history-modal">
        <h3>${escapeHtml(fileName)} · 历史版本</h3>
        <p class="muted">每次智能体写入、手动保存、导入或恢复前的旧内容都会保存在这里，每个文件保留最近 10 个版本。</p>
        <div class="history-cols">
          <div class="history-list" id="file-history-list"></div>
          <div class="history-pane" id="file-history-pane">
            <div class="hist-pane-head">
              <div class="hist-pane-meta" id="file-history-meta"></div>
              <div class="hist-pane-actions">
                <div class="history-view-toggle" id="file-history-view-toggle" hidden>
                  <button class="btn ghost small" type="button" data-history-view="compare">对照当前</button>
                  <button class="btn ghost small" type="button" data-history-view="version">只看这一版</button>
                </div>
                <button class="btn secondary" id="file-history-restore" type="button" disabled>恢复此版本</button>
              </div>
            </div>
            <p class="history-compare-note" id="file-history-compare-note" hidden></p>
            <article class="file-article md-body history-preview" id="file-history-preview"><p class="muted">从左侧选择一个版本，对照当前内容查看差异。</p></article>
          </div>
        </div>
        <div class="error" data-error></div>
        <div class="row modal-actions">
          <button class="btn secondary" id="file-history-close" type="button">关闭</button>
        </div>
      </div>
    </div>`
  );
  document.body.appendChild(mask);
  const onKey = (event) => {
    if (event.key === "Escape") close();
  };
  const close = () => {
    document.removeEventListener("keydown", onKey);
    mask.remove();
  };
  mask._close = close;
  document.addEventListener("keydown", onKey);
  mask.addEventListener("click", (event) => {
    if (event.target === mask) close();
  });
  mask.querySelector("#file-history-close").addEventListener("click", close);

  const list = mask.querySelector("#file-history-list");
  const pane = mask.querySelector("#file-history-pane");
  const preview = mask.querySelector("#file-history-preview");
  const meta = mask.querySelector("#file-history-meta");
  const restoreBtn = mask.querySelector("#file-history-restore");
  const errorNode = mask.querySelector("[data-error]");
  const compare = bindHistoryCompare(
    pane,
    preview,
    mask.querySelector("#file-history-compare-note"),
    mask.querySelector("#file-history-view-toggle")
  );
  let selected = null;
  let versions = [];
  const novelId = state.novel ? state.novel.id : "";

  const selectVersion = async (version, item) => {
    selected = version;
    list.querySelectorAll(".history-item").forEach((node) => node.classList.toggle("selected", node === item));
    restoreBtn.disabled = true;
    errorNode.textContent = "";
    meta.textContent = "正在读取…";
    compare.clear();
    preview.classList.remove("history-diff");
    preview.innerHTML = '<p class="muted">正在读取…</p>';
    try {
      const detail = await api(
        `/api/novels/${novelId}/files/history/${encodeURIComponent(version.id)}?path=${encodeURIComponent(path)}`,
        { headers: authHeaders() }
      );
      let currentText = "";
      let currentError = "";
      try {
        currentText = await readCurrentFileText(path);
      } catch (err) {
        currentError = err.message || "当前内容读取失败";
      }
      if (selected !== version || !preview.isConnected) return;
      meta.textContent = `${version.created_at} · ${version.source_label} · ${formatNumber(version.words)} 字`;
      compare.show(detail.content || "", currentText, currentError);
      restoreBtn.disabled = false;
    } catch (err) {
      if (selected !== version || !preview.isConnected) return;
      meta.textContent = "";
      preview.innerHTML = '<p class="muted">读取历史版本失败。</p>';
      errorNode.textContent = err.message || "读取历史版本失败";
    }
  };

  const restoreVersion = async () => {
    const version = selected;
    if (!version) return;
    const first = await confirmDialog({
      title: "恢复历史版本",
      message: `确定把「${fileName}」恢复到 ${version.created_at}（${version.source_label}，${formatNumber(version.words)} 字）的版本吗？当前内容会先保存到历史记录。`,
      confirmText: "下一步",
      cancelText: "取消",
    });
    if (!first) return;
    const second = await confirmDialog({
      title: "再次确认恢复",
      message: `恢复后，「${fileName}」当前内容会被 ${version.created_at} 的版本覆盖。确定继续吗？`,
      confirmText: "确认恢复",
      cancelText: "再想想",
      danger: true,
    });
    if (!second) return;
    if (!restoreBtn.isConnected) return;
    restoreBtn.disabled = true;
    errorNode.textContent = "";
    try {
      await api(`/api/novels/${novelId}/files/history/${encodeURIComponent(version.id)}/restore`, {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ path }),
      });
      close();
      await renderShell();
      showToast(`已恢复到 ${version.created_at} 的版本`);
    } catch (err) {
      restoreBtn.disabled = false;
      errorNode.textContent = err.message || "恢复失败";
    }
  };
  restoreBtn.addEventListener("click", restoreVersion);

  api(`/api/novels/${novelId}/files/history?path=${encodeURIComponent(path)}`, { headers: authHeaders() })
    .then((data) => {
      if (!mask.isConnected) return;
      versions = data.versions || [];
      if (!versions.length) {
        list.innerHTML = `<div class="empty chapter-empty">这个文件还没有历史版本。每次智能体写入、手动保存或导入前，旧内容都会自动保存在这里。</div>`;
        pane.hidden = true;
        return;
      }
      versions.forEach((version, index) => {
        const item = document.createElement("button");
        item.type = "button";
        item.className = "history-item";
        item.innerHTML = `
          <span class="history-item-main">
            <span class="history-item-title">${escapeHtml(version.title || fileName)}</span>
            <span class="history-item-meta">
              <span class="history-tag">${escapeHtml(version.source_label)}</span>
              <span>${escapeHtml(version.created_at)}</span>
              <span>${formatNumber(version.words)} 字</span>
            </span>
          </span>
        `;
        item.addEventListener("click", () => selectVersion(version, item));
        list.appendChild(item);
        if (index === 0) selectVersion(version, item);
      });
    })
    .catch((err) => {
      if (!mask.isConnected) return;
      errorNode.textContent = err.message || "读取历史版本失败";
      list.innerHTML = `<div class="empty chapter-empty">历史版本读取失败。</div>`;
      pane.hidden = true;
    });
}


const CHAPTER_STATUS_LABELS = {
  planned: "待确认",
  confirmed: "待写",
  drafting: "写作中",
  draft: "初稿",
  backfill_pending: "核对中",
  backfill_failed: "核对未完成",
  reviewed: "已审",
  written: "已写",
};
const SEVERITY_LABELS = { error: "错误", warning: "提醒", suggestion: "建议" };
const REVIEW_STATUS_LABELS = { open: "待处理", fixed: "已修复", ignored: "已忽略" };
const STUDIO_TABS = [
  { id: "characters", label: "人物" },
  { id: "world", label: "世界观" },
  { id: "timeline", label: "时间线" },
  { id: "foreshadowing", label: "伏笔" },
  { id: "review", label: "审稿问题" },
];

function statusPill(status, label) {
  return `<span class="status-pill ${escapeHtml(status || "")}">${escapeHtml(label)}</span>`;
}

function studioChapterMap(data) {
  const map = {};
  ((data.workbench && data.workbench.chapters) || []).forEach((entry) => {
    if (entry.number !== null && entry.number !== undefined) map[entry.number] = entry;
  });
  return map;
}

function studioCharacterNames(data) {
  const map = {};
  ((data.characters && data.characters.items) || []).forEach((item) => {
    if (item.id) map[item.id] = item.name || item.id;
  });
  return map;
}

function studioChapterChip(number, data) {
  if (number === null || number === undefined || number === "") return "";
  const entry = studioChapterMap(data)[number];
  if (entry && entry.has_file) {
    return `<button class="chip link" type="button" data-studio-chapter="${escapeHtml(entry.path)}">第${escapeHtml(String(number))}章</button>`;
  }
  return `<span class="chip">第${escapeHtml(String(number))}章${entry ? " · 待写" : ""}</span>`;
}

function studioEmptyHtml(title, hint) {
  return `
    <div class="studio-empty">
      <div class="studio-empty-title">${escapeHtml(title)}</div>
      <p class="muted studio-empty-hint">${escapeHtml(hint || "")}</p>
      <button class="btn secondary" id="studio-go-chat" type="button">去和主智能体对话</button>
    </div>
  `;
}

function staleTip(section, sourceLabel) {
  if (!section || !section.stale) return "";
  return `<div class="stale-tip">${escapeHtml(sourceLabel)}在上次整理后有改动，这里的内容可能已过期。</div>`;
}

async function openChapterFromStudio(path) {
  if (!state.novel || !path) return;
  state.view = "chapters";
  state.chapterPath = path;
  state.chapterEditing = false;
  state.chapterHistoryOpen = false;
  state.chapterHistoryPreview = "";
  await renderShell();
}

async function goToMainChat() {
  if (!state.novel) return;
  state.agentId = "main";
  state.view = "chat";
  await renderShell();
}

function stopWorkbenchPolling() {
  if (state.workbenchPollTimer) {
    clearTimeout(state.workbenchPollTimer);
    state.workbenchPollTimer = null;
  }
}

function workbenchSignature(data) {
  const wb = (data && data.workbench) || {};
  const pipeline = (wb.pipeline || []).map((stage) => [stage.id, stage.status, stage.running ? 1 : 0, stage.progress || "", stage.summary || ""]);
  const activity = (wb.activity || []).map((item) => [item.agent_id, item.progress || ""]);
  const chapters = (wb.chapters || []).map((entry) => [entry.path || entry.number, entry.status, entry.has_file ? 1 : 0, entry.words || 0]);
  const first = (wb.recent_changes || [])[0] || {};
  return JSON.stringify({ pipeline, activity, chapters, counts: wb.counts || {}, change: [first.time || "", first.summary || ""] });
}

function scheduleWorkbenchRefresh(active) {
  stopWorkbenchPolling();
  const novelId = state.novel && state.novel.id;
  if (!novelId || state.view !== "workbench") return;
  // 有任务在跑时快速刷新；空闲时慢速轮询，也能发现后台自动核对或其它窗口启动的任务。
  const delay = active ? 2500 : 6000;
  state.workbenchPollTimer = setTimeout(async () => {
    state.workbenchPollTimer = null;
    if (!state.novel || state.novel.id !== novelId || state.view !== "workbench") return;
    let fresh;
    try {
      fresh = await api(`/api/novels/${novelId}/studio`, { headers: authHeaders() });
    } catch {
      if (state.novel && state.novel.id === novelId && state.view === "workbench") scheduleWorkbenchRefresh(true);
      return;
    }
    if (!state.novel || state.novel.id !== novelId || state.view !== "workbench") return;
    const body = document.querySelector("#chat-body");
    if (!body) return;
    if (workbenchSignature(fresh) !== state.workbenchSig) paintWorkbench(body, fresh);
    else scheduleWorkbenchRefresh(Boolean((fresh.workbench || {}).active));
  }, delay);
}

async function renderWorkbench(body) {
  if (!state.novel) return;
  const novelId = state.novel.id;
  let data;
  try {
    data = await api(`/api/novels/${novelId}/studio`, { headers: authHeaders() });
  } catch (err) {
    if (!body.isConnected) return;
    body.innerHTML = `<div class="panel-page"><div class="empty">${escapeHtml(err.message || "工作台加载失败，请稍后重试。")}</div></div>`;
    return;
  }
  if (!body.isConnected || !state.novel || state.novel.id !== novelId || state.view !== "workbench") return;
  paintWorkbench(body, data);
}

function paintWorkbench(body, data) {
  const wb = data.workbench || {};
  const counts = wb.counts || {};
  const review = data.review || {};
  const total = Number(counts.total_words || 0);
  const target = Number(counts.target_words || 0);
  const percent = target > 0 ? Math.min(100, Math.round((total / target) * 100)) : 0;
  const progressText = target > 0 ? `${formatNumber(total)} / ${formatNumber(target)} 字 · ${percent}%` : `${formatNumber(total)} 字`;
  const pipeline = wb.pipeline || [];
  const chapters = wb.chapters || [];
  const changes = wb.recent_changes || [];
  const visibleChanges = changes.slice(0, 8);
  const activity = wb.activity || [];
  const openIssues = ((review.issues || [])).filter((issue) => (issue.status || "open") === "open");
  const issueOpen = Number(counts.issue_open || openIssues.length);

  const activityHtml = activity.length
    ? `<div class="wb-activity">${activity
        .map((item) => `<span class="wb-activity-item"><span class="wb-pulse"></span><span>正在工作：<b>${escapeHtml(item.name)}</b> · ${escapeHtml(item.progress)}</span></span>`)
        .join("")}</div>`
    : "";

  const pipelineHtml = pipeline
    .map((stage) => {
      const running = Boolean(stage.running);
      const actionText = stage.status === "done" ? "查看" : stage.id === "review" ? "查看清单" : "去处理";
      const liveHtml = running ? '<span class="pipeline-live">进行中</span>' : "";
      const progressHtml = running
        ? `<span class="pipeline-progress">${escapeHtml(stage.progress || "正在进行…")}</span>`
        : "";
      return `
        <button class="pipeline-card ${escapeHtml(stage.status || "")}${running ? " running" : ""}" type="button" data-stage="${escapeHtml(stage.id)}"${running ? ' aria-busy="true"' : ""}>
          <span class="pipeline-title"><span class="pipeline-dot"></span>${escapeHtml(stage.title)}${liveHtml}</span>
          <span class="pipeline-summary">${escapeHtml(stage.summary || "")}</span>
          ${progressHtml}
          <span class="pipeline-action">${running ? "正在运行…" : `${actionText} →`}</span>
        </button>`;
    })
    .join("");
  const workbenchActive = Boolean(wb.active) || activity.length > 0 || pipeline.some((stage) => Boolean(stage.running));

  const chapterHtml = chapters.length
    ? chapters
        .map((entry) => {
          const card = entry.card || {};
          const statusMeta = chapterStatusMeta(entry.status || "written");
          const metaParts = [];
          if (entry.has_file) {
            metaParts.push(`${formatNumber(entry.words)} 字`);
            if (entry.updated_at) metaParts.push(entry.updated_at);
          } else {
            if (card.target_words) metaParts.push(`目标 ${formatNumber(card.target_words)} 字`);
            metaParts.push("章节卡");
          }
          const goalHtml = !entry.has_file && card.goal ? `<span class="wb-chapter-goal">${escapeHtml(card.goal)}</span>` : "";
          const noText = entry.number !== null && entry.number !== undefined ? `第${entry.number}章` : "章节";
          let titleText = entry.title || entry.name || "";
          if (noText !== "章节") {
            const prefix = `${noText} `;
            if (titleText.startsWith(prefix)) titleText = titleText.slice(prefix.length);
          }
          return `
            <button class="wb-chapter ${entry.has_file ? "" : "is-planned"}" type="button" data-wb-chapter="${escapeHtml(entry.path || "")}" data-has-file="${entry.has_file ? "1" : "0"}" title="${entry.has_file ? "打开章节" : "打开写作卡"}">
              <span class="wb-chapter-no">${escapeHtml(noText)}</span>
              <span class="wb-chapter-main">
                <span class="wb-chapter-title">${escapeHtml(titleText)}</span>
                <span class="wb-chapter-meta">${escapeHtml(metaParts.join(" · "))}</span>
                ${goalHtml}
              </span>
              ${statusPill(statusMeta.pill, statusMeta.label)}
            </button>`;
        })
        .join("")
    : `<div class="studio-empty"><div class="studio-empty-title">还没有章节</div><p class="muted studio-empty-hint">可以点上方「章节计划」或「正文」进入章节页，让写作智能体开始第一章。</p></div>`;

  const issueHtml = openIssues.length
    ? openIssues
        .slice(0, 3)
        .map((issue) => {
          const severity = issue.severity || "suggestion";
          return `
            <button class="issue-mini" type="button" data-wb-issue="${escapeHtml(issue.id || "")}">
              <span class="row">
                <span class="sev-tag ${escapeHtml(severity)}">${escapeHtml(SEVERITY_LABELS[severity] || severity)}</span>
                <span class="issue-mini-title">第${escapeHtml(String(issue.chapter ?? "?"))}章 · ${escapeHtml(issue.type || "审稿问题")}</span>
              </span>
              <span class="issue-mini-desc">${escapeHtml(issue.description || "")}</span>
            </button>`;
        })
        .join("")
    : review.available
      ? `<div class="muted wb-empty-line">没有待处理的审稿问题。</div>`
      : `<div class="muted wb-empty-line">还没有审稿报告。</div>`;

  const changeHtml = visibleChanges.length
    ? `<ol class="wb-change-list">${visibleChanges
        .map(
          (change) => `
          <li class="wb-change">
            <span class="wb-change-head"><span>${escapeHtml(change.time || "")}</span><span class="wb-change-actor">${escapeHtml(change.actor || "系统")}</span></span>
            <span class="wb-change-summary">${escapeHtml(change.summary || "")}</span>
          </li>`
        )
        .join("")}</ol>`
    : `<div class="muted wb-empty-line">还没有改动记录。</div>`;

  const scrollTop = body.scrollTop;
  body.innerHTML = `
    <div class="panel-page wb-page">
      <section class="progress-card wb-hero">
        <div class="wb-hero-head">
          <div>
            <div class="wb-eyebrow">创作总览</div>
            <div class="wb-hero-title">《${escapeHtml((state.novel && state.novel.title) || "")}》</div>
          </div>
          <div class="wb-progress-num">${progressText}</div>
        </div>
        <div class="progress-track wb-progress-track"><div class="progress-fill" style="width:${percent}%"></div></div>
        <div class="wb-stats">
          <div class="wb-stat"><b>${formatNumber(counts.chapter_count || 0)}</b><span>已写章节</span></div>
          <div class="wb-stat"><b>${formatNumber(counts.planned_count || 0)}</b><span>待写章节</span></div>
          <div class="wb-stat"><b>${formatNumber(counts.character_count || 0)}</b><span>人物</span></div>
          <div class="wb-stat"><b>${formatNumber(issueOpen)}</b><span>待处理问题</span></div>
        </div>
        ${activityHtml}
      </section>

      <section class="wb-section">
        <div class="section-head"><h3>创作流水线</h3><span class="muted">${workbenchActive ? "实时更新中" : "从设定到审稿"}</span></div>
        <div class="pipeline-grid">${pipelineHtml}</div>
      </section>

      <div class="wb-cols">
        <section class="wb-section">
          <div class="section-head"><h3>章节看板</h3><span class="muted">已写 ${formatNumber(counts.chapter_count || 0)} 章 · 待写 ${formatNumber(counts.planned_count || 0)} 章</span></div>
          <div class="wb-chapter-list">${chapterHtml}</div>
        </section>
        <aside class="wb-side">
          <section class="wb-section wb-side-card">
            <div class="section-head">
              <h3>待处理问题</h3>
              ${review.available ? '<button class="btn secondary small" type="button" data-wb-open-review>查看清单</button>' : ""}
            </div>
            ${issueHtml}
          </section>
          <section class="wb-section wb-side-card">
            <div class="section-head"><h3>最近改动</h3><span class="muted">最近 ${visibleChanges.length} 条${changes.length > visibleChanges.length ? `（共 ${changes.length} 条）` : ""}</span></div>
            ${changeHtml}
          </section>
        </aside>
      </div>
    </div>
  `;

  body.querySelectorAll("[data-stage]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const stage = pipeline.find((item) => item.id === btn.dataset.stage);
      if (!stage) return;
      if (stage.action === "file") {
        state.filePath = stage.target || "大纲.md";
        state.view = "files";
        state.filesOpen = false;
        await renderShell();
      } else if (stage.action === "review") {
        state.studioTab = "review";
        state.view = "studio";
        await renderShell();
      } else {
        state.view = "chapters";
        state.chapterPath = "";
        state.chapterEditing = false;
        state.chapterHistoryOpen = false;
        await renderShell();
      }
    });
  });
  body.querySelectorAll("[data-wb-chapter]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      if (btn.dataset.wbChapter) {
        await openChapterFromStudio(btn.dataset.wbChapter);
        return;
      }
      state.view = "chapters";
      state.chapterPath = "";
      state.chapterEditing = false;
      state.chapterHistoryOpen = false;
      await renderShell();
    });
  });
  body.querySelectorAll("[data-wb-issue]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      state.studioTab = "review";
      state.studioFocusIssue = btn.dataset.wbIssue || "";
      state.view = "studio";
      await renderShell();
    });
  });
  const reviewBtn = body.querySelector("[data-wb-open-review]");
  if (reviewBtn) {
    reviewBtn.addEventListener("click", async () => {
      state.studioTab = "review";
      state.view = "studio";
      await renderShell();
    });
  }
  body.scrollTop = scrollTop;
  state.workbenchSig = workbenchSignature(data);
  scheduleWorkbenchRefresh(workbenchActive);
}

const ROUNDTABLE_STATUS_LABELS = {
  running: "进行中",
  done: "已完成",
  failed: "失败",
  cancelled: "已停止",
  interrupted: "已中断",
};

function stopRoundtablePolling() {
  if (state.roundtablePollTimer) {
    clearTimeout(state.roundtablePollTimer);
    state.roundtablePollTimer = null;
  }
}

function roundtableSignature(data) {
  const sessions = (data && data.sessions) || [];
  return JSON.stringify({
    running: Boolean(data && data.running),
    progress: (data && data.progress) || "",
    sessions: sessions.map((item) => [
      item.id,
      item.status,
      (item.statements || []).length,
      (item.interjections || []).length,
      item.summary ? 1 : 0,
      item.adopted_at || "",
      item.error || "",
      item.progress || "",
    ]),
  });
}

function roundtableHandoffMessage(session) {
  const summary = (session && session.summary) || {};
  const lines = ["【圆桌会议纪要】", `议题：${(session && session.topic) || ""}`, `结论：${summary.conclusion || "（无）"}`];
  const block = (label, items) => {
    if (!items || !items.length) return;
    lines.push(`${label}：`);
    items.forEach((text) => lines.push(`- ${text}`));
  };
  block("共识", summary.consensus);
  block("分歧", summary.disagreements);
  block("下一步", summary.actions);
  lines.push("", "请根据以上会议纪要，把需要落实的修改更新到对应的共享资料中，并在改动记录里说明。");
  return lines.join("\n");
}

function scheduleRoundtableRefresh(active) {
  stopRoundtablePolling();
  if (!active) return;
  const novelId = state.novel && state.novel.id;
  if (!novelId || state.view !== "roundtable") return;
  state.roundtablePollTimer = setTimeout(async () => {
    state.roundtablePollTimer = null;
    if (!state.novel || state.novel.id !== novelId || state.view !== "roundtable") return;
    let fresh;
    try {
      fresh = await api(`/api/novels/${novelId}/roundtable`, { headers: authHeaders() });
    } catch {
      if (state.novel && state.novel.id === novelId && state.view === "roundtable") scheduleRoundtableRefresh(true);
      return;
    }
    if (!state.novel || state.novel.id !== novelId || state.view !== "roundtable") return;
    const body = document.querySelector("#chat-body");
    if (!body) return;
    if (roundtableSignature(fresh) !== state.roundtableSig) paintRoundtable(body, fresh);
    else scheduleRoundtableRefresh(Boolean(fresh.running));
  }, 2000);
}

async function renderRoundtable(body) {
  if (!state.novel) return;
  const novelId = state.novel.id;
  let data;
  try {
    data = await api(`/api/novels/${novelId}/roundtable`, { headers: authHeaders() });
  } catch (err) {
    if (!body.isConnected) return;
    body.innerHTML = `<div class="panel-page"><div class="empty">${escapeHtml(err.message || "圆桌会议加载失败，请稍后重试。")}</div></div>`;
    return;
  }
  if (!body.isConnected || !state.novel || state.novel.id !== novelId || state.view !== "roundtable") return;
  paintRoundtable(body, data);
}

function paintRoundtable(body, data) {
  state.roundtableData = data;
  const sessions = data.sessions || [];
  const running = Boolean(data.running);
  const agents = data.agents || [];
  const limits = data.limits || {};
  const runningSession = sessions.find((item) => item.status === "running" || item.status === "stopping") || null;
  let selected = sessions.find((item) => item.id === state.roundtableSelected) || null;
  if (!selected && runningSession) {
    selected = runningSession;
    state.roundtableSelected = runningSession.id;
    state.roundtableOpenedFromHistory = false;
  }
  const openedFromHistory = Boolean(state.roundtableOpenedFromHistory);
  const showDetail = Boolean(selected && (selected.status === "running" || selected.status === "stopping" || openedFromHistory));
  const showActions = Boolean(showDetail && openedFromHistory && selected && selected.summary);

  const defaultAgents = ["outline", "world", "characters"].filter((id) => agents.some((agent) => agent.id === id));
  const checkedIds = defaultAgents.length >= 2 ? defaultAgents : agents.slice(0, 3).map((agent) => agent.id);
  const disabledAttr = running ? " disabled" : "";
  const agentsHtml = agents.length
    ? agents
        .map(
          (agent) => `
        <label class="rt-agent" title="${escapeHtml(agent.role || "")}">
          <input type="checkbox" class="rt-agent-check" value="${escapeHtml(agent.id)}" ${checkedIds.includes(agent.id) ? "checked" : ""}${disabledAttr} />
          <span class="rt-agent-name">${escapeHtml(agent.name)}</span>
          <span class="rt-agent-role">${escapeHtml(agent.role || "")}</span>
        </label>`
        )
        .join("")
    : '<span class="muted">登记表里还没有子智能体。</span>';

  const formHtml = running
    ? `
      <div class="rt-running">
        <div class="rt-running-text"><span class="wb-pulse"></span>会议进行中：${escapeHtml(data.progress || "正在准备会议…")}</div>
        <button class="btn secondary small" id="rt-stop" type="button">停止会议</button>
      </div>`
    : `
      <div class="rt-form">
        <label class="rt-field">
          <span class="rt-label">会议议题</span>
          <input id="rt-topic" type="text" maxlength="${Number(limits.max_topic_chars || 200)}" placeholder="例如：第 3 章主角的动机是否成立？接下来该往哪走？" />
        </label>
        <div class="rt-field">
          <span class="rt-label">参与的子智能体（至少 ${Number(limits.min_participants || 2)} 位，最多 ${Number(limits.max_participants || 6)} 位）</span>
          <div class="rt-agents">${agentsHtml}</div>
        </div>
        <div class="rt-form-foot">
          <label class="rt-rounds">讨论轮数
            <select id="rt-rounds">
              <option value="1">1 轮</option>
              <option value="2" selected>2 轮</option>
              <option value="3">3 轮</option>
            </select>
          </label>
          <button class="btn" id="rt-start" type="button">开始会议</button>
        </div>
        <div class="error" data-rt-error></div>
      </div>`;

  const statements = (selected && selected.statements) || [];
  const interjections = (selected && selected.interjections) || [];
  const maxInterjections = Number(limits.max_interjections || 5);
  const interjectionsLeft = Math.max(0, maxInterjections - interjections.length);
  const interjectionsByAfter = new Map();
  interjections.forEach((item) => {
    const key = Number(item.after || 0);
    if (!interjectionsByAfter.has(key)) interjectionsByAfter.set(key, []);
    interjectionsByAfter.get(key).push(item);
  });
  const interjectionHtml = (item) => `
    <article class="rt-statement rt-interjection">
      <div class="rt-speaker">你 · 插话</div>
      <div class="rt-statement-body">${escapeHtml(item.text || "")}</div>
    </article>`;
  const interjectionsAfter = (count) => (interjectionsByAfter.get(count) || []).map(interjectionHtml).join("");
  const totalRounds = Number((selected && selected.rounds) || 0);
  const roundNumbers = [...new Set(statements.map((item) => Number(item.round) || 1))].sort((a, b) => a - b);
  for (let roundNo = 1; roundNo <= totalRounds; roundNo += 1) {
    if (!roundNumbers.includes(roundNo)) roundNumbers.push(roundNo);
  }
  roundNumbers.sort((a, b) => a - b);
  const statementParts = [interjectionsAfter(0)];
  roundNumbers.forEach((roundNo) => {
    const items = statements.filter((item) => Number(item.round) === roundNo);
    if (!items.length) return;
    const rows = items
      .map((item) => {
        const index = statements.indexOf(item);
        return `
            <article class="rt-statement">
              <div class="rt-speaker">${escapeHtml(item.name || item.agent_id || "成员")}</div>
              <div class="rt-statement-body md-body" data-rt-body="${index}"></div>
            </article>${interjectionsAfter(index + 1)}`;
      })
      .join("");
    statementParts.push(`<section class="rt-round"><div class="rt-round-head">第 ${roundNo} 轮</div>${rows}</section>`);
  });
  const statementHtml = statementParts.join("");

  const summary = selected && selected.summary;
  const listHtml = (items) =>
    items && items.length ? `<ul>${items.map((text) => `<li>${escapeHtml(text)}</li>`).join("")}</ul>` : '<p class="muted">无</p>';
  const summaryHtml = summary
    ? `
      <section class="rt-summary">
        <div class="rt-round-head">会议纪要</div>
        ${summary.conclusion ? `<p class="rt-conclusion">${escapeHtml(summary.conclusion)}</p>` : ""}
        <div class="rt-summary-grid">
          <div class="rt-summary-col"><h4>共识</h4>${listHtml(summary.consensus)}</div>
          <div class="rt-summary-col"><h4>分歧</h4>${listHtml(summary.disagreements)}</div>
          <div class="rt-summary-col"><h4>下一步</h4>${listHtml(summary.actions)}</div>
        </div>
        ${showActions ? `<div class="rt-summary-actions">
          <button class="btn" id="rt-to-main" type="button">交给主智能体执行</button>
          <button class="btn secondary" id="rt-adopt" type="button"${selected.adopted_at ? " disabled" : ""}>${selected.adopted_at ? "已采纳为决议" : "采纳为决议"}</button>
          <span class="muted rt-adopted">${selected.adopted_at ? `已于 ${escapeHtml(selected.adopted_at)} 写入改动记录` : "「采纳为决议」会把结论写进改动记录，后续对话的智能体都能读到。"}</span>
        </div>` : ""}
      </section>`
    : "";
  const progressLine =
    selected && selected.status === "running"
      ? `<div class="rt-progress"><span class="wb-pulse"></span>${escapeHtml(selected.progress || data.progress || "正在进行…")}</div>`
      : "";
  const interjectBox =
    selected && selected.status === "running"
      ? `
        <div class="rt-interject">
          <input id="rt-interject-input" type="text" maxlength="${Number(limits.max_interjection_chars || 300)}" placeholder="${interjectionsLeft > 0 ? `插话（从下一位发言者开始生效，还可插 ${interjectionsLeft} 次）` : "本场插话次数已用完"}"${interjectionsLeft > 0 ? "" : " disabled"} />
          <button class="btn secondary small" id="rt-interject-send" type="button"${interjectionsLeft > 0 ? "" : " disabled"}>插话</button>
        </div>
        <div class="error" data-rt-interject-error></div>`
      : "";
  const errorLine = selected && selected.error ? `<div class="error">${escapeHtml(selected.error)}</div>` : "";
  const detailHtml = showDetail && selected
    ? `
      <section class="rt-detail">
        <div class="rt-detail-head">
          <div>
            <div class="rt-detail-topic">${escapeHtml(selected.topic || "")}</div>
            <div class="rt-detail-meta">${escapeHtml(selected.created_at || "")} · ${selected.rounds || 0} 轮 · ${(selected.participants || [])
              .map((item) => escapeHtml(item.name || item.id))
              .join("、")}</div>
          </div>
          <div class="rt-detail-tools">
            <span class="rt-status ${escapeHtml(selected.status || "")}">${escapeHtml(ROUNDTABLE_STATUS_LABELS[selected.status] || selected.status || "")}</span>
            ${openedFromHistory ? `<button class="btn ghost small" id="rt-close-detail" type="button">收起</button>` : ""}
          </div>
        </div>
        ${progressLine}${errorLine}
        ${interjectBox}
        ${statementHtml || (selected.status === "running" ? "" : '<div class="muted">本次会议没有发言记录。</div>')}
        ${summaryHtml}
      </section>`
    : "";

  const historyHtml = sessions.length
    ? sessions
        .map(
          (item) => `
        <button class="rt-session ${selected && item.id === selected.id ? "active" : ""}" type="button" data-rt-session="${escapeHtml(item.id)}">
          <span class="rt-session-topic">${escapeHtml(item.topic || "未命名议题")}</span>
          <span class="rt-session-meta">${escapeHtml(item.created_at || "")} · ${item.rounds || 0} 轮 · ${(item.participants || []).length} 人 · ${escapeHtml(ROUNDTABLE_STATUS_LABELS[item.status] || item.status || "")}</span>
        </button>`
        )
        .join("")
    : '<div class="muted">还没有会议记录。</div>';

  const scrollTop = body.scrollTop;
  body.innerHTML = `
    <div class="panel-page rt-page">
      <section class="rt-intro">
        <div class="section-head"><h3>圆桌会议</h3><span class="muted">多位子智能体分轮发言，主智能体汇总共识与分歧</span></div>
        ${formHtml}
      </section>
      <section class="rt-history">
        <div class="section-head"><h3>历史会议</h3><span class="muted">点开查看详情；最近 ${sessions.length} 场</span></div>
        <div class="rt-session-list">${historyHtml}</div>
      </section>
      ${detailHtml}
    </div>
  `;
  body.scrollTop = scrollTop;

  const interjectInput = body.querySelector("#rt-interject-input");
  if (interjectInput) {
    if (state.roundtableInterjectDraft) {
      interjectInput.value = state.roundtableInterjectDraft;
      interjectInput.focus();
      interjectInput.setSelectionRange(interjectInput.value.length, interjectInput.value.length);
    }
    interjectInput.addEventListener("input", () => {
      state.roundtableInterjectDraft = interjectInput.value;
    });
  }

  if (statements.length) {
    body.querySelectorAll("[data-rt-body]").forEach((node) => {
      const item = statements[Number(node.dataset.rtBody)];
      if (item) fillMarkdown(node, item.content || "");
    });
  }

  const startBtn = body.querySelector("#rt-start");
  if (startBtn) {
    startBtn.addEventListener("click", async () => {
      const topicInput = body.querySelector("#rt-topic");
      const topic = ((topicInput && topicInput.value) || "").trim();
      const picked = [...body.querySelectorAll(".rt-agent-check:checked")].map((el) => el.value);
      const roundsSelect = body.querySelector("#rt-rounds");
      const rounds = Number((roundsSelect && roundsSelect.value) || 2);
      const errBox = body.querySelector("[data-rt-error]");
      const fail = (message) => {
        if (errBox) errBox.textContent = message;
      };
      if (!topic) return fail("请先填写会议议题。");
      if (picked.length < Number(limits.min_participants || 2)) {
        return fail(`至少选择 ${Number(limits.min_participants || 2)} 位参与的子智能体。`);
      }
      startBtn.disabled = true;
      fail("");
      try {
        const res = await api(`/api/novels/${state.novel.id}/roundtable`, {
          method: "POST",
          headers: authHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({ topic, agents: picked, rounds }),
        });
        state.roundtableSelected = res.session_id || "";
        state.roundtableOpenedFromHistory = false;
        await renderRoundtable(body);
      } catch (err) {
        startBtn.disabled = false;
        fail(err.message || "无法开始会议");
      }
    });
  }
  const stopBtn = body.querySelector("#rt-stop");
  if (stopBtn) {
    stopBtn.addEventListener("click", async () => {
      stopBtn.disabled = true;
      try {
        await api(`/api/novels/${state.novel.id}/roundtable/stop`, {
          method: "POST",
          headers: authHeaders({ "Content-Type": "application/json" }),
          body: "{}",
        });
      } catch (err) {
        stopBtn.disabled = false;
      }
    });
  }
  const interjectSend = body.querySelector("#rt-interject-send");
  if (interjectSend && selected) {
    const errBox = body.querySelector("[data-rt-interject-error]");
    const submitInterjection = async () => {
      const input = body.querySelector("#rt-interject-input");
      const text = ((input && input.value) || "").trim();
      if (!text) {
        if (errBox) errBox.textContent = "请先写下要插的话。";
        return;
      }
      interjectSend.disabled = true;
      if (errBox) errBox.textContent = "";
      try {
        await api(`/api/novels/${state.novel.id}/roundtable/interject`, {
          method: "POST",
          headers: authHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({ session_id: selected.id, text }),
        });
        state.roundtableInterjectDraft = "";
        showToast("已插话，会从下一位发言者开始生效");
        await renderRoundtable(body);
      } catch (err) {
        interjectSend.disabled = false;
        if (errBox) errBox.textContent = err.message || "插话失败，请稍后重试";
      }
    };
    interjectSend.addEventListener("click", submitInterjection);
    const input = body.querySelector("#rt-interject-input");
    if (input) {
      input.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          submitInterjection();
        }
      });
    }
  }
  const adoptBtn = body.querySelector("#rt-adopt");
  if (adoptBtn && selected) {
    adoptBtn.addEventListener("click", async () => {
      adoptBtn.disabled = true;
      try {
        const res = await api(`/api/novels/${state.novel.id}/roundtable/adopt`, {
          method: "POST",
          headers: authHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({ session_id: selected.id }),
        });
        showToast(res.already ? "这场会议的决议已经采纳过了" : "已采纳为决议，写入改动记录");
        await renderRoundtable(body);
      } catch (err) {
        adoptBtn.disabled = false;
        showToast(err.message || "采纳失败，请稍后重试");
      }
    });
  }
  const toMainBtn = body.querySelector("#rt-to-main");
  if (toMainBtn && selected) {
    toMainBtn.addEventListener("click", async () => {
      const novelId = state.novel.id;
      const key = chatKey(novelId, "main");
      if (state.pendingChats[key]) {
        showToast("主智能体正在生成中，等它完成后再试");
        return;
      }
      const message = roundtableHandoffMessage(selected);
      state.agentId = "main";
      state.view = "chat";
      state.roundtableInterjectDraft = "";
      await renderShell();
      const input = document.querySelector("#chat-input");
      if (!input) return;
      input.value = message;
      await sendChat();
    });
  }
  body.querySelectorAll("[data-rt-session]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = btn.dataset.rtSession || "";
      if (state.roundtableOpenedFromHistory && state.roundtableSelected === id) {
        state.roundtableOpenedFromHistory = false;
        if (!(runningSession && runningSession.id === id)) state.roundtableSelected = "";
      } else {
        state.roundtableSelected = id;
        state.roundtableOpenedFromHistory = true;
      }
      paintRoundtable(body, state.roundtableData || data);
    });
  });
  const closeDetail = body.querySelector("#rt-close-detail");
  if (closeDetail) {
    closeDetail.addEventListener("click", () => {
      state.roundtableOpenedFromHistory = false;
      if (!(runningSession && selected && runningSession.id === selected.id)) state.roundtableSelected = "";
      paintRoundtable(body, state.roundtableData || data);
    });
  }
  state.roundtableSig = roundtableSignature(data);
  scheduleRoundtableRefresh(running);
}

async function renderStudio(body) {
  if (!state.novel) return;
  const novelId = state.novel.id;
  let data;
  try {
    data = await api(`/api/novels/${novelId}/studio`, { headers: authHeaders() });
  } catch (err) {
    if (!body.isConnected) return;
    body.innerHTML = `<div class="panel-page"><div class="empty">${escapeHtml(err.message || "设定中心加载失败，请稍后重试。")}</div></div>`;
    return;
  }
  if (!body.isConnected || !state.novel || state.novel.id !== novelId || state.view !== "studio") return;
  if (!STUDIO_TABS.some((tab) => tab.id === state.studioTab)) state.studioTab = "characters";
  paintStudio(body, data);
}

function paintStudio(body, data) {
  const characters = data.characters || {};
  const timeline = data.timeline || {};
  const foreshadowing = data.foreshadowing || {};
  const review = data.review || {};
  const openIssues = Number((review.summary && review.summary.open) || 0);
  const foreshadowItems = foreshadowing.items || [];
  const foreshadowOpen = foreshadowItems.filter((item) => (item.status || "open") !== "resolved").length;
  const tabMeta = {
    characters: (characters.items || []).length,
    world: null,
    timeline: (timeline.events || []).length,
    foreshadowing: foreshadowOpen,
    review: openIssues,
  };
  const tabsHtml = STUDIO_TABS.map((tab) => {
    const count = tabMeta[tab.id];
    const badge =
      count === null || count === undefined || count === 0
        ? ""
        : `<span class="studio-tab-badge ${tab.id === "review" ? "danger" : ""}">${count}</span>`;
    return `<button class="studio-tab ${state.studioTab === tab.id ? "active" : ""}" type="button" role="tab" aria-selected="${state.studioTab === tab.id ? "true" : "false"}" data-studio-tab="${tab.id}">${escapeHtml(tab.label)}${badge}</button>`;
  }).join("");

  let content = "";
  if (state.studioTab === "characters") content = studioCharactersHtml(data);
  else if (state.studioTab === "world") content = studioWorldHtml(data);
  else if (state.studioTab === "timeline") content = studioTimelineHtml(data);
  else if (state.studioTab === "foreshadowing") content = studioForeshadowingHtml(data);
  else content = studioReviewHtml(data);

  body.innerHTML = `
    <div class="panel-page studio-page">
      <div class="studio-tabs" role="tablist" aria-label="设定中心">${tabsHtml}</div>
      <div class="studio-content" id="studio-content">${content}</div>
    </div>
  `;

  body.querySelectorAll("[data-studio-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.studioTab = btn.dataset.studioTab || "characters";
      paintStudio(body, data);
    });
  });
  body.querySelectorAll("[data-studio-chapter]").forEach((btn) => {
    btn.addEventListener("click", () => openChapterFromStudio(btn.dataset.studioChapter));
  });
  const goChat = body.querySelector("#studio-go-chat");
  if (goChat) goChat.addEventListener("click", goToMainChat);

  if (state.studioFocusIssue) {
    const target = Array.from(body.querySelectorAll("[data-issue-id]")).find(
      (node) => node.dataset.issueId === state.studioFocusIssue
    );
    if (target) target.scrollIntoView({ block: "center" });
    state.studioFocusIssue = "";
  }
}

function studioCharactersHtml(data) {
  const section = data.characters || {};
  if (!section.available) {
    return studioEmptyHtml("还没有结构化人物设定", "可以让主智能体根据 人物设定.md 整理人物卡，再回到这里查看。");
  }
  const items = section.items || [];
  const relationships = section.relationships || [];
  const names = studioCharacterNames(data);
  const cards = items
    .map((ch) => {
      const tags = (ch.personality || []).map((tag) => `<span class="chip">${escapeHtml(tag)}</span>`).join("");
      const aliases = ch.aliases && ch.aliases.length ? `<div class="character-sub">又称：${escapeHtml(ch.aliases.join("、"))}</div>` : "";
      const fields = [
        ["身份", [ch.identity, ch.age ? `${ch.age} 岁` : ""].filter(Boolean).join(" · ")],
        ["动机", ch.motivation],
        ["秘密", ch.secret],
        ["成长线", ch.arc],
        ["外貌", ch.appearance],
      ]
        .filter(([, value]) => value)
        .map(([label, value]) => `<div class="character-field"><b>${escapeHtml(label)}</b>${escapeHtml(value)}</div>`)
        .join("");
      const appearances = ch.appearances || [];
      const appearancesHtml = appearances.length
        ? appearances
            .map((appearance) => `<button class="chip link" type="button" data-studio-chapter="${escapeHtml(appearance.path)}">第${escapeHtml(String(appearance.number ?? appearance.name))}章</button>`)
            .join("")
        : '<span class="muted">正文中暂未出场</span>';
      const statusTag = ch.status === "missing" ? statusPill("warn", "失踪") : "";
      return `
        <article class="character-card">
          <div class="character-head">
            <span class="character-name">${escapeHtml(ch.name || "未命名人物")}</span>
            <span class="row">${statusTag}${ch.role ? `<span class="character-role">${escapeHtml(ch.role)}</span>` : ""}</span>
          </div>
          ${aliases}
          ${tags ? `<div class="chip-row">${tags}</div>` : ""}
          ${fields}
          <div class="link-row"><span>出场：</span>${appearancesHtml}</div>
        </article>`;
    })
    .join("");
  const relationsHtml = relationships
    .map((rel) => {
      const from = names[rel.from] || rel.from || "";
      const to = names[rel.to] || rel.to || "";
      return `
        <div class="relation-item">
          <div class="relation-head">
            <span class="relation-name">${escapeHtml(from)}</span>
            <span class="relation-type">— ${escapeHtml(rel.type || "关系")} →</span>
            <span class="relation-name">${escapeHtml(to)}</span>
          </div>
          ${rel.note ? `<div class="relation-note">${escapeHtml(rel.note)}</div>` : ""}
        </div>`;
    })
    .join("");
  return `
    ${staleTip(section, "人物设定.md")}
    <div class="studio-meta">更新于 ${escapeHtml(section.updated_at || "—")} · ${items.length} 位人物${relationships.length ? ` · ${relationships.length} 条关系` : ""}</div>
    ${items.length ? `<div class="character-grid">${cards}</div>` : `<div class="studio-empty"><div class="studio-empty-title">人物卡是空的</div></div>`}
    ${relationsHtml ? `<h4 class="section-subtitle">人物关系</h4><div class="relation-list">${relationsHtml}</div>` : ""}
  `;
}

function studioWorldHtml(data) {
  const section = data.world || {};
  if (!section.available) {
    return studioEmptyHtml("还没有结构化世界观", "可以让主智能体根据 世界观.md 整理世界观分区与设定条目。");
  }
  const sections = (section.sections || [])
    .map((sec) => {
      const items = (sec.items || [])
        .map((item) => {
          if (item && typeof item === "object") {
            return `<li><b>${escapeHtml(item.name || "")}</b>${item.desc ? `：${escapeHtml(item.desc)}` : ""}</li>`;
          }
          return `<li>${escapeHtml(String(item))}</li>`;
        })
        .join("");
      return `<section class="world-card"><h4>${escapeHtml(sec.title || "未命名分区")}</h4>${items ? `<ul class="world-list">${items}</ul>` : '<span class="muted">暂无条目</span>'}</section>`;
    })
    .join("");
  const facts = (section.facts || [])
    .map((fact) => `<span class="fact-item"><b>${escapeHtml(fact.key || "")}</b>：${escapeHtml(fact.value || "")}</span>`)
    .join("");
  return `
    ${staleTip(section, "世界观.md")}
    <div class="studio-meta">更新于 ${escapeHtml(section.updated_at || "—")}</div>
    ${section.summary ? `<p class="world-summary">${escapeHtml(section.summary)}</p>` : ""}
    ${sections ? `<div class="world-grid">${sections}</div>` : '<div class="studio-empty"><div class="studio-empty-title">还没有世界观分区</div></div>'}
    ${facts ? `<h4 class="section-subtitle">关键事实</h4><div class="fact-row">${facts}</div>` : ""}
  `;
}

function studioTimelineHtml(data) {
  const section = data.timeline || {};
  if (!section.available) {
    return studioEmptyHtml("还没有结构化时间线", "可以让主智能体根据大纲与章节整理时间线事件。");
  }
  const names = studioCharacterNames(data);
  const events = (section.events || [])
    .map((event) => {
      const chars = (event.characters || [])
        .map((id) => `<span class="chip">${escapeHtml(names[id] || id)}</span>`)
        .join("");
      const chapterChip = event.chapter !== null && event.chapter !== undefined ? studioChapterChip(event.chapter, data) : "";
      return `
        <li class="timeline-item">
          <div class="timeline-when">${escapeHtml(event.when || "")}${event.status ? `<span class="chip">${escapeHtml(event.status)}</span>` : ""}${chapterChip}</div>
          <div class="timeline-title">${escapeHtml(event.title || "")}</div>
          <div class="timeline-desc">${escapeHtml(event.description || "")}</div>
          ${chars ? `<div class="timeline-chars">${chars}</div>` : ""}
        </li>`;
    })
    .join("");
  return `
    ${staleTip(section, "大纲或章节正文")}
    <div class="studio-meta">更新于 ${escapeHtml(section.updated_at || "—")} · ${(section.events || []).length} 个事件</div>
    ${events ? `<ol class="timeline-list">${events}</ol>` : '<div class="studio-empty"><div class="studio-empty-title">还没有时间线事件</div></div>'}
  `;
}

function studioForeshadowingHtml(data) {
  const section = data.foreshadowing || {};
  if (!section.available) {
    return studioEmptyHtml("还没有结构化伏笔表", "可以让主智能体根据大纲与章节整理已埋伏笔和回收情况。");
  }
  const items = section.items || [];
  const openCount = items.filter((item) => (item.status || "open") !== "resolved").length;
  const cards = items
    .map((item) => {
      const resolved = (item.status || "open") === "resolved";
      const flowParts = [];
      if (item.planted_chapter !== null && item.planted_chapter !== undefined) flowParts.push(`第${item.planted_chapter}章 埋下`);
      if (item.payoff_chapter !== null && item.payoff_chapter !== undefined) flowParts.push(`第${item.payoff_chapter}章 回收`);
      return `
        <article class="foreshadow-card">
          <div class="foreshadow-head">
            <span class="foreshadow-title">${escapeHtml(item.title || item.id || "未命名伏笔")}</span>
            ${statusPill(resolved ? "resolved" : "open", resolved ? "已回收" : "待回收")}
            ${flowParts.length ? `<span class="foreshadow-flow">${escapeHtml(flowParts.join(" → "))}</span>` : ""}
          </div>
          ${item.planted_quote ? `<blockquote class="foreshadow-quote">${escapeHtml(item.planted_quote)}</blockquote>` : ""}
          ${item.note ? `<div class="character-field">${escapeHtml(item.note)}</div>` : ""}
        </article>`;
    })
    .join("");
  return `
    ${staleTip(section, "大纲或章节正文")}
    <div class="studio-meta">更新于 ${escapeHtml(section.updated_at || "—")} · 待回收 ${openCount} / 共 ${items.length}</div>
    ${cards ? `<div class="foreshadow-list">${cards}</div>` : '<div class="studio-empty"><div class="studio-empty-title">还没有伏笔记录</div></div>'}
  `;
}

function studioReviewHtml(data) {
  const section = data.review || {};
  if (!section.available) {
    return studioEmptyHtml("还没有审稿报告", "可以让审稿子智能体检查书稿，生成带章节定位的问题清单。");
  }
  const summary = section.summary || {};
  const stats = `
    <div class="review-summary">
      <span class="review-stat"><b>${formatNumber(summary.total || 0)}</b>问题总数</span>
      <span class="review-stat"><b>${formatNumber(summary.open || 0)}</b>待处理</span>
      <span class="review-stat"><b>${formatNumber(summary.fixed || 0)}</b>已修复</span>
      <span class="review-stat"><b>${formatNumber(summary.errors || 0)}</b>错误</span>
      <span class="review-stat"><b>${formatNumber(summary.warnings || 0)}</b>提醒</span>
      <span class="review-stat"><b>${formatNumber(summary.suggestions || 0)}</b>建议</span>
    </div>`;
  const issues = (section.issues || [])
    .map((issue) => {
      const status = issue.status || "open";
      const severity = issue.severity || "suggestion";
      const chapterChip = issue.chapter !== null && issue.chapter !== undefined ? studioChapterChip(issue.chapter, data) : "";
      return `
        <article class="issue-card ${escapeHtml(status)}" data-issue-id="${escapeHtml(issue.id || "")}">
          <div class="issue-head">
            <span class="sev-tag ${escapeHtml(severity)}">${escapeHtml(SEVERITY_LABELS[severity] || severity)}</span>
            ${statusPill(status, REVIEW_STATUS_LABELS[status] || status)}
            <span class="issue-type">${escapeHtml(issue.type || "审稿问题")}</span>
            ${issue.id ? `<span class="issue-id">${escapeHtml(issue.id)}</span>` : ""}
            ${chapterChip}
          </div>
          ${issue.quote ? `<blockquote class="issue-quote">${escapeHtml(issue.quote)}</blockquote>` : ""}
          ${issue.description ? `<p class="issue-desc">${escapeHtml(issue.description)}</p>` : ""}
          ${issue.suggestion ? `<p class="issue-suggestion">建议：${escapeHtml(issue.suggestion)}</p>` : ""}
          ${issue.resolved_at ? `<div class="studio-meta">修复于 ${escapeHtml(issue.resolved_at)}</div>` : ""}
        </article>`;
    })
    .join("");
  return `
    ${staleTip(section, "章节正文")}
    <div class="studio-meta">${section.by ? `${escapeHtml(section.by)} · ` : ""}生成于 ${escapeHtml(section.updated_at || "—")}</div>
    ${stats}
    ${issues ? `<div class="review-issues">${issues}</div>` : '<div class="studio-empty"><div class="studio-empty-title">审稿没有发现问题</div></div>'}
  `;
}

async function renderCustom(body) {
  let templates = [];
  let mine = [];
  try {
    templates = await api("/api/agent-templates", { headers: authHeaders() });
    mine = await api("/api/agent-templates/mine", { headers: authHeaders() });
  } catch (err) {
    setError(err.message);
  }
  if (!body.isConnected) return;
  const registry = state.registries[state.novel.id] || { agents: [] };
  const customAgents = (registry.agents || []).filter((item) => !item.builtin);
  const publishedByAgent = new Map();
  mine.forEach((item) => {
    if (item.source_novel_id === state.novel.id) {
      publishedByAgent.set(item.source_agent_id, item);
    }
  });
  const options = templates.map((item) => {
    const label = `${item.name}（${item.source_label || (item.source === "system" ? "系统模板" : "用户发布")}）`;
    return `<option value="${escapeHtml(item.id)}">${escapeHtml(label)}</option>`;
  }).join("");
  const publishRows = customAgents.length
    ? customAgents.map((agent) => {
        const published = publishedByAgent.get(agent.id);
        return `<div class="publish-row">
          <div>
            <div class="publish-name">${escapeHtml(agent.name)}</div>
            <div class="muted">${escapeHtml(agent.role || "")}</div>
          </div>
          ${published
            ? `<span class="muted">${escapeHtml(publishStatusText(published.status))}${published.status === "rejected" && published.review_reason ? "：" + escapeHtml(published.review_reason) : ""}</span><button class="btn secondary small" type="button" data-unpublish="${escapeHtml(published.id)}">撤回发布</button>`
            : `<button class="btn secondary small" type="button" data-publish="${escapeHtml(agent.id)}">发布</button>`}
        </div>`;
      }).join("")
    : `<p class="muted">这本小说还没有自建子智能体。建好后可以在这里发布。</p>`;
  body.innerHTML = `
    <div class="panel-page form-page stack">
      <label>从模板开始
        <select id="template-pick">
          <option value="">不使用模板，自己填写</option>
          ${options}
        </select>
      </label>
      <p class="set-note">模板会带出名称、职能和提示词，填入后仍可修改。别人发布并审核通过的内容在「市场」里。</p>
      <div class="form-two">
        <label>名称<input id="custom-name" placeholder="例如：时间线" /></label>
        <label>职能<input id="custom-role" placeholder="例如：专门管理各章的时间线" /></label>
      </div>
      <div class="prompt-block">
        <div class="prompt-head">
          <span class="field-label">提示词</span>
          <button class="btn secondary small" id="gen-prompt" type="button">AI 生成提示词</button>
        </div>
        <textarea id="custom-prompt" placeholder="可先生成再修改，也可以直接自己写"></textarea>
      </div>
      <div class="btn-row">
        <button class="btn" id="save-agent" type="button">保存子智能体</button>
      </div>
      <div class="publish-block">
        <div class="field-label">发布自己建好的子智能体</div>
        <p class="set-note">发布后先自动审查。通过的会进入市场，别人可以复制到自己的小说里；没通过的会交给管理员审核。之后你再修改或撤回，不影响已经复制出去的那一份。基础子智能体、正文和共享资料不会发布。</p>
        ${publishRows}
      </div>
    </div>
  `;
  body.querySelector("#template-pick").addEventListener("change", (event) => {
    const picked = templates.find((item) => item.id === event.target.value);
    if (!picked) return;
    body.querySelector("#custom-name").value = picked.name || "";
    body.querySelector("#custom-role").value = picked.role || "";
    body.querySelector("#custom-prompt").value = picked.prompt || "";
    setError("");
  });
  const genBtn = body.querySelector("#gen-prompt");
  genBtn.addEventListener("click", async () => {
    if (genBtn.disabled) return;
    genBtn.disabled = true;
    genBtn.textContent = "生成中…";
    try {
      const result = await api(`/api/novels/${state.novel.id}/agents/generate-prompt`, {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({
          name: body.querySelector("#custom-name").value.trim(),
          duty: body.querySelector("#custom-role").value.trim(),
        }),
      });
      body.querySelector("#custom-prompt").value = result.prompt;
      setError("");
    } catch (err) {
      setError(err.message);
    } finally {
      genBtn.disabled = false;
      genBtn.textContent = "AI 生成提示词";
    }
  });
  const saveAgentBtn = body.querySelector("#save-agent");
  saveAgentBtn.addEventListener("click", async () => {
    if (saveAgentBtn.disabled) return;
    saveAgentBtn.disabled = true;
    try {
      const created = await api(`/api/novels/${state.novel.id}/agents`, {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({
          name: body.querySelector("#custom-name").value.trim(),
          role: body.querySelector("#custom-role").value.trim(),
          prompt: body.querySelector("#custom-prompt").value.trim(),
        }),
      });
      setError("");
      await selectNovel(state.novel.id, created.id);
    } catch (err) {
      saveAgentBtn.disabled = false;
      setError(err.message);
    }
  });
  body.querySelectorAll("[data-publish]").forEach((button) => {
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        const result = await api(`/api/agent-templates/novels/${state.novel.id}/agents/${button.dataset.publish}`, {
          method: "POST",
          headers: authHeaders(),
        });
        setError("");
        showToast(result.status === "pending" ? "已提交，等待审核" : "已发布到市场");
        await renderCustom(body);
      } catch (err) {
        button.disabled = false;
        setError(err.message);
      }
    });
  });
  body.querySelectorAll("[data-unpublish]").forEach((button) => {
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        await api(`/api/agent-templates/${button.dataset.unpublish}`, {
          method: "DELETE",
          headers: authHeaders(),
        });
        setError("");
        showToast("已撤回发布");
        await renderCustom(body);
      } catch (err) {
        button.disabled = false;
        setError(err.message);
      }
    });
  });
}



function publishStatusText(status) {
  if (status === "pending") return "待审核";
  if (status === "rejected") return "已驳回";
  return "已进入市场";
}

async function renderMarket(body) {
  let items = [];
  try {
    items = await api("/api/agent-templates/market", { headers: authHeaders() });
  } catch (err) {
    setError(err.message);
  }
  if (!body.isConnected) return;
  const novels = state.novels || [];
  const novelOptions = novels.map((novel) => `<option value="${escapeHtml(novel.id)}" ${state.novel && state.novel.id === novel.id ? "selected" : ""}>${escapeHtml(novel.title)}</option>`).join("");
  body.innerHTML = `
    <div class="panel-page form-page stack">
      <p class="set-note">这里是系统模板，以及审核通过的用户发布。复制后会成为你自己小说里的子智能体，之后可以自己改。</p>
      <label>复制到哪本小说
        <select id="market-novel">${novelOptions || '<option value="">还没有小说</option>'}</select>
      </label>
      <div class="market-list">
        ${items.map((item) => `
          <article class="publish-row market-card">
            <div>
              <div class="publish-name">${escapeHtml(item.name)} <span class="muted">${escapeHtml(item.source_label || "")}</span></div>
              <div class="muted">${escapeHtml(item.role || "")}</div>
              <pre class="market-prompt">${escapeHtml(item.prompt || "")}</pre>
            </div>
            <button class="btn secondary small" type="button" data-copy="${escapeHtml(item.id)}">复制到小说</button>
          </article>
        `).join("")}
      </div>
    </div>
  `;
  body.querySelectorAll("[data-copy]").forEach((button) => {
    button.addEventListener("click", async () => {
      const novelId = body.querySelector("#market-novel").value;
      if (!novelId) {
        setError("请先新建一本小说，再复制");
        return;
      }
      button.disabled = true;
      try {
        const created = await api(`/api/agent-templates/market/${button.dataset.copy}/copy`, {
          method: "POST",
          headers: authHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({ novel_id: novelId }),
        });
        setError("");
        showToast("已复制到小说");
        await selectNovel(novelId, created.id);
      } catch (err) {
        button.disabled = false;
        setError(err.message);
      }
    });
  });
}

async function renderReview(body) {
  if (!state.user || !state.user.is_admin) {
    body.innerHTML = `<div class="panel-page"><p class="set-note">只有管理员可以审核。</p></div>`;
    return;
  }
  let items = [];
  try {
    items = await api("/api/agent-templates/admin/reviews", { headers: authHeaders() });
  } catch (err) {
    setError(err.message);
  }
  if (!body.isConnected) return;
  const groups = [
    ["pending", "待审核"],
    ["approved", "已通过"],
    ["rejected", "已驳回"],
  ];
  body.innerHTML = `
    <div class="panel-page form-page stack">
      ${groups.map(([status, title]) => {
        const rows = items.filter((item) => (item.status || "approved") === status);
        const cards = rows.length ? rows.map((item) => `
          <article class="review-card">
            <div class="publish-name">${escapeHtml(item.name)} <span class="muted">${escapeHtml(item.publisher || "")}</span></div>
            <div class="muted">${escapeHtml(item.role || "")}</div>
            ${item.auto_review_reason ? `<p class="set-note">自动审查：${escapeHtml(item.auto_review_reason)}</p>` : ""}
            ${item.review_reason ? `<p class="set-note">驳回原因：${escapeHtml(item.review_reason)}</p>` : ""}
            <pre class="market-prompt">${escapeHtml(item.prompt || "")}</pre>
            ${status === "pending" ? `<div class="btn-row">
              <button class="btn small" type="button" data-approve="${escapeHtml(item.id)}">批准</button>
              <button class="btn secondary small" type="button" data-reject="${escapeHtml(item.id)}">驳回</button>
            </div>` : ""}
          </article>
        `).join("") : `<p class="muted">没有${title}的内容。</p>`;
        return `<section class="stack"><div class="field-label">${title}</div>${cards}</section>`;
      }).join("")}
    </div>
  `;
  body.querySelectorAll("[data-approve]").forEach((button) => {
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        await api(`/api/agent-templates/admin/reviews/${button.dataset.approve}/approve`, {
          method: "POST",
          headers: authHeaders(),
        });
        showToast("已批准，进入市场");
        await renderReview(body);
      } catch (err) {
        button.disabled = false;
        setError(err.message);
      }
    });
  });
  body.querySelectorAll("[data-reject]").forEach((button) => {
    button.addEventListener("click", async () => {
      const reason = window.prompt("驳回原因（可以不填）", "") || "";
      button.disabled = true;
      try {
        await api(`/api/agent-templates/admin/reviews/${button.dataset.reject}/reject`, {
          method: "POST",
          headers: authHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({ reason }),
        });
        showToast("已驳回");
        await renderReview(body);
      } catch (err) {
        button.disabled = false;
        setError(err.message);
      }
    });
  });
}

async function renderSettings(body) {
  state.providers = await api("/api/llm/providers", { headers: authHeaders() });
  if (!body.isConnected) return;
  const current = state.settings || {};
  const isCustomProvider = (id) => {
    const provider = state.providers.find((item) => item.id === id);
    return Boolean(provider && provider.requires_base_url);
  };
  const options = state.providers.map((item) => `<option value="${escapeHtml(item.id)}" ${item.id === current.provider ? "selected" : ""}>${escapeHtml(item.name)}</option>`).join("");
  body.innerHTML = `
    <div class="panel-page form-page stack">
      ${trialAvailable() ? `<div class="trial-choice" id="trial-choice">
        <div class="field-label">使用哪个模型</div>
        <div class="model-source-switch" role="group" aria-label="使用哪个模型">
          <button type="button" class="model-source-btn ${usingTrial() ? "active" : ""}" data-source="trial">服务器试用</button>
          <button type="button" class="model-source-btn ${usingTrial() ? "" : "active"}" data-source="own">自己的 API Key</button>
        </div>
        <p class="set-note" id="trial-note">${usingTrial()
          ? `默认使用服务器提供的智谱 GLM-4.7-Flash，不用填写 API Key。${escapeHtml(trialLimitText())}。${typeof current.trial_remaining_calls === "number" && typeof current.trial_remaining_chars === "number" ? `今天还可试用 ${current.trial_remaining_calls} 次、${current.trial_remaining_chars} 字。` : ""}${trialQuotaExhausted() ? "今日试用额度已用完，可以改用自己的 API Key。" : ""}`
          : "当前使用自己保存的 API Key。可以改回服务器试用，已保存的 Key 会保留。"}</p>
      </div>` : ""}
      <div id="own-key-fields" class="stack" ${trialAvailable() && usingTrial() ? "hidden" : ""}>
      <p class="set-note">当前 Key：${escapeHtml(current.api_key_masked || "尚未保存")}。API Key 可以留空：已保存过时沿用原来的 Key，但保存前仍会先做连通测试。</p>
      <label>服务商<select id="provider">${options}</select></label>
      <label id="base-url-wrap">自定义地址<input id="base-url" placeholder="https://example.com/v1" value="${escapeHtml(isCustomProvider(current.provider) ? (current.base_url || "") : "")}" /></label>
      <label>API Key<input id="api-key" type="password" placeholder="留空则沿用已保存的 Key" /></label>
      <div class="input-row">
        <button class="btn secondary" id="load-models" type="button">获取可用模型</button>
        <span class="hint-text muted" id="models-source">模型列表来源：获取后显示</span>
      </div>
      <label>模型<select id="model"></select></label>
      <label>上下文长度<select id="context-tier">
        <option value="auto" ${(current.context_tier || "auto") === "auto" ? "selected" : ""}>自动（按模型判断）</option>
        <option value="32k" ${current.context_tier === "32k" ? "selected" : ""}>32K</option>
        <option value="64k" ${current.context_tier === "64k" ? "selected" : ""}>64K</option>
        <option value="128k" ${current.context_tier === "128k" ? "selected" : ""}>128K</option>
        <option value="256k" ${current.context_tier === "256k" ? "selected" : ""}>256K</option>
      </select></label>
      <p class="set-note">决定每次对话能带多少共享资料和历史记录：选自动时按模型名推断，本地模型或网关识别不准时请手动选择。</p>
      <div class="btn-row">
        <button class="btn" id="save-settings" type="button">测试并保存</button>
      </div>
      </div>
    </div>
  `;
  const providerSelect = body.querySelector("#provider");
  const fillModels = (models, { includeCurrent = false } = {}) => {
    const select = body.querySelector("#model");
    const list = models.length ? [...models] : [...(state.providers.find((item) => item.id === providerSelect.value)?.models || [])];
    // 已保存的模型可能不在预置名单里（从服务商拉取后保存的，或自定义服务商）：
    // 打开设置页时保留它并默认选中，避免点保存时被悄悄换成列表里的第一个模型。
    if (includeCurrent && current.model && !list.includes(current.model)) {
      list.unshift(current.model);
    }
    const selected = current.model && list.includes(current.model) ? current.model : (list[0] || "");
    // 模型名来自服务商返回或已保存的设置，必须转义后再拼进选项。
    select.innerHTML = list.map((name) => `<option value="${escapeHtml(name)}" ${name === selected ? "selected" : ""}>${escapeHtml(name)}</option>`).join("");
  };
  const syncCustom = (preserveSaved = false) => {
    const provider = state.providers.find((item) => item.id === providerSelect.value);
    body.querySelector("#base-url-wrap").style.display = provider && provider.requires_base_url ? "flex" : "none";
    fillModels(provider ? provider.models : [], { includeCurrent: preserveSaved });
  };
  const customAddressMissing = () => {
    if (!isCustomProvider(providerSelect.value)) return false;
    const raw = body.querySelector("#base-url").value.trim();
    if (!raw) {
      setError("请填写自定义接口地址");
      return true;
    }
    if (!/^https?:\/\/[^\s/]+/i.test(raw)) {
      setError("接口地址需以 http:// 或 https:// 开头，并填写完整域名");
      return true;
    }
    return false;
  };
  providerSelect.addEventListener("change", () => {
    // 切换服务商时清空地址，避免把上一个服务商的地址带过去。
    body.querySelector("#base-url").value = "";
    setError("");
    syncCustom();
  });
  syncCustom(true);
  const ownFields = body.querySelector("#own-key-fields");
  const showOwnFields = (show) => {
    if (ownFields) ownFields.hidden = !show;
    body.querySelectorAll(".model-source-btn").forEach((button) => {
      button.classList.toggle("active", (button.dataset.source === "own") === show);
    });
  };
  body.querySelectorAll(".model-source-btn").forEach((button) => {
    button.addEventListener("click", async () => {
      const useTrial = button.dataset.source === "trial";
      if (!useTrial && !hasModelKey()) {
        showOwnFields(true);
        setError("");
        return;
      }
      if (useTrial && usingTrial()) {
        showOwnFields(false);
        setError("");
        return;
      }
      if (!useTrial && !usingTrial()) return;
      try {
        state.settings = await api("/api/llm/trial-mode", {
          method: "PUT",
          headers: authHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({ use_trial: useTrial }),
        });
        setError("");
        await renderShell();
        showToast(useTrial ? "已改用服务器试用模型" : "已改用自己的 API Key");
      } catch (err) {
        setError(err.message);
      }
    });
  });
  const sourceHint = body.querySelector("#models-source");
  body.querySelector("#load-models").addEventListener("click", async () => {
    if (customAddressMissing()) return;
    const loadBtn = body.querySelector("#load-models");
    if (loadBtn.disabled) return;
    loadBtn.disabled = true;
    try {
      const result = await api("/api/llm/models", {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(settingsPayload(body, false)),
      });
      fillModels(result.models || [], { includeCurrent: true });
      const source = result.source === "remote" ? "服务商返回" : (result.source === "builtin" ? "预置名单" : (result.source || "未知"));
      sourceHint.textContent = `模型列表来源：${source}`;
      setError("");
    } catch (err) {
      setError(err.message);
    } finally {
      loadBtn.disabled = false;
    }
  });
  body.querySelector("#save-settings").addEventListener("click", async () => {
    if (customAddressMissing()) return;
    const saveBtn = body.querySelector("#save-settings");
    if (!body.querySelector("#model").value) {
      setError("请先获取并选择模型");
      return;
    }
    if (saveBtn.disabled) return;
    saveBtn.disabled = true;
    try {
      state.settings = await api("/api/llm/settings", {
        method: "PUT",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(settingsPayload(body, true)),
      });
      await renderShell();
      showToast("模型设置已保存");
    } catch (err) {
      saveBtn.disabled = false;
      setError(err.message);
    }
  });
}

function settingsPayload(card, includeModel) {
  const providerId = card.querySelector("#provider").value;
  const provider = (state.providers || []).find((item) => item.id === providerId);
  const payload = {
    provider: providerId,
    api_key: card.querySelector("#api-key").value.trim(),
  };
  // 只有自定义服务商才提交地址；否则会把上次保存的旧地址带给新服务商。
  if (provider && provider.requires_base_url) {
    const baseUrl = card.querySelector("#base-url").value.trim();
    if (baseUrl) payload.base_url = baseUrl;
  }
  if (includeModel) {
    payload.model = card.querySelector("#model").value;
    payload.context_tier = card.querySelector("#context-tier").value;
  }
  return payload;
}

function isFinalAssistant(item) {
  return item && item.role === "assistant" && item.kind !== "subagent";
}

function renderMarkdown(source) {
  const raw = String(source || "").replace(/\r\n/g, "\n");
  let text = escapeHtml(raw);
  const blocks = [];
  text = text.replace(/```([\s\S]*?)```/g, (_, code) => {
    const token = `@@CODEBLOCK${blocks.length}@@`;
    blocks.push(`<pre><code>${code.replace(/^\n+/, "").replace(/\n+$/, "")}</code></pre>`);
    return token;
  });
  text = text.replace(/`([^`\n]+)`/g, "<code>$1</code>");
  text = text.replace(/^######\s+(.+)$/gm, "<h6>$1</h6>");
  text = text.replace(/^#####\s+(.+)$/gm, "<h5>$1</h5>");
  text = text.replace(/^####\s+(.+)$/gm, "<h4>$1</h4>");
  text = text.replace(/^###\s+(.+)$/gm, "<h3>$1</h3>");
  text = text.replace(/^##\s+(.+)$/gm, "<h2>$1</h2>");
  text = text.replace(/^#\s+(.+)$/gm, "<h1>$1</h1>");
  text = text.replace(/^>\s?(.+)$/gm, "<blockquote>$1</blockquote>");
  text = text.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
  text = text.replace(/__([^_\n]+)__/g, "<strong>$1</strong>");
  text = text.replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, "$1<em>$2</em>");
  text = text.replace(/(^|[^_])_([^_\n]+)_(?!_)/g, "$1<em>$2</em>");
  text = text.replace(/^\s*[-*]\s+(.+)$/gm, "<li>$1</li>");
  text = text.replace(/^\s*\d+\.\s+(.+)$/gm, "<li data-ol=\"1\">$1</li>");
  text = text.replace(/(?:<li>.*?<\/li>\n?)+/g, (chunk) => {
    if (chunk.includes('data-ol="1"')) {
      return `<ol>${chunk.replace(/ data-ol="1"/g, "")}</ol>`;
    }
    return `<ul>${chunk}</ul>`;
  });
  text = text.replace(/^(?!<h\d|<ul>|<ol>|<li>|<pre>|<blockquote>|<p>|@@CODEBLOCK)(.+)$/gm, "<p>$1</p>");
  text = text.replace(/<p><\/p>/g, "");
  text = text.replace(/\n{2,}/g, "\n");
  blocks.forEach((html, index) => {
    text = text.replace(`@@CODEBLOCK${index}@@`, html);
  });
  return text;
}

function fillMarkdown(node, content) {
  node.classList.add("md-body");
  node.innerHTML = renderMarkdown(content);
}


function escapeHtml(value) {
  return String(value || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

boot();
