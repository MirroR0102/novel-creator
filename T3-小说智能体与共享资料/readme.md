# T3 小说智能体、共享资料与 graph — readme.md

状态：已完成，待测试智能体复测。

## 进展

- 2026-12-24：项目 Bot 建立本步骤，尚未开始实现。
- 2026-12-24：Cursor 智能体完成本步实现。
  - 新建小说时，在 `data/users/{用户id}/novels/{小说id}/` 创建共享资料：`大纲.md`、`世界观.md`、`人物设定.md`、`章节/`、`改动记录.md`、`登记表.json`。
  - 自动写入小说主智能体和五个基础子智能体：大纲、世界观、人物设定、分章节写作、审稿。
  - 每个智能体各有一份 LangGraph 文件，位于 `graphs/`。
  - 登记表记录名称、职责、提示词和 graph 文件；五个基础子智能体带默认提示词。
  - 提供统一读写：修改共享文件后追加改动记录；其他智能体再次读取能看到新内容。
  - 不同用户的小说互相不可见。对话调度留到 T4。
- 2026-12-24：按测试结果修复 T3-05。graph 文件会写入对应智能体的 id 和名称；已有小说的 graph 文件已重新生成。

## 接口说明

均需登录，请求头：`Authorization: Bearer <token>`。

- `POST /api/novels`：新建小说并初始化文件夹、共享文件、登记表和 graph。
- `GET /api/novels`、`GET /api/novels/{id}`：只返回当前用户自己的小说。
- `GET /api/novels/{id}/agents`：读取登记表。
- `GET /api/novels/{id}/files/{文件名}`：读取共享文件，例如 `大纲.md`、`改动记录.md`。
- `PUT /api/novels/{id}/files/{文件名}`：JSON `{"content":"...","actor":"人物设定","summary":"写明改了什么"}`。
- `GET /api/novels/{id}/shared?reader=审稿`：按子智能体读取共享资料和改动记录。

小说文件夹示例：

```text
data/users/{用户id}/novels/{小说id}/
  大纲.md
  世界观.md
  人物设定.md
  章节/
  改动记录.md
  登记表.json
  graphs/
    main.py
    outline.py
    world.py
    characters.py
    chapters.py
    review.py
```

本地启动：

```powershell
.\.venv\Scripts\python.exe -m uvicorn novel_assistant.main:app --app-dir src --host 127.0.0.1 --port 8000
```

请先停掉旧进程再启动当前代码。

自动化测试：

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

## 实现方自检

- `pytest`：31 passed。
- 已核对新建小说后的文件夹、共享文件、登记表、graph 文件、改动记录、跨智能体读取和用户隔离。
- 生成的 `graphs/outline.py` 可以加载。

正式验收以本目录 `test.md` 为准。

## 未完成项

- 等待测试智能体按 `test.md` 验收。
- 与主智能体或子智能体对话、自建子智能体在 T4 实现。

## 下一步建议

- 请测试智能体按 `T3-小说智能体与共享资料/test.md` 验收。
- 验收通过后再开始 T4。


## 2026-12-25 删除小说智能体

- 新增 `DELETE /api/novels/{id}`。只能删除当前登录用户自己的小说；别人的小说返回 404。
- 删除时移除数据库中的小说记录，并删除 `data/users/{用户id}/novels/{小说id}/` 整个文件夹，包括大纲、世界观、人物设定、章节、改动记录、登记表、`graphs/` 和 `对话/`。
- 同目录留下很小的删除标记 `.deleted-{小说id}`，避免删除时仍在生成的任务把文件夹重新写出来。这个标记不是小说内容。
- 不提供删除单个子智能体的接口。`DELETE /api/novels/{id}/agents/{agent_id}` 不可用。
- 测试：`tests/test_delete_novel.py`。
