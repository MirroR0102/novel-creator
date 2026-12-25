# T2 用户 API Key 与模型选择 — readme.md

状态：已完成，待测试智能体验收。

## 进展

- 2026-12-24：项目 Bot 建立本步骤，尚未开始实现。
- 2026-12-24：Cursor 智能体完成本步实现。
  - 提供服务商列表：DeepSeek、通义千问、OpenAI、Kimi、自定义（兼容 OpenAI 接口）。
  - 输入 Key 后可向服务商请求可用模型；常见服务商同时提供内置模型列表。
  - 保存前做连通测试；失败时区分地址、模型名、Key 问题。
  - API Key 用 Fernet 加密后按用户写入 `data/app.db` 的 `llm_settings` 表；接口只返回后几位。
  - 提供统一调用封装 `novel_assistant.llm_client.complete_for_user`，后续智能体用当前用户保存的配置调用大模型。
  - 网页设置界面留到 T5；本步先提供后端接口，测试可直接调接口。

## 接口说明

均需登录，请求头：`Authorization: Bearer <token>`。

- `GET /api/llm/providers`：服务商列表，含内置模型和下拉选项。
- `POST /api/llm/models`：JSON `{"provider":"deepseek","api_key":"..."}`；自定义需加 `base_url`。成功时返回 `models` 和 `source`（`remote` 或 `builtin`）。
- `POST /api/llm/test`：JSON `{"provider":"...","api_key":"...","model":"..."}`；自定义需加 `base_url`。失败时 HTTP 400，`detail.code` 为 `invalid_key` / `invalid_model` / `invalid_base_url`。
- `PUT /api/llm/settings`：先测试再保存。成功后只返回 `api_key_masked`（如 `****abcd`）。
- `GET /api/llm/settings`：查看当前用户自己的设置，不含完整 Key。

加密密钥来自环境变量 `ENCRYPTION_KEY`；未设置时写在 `data/.encryption_key`，该目录不进入 git。

本地启动仍用：

```powershell
.\.venv\Scripts\python.exe -m uvicorn novel_assistant.main:app --app-dir src --host 127.0.0.1 --port 8000
```

若 8000 已被占用，可改用其他端口。

自动化测试：

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

## 实现方自检

- `pytest`：24 passed。
- 用本地假服务商核对了：模型列表、保存、错误 Key / 模型名 / 地址提示、加密存储、只显示后几位、用户隔离、未登录拒绝。
- 数据库中无明文 Key。

正式验收以本目录 `test.md` 为准。需要真实连通时，由用户向测试智能体提供 API Key，不要把 Key 写进文件。

## 未完成项

- 等待测试智能体按 `test.md` 验收。
- 网页上的模型设置界面在 T5 实现。

## 下一步建议

- 请测试智能体按 `T2-用户APIKey与模型选择/test.md` 验收。
- 验收通过后再开始 T3。

## 2026-12-25 显示与资料页

- 对话气泡和共享资料按 Markdown 安全渲染：先转义 HTML，再显示加粗、标题、列表等；不执行用户或模型输出中的 HTML。
- 共享资料：现有左侧栏右侧再加文件栏，桌面为「左侧栏 | 文件栏 | 内容」；窄屏文件栏当时改为横向滚动，同日下午已改为侧面滑出的竖排文件列表，见下文。资料只读，去掉页面内编辑保存；保留上传导入。导出增加 `.md`（内容与 txt 相同）。
- 主智能体仍按顺序调用子智能体。每个子智能体完成后，立刻把带名称的中间回复写入主对话；全部完成后再写入汇总。页面轮询可在 POST 返回前看到中间回复。若生成失败且本轮已有中间回复，保留用户消息和中间回复。
- 获取可用模型：本次填写了 Key 就用新 Key；未填写且已保存过 Key 则用已保存 Key；并标明来源是服务商返回还是预置名单。保存设置时仍须填写 Key。
- service worker 缓存名改为 `novel-assistant-v5`。
- 改动记录：子智能体不能直接覆盖 `改动记录.md`；通过 `write_shared_file` 更新大纲/世界观/人物设定/章节时，程序会自动追加改动记录。已有测试覆盖。

## 2026-12-25 下午 手机共享资料

- 电脑宽屏保持三栏：现有左侧栏、竖排文件栏、只读正文。
- 手机窄屏（宽度小于 900 像素）不再把文件栏放到内容上方做成横向滑动的一排。共享资料默认只显示正文。
- 顶部增加「文件」按钮，只在窄屏的共享资料页出现。点开后从侧面滑出竖排文件列表，样式接近子智能体列表。选中一份文件后列表收起，回到正文。
- 点遮罩，或再点一次「文件」，可以关闭文件列表。打开「文件」时收起智能体栏；打开「智能体」时收起文件列表。两个抽屉不会叠在一起而无法关闭。
- 对话页布局不因此改动。共享资料继续只读，保留上传导入，导出 txt / md / Word 保留。页面保持白底黑字。
- 静态资源有变化，service worker 缓存名从 novel-assistant-v5 升为 novel-assistant-v6。
