# T5 网页界面与导入导出 — readme.md

状态：已完成，待测试智能体验收。

## 进展

- 2026-12-24：项目 Bot 建立本步骤，尚未开始实现。
- 2026-12-24：Cursor 智能体完成本步实现。
- 2026-12-24：按用户要求调整界面。左侧列出各本小说智能体，点开后下拉显示主智能体和子智能体；选中后右侧对话，输入框固定在底部。
  - 提供网页界面：注册登录、API Key 与模型设置、小说列表与新建、对话、共享资料编辑、自建子智能体。
  - 电脑宽屏左侧列出智能体和资料，右侧显示对话或正文；窄屏使用底部「目录 / 对话 / 资料」。
  - 做成 PWA：提供 `manifest.webmanifest`、图标和 service worker，可添加到手机主屏幕。
  - 上传按钮调用系统文件选择器，把文件写入当前共享资料。
  - 可将小说导出为 txt、Word，并支持系统分享；不支持分享时改为下载。

## 使用说明

启动后端后，用浏览器打开：

```text
http://127.0.0.1:8000/
```

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn novel_assistant.main:app --app-dir src --host 127.0.0.1 --port 8000
```

导入接口：`POST /api/novels/{id}/import`，表单字段 `target` 和 `file`。
导出接口：`GET /api/novels/{id}/export?format=txt` 或 `format=docx`。

自动化测试：

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

## 实现方自检

- `pytest`：51 passed。
- 浏览器已核对：注册登录、新建小说、编辑大纲、电脑宽屏左右布局、手机窄屏底部导航、自建子智能体表单。
- 导入、导出 txt/Word、PWA 配置由自动化测试覆盖。

正式验收以本目录 `test.md` 为准。对话和生成提示词需要先在页面上保存可用的 API Key。

## 未完成项

- 等待测试智能体按 `test.md` 验收。
- 云服务器部署在 T6。

## 下一步建议

- 请测试智能体按 `T5-网页界面与导入导出/test.md` 验收。
- 验收通过后再开始 T6。

- 2026-12-25：对话显示调整。发送后用户消息立即出现在当前对话中，并显示正在生成及当前进度；用户消息在开始处理时写入对话记录，助手回复在生成结束时写入。页面若遇到 504/502，不再显示 Nginx 的 HTML，而是提示正在生成并轮询对话记录，后台写完后显示回复。
