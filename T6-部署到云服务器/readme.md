# T6 部署到云服务器 — readme.md

状态：部署文件与说明已完成；尚未实际部署，因为云服务器和域名还没有提供。

## 进展

- 2026-12-24：项目 Bot 建立本步骤，尚未开始实现。
- 2026-12-25：Cursor 智能体完成部署准备。
  - 依赖清单：`requirements.txt`
  - 启动方式：`deploy/novel-assistant.service`，以及手动 uvicorn 命令
  - 反向代理与 HTTPS 示例：`deploy/nginx.conf.example`
  - 环境变量说明：`deploy/env.production.example`、`deploy/部署说明.md`
  - 生产环境必须通过环境变量提供 `JWT_SECRET` 和 `ENCRYPTION_KEY`，缺少时拒绝启动
  - 数据目录通过 `DATA_DIR` 放到项目目录之外，默认示例为 `/var/lib/novel-assistant`
  - 备份脚本：`deploy/backup.sh`
- 没有购买服务器或域名，也没有对任何云主机做部署。

## 使用说明

完整步骤见 `deploy/部署说明.md`。

别人拿到服务器后，按该说明安装依赖、配置环境变量、启动服务、配置 Nginx 和 HTTPS。

自动化测试：

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

## 实现方自检

- `pytest`：60 passed。
- 部署目录已包含说明、环境变量示例、Nginx 示例、systemd 单元和备份脚本。
- 生产环境缺少密钥时无法启动。

正式验收以本目录 `test.md` 为准。T6-06 到 T6-10 需要用户提供服务器后才能测。

## 未完成项

- T6-01 到 T6-05 已由测试智能体验收通过（见 `test.md`）；`deploy/` 已在提交 `c5bac29` 纳入 git 并推送。
- 用户提供云服务器和域名后，再实际部署、配置 HTTPS，并复测 T6-06 到 T6-10（网址访问、完整流程、重启后数据保留）。

## 下一步建议

- 请测试智能体按 `T6-部署到云服务器/test.md` 先测部署文件和说明。
- 需要实际上线时，请提供服务器登录方式和域名。
