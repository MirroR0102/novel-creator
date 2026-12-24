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
