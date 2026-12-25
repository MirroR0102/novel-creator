# T4 对话调度与自建子智能体 — readme.md

状态：已完成，待测试智能体验收。

## 进展

- 2026-12-24：项目 Bot 建立本步骤，尚未开始实现。
- 2026-12-24：Cursor 智能体完成本步实现。
  - 用户可与某本书的主智能体对话。主智能体按登记表决定调用哪些子智能体，并汇总结果。
  - 用户也可直接与某个子智能体对话，此时进入该子智能体自己的 graph。
  - 子智能体读写共享文件；后一个子智能体能看到前一个写入的新内容。
  - 审稿子智能体读取大纲、设定和章节，指出前后矛盾。
  - 可自建子智能体：可先让 AI 按名称和职责生成提示词，再修改保存；也可直接提交自写提示词。保存后写入登记表并生成独立 graph 文件。
  - 每本书按智能体保存对话记录，文件在小说目录的 `对话/` 下。
  - 网页对话界面留到 T5；本步先提供后端接口。

## 接口说明

均需登录，并先保存可用的 API Key 和模型。

- `POST /api/novels/{id}/chat`：JSON `{"agent_id":"main","message":"帮我写一个大纲"}`。`agent_id` 可以是 `main` 或登记表中的子智能体 id，如 `outline`、`characters`、`chapters`、`review`。
- `GET /api/novels/{id}/chat/{agent_id}`：读取与该智能体的对话记录。
- `POST /api/novels/{id}/agents/generate-prompt`：JSON `{"name":"时间线","duty":"专门管理各章的时间线"}`，返回可修改的提示词。
- `POST /api/novels/{id}/agents`：JSON `{"name":"...","role":"...","prompt":"..."}`，可选 `"id"`。

本地启动：

```powershell
.\.venv\Scripts\python.exe -m uvicorn novel_assistant.main:app --app-dir src --host 127.0.0.1 --port 8000
```

接口文档：`http://127.0.0.1:8000/docs`

自动化测试：

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

## 实现方自检

- `pytest`：42 passed。
- 已用本地假模型接口核对：主智能体写大纲、直接对话人物设定、生成提示词、自建子智能体入登记表、对话记录和用户隔离。

正式验收以本目录 `test.md` 为准。需要真实大模型时，由用户提供 API Key，不要把 Key 写进文件。

## 未完成项

- 等待测试智能体按 `test.md` 验收。
- 网页对话界面在 T5 实现。

## 下一步建议

- 请测试智能体按 `T4-对话调度与自建子智能体/test.md` 验收。
- 验收通过后再开始 T5。

- 2026-12-25：对话显示调整。发送后用户消息立即出现在当前对话中，并显示正在生成及当前进度；用户消息在开始处理时写入对话记录，助手回复在生成结束时写入。页面若遇到 504/502，不再显示 Nginx 的 HTML，而是提示正在生成并轮询对话记录，后台写完后显示回复。
