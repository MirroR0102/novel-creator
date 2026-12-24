# T1 项目骨架与用户账号 — readme.md

状态：已实现，待测试智能体验收。

## 进展

- 2026-12-24：项目 Bot 建立本步骤，尚未开始实现。
- 2026-12-24：Cursor 智能体完成本步实现。
  - 在 `src/novel_assistant/` 建立 FastAPI 项目，依赖清单为根目录 `requirements.txt`（含 FastAPI、LangGraph、加密与数据库相关库）。
  - 提供入口 `novel_assistant.main:app` 和健康检查 `GET /health`。
  - 用户注册登录：用户名 + 密码；密码只存 bcrypt 哈希；登录后用 JWT 访问。
  - 用户数据与小说目录放在项目内 `data/`：`data/app.db`、`data/users/{用户id}/novels/{小说id}/`。
  - 已 `git init`，并写好 `.gitignore`（数据目录、密钥、虚拟环境、缓存）。
  - 为验收用户隔离，提供需登录的小说列表/创建/读取接口；T3 再补共享资料、登记表和子智能体。

## 本地启动

在项目根目录执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn novel_assistant.main:app --app-dir src --host 127.0.0.1 --port 8000
```

- 健康检查：`GET http://127.0.0.1:8000/health`
- 注册：`POST /api/auth/register`，JSON：`{"username":"...","password":"..."}`
- 登录：`POST /api/auth/login`，成功后返回 `access_token`
- 当前用户：`GET /api/auth/me`，请求头：`Authorization: Bearer <token>`
- 小说列表/创建/读取：`GET /api/novels`、`POST /api/novels`、`GET /api/novels/{id}`，均需登录；只能看到自己的小说

可选：复制 `.env.example` 为 `.env`，设置 `JWT_SECRET`。未设置时会在 `data/.jwt_secret` 生成并保存，该目录不进入 git。

自动化测试：

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

## 实现方自检

- FastAPI 已在本地启动，`GET /health` 返回 `{"status":"ok"}`。
- 注册、重复注册、登录成功、错误密码、未登录访问、密码哈希、用户隔离均已用接口核对。
- `pytest`：13 passed。
- `.gitignore` 已排除 `data/`、`.env`、`.venv/`、缓存。

正式验收以本目录 `test.md` 为准，由测试智能体填写结果。

## 未完成项

- 等待测试智能体按 `test.md` 验收。
- T2 及之后步骤尚未开始。

## 下一步建议

- 请测试智能体按 `T1-项目骨架与用户账号/test.md` 验收。
- 验收通过后再开始 T2（用户 API Key 与模型选择）。
