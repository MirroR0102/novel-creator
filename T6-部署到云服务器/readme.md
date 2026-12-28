# T6 部署到云服务器 — readme.md

状态：部署文件与说明已完成；已部署到阿里云轻量应用服务器 `https://39.105.54.92/`（2026-12-28：已启用 IP 地址 HTTPS 证书，无域名），T6-06、T6-08 到 T6-10 待复测。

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
- 2026-12-28：用户确认已部署到阿里云轻量应用服务器，线上地址原为 `http://39.105.54.92/`；实测首页 200、`/health` 返回 `{"status":"ok"}`，线上前端与本地一致（`sw.js` 缓存为 novel-assistant-v8）。此前「尚未实际部署」的记录已过时。
- 2026-12-28（第一部分：HTTPS）：用户确认不买域名。已用 Let's Encrypt IP 地址证书启用 HTTPS：`https://39.105.54.92/`，HTTP 301 跳转 HTTPS；证书 SAN 为 `IP Address:39.105.54.92`（`shortlived` 档，约 6 天有效）。certbot 5.12.1 装在 `/opt/certbot/venv`，验证目录 `/var/www/letsencrypt`；自动续期由 `certbot-renew.timer`（每天 03:17、15:17）执行，续期后自动 `systemctl reload nginx`。已验证 `renew --dry-run` 成功、强制续期后新证书生效、`/health` 与静态资源经 HTTPS 均 200。服务器细节见 `deploy/部署说明.md` 5.2 节与 `deploy/nginx-ip.conf.example`。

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
- 域名仍未配置（T6-07 已用 IP 证书满足 HTTPS）；后续如改域名需购买域名并完成 ICP 备案后重签证书。
- IP 证书约 6 天有效，依赖服务器 `certbot-renew.timer` 自动续期；应用已内置到期告警（剩余不足 2 天时页面顶部提醒、日志告警、可配 `CERT_ALERT_WEBHOOK` 推送）。
- 复测 T6-06（浏览器/手机端访问）、T6-08、T6-09、T6-10（首页、`/health` 与静态资源已通过 HTTPS 初测 200，其余待测）。

## 下一步建议

- 请测试智能体按 `T6-部署到云服务器/test.md` 复测 T6-06、T6-08 到 T6-10。
- 需要改用域名时，再补域名 + ICP 备案并重签证书。
