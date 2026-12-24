const state = {
  token: localStorage.getItem("token") || "",
  user: null,
  novels: [],
  registries: {},
  expandedId: "",
  novel: null,
  agentId: "main",
  filePath: "大纲.md",
  view: "chat",
  settings: null,
  providers: [],
  sidebarOpen: false,
  error: "",
};

const $ = (html) => {
  const box = document.createElement("div");
  box.innerHTML = html.trim();
  return box.firstElementChild;
};

function authHeaders(extra = {}) {
  const headers = { ...extra };
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  return headers;
}

async function api(path, options = {}) {
  const response = await fetch(path, options);
  const contentType = response.headers.get("content-type") || "";
  const data = contentType.includes("application/json") ? await response.json() : await response.text();
  if (!response.ok) {
    const detail = data && data.detail ? data.detail : data;
    const message = typeof detail === "string" ? detail : detail.message || JSON.stringify(detail);
    throw new Error(message || "请求失败");
  }
  return data;
}

function setError(message) {
  state.error = message || "";
  const node = document.querySelector("[data-error]");
  if (node) node.textContent = state.error;
}

async function boot() {
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
  if (state.token) {
    try {
      state.user = await api("/api/auth/me", { headers: authHeaders() });
      await loadApp();
      return;
    } catch {
      localStorage.removeItem("token");
      state.token = "";
    }
  }
  renderAuth();
}

function renderAuth(mode = "login") {
  const app = document.getElementById("app");
  app.innerHTML = "";
  app.appendChild($(`
    <div class="auth-wrap">
      <div class="card stack">
        <h1 class="brand">小说生成助手</h1>
        <p class="muted">登录后从左侧选择小说智能体，再和主智能体或子智能体对话。</p>
        <div class="row">
          <button class="btn ${mode === "login" ? "" : "secondary"}" data-mode="login">登录</button>
          <button class="btn ${mode === "register" ? "" : "secondary"}" data-mode="register">注册</button>
        </div>
        <label>用户名<input id="username" autocomplete="username" /></label>
        <label>密码<input id="password" type="password" autocomplete="${mode === "login" ? "current-password" : "new-password"}" /></label>
        <button class="btn" id="submit">${mode === "login" ? "登录" : "注册并登录"}</button>
        <div class="error" data-error></div>
      </div>
    </div>
  `));
  app.querySelectorAll("[data-mode]").forEach((btn) => btn.addEventListener("click", () => renderAuth(btn.dataset.mode)));
  app.querySelector("#submit").addEventListener("click", async () => {
    try {
      const username = app.querySelector("#username").value.trim();
      const password = app.querySelector("#password").value;
      if (mode === "register") {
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
  });
}

async function loadApp() {
  state.novels = await api("/api/novels", { headers: authHeaders() });
  state.settings = await api("/api/llm/settings", { headers: authHeaders() });
  if (!state.novel && state.novels[0]) {
    await selectNovel(state.novels[0].id, "main", false);
  }
  await renderShell();
}

async function selectNovel(novelId, agentId = "main", rerender = true) {
  state.novel = state.novels.find((item) => item.id === novelId) || await api(`/api/novels/${novelId}`, { headers: authHeaders() });
  state.registries[novelId] = await api(`/api/novels/${novelId}/agents`, { headers: authHeaders() });
  state.expandedId = novelId;
  state.agentId = agentId;
  state.view = "chat";
  state.sidebarOpen = false;
  if (rerender) await renderShell();
}

async function renderShell() {
  const app = document.getElementById("app");
  app.innerHTML = "";
  app.appendChild($(`
    <div class="shell">
      <aside class="sidebar ${state.sidebarOpen ? "open" : ""}" id="sidebar"></aside>
      <main class="main" id="main"></main>
    </div>
  `));
  renderSidebar(app.querySelector("#sidebar"));
  await renderMain(app.querySelector("#main"));
}

function renderSidebar(sidebar) {
  sidebar.innerHTML = `
    <div class="sidebar-head">
      <h1>小说生成助手</h1>
      <button class="btn ghost" id="logout">退出</button>
    </div>
    <div class="novel-create">
      <input id="new-title" placeholder="新小说标题" />
      <button class="btn" id="create-novel">新建</button>
    </div>
    <div class="agent-tree" id="agent-tree"></div>
    <div class="sidebar-foot">
      <button class="side-link" id="open-settings">模型设置</button>
      <div class="muted" style="padding:0 12px 6px">${escapeHtml(state.user.username)}</div>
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
    block.appendChild($(`
      <button class="novel-toggle ${open ? "open" : ""}" data-novel="${novel.id}">
        <span>${escapeHtml(novel.title)}</span>
        <span>${open ? "▾" : "▸"}</span>
      </button>
    `));
    const sub = document.createElement("div");
    sub.className = `sub-list ${open ? "open" : ""}`;
    if (open) {
      const registry = state.registries[novel.id] || { agents: [] };
      const agents = [{ id: "main", name: "主智能体" }, ...(registry.agents || [])];
      agents.forEach((agent) => {
        const btn = document.createElement("button");
        btn.className = `agent-item ${state.novel && state.novel.id === novel.id && state.agentId === agent.id && state.view === "chat" ? "active" : ""}`;
        btn.textContent = agent.name;
        btn.addEventListener("click", () => selectNovel(novel.id, agent.id));
        sub.appendChild(btn);
      });
      const filesBtn = document.createElement("button");
      filesBtn.className = `agent-item ${state.novel && state.novel.id === novel.id && state.view === "files" ? "active" : ""}`;
      filesBtn.textContent = "共享资料";
      filesBtn.addEventListener("click", async () => {
        await selectNovel(novel.id, state.agentId, false);
        state.view = "files";
        await renderShell();
      });
      sub.appendChild(filesBtn);
      const customBtn = document.createElement("button");
      customBtn.className = `agent-item ${state.novel && state.novel.id === novel.id && state.view === "custom" ? "active" : ""}`;
      customBtn.textContent = "自建子智能体";
      customBtn.addEventListener("click", async () => {
        await selectNovel(novel.id, state.agentId, false);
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
  sidebar.querySelector("#logout").addEventListener("click", () => {
    localStorage.removeItem("token");
    state.token = "";
    renderAuth();
  });
  sidebar.querySelector("#create-novel").addEventListener("click", createNovel);
  sidebar.querySelector("#open-settings").addEventListener("click", async () => {
    state.view = "settings";
    state.sidebarOpen = false;
    await renderShell();
  });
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
  const title = currentTitle();
  main.innerHTML = `
    <div class="chat-head">
      <div class="row">
        <button class="btn ghost mobile-bar" id="open-sidebar">智能体</button>
        <h2>${escapeHtml(title)}</h2>
      </div>
      <div class="row" id="head-actions"></div>
    </div>
    <div class="chat-body" id="chat-body"></div>
    <div class="composer-wrap ${state.view === "chat" ? "" : "hidden"}" id="composer-wrap">
      <div class="composer">
        <textarea id="chat-input" placeholder="输入你想说的话"></textarea>
        <button class="btn" id="send-chat">发送</button>
      </div>
    </div>
    <div class="composer-wrap">
      <div class="error" data-error></div>
    </div>
  `;
  const openBtn = main.querySelector("#open-sidebar");
  if (openBtn) {
    openBtn.addEventListener("click", async () => {
      state.sidebarOpen = true;
      await renderShell();
    });
  }
  if (state.view === "settings") await renderSettings(main.querySelector("#chat-body"));
  else if (!state.novel) main.querySelector("#chat-body").innerHTML = `<div class="empty">先在左侧新建或选择一本小说。</div>`;
  else if (state.view === "files") await renderFiles(main);
  else if (state.view === "custom") renderCustom(main.querySelector("#chat-body"));
  else await renderChat(main.querySelector("#chat-body"));
}

function currentTitle() {
  if (state.view === "settings") return "模型设置";
  if (!state.novel) return "选择一个智能体";
  if (state.view === "files") return `${state.novel.title} · 共享资料`;
  if (state.view === "custom") return `${state.novel.title} · 自建子智能体`;
  const registry = state.registries[state.novel.id] || { agents: [] };
  const agent = state.agentId === "main" ? "主智能体" : ((registry.agents || []).find((item) => item.id === state.agentId) || {}).name;
  return `${state.novel.title} · ${agent || "智能体"}`;
}

async function renderChat(body) {
  const history = await api(`/api/novels/${state.novel.id}/chat/${state.agentId}`, { headers: authHeaders() });
  body.innerHTML = `<div class="chat-log" id="chat-log"></div>`;
  const log = body.querySelector("#chat-log");
  if (!(history.messages || []).length) {
    log.innerHTML = `<div class="empty">开始和这个智能体对话吧。</div>`;
  }
  (history.messages || []).forEach((item) => {
    const bubble = document.createElement("div");
    bubble.className = `bubble ${item.role === "user" ? "user" : "assistant"}`;
    bubble.textContent = item.content;
    log.appendChild(bubble);
  });
  body.scrollTop = body.scrollHeight;
  const send = document.querySelector("#send-chat");
  const input = document.querySelector("#chat-input");
  send.addEventListener("click", sendChat);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      sendChat();
    }
  });
}

async function sendChat() {
  const input = document.querySelector("#chat-input");
  const message = input.value.trim();
  if (!message || !state.novel) return;
  try {
    setError("");
    document.querySelector("#send-chat").disabled = true;
    await api(`/api/novels/${state.novel.id}/chat`, {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ agent_id: state.agentId, message }),
    });
    await renderShell();
  } catch (err) {
    setError(err.message);
    const send = document.querySelector("#send-chat");
    if (send) send.disabled = false;
  }
}

async function renderFiles(main) {
  const shared = await api(`/api/novels/${state.novel.id}/shared`, { headers: authHeaders() });
  const files = Object.keys(shared.files);
  if (!files.includes(state.filePath)) state.filePath = files[0];
  const body = main.querySelector("#chat-body");
  const actions = main.querySelector("#head-actions");
  actions.innerHTML = `
    <button class="btn secondary" id="export-txt">导出 txt</button>
    <button class="btn secondary" id="export-docx">导出 Word</button>
  `;
  actions.querySelector("#export-txt").addEventListener("click", () => downloadExport("txt"));
  actions.querySelector("#export-docx").addEventListener("click", () => downloadExport("docx"));
  body.innerHTML = `
    <div class="panel-page stack">
      <div class="file-toolbar" id="file-toolbar"></div>
      <textarea id="file-content" ${state.filePath === "改动记录.md" ? "readonly" : ""}>${escapeHtml(shared.files[state.filePath] || "")}</textarea>
      <div class="row">
        ${state.filePath === "改动记录.md" ? "" : `<button class="btn" id="save-file">保存修改</button>`}
        <label class="btn secondary">上传导入<input id="import-file" type="file" hidden /></label>
      </div>
    </div>
  `;
  const toolbar = body.querySelector("#file-toolbar");
  files.forEach((path) => {
    const btn = document.createElement("button");
    btn.className = `btn ${path === state.filePath ? "" : "secondary"}`;
    btn.textContent = path;
    btn.addEventListener("click", async () => {
      state.filePath = path;
      await renderShell();
    });
    toolbar.appendChild(btn);
  });
  const save = body.querySelector("#save-file");
  if (save) {
    save.addEventListener("click", async () => {
      try {
        await api(`/api/novels/${state.novel.id}/files/${encodeURI(state.filePath)}`, {
          method: "PUT",
          headers: authHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({
            content: body.querySelector("#file-content").value,
            actor: "用户",
            summary: `手动修改了 ${state.filePath}`,
          }),
        });
        await renderShell();
      } catch (err) {
        setError(err.message);
      }
    });
  }
  body.querySelector("#import-file").addEventListener("change", async (event) => {
    const file = event.target.files[0];
    if (!file) return;
    const form = new FormData();
    form.append("target", state.filePath === "改动记录.md" ? "大纲.md" : state.filePath);
    form.append("file", file);
    try {
      await api(`/api/novels/${state.novel.id}/import`, {
        method: "POST",
        headers: authHeaders(),
        body: form,
      });
      await renderShell();
    } catch (err) {
      setError(err.message);
    }
  });
}

function renderCustom(body) {
  body.innerHTML = `
    <div class="panel-page stack">
      <label>名称<input id="custom-name" placeholder="例如：时间线" /></label>
      <label>一句话职责<input id="custom-role" placeholder="例如：专门管理各章的时间线" /></label>
      <button class="btn secondary" id="gen-prompt">AI 生成提示词</button>
      <label>提示词<textarea id="custom-prompt" placeholder="可先生成再修改，也可以直接自己写"></textarea></label>
      <button class="btn" id="save-agent">保存子智能体</button>
    </div>
  `;
  body.querySelector("#gen-prompt").addEventListener("click", async () => {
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
    } catch (err) {
      setError(err.message);
    }
  });
  body.querySelector("#save-agent").addEventListener("click", async () => {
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
      await selectNovel(state.novel.id, created.id);
    } catch (err) {
      setError(err.message);
    }
  });
}

async function renderSettings(body) {
  state.providers = await api("/api/llm/providers", { headers: authHeaders() });
  const current = state.settings || {};
  const options = state.providers.map((item) => `<option value="${item.id}" ${item.id === current.provider ? "selected" : ""}>${item.name}</option>`).join("");
  body.innerHTML = `
    <div class="panel-page stack">
      <p class="muted">当前 Key：${current.api_key_masked || "尚未保存"}。系统只保存你这次填写的 Key。</p>
      <label>服务商<select id="provider">${options}</select></label>
      <label id="base-url-wrap">自定义地址<input id="base-url" placeholder="https://example.com/v1" value="${escapeHtml(current.base_url || "")}" /></label>
      <label>API Key<input id="api-key" type="password" placeholder="请填写 API Key" /></label>
      <button class="btn secondary" id="load-models">获取可用模型</button>
      <label>模型<select id="model"></select></label>
      <button class="btn" id="save-settings">测试并保存</button>
    </div>
  `;
  const providerSelect = body.querySelector("#provider");
  const fillModels = (models) => {
    const select = body.querySelector("#model");
    const list = models.length ? models : (state.providers.find((item) => item.id === providerSelect.value)?.models || []);
    select.innerHTML = list.map((name) => `<option value="${name}" ${name === current.model ? "selected" : ""}>${name}</option>`).join("");
  };
  const syncCustom = () => {
    const provider = state.providers.find((item) => item.id === providerSelect.value);
    body.querySelector("#base-url-wrap").style.display = provider && provider.requires_base_url ? "flex" : "none";
    fillModels(provider ? provider.models : []);
  };
  providerSelect.addEventListener("change", syncCustom);
  syncCustom();
  body.querySelector("#load-models").addEventListener("click", async () => {
    try {
      const result = await api("/api/llm/models", {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(settingsPayload(body, false)),
      });
      fillModels(result.models || []);
      setError("");
    } catch (err) {
      setError(err.message);
    }
  });
  body.querySelector("#save-settings").addEventListener("click", async () => {
    try {
      state.settings = await api("/api/llm/settings", {
        method: "PUT",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(settingsPayload(body, true)),
      });
      await renderShell();
    } catch (err) {
      setError(err.message);
    }
  });
}

function settingsPayload(card, includeModel) {
  const payload = {
    provider: card.querySelector("#provider").value,
    api_key: card.querySelector("#api-key").value.trim(),
  };
  const baseUrl = card.querySelector("#base-url").value.trim();
  if (baseUrl) payload.base_url = baseUrl;
  if (includeModel) payload.model = card.querySelector("#model").value;
  return payload;
}

async function downloadExport(format) {
  const response = await fetch(`/api/novels/${state.novel.id}/export?format=${format}`, { headers: authHeaders() });
  if (!response.ok) {
    setError("导出失败");
    return;
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `${state.novel.title}.${format === "docx" ? "docx" : "txt"}`;
  link.click();
  URL.revokeObjectURL(url);
}

function escapeHtml(value) {
  return String(value || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

boot();
