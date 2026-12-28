from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "novel_assistant" / "web"


def test_welcome_card_for_new_users():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    css = (WEB / "app.css").read_text(encoding="utf-8")
    assert "function renderWelcome" in script
    assert "欢迎使用小说生成助手" in script
    assert "welcome-create" in script
    assert "配置大模型" in script
    assert "和主智能体说第一句话" in script
    # 旧的空状态文案已由欢迎卡替代
    assert "先在左侧新建或选择一本小说" not in script
    assert ".welcome-step" in css


def test_model_tip_and_send_guard():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    css = (WEB / "app.css").read_text(encoding="utf-8")
    assert "function hasModelKey" in script
    assert "function modelTipHtml" in script
    assert 'id="model-tip"' in script
    assert 'id="go-settings"' in script
    assert "function openSettingsView" in script
    assert "还没有配置大模型，请先点击上方" in script
    assert ".model-tip" in css


def test_agent_intro_shown_on_empty_chat():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    css = (WEB / "app.css").read_text(encoding="utf-8")
    assert "const AGENT_INTROS" in script
    assert "function agentIntroHtml" in script
    assert "function currentAgentMeta" in script
    assert "log.innerHTML = agentIntroHtml();" in script
    assert "开始和这个智能体对话吧" not in script
    for agent_id in ["main", "outline", "world", "characters", "chapters", "review"]:
        assert f"{agent_id}: {{" in script
    assert ".agent-intro" in css
    # 发出第一条消息时移除开场介绍
    assert ".agent-intro, .empty" in script


def test_settings_page_has_back_button():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    assert 'id="settings-back"' in script


def test_account_switch_clears_previous_session_state():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    assert "function resetAppState" in script
    load_start = script.index("async function loadApp")
    load_body = script[load_start: script.index("async function selectNovel")]
    assert "resetAppState();" in load_body
    logout_start = script.index('sidebar.querySelector("#logout")')
    logout_body = script[logout_start: logout_start + 400]
    assert "resetAppState();" in logout_body
    reset_body = script[script.index("function resetAppState"): load_start]
    for field in ["state.novels = []", "state.novel = null", "state.registries = {}", "state.pendingChats = {}", "state.settings = null"]:
        assert field in reset_body


def test_layout_constraints_still_hold():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    css = (WEB / "app.css").read_text(encoding="utf-8")
    assert "flex-direction: row" not in css
    assert "window.confirm" not in script
