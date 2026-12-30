from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "novel_assistant" / "web"


def test_six_themes_declared_in_css():
    css = (WEB / "app.css").read_text(encoding="utf-8")
    for theme in ["clear", "warm", "forest", "dusk", "rose", "night"]:
        assert f'html[data-theme="{theme}"]' in css
    # 深色主题使用深色原生控件与深色背景
    night = css[css.index('html[data-theme="night"]'):]
    assert "color-scheme: dark" in night
    assert "--bg: #10161d" in night
    assert "--panel: #1b242e" in night


def test_theme_switcher_in_script():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    assert 'const THEME_KEY = "theme"' in script
    for name in ["清冷", "暖纸", "森绿", "暮紫", "蔷薇", "深夜"]:
        assert f'name: "{name}"' in script
    assert "function applyTheme" in script
    assert "data-theme-choice" in script
    assert "localStorage.setItem(THEME_KEY" in script
    assert 'document.documentElement.dataset.theme' in script


def test_register_requires_confirm_password():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    assert 'id="password-confirm"' in script
    assert "两次输入的密码不一致" in script
    assert "确认密码" in script
    assert "登录后从左侧" not in script
    assert "选择小说智能体" not in script
    assert "auth-switch" in script


def test_gear_menu_replaces_sidebar_links():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    assert 'id="open-menu"' in script
    assert 'id="gear-menu"' in script
    assert "GEAR_ICON" in script
    assert "closeGearMenu" in script
    assert "sidebar-foot" in script
    # 菜单里保留四个入口
    for item in ["open-theme", "open-settings", "open-password", "logout"]:
        assert f'id="{item}"' in script


def test_theme_switcher_moved_out_of_model_settings():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    # 主题由齿轮菜单单独弹窗选择
    assert "function openThemeDialog" in script
    assert 'id="theme-dialog"' in script
    start = script.index("async function renderSettings")
    end = script.index("function settingsPayload")
    settings_body = script[start:end]
    assert "data-theme-choice" not in settings_body
    assert "theme-pills" not in settings_body
    assert "THEMES" not in settings_body


def test_custom_agent_uses_duty_wording():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    assert "职能" in script
    assert "一句话职责" not in script
    assert "form-two" in script
    assert "prompt-head" in script


def test_layout_changes_present_in_script_and_css():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    css = (WEB / "app.css").read_text(encoding="utf-8")
    # 顶栏两行标题
    assert "head-titles" in script
    assert "head-crumb" in script
    assert ".head-crumb" in css
    # 一体式输入区
    assert "composer-foot" in script
    assert "Enter 发送 · Shift+Enter 换行" in script
    assert ".composer-foot" in css
    # 章节续写按钮在顶栏操作区
    assert 'actions.innerHTML = `<button class="btn secondary" id="new-chapter" type="button">新建章节</button><button class="btn" id="continue-next"' in script
    assert "progress-bottom" in script
    assert ".progress-bottom" in css
    # 历史左右两栏
    assert "history-cols" in script
    assert "history-pane" in script
    assert ".history-cols" in css
    assert "history-restore-btn" not in script
    # 共享资料文件数
    assert "个文件" in script
    # 设置页与自建页表单宽度
    assert "form-page" in script
    assert ".form-page { max-width: 600px; }" in css
    # 弹窗按钮靠右
    assert "modal-actions" in script
    assert ".modal-actions { justify-content: flex-end; }" in css
    # 原有约束仍成立
    assert "flex-direction: row" not in css
    assert "window.confirm" not in script


def test_homepage_and_assets_served(client):
    home = client.get("/").text
    assert "theme-color" in home
    css = client.get("/app.css")
    assert css.status_code == 200
    assert 'data-theme="night"' in css.text
    script = client.get("/app.js")
    assert script.status_code == 200
    assert "applyTheme" in script.text
