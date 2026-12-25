# 小说生成助手

用纯代码写成的 Agent，调用大模型辅助小说内容生成。不使用 RPA。

## 已确认的做法

- 每写一本新小说，新建一个小说智能体；创建后自动生成 5 个基础子智能体：大纲、世界观、人物设定、分章节写作、审稿。
- 子智能体之间可以互相沟通，用户也可以直接和某个子智能体对话。
- 允许用户自建子智能体；提示词默认由 AI 生成、用户可修改，也可以自己输入。
- 每本小说一个文件夹，存放共享资料和改动记录；用 LangGraph 编排，每个智能体有自己的 graph 文件，新增的子智能体通过登记表接入。
- 大模型由用户自带 API Key：先选服务商，再从该 Key 可用的模型中选择，保存前测试连通。
- 先做成网页应用，手机和电脑浏览器都能用，给别人使用，后端部署在云服务器。可上传文件，也可把小说导出保存到手机。

项目路径：`C:\Users\LENOVO\Desktop\AI-Projects\小说生成助手`

智能体请先读 `AGENT.md`。

## 本地启动（T1）

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn novel_assistant.main:app --app-dir src --host 127.0.0.1 --port 8000
```

网页：打开 `http://127.0.0.1:8000/`。
健康检查：打开 `http://127.0.0.1:8000/health`。

云服务器部署见 `deploy/部署说明.md`。

## 快速链接

- 项目 Bot：项目-小说生成助手
- 项目群：未建