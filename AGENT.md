# AGENT.md — 小说生成助手

> 给智能体阅读的项目说明。人读 README；智能体优先读本文件。

## 目标

用纯代码写成的 Agent，调用大模型辅助小说内容生成。不使用 RPA。做成手机和电脑浏览器都能用的网页应用，供其他人使用，后端部署在云服务器。

### 已确认的范围（2026-12-24 用户确认）

1. **一本小说对应一个智能体**：用户想写一本新小说时，新建一个「小说智能体」。
2. **自动创建子智能体**：小说智能体创建后，自动在其下创建 5 个基础子智能体：
   - 大纲
   - 世界观
   - 人物设定
   - 分章节写作
   - 审稿
3. **沟通方式**：子智能体之间可以互相沟通；用户既可以和小说智能体（主智能体）沟通，也可以直接和某一个子智能体沟通。
4. **允许用户自建子智能体**：用户可以为某本书添加自己想要的子智能体（例如时间线、伏笔管理）。自建子智能体与基础子智能体一样，能读写共享资料、与其他子智能体沟通，用户也能直接和它对话。
5. **自建子智能体的提示词**：默认由 AI 根据用户的一句话描述和本书已有设定生成，用户查看后可修改；也允许用户直接自己输入提示词。
6. **共享资料用文件**：每本小说一个文件夹，存大纲、世界观、人物设定、各章节正文，以及一份改动记录。各子智能体工作时先读这些文件，改完写回，并在改动记录里写明改了什么，其他子智能体下次工作即可看到最新内容。
7. **编排用 LangGraph**：用户请求交给该小说的主智能体，由它决定调用哪个子智能体或按什么顺序调用多个；用户直接找某个子智能体时，直接进入该子智能体。
8. **每个智能体有自己的 graph 文件**：小说主智能体和每个子智能体（含用户自建的）各自对应一份 graph 文件。
9. **子智能体登记表**：每本书维护一份登记表，5 个基础子智能体创建时即登记；用户新建的子智能体也登记进去，写明名称、职责、提示词和对应的 graph 文件。主智能体按登记表决定可调用的子智能体，因此新增子智能体不需要改动图结构。

10. **大模型由用户自带 API Key**（2026-12-24 用户确认）：用户先选服务商；输入 API Key 后，尽量向服务商请求该 Key 可用的模型列表，由用户从列表中选择（一个 Key 通常可访问该账号有权限的多个模型，但不保证是平台全部模型）；常见服务商的模型也可做成下拉列表，避免手打出错。仅「自定义」（兼容 OpenAI 接口格式）需要用户填写地址和模型名。保存前发一次简短测试请求，失败时区分提示是地址、模型名还是 Key 的问题。Key 加密存于后端，不写入小说文件、不提交 git，界面只显示后几位。

11. **形态与部署**（2026-12-24 用户确认）：确认给别人用；先做成网页应用（PWA，可添加到手机主屏幕），手机和电脑浏览器打开同一网址都能用，界面自适应（手机窄屏布局；电脑宽屏可左侧列小说与子智能体、右侧显示对话与正文）。后端用 Python + FastAPI，部署在云服务器；大模型走云端 API，服务器入门配置即可。给别人用需要区分不同用户的数据，因此需要用户注册登录，每人只能看到自己的小说和自己的 API Key（2026-12-24 用户同意）。
12. **手机文件读写**：网页不能随意访问手机文件夹。导入：提供上传按钮，用户通过系统文件选择器挑选文件。导出：触发下载保存到手机下载目录或由用户选择位置，也可调用系统分享；导出格式如 txt、Word。小说内容平时保存在服务器上。

13. **删除小说智能体与页面布局**（2026-12-25）：已创建的小说智能体可以删除，删除前要确认。删除时一并删除这本小说的文件夹，包括共享资料、章节、改动记录、登记表、各智能体 graph 和对话记录。只能删除当前登录用户自己的小说。子智能体不能单独删除，页面不提供子智能体删除入口，后端也不提供删除单个子智能体的接口。生成过程中切换到另一个子智能体或另一本小说，不会暂停原来的生成。左侧智能体列表和中间对话区各自滚动，左下角用户区和底部输入框保持固定。页面为白底黑字，可点击的按钮和左侧条目有边框或底色，悬停时变化。
14. **显示与资料页**（2026-12-25）：对话气泡和共享资料按 Markdown 安全渲染（先转义再排版），不执行 HTML。共享资料在现有左侧栏右侧再加文件栏，电脑宽屏为三栏：现有左侧栏、竖排文件栏、只读正文。手机窄屏（宽度小于 900 像素）不把文件栏放到内容上方做成横向滑动的一排；共享资料默认只显示正文，顶部出现「文件」按钮，点开后从侧面滑出竖排文件列表，选中一份后列表收起并回到正文。点遮罩或再点「文件」可关闭列表。打开「文件」时收起智能体栏，打开「智能体」时收起文件列表，两个抽屉不会叠在一起。对话页不因此改布局。资料只读，保留上传导入；导出支持 txt / md / Word。主智能体按顺序调用子智能体，每完成一个就把该子智能体回复写入主对话（带名称），全部完成后再写汇总；失败时若已有中间回复则保留。获取可用模型时，未填写 Key 可用已保存 Key，并标明列表来自服务商或预置名单。

## 待确认


- 已部署到阿里云轻量应用服务器（北京），线上地址 `https://39.105.54.92/`；未买域名，使用 Let's Encrypt IP 地址证书（约 6 天有效，服务器定时自动续期）。
- Git：已是 git 仓库，远程为 `https://github.com/MirroR0102/novel-creator.git`。T6 部署文件已提交并推送，本地与 `origin/master` 同步。

## 非目标

- 不使用实在智能或其他 RPA 平台。
- 不擅自扩大成发布、社区或商业化功能。

## 路径

- 项目文件夹：`C:\Users\LENOVO\Desktop\AI-Projects\小说生成助手`
- 用户已于 2026-12-24 建好该文件夹。文件夹原先是空的，同日放入 `_template` 的结构。
- 没有迁到 `D:\AI-Projects`。用户没有要求迁移，不要移动。

## 目录

- `docs/` 文档与设计
- `src/` 代码或可运行产物
- `notes/` 过程笔记
- `agents/` 子角色说明（可选）

## 技术栈

- 默认 Python，除非用户当场指定其他技术栈。
- 多智能体编排：LangGraph。
- 后端接口：FastAPI。
- 前端：适配手机与电脑的网页应用（PWA）。

## 当前状态

- 阶段：T1–T5 已由测试智能体验收通过；T6 部署完成，线上地址 `https://39.105.54.92/`（阿里云轻量应用服务器，无域名，2026-12-28 启用 IP 地址 HTTPS 证书，certbot 定时续期）。四部分优化（① HTTPS、② 上传与账号安全、③ 流式输出、④ 章节管理）与共享资料历史版本、PDF 导出等都已提交推送并部署到线上。2026-12-29 完成一轮 10 项修复并部署：PDF 中文字体移出仓库（改用 `NOVEL_PDF_FONT` 指向服务器固定目录）、自建子智能体名称安全生成 graph 并在创建时 `compile()` 自检、`PUT /api/novels/{id}/files/{path}` 收紧（内容上限、来源由服务端决定、章节走冲突检查）、备份脚本改用一致性快照、单 worker 约束写进 systemd 与文档、共享资料与章节保存加 per-file 锁、对话摘要刷新移出锁、`.gitignore` 与 `.env.example` 修正。
- 项目 Bot：项目-小说生成助手
- 项目群：未建（用户说只建一个 Bot）
- 下一步：没有待做的既定项；后续可按建议做界面样式改造（纸墨风格）或其它新功能。改动前后的线上验证：`https://39.105.54.92/health`、`https://39.105.54.92/sw.js`（CACHE=novel-assistant-v34）。Git 远程为 `https://github.com/MirroR0102/novel-creator.git`。

## 任务拆分

| ID | 任务 | 负责 Bot / 角色 | 状态 | 验收标准 |
| --- | --- | --- | --- | --- |
| T1 | 项目骨架与用户账号 | Cursor 智能体 | 已验收通过 | Python 项目结构、FastAPI 可启动；注册登录可用，用户数据相互隔离 |
| T2 | 用户 API Key 与模型选择 | Cursor 智能体 | 已验收通过 | 选服务商、填 Key、列出可用模型、测试连通；Key 加密保存，不进小说文件和 git |
| T3 | 小说智能体、共享资料与 graph | Cursor 智能体 | 已验收通过 | 新建小说自动建文件夹、改动记录、登记表与五个基础子智能体，每个智能体有自己的 graph 文件 |
| T4 | 对话调度与自建子智能体 | Cursor 智能体 | 已验收通过 | 可与主智能体或指定子智能体对话；子智能体通过共享文件协作；可自建子智能体，提示词 AI 生成可改或自行输入 |
| T5 | 网页界面与导入导出 | Cursor 智能体 | 已验收通过 | 手机与电脑浏览器可用、自适应；可上传文件，可导出 txt/Word |
| T6 | 部署到云服务器 | Cursor 智能体 | 已部署，IP 地址 HTTPS 已启用；T6-06、T6-08 到 T6-10 待复测 | 他人可通过网址访问并完成上述流程 |

## 协作约定

- 本项目不建群，只在项目 Bot 和用户的对话里同步。
- 改范围先改本文件。
- 项目 Bot 负责拆步、维护本文件，不写实现代码。实现由用户交给 Cursor 智能体，按各步 `agent.md` 编写。
- 步骤文件夹命名为 `T1-步骤名`、`T2-步骤名`。每一步必须同时有 `agent.md` 和对应的 `readme.md`。
- 每个步骤文件夹另有 `test.md`（2026-12-24 用户要求），写明该步的测试用例、通过标准和测试结果，供用户新建的专门测试智能体使用。
- 默认不创建执行 Bot。只有重复出现的专项工种才建议新建，并写入 `agents/ROLES.md`。

## 每步 agent.md 必须写入的启动与暂停逻辑

### 当用户说「启动」/「开始」/「继续」（或同义）时

1. 阅读项目文件夹下所有已有的 `agent.md`（含各 `T*-…/agent.md`）。
2. 开始完成项目；若项目分成多个可并行部分，建立同等数量的子智能体，分别负责不同部分（每个部分对应其 `agent.md`）。
3. 每一个 `agent.md` 都必须有对应的 `readme.md`（若缺失则先创建再开工）。
4. 持续推进，直到用户说「暂停」。

### 当用户说「暂停」时

1. 将所有已修改过的文件保存。
2. 总结已经做过的工作，写入对应的 `readme.md` 和 `agent.md`（进度、未完成项、下一步建议）。
3. 执行 `git commit`；若已配置远程则 `git push`（无远程则跳过 push 并在总结里注明）。
4. 然后结束本轮工作（不要继续改代码）。

## Cursor 窗口

- 用户对项目 Bot 说「启动」：执行 `cursor "C:\Users\LENOVO\Desktop\AI-Projects\小说生成助手"` 单开该项目窗口，不用 `-a`。
- 用户对项目 Bot 说「暂停」：先确认用户已让 Cursor 智能体保存、总结并 commit；没有就先提醒。确认后只关闭标题精确等于「小说生成助手 - Cursor」的窗口，发 WM_CLOSE。匹配数必须恰好为 1，否则中止。禁止 taskkill。

## 风险与依赖

- 已部署到阿里云轻量应用服务器 `https://39.105.54.92/`（IP 地址 HTTPS，无域名）；IP 证书约 6 天有效，依赖服务器 `certbot-renew.timer` 自动续期，证书剩余不足 2 天时应用会在服务器日志写告警（仅日志）；T6-06、T6-08 到 T6-10 尚未复测；账号方案已定为注册登录、用户数据隔离。
- 真实服务商 API Key 的成功连通和生成效果尚未测；实体手机添加到主屏幕尚未测。

## 2026-12-25 后台生成与子智能体对话记录

用户同意：发送后不再等整次生成结束才返回；生成放到后台继续，页面仍要看到途中过程；主智能体调用子智能体时，被调用的子智能体自己的对话也要留下记录，并在运行时能看出它正在运行。

- 接口：`POST /api/novels/{novel_id}/chat` 接收后立即返回 202，内容为 `{agent_id, turn_id, accepted: true, status: "running", reply: "", invoked_agents: []}`，不再返回最终回复。生成在后台线程中继续，使用独立的数据库会话。进度、中间回复、汇总和失败原因通过原有的 `GET /api/novels/{novel_id}/chat/{agent_id}` 轮询获得。未登录仍为 401；未配置模型、找不到智能体仍在接收前返回 400，不写入用户消息。
- 同一对话正在生成时再次发送，返回 409，提示「这个对话正在生成中，请等当前回复完成后再发送。」，不会把同一轮跑两遍。被主智能体调用而正在运行的子智能体，此时直接给它发消息也会返回 409。
- 页面：发送成功后不再把这次发送当作结束，继续轮询，依次显示用户刚发的话、正在安排调用、正在调用哪个子智能体、各子智能体带名称的中间回复和最后的汇总。刷新或切换页面后，仍按对话记录和状态恢复进行中的过程与之后的结果。
- 失败：保留已写入的用户消息和已写出的中间回复，状态记为 error 并保存失败原因。页面在对话末尾显示「生成失败：原因」，刷新后也能看到。此前没有中间回复时会撤回用户消息，现已改为保留。
- 子智能体记录：主智能体每调用一个子智能体，先在该子智能体自己的对话里写入用户原话，标记 `kind=delegated`，页面显示标签「主智能体转交的用户原话」；该子智能体完成后，把它的回复写入它自己的对话。调用期间该子智能体状态为 running，进度为「主智能体正在调用本智能体，正在生成…」。若这个子智能体正在被用户直接对话，主智能体等那一轮结束后再写入，避免两轮交错。用户直接和子智能体对话的记录不变，不带 delegated 标记。
- 正在运行的可见性：对话页每 1.5 秒检查当前打开的对话。即使用户没有在这里发送，只要这个子智能体被主智能体调用而处于运行中，也会显示运行进度，完成后显示转交记录和回复。
- 子智能体仍按顺序调用，不并行。
- 对话记录和状态文件改为先写临时文件再替换，读取失败时短暂重试，避免轮询读到写了一半的文件而误判为未在生成。
- 静态资源有变化，service worker 缓存名从 novel-assistant-v7 升为 novel-assistant-v8。
- 本次已按用户要求提交并推送，云服务器尚未更新。

## 2026-12-25 重启后标记未完成生成

用户同意：生成途中服务重启时，上次没跑完的生成不应继续显示正在运行、等到约 20 分钟后才变成已中断；服务启动时就直接标成已中断，并提示重新发送。

- 启动处理：`create_app()` 在准备好数据目录后，扫描 `data/users/*/novels/*/对话/*.status.json`。进程刚启动时不可能还有本进程的后台生成线程在跑，所以此时仍为 running 的状态都视为上次进程留下的未完成生成，包括主智能体调用子智能体时子智能体自己的 running 对话。这些状态文件改写为 `interrupted`，进度写成现有的「生成可能已中断，请重新发送。」，保留原来的 turn_id。
- 只改状态文件，不改对话记录，已写入的用户消息、delegated 转交记录和中间回复都保留。done、error、idle 等其他状态不动。损坏或读不出的状态文件跳过，不影响服务启动。
- 页面不用改：打开这个对话时，对话末尾显示「生成可能已中断，请重新发送。」；如果页面原本正在轮询这一轮，轮询到 interrupted 后也会停止等待，并在顶部错误区显示同一句提示。用户可以直接重新发送，不会再被 409 拦住。
- 原来的 20 分钟超时判断（`STALE_RUNNING_SECONDS`）保留，作为运行期间的兜底。
- 前端静态资源没有改动，service worker 缓存名仍为 novel-assistant-v8。
- 新增 `tests/test_startup_interrupt.py`：模拟 running 状态文件，重新创建应用后变为 interrupted，历史消息仍在；done、error 不变；中断后可以重新发送并完成。全套 pytest 77 项通过。
- 本次已按用户要求提交并推送，云服务器尚未更新。

## 2026-12-28 线上地址确认与文档修正

- 用户确认项目已部署到阿里云。线上地址：`http://39.105.54.92/`（阿里云轻量应用服务器，北京区域；HTTP + IP 访问，未配置域名与 HTTPS）。健康检查 `http://39.105.54.92/health` 返回 `{"status":"ok"}`；线上 `app.js`、`app.css` 与 `sw.js`（CACHE=novel-assistant-v8）与本地一致。
- 此前 T6 的 agent.md/readme.md/test.md 写着「尚未实际部署」，与事实不符。本次已将 README、AGENT、deploy/部署说明.md 与 T6 文档统一为「已部署（HTTP + IP），域名/HTTPS 未配，T6-06 到 T6-10 待复测」。
- 同日修复 `classify_http_error`：502/503/504 响应含连接失败特征（如 `connect failed`、`getaddrinfo`、「不知道这样的主机」）时改为 `invalid_base_url`；`test_wrong_base_url_reports_address_problem` 改用 `http://127.0.0.1:1` 并新增两条分类回归测试，全套 pytest 79 项通过。该代码与测试修复已提交推送（`fc3da09`）；文档过时状态修正此前已提交推送（`0b0cc49`）；本次补线上地址的文档改动按用户要求尚未提交推送。
- 线上为 IP 访问；2026-12-28 起已用 Let's Encrypt IP 证书启用 HTTPS（见下节），PWA 安装与传输加密限制已解除；域名与 ICP 备案仍未配置。

## 2026-12-28 四个优化部分（按序逐项做）

用户确认顺序：① HTTPS/域名 ② 上传与账号安全 ③ 流式输出 ④ 章节管理；每完成一部分暂停给用户看并测试。另就界面样式给出「纸墨风格」改造建议（单独一轮做），尚未实施。

### 第一部分：HTTPS（IP 地址证书）— 已完成

- 用户不买域名；改为 Let's Encrypt IP 地址证书。前置：本机生成部署密钥 `~/.ssh/novel_assistant_deploy`，公钥已加入服务器 `admin` 用户的 `authorized_keys`（可随时移除）；阿里云防火墙已放行 80/443/22。
- 服务器：Ubuntu 24.04，Nginx 1.24，应用 `/opt/novel-assistant`，systemd `novel-assistant` 正常；数据 `/var/lib/novel-assistant`，环境变量 `/etc/novel-assistant.env`。
- 安装：`python3 -m venv /opt/certbot/venv` + pip 安装 certbot（5.12.1）；原 Nginx 配置备份到 `/var/backups/novel-assistant/nginx-novel-assistant.orig.conf`。
- 签发：`/var/www/letsencrypt` 为 ACME webroot（80 端口 `/.well-known/acme-challenge/` 不跳转）；`certbot certonly --webroot -w /var/www/letsencrypt --ip-address 39.105.54.92 --preferred-profile shortlived --cert-name 39.105.54.92 --register-unsafely-without-email`（先 `--staging` 成功再正式）。证书在 `/etc/letsencrypt/live/39.105.54.92/`（ECDSA P-384），SAN `IP Address:39.105.54.92`，issuer Let's Encrypt YE2（链 ISRG Root YE），160 小时（约 6 天）。续期配置记录了 `preferred_profile=shortlived` 和正式 ACME 目录。
- Nginx：80 除验证目录外全部 301 到 `https://$host$request_uri`；443 `ssl http2 default_server` 反代 `127.0.0.1:8000`。示例见 `deploy/nginx-ip.conf.example`。
- 自动续期：`/etc/systemd/system/certbot-renew.service` + `certbot-renew.timer`，每天 03:17、15:17（RandomizedDelaySec=1800，Persistent=true）执行 `certbot renew --quiet --non-interactive --deploy-hook "systemctl reload nginx"`。实测 `certbot renew --dry-run` 成功；强制续期后 Nginx 已加载新证书（序列号一致）；正常 `renew` 返回 `Certificate not yet due for renewal`，不会每次重复签发。
- 验证：http→301 https；`https://39.105.54.92/` 200（首页 562B）、`/health` 返回 `{"status":"ok"}`、app.js/app.css/sw.js/manifest 均 200；Windows Schannel、服务器本机、境外 VPN 出口 curl 校验均 `verify=0`；TLSv1.3。
- 遗留/风险：IP 证书约 6 天有效，若续期失败无主动告警可能静默过期（建议后续加到期监控）；换服务器 IP 需重签；以后改用域名仍需买域名 + ICP 备案。
- 文档已更新（未提交）：`README.md`、`AGENT.md`、`deploy/部署说明.md`（新增 5.2 节）、`deploy/nginx-ip.conf.example`（新增）、`T6-部署到云服务器/readme.md` 与 `test.md`（T6-07 记通过；T6-06、T6-08 到 T6-10 仍待测）。

### 第二部分：上传与账号安全 — 已完成并部署（提交 213ceb9）

- 上传限制：`/{novel_id}/import` 只接受 `.txt` / `.md` / `.markdown`（否则 400「只支持上传 txt、md 文本文件」）；分块读取，超过 `MAX_UPLOAD_BYTES`（10MB）立即返回 413「文件不能超过 10MB」，不再整个读入内存。前端上传控件加 `accept`，提交前校验类型和大小并提示。
- 修改密码：新增 `POST /api/auth/change-password`（需登录，校验当前密码；新密码 6–72 位且不能与当前密码相同），成功后返回新令牌。JWT 增加 `pv` 声明（当前密码哈希的 SHA-256 前 16 位），`get_current_user` 校验 `pv` 与用户当前密码匹配——改密码后此前签发的所有旧令牌立即失效（部署后老用户需重新登录一次）。前端左下角新增「修改密码」弹窗。
- 登录限流：新增 `rate_limit.py` 的 `LoginRateLimiter`（进程内内存、线程安全），按「客户端 IP|用户名」统计，15 分钟内失败 5 次后返回 429「登录失败次数过多，请稍后再试」并带 `Retry-After`；成功登录清零。IP 优先取 `X-Real-IP` / `X-Forwarded-For` 首个地址，回退 `request.client.host`（适配 Nginx 反代）。服务重启后计数清零。
- SQLite：`make_engine` 连接时设置 `PRAGMA journal_mode=WAL`、`busy_timeout=15000`、`synchronous=NORMAL`，连接超时 15 秒，降低并发写入时 `database is locked` 风险。
- 修复测试顺序依赖：`tests/test_t6_deploy.py::test_production_refuses_to_start_without_secrets` 先在开发环境导入 main 模块再切生产环境，单独运行该文件也通过。
- 前端：`sw.js` 缓存名 v8 → v9；`app.css` 增加修改密码弹窗样式。
- 测试：新增 `tests/test_part2_security.py`（修改密码、旧令牌失效、登录限流、上传类型/大小、WAL 等）；更新 `tests/test_chat_display.py` 的缓存版本断言。全套 pytest 92 passed，`node --check` 通过。
- 未做：找回密码（无邮件/短信服务）；限流为单进程内存计数，多进程/重启不共享。
- 文档更新（未提交）：`README.md`、`AGENT.md`。本部分尚未部署到线上。

### 第三部分：流式输出 — 已完成并部署（提交 aaa23b9）

- 模型调用：`llm_client.chat_complete_stream()` 用 `stream: true` 逐段解析 SSE（`choices[0].delta.content`）；服务商忽略 stream 返回普通 JSON 时整段产出一次；400 且提示不支持 stream 时退回普通调用。`complete_for_user(..., on_delta=...)` 传入回调即走流式，不传时行为不变（既有测试的 monkeypatch 仍生效）。
- 事件广播：新增 `stream_bus.py` 的 `StreamBroker`（进程内、线程安全）。`POST /chat` 接收后先 `open(key, turn_id)` 再启动后台线程；生成线程通过 `on_event` 发布 progress / delta / subagent / done / error；订阅者先收到带当前进度与已生成文本的 `snapshot`，通道在 done/error 时删除。
- 子智能体流式：直接和子智能体对话时，模型输出是 JSON；新增 `stream_parse.JsonReplyStreamExtractor` 增量提取 `reply` 字段文本再推送，页面不会看到 JSON 语法；非 JSON 输出退化为显示原文；委托调用（主智能体调用子智能体）仍用非流式。
- 接口：新增 `GET /api/novels/{novel_id}/chat/{agent_id}/stream`（SSE，需登录且校验小说归属）。事件 `data: {...}`；没有运行中的轮次时立即返回 `{"type":"idle"}`；15 秒无事件发 `: ping`；最长 30 分钟；响应头带 `X-Accel-Buffering: no`，Nginx 不会缓冲。
- 前端：`app.js` 用 `fetch` + `ReadableStream` 读取 SSE（携带 Authorization 头，不走 EventSource），收到 delta 直接更新流式气泡（Markdown 渲染 + 光标），收到 subagent 立即插入中间回复气泡，done/error 后重新拉取对话记录重绘；连接失败、非 SSE 响应或 idle 时自动回退到原有 1.5 秒轮询（轮询只在没有活动流时运行）。`sw.js` 缓存 v9 → v10，`app.css` 增加 `.bubble.streaming` 光标样式。
- 测试：新增 `tests/test_part3_stream.py`（流式分段、忽略 stream 回退、错误分类、reply 增量提取含转义/代理对/代码块/纯文本退化、broker 快照与清理、SSE 端到端含进度/子智能体/逐字/错误事件、idle、鉴权与归属、前端冒烟）；`tests/fake_llm_server.py` 支持 SSE 流式（可配分段大小与延时、可模拟忽略 stream）。全套 pytest 105 passed；真实 uvicorn 冒烟：delta 按间隔陆续到达，快照/进度/子智能体/done 事件齐全，历史最终一致。
- 未做/说明：事件广播在进程内内存中，多 worker 或重启会丢（现有单进程 uvicorn 无影响）；页面刷新后重新订阅拿到快照继续显示；委托中的子智能体页面仍靠轮询；Nginx 线上配置无需改动（响应头已控制不缓冲）。
- 部署与缓存说明：部署后曾出现「页面仍整段输出」——原因是浏览器旧标签页一直运行部署前加载的旧版 `app.js`（Service Worker 已在后台更新但页面不自动重载），服务器日志只有 1.5 秒轮询、没有 `/stream` 请求；用户关闭标签页重开后流式生效。第四部分已在 `boot()` 增加 `controllerchange` 监听（已有 controller 时新版本接管后自动刷新一次）。

### 第四部分：章节管理 — 已完成并部署（提交 c2257d4）

- 后端新增 `chapters.py`：`count_words`（中文按字、连续英文/数字按一个词，忽略空白标点）、章节号解析（`第12章`、`第一章`、`第二十三章`、`第一百零三章`）、章节列表（扫描 `章节/*.md`，排除 `目录.md`，按章节号自然排序，返回标题、字数、更新时间、路径）、目标字数读写（`写作设置.json`，0–1000 万）、`next_chapter_prompt`。
- 新接口：`GET /api/novels/{novel_id}/chapters`（列表 + 总字数 + 目标字数 + 下一章编号）；`PUT /api/novels/{novel_id}/chapters/settings`（保存目标字数）；`POST /api/novels/{novel_id}/chapters/next`（让「分章节写作」子智能体续写下一章，复用 `prepare_chat_turn` + 后台线程 + SSE 事件通道，返回 202 与 chapter/filename/message；该智能体正在生成时返回 409）。`routers/novels.py` 抽出 `_start_turn` 复用聊天与续写逻辑。
- 前端：左侧小说下新增「章节」入口；章节页显示写作进度条（总字数 / 目标字数、完成百分比、距目标还差多少、章节数）、目标字数设置表单、章节列表（标题、文件名、字数、更新时间）；点章节进入只读阅读页并可下载本章 txt；「续写第 N 章」按钮调用续写接口后自动切到「分章节写作」智能体对话页并接入 SSE 逐字显示。`sw.js` 缓存 v10 → v11；`boot()` 增加 `controllerchange` 自动刷新；`app.css` 增加章节页样式（`.progress-card` / `.progress-track` / `.chapter-item` 等）。
- 测试：新增 `tests/test_part4_chapters.py`（字数统计、章节号解析、空小说、排序/标题/字数/排除目录、目标字数校验与持久化、续写下一章写入 `章节/第2章.md`、忙碌时 409、登录与归属、前端冒烟）；`fake_llm_server.py` 的分章节写作回复改为从用户话里解析 `第N章`。全套 pytest 114 passed；真实 uvicorn 冒烟：设置目标、续写返回 202、SSE 收到 snapshot/delta/done、章节列表与字数正确。
- 说明：章节写作仍由模型通过 `writes` 写 `章节/某章.md` 完成；若模型不按要求的文件名写，章节列表会按实际文件显示，下次「续写第 N 章」按已解析的最大章节号 +1。

### 第五部分：证书续期失败告警 — 仅服务器日志 — 已完成（已提交部署）

- 新增 `cert_status.py`：`evaluate_cert_expiry`（剩余 >2 天 ok、≤2 天 warning、≤1 天 critical、≤0 expired）、`fetch_certificate_not_after`（连接 `CERT_CHECK_HOST:CERT_CHECK_PORT` 默认 `127.0.0.1:443`，忽略校验读取服务端证书到期时间）、`get_certificate_status`（读取失败返回 unavailable，不抛错）、`format_alert_message`、`CertWatcher` 后台线程（每 6 小时检查；warning/critical/expired 时 `logger.warning` 写服务器日志；同一证书同一状态只记一次；恢复后重置）。
- 配置：`config.py` 新增 `cert_check_host`、`cert_check_port`；`main.py` 仅在 `APP_ENV=production` 时启动 `CertWatcher`（本地开发与测试不启动线程）。
- 范围：按用户要求告警只保留服务器日志一种——不提供状态接口、不在网页显示横幅、不推送 webhook。`journalctl -u novel-assistant | grep 'HTTPS 证书'` 查看。
- 文档：`deploy/部署说明.md` 5.2 节补充告警与排查命令；`README.md`、`T6` 文档同步。
- 测试：`tests/test_part5_cert_alert.py`（阈值判定、文案、无 HTTPS 返回 unavailable、本地自签证书 TLS 握手读取到期时间与 warning 判定、watcher 同一状态只记一次日志、正常/不可用时不告警、确认页面与接口不暴露证书信息）；缓存版本断言 v12 → v13。

### 第六部分：章节在线编辑 — 已完成（已提交部署）

- 后端：`chapters.py` 新增 `ChapterConflictError`、`_chapter_item`（章节项增加 `mtime` 浮点修改时间，供乐观锁使用）、`_atomic_write_text`（临时文件 + `os.replace` 原子替换，Windows 被占用时短暂重试）、`save_chapter_content(folder, relative, content, base_mtime)`。校验：内容字符串、无 NUL、UTF-8 不超过 2MB；路径必须通过 `_safe_relative_path` 且是 `章节/*.md`（拒绝 `目录.md`、子目录、共享资料、路径穿越）；文件必须已存在（不能借编辑接口新建章节）；`load_status(folder, "chapters") == "running"` 时拒绝；`base_mtime` 与当前 `st_mtime` 不一致时拒绝；内容与原文相同则不写文件不记改动记录；写入后追加改动记录（`用户 | 手动编辑了 章节/xx.md`）。
- 接口：`PUT /api/novels/{novel_id}/chapters/content`，body `{path, content, base_mtime?}`，返回 `{chapter, count, total_words, target_words}`；冲突（文件已更新 / 写作智能体生成中）返回 409，参数或路径问题 400，未登录 401，非本人小说 404。`schemas.py` 新增 `ChapterContentUpdate`（content 最大 2,000,000 字符）、`ChapterSaveResponse`，`ChapterItem` 增加 `mtime`。
- 前端：章节阅读页新增「编辑」按钮（正文读取成功后才可点）；进入编辑态后页面显示文本编辑区（`state.chapterEditing/chapterDraft/chapterOriginal/chapterMtime`）、实时字数、取消与保存按钮；保存调用新接口，成功后回到阅读页并用 toast 提示「已保存，共 X 字」；409 等错误显示在编辑区下方且保留草稿不丢失；未保存时返回/取消/切换小说/切换视图/退出登录前 `confirm` 确认，关闭标签页由 `beforeunload` 提示。`app.css` 增加 `.chapter-editor`、`.chapter-editor-meta`、`.toast` 样式；`sw.js` 缓存 v13 → v14。
- 测试：新增 `tests/test_part6_chapter_edit.py`（保存后文件/字数/标题/总字数/改动记录更新、标题随首行变化、无改动保存不触碰文件、mtime 过期 409、写作智能体运行中 409、不存在/目录.md/共享资料/子目录/路径穿越 400、超过 2MB 400、未登录与越权、前端冒烟）；真实 uvicorn 冒烟：写章节 → 读 mtime → 保存成功字数 10→19 → 用旧 mtime 再存返回 409；`node --check app.js` 语法通过；全套 pytest 135 passed。

### 第七部分：章节历史版本 + 居中确认弹窗 — 已完成（已提交部署）

- 新增 `chapter_history.py`：历史目录 `章节/.历史/<章节名>-<sha1前8位>/`，版本文件名为 `<YYYYMMDD-HHMMSS-微秒>-<来源>.md`，来源 `manual/agent/restore/import`（页面显示 手动编辑/智能体写入/恢复版本/导入）；`snapshot_chapter` 在覆盖前保存当前内容（内容与最新历史相同则跳过），每章只保留最近 10 个版本（`MAX_VERSIONS`），单章超过 2MB 不存历史；`list_history` / `get_history_version` 只接受 `章节/*.md`（拒绝 `目录.md`、子目录、共享资料、路径穿越）；`atomic_write_text` 供章节与历史共用。
- 写入钩子：`workspace.write_shared_file` 覆盖已有章节文件前自动快照（来源按 actor 映射：用户→manual、导入→import、其余→agent），快照失败只记日志不阻断保存；`chapters.save_chapter_content` 手动保存前存 manual；新增 `restore_chapter_history` 恢复前把当前内容存为 restore、原子写回、写改动记录；`chapters.list_chapter_history` / `read_chapter_history` 转为 WorkspaceError。
- 接口：`GET /api/novels/{id}/chapters/history?path=...`（版本列表，新→旧）、`GET /api/novels/{id}/chapters/history/{version_id}?path=...`（含正文预览）、`POST /api/novels/{id}/chapters/history/{version_id}/restore`（body `{path, base_mtime?}`；写作智能体运行中或 mtime 变化返回 409）；`schemas.py` 新增 `ChapterVersionItem`、`ChapterHistoryList`、`ChapterVersionDetail`、`ChapterRestoreRequest`、`ChapterRestoreResponse`。
- 前端：章节阅读页新增「历史」按钮，历史页列出时间/来源/字数/标题，支持「预览」与「恢复此版本」；恢复需连续两次居中确认（第一次说明将恢复的版本、第二次警告会覆盖当前正文），成功后回到阅读页并 toast；失败（如 409）在历史页显示错误且保留列表。新增通用 `confirmDialog` 居中弹窗（基于 `.modal-mask` grid 居中，支持 Esc/点击遮罩取消、Enter 确认、危险按钮样式 `.btn.danger`），替换全部 `window.confirm`（删除小说、放弃未保存修改），`confirmDiscardChapterEdit` 改为 async，相关调用点全部 await。
- 样式：`app.css` 增加 `.history-list/.history-item/.history-preview/.confirm-card/.confirm-message/.confirm-actions/.btn.danger`；`sw.js` 缓存 v14 → v15，测试断言同步。
- 测试：新增 `tests/test_part7_chapter_history.py`（智能体写入与手动保存各存旧版、相同内容不重复存、最多保留 10 版、恢复写回旧版且先存当前、重复恢复不新增、mtime 过期 409、写作智能体运行中 409、非法路径/未知版本/未登录/越权、非章节文件不产生历史、前端含历史与居中弹窗且无 window.confirm、缓存 v15）；`test_delete_novel.py` 断言改为 `confirmDialog`；真实 uvicorn 冒烟通过；全套 pytest 147 passed。
- 说明：历史只存“写入前的旧内容”，最新内容在章节文件中；按顺序写入时三方内容都会留存（历史 + 当前文件）。写入路径尚无文件级互斥锁，极端并发下仍可能丢中间版本（已在回复中向用户说明）。

### 第八部分：界面与按钮样式美化（清冷极简） — 已完成（已提交部署）

- 方向经三轮预览确认（暖纸墨色 → 清冷霜蓝 → 清冷极简），最终采用「冷白底 + 细灰线 + 单一黛蓝主色」，预览稿见未入库的 `docs/ui-preview.html`。
- `app.css` 重写配色与视觉规则，结构与所有类名不变：`--bg #f6f8fa`、`--sidebar #eef2f6`、`--panel #fff`、`--ink #1f2933`、`--muted #6b7a88`、`--line #e3e9ef`、`--line-strong #c9d4de`、`--accent #2f5f7a`、`--accent-deep #24495e`、`--accent-soft/--user/--active #e8f0f5`、`--danger #c0392b`；新增 `--shadow-sm/md/lg`、`--serif/--sans`。
- 具体：去掉按钮阴影、hover 位移与渐变色；主按钮黛蓝实心，次按钮白底细边，ghost 改为无边框文字按钮；输入框/下拉/文本域圆角 9px、聚焦黛蓝描边 + 淡蓝光环；侧栏与文件栏背景 `--sidebar`，智能体/导航项改为扁平透明项，选中态浅蓝底 + 黛蓝字；小说标题卡片保留白底细边；对话页主区白底，用户气泡浅蓝 `#e8f0f5` + 边 `#d5e3ec`，智能体气泡白底细边；进度条纯色 `--accent`；章节列表与历史卡片 hover 只变底色不位移；弹窗遮罩 `rgba(18,30,42,0.32)`、白卡片圆角 14px；toast 深灰蓝胶囊 `#22303c`；标题（`.brand`、侧栏/顶栏标题、章节与历史标题、`.modal-card h3`、Markdown 标题、编辑区）使用衬线字体，正文保持无衬线。
- `index.html` 的 `theme-color` 改为 `#f6f8fa`；`sw.js` 缓存版本 v15 → v16，6 个测试文件中的版本断言同步。
- 测试：全套 pytest 147 passed；CSS 约束检查（无 `flex-direction: row`、无 `.cert-alert`、保留 `.progress-track`/`.chapter-item`/`.chapter-editor`/`.toast`/`.history-item`/`.confirm-card`/`.btn.danger`/`.modal-mask`/`place-items: center` 等）通过。

### 第九部分：桌面端布局调整 + 6 套主题 + 注册确认密码 — 已完成（已提交部署）

- 主题：`app.css` 将全部颜色与阴影收进 CSS 变量，新增 6 套主题：`clear` 清冷（默认）、`warm` 暖纸、`forest` 森绿、`dusk` 暮紫、`rose` 蔷薇、`night` 深夜（深色，`color-scheme: dark`，覆盖气泡 / 编辑区 / 弹窗 / toast 等全部颜色）。`app.js` 顶部定义 `THEMES`、`applyTheme`（写 `html[data-theme]` 与 `localStorage.theme`，并同步 `meta[name=theme-color]`），启动时先应用；齿轮菜单新增「外观主题」入口（`#open-theme` → `openThemeDialog`），弹出居中弹窗列出 6 个带色块按钮，点选立即生效并高亮当前项，模型设置页不再包含主题块。
- 登录页：去掉「登录后从左侧选择…」说明，改为短句「写下你的故事。」；登录 / 注册改为等宽分段切换（`.auth-switch` / `.auth-tab`）；注册模式新增「确认密码」，前端校验必填、至少 6 位、两次一致；卡片宽 380px、主按钮全宽、回车提交。
- 侧栏：宽 300 → 264px；顶部只留品牌，「新建」改次按钮；子列表分「对话 / 页面」两组；删除按钮改为悬停（或键盘聚焦 / 触屏）才显示且隐藏时不可点；左下角改为用户名 + 齿轮按钮，点击弹出菜单：模型设置 / 修改密码 / 退出（`#gear-menu`、`closeGearMenu`，点击外部或 Esc 关闭）；后续已把主题入口也移入该菜单（见第十部分）。
- 顶栏：改为两行标题（`.head-crumb` 小说名在上、`h2` 当前智能体或页面在下）；章节列表的「续写第 N 章」移到顶栏右侧 `#head-actions`，滚动时仍可点。
- 对话：输入区改成一个卡片，textarea 在上，下方左侧「Enter 发送 · Shift+Enter 换行」提示、右侧发送按钮；内容区与输入区统一 820px 宽。
- 章节：进度卡底部左侧进度说明、右侧目标字数表单排成一行（`.progress-bottom`）；列表前加「章节 · 共 N 章」；行高 60px；阅读页返回靠左，下载 / 历史 / 编辑归组靠右，正文列宽 760px、行距 1.95。
- 章节历史：桌面端左右两栏（左 300px 版本列表 + 右侧预览），点击版本在右侧查看，条目用来源标签；「恢复此版本」放到预览区右上角，点击后仍连续两次居中确认；窄屏自动改为上下排列。
- 共享资料：文件栏 220 → 236px，头部显示「共享资料 / N 个文件」；正文与操作区宽度 760px；三个导出按钮统一小号。
- 自建子智能体 / 设置：表单宽度限制 600px；自建页「名称 / 职能」并排两列（「一句话职责」改为「职能」），提示词标题与「AI 生成提示词」同一行；设置页「获取可用模型」与来源说明同一行，保存按钮靠右；修改密码弹窗按钮顺序改为「取消在左、保存在右」。
- `sw.js` 缓存 v17 → v18，6 个测试文件中版本断言同步。
- 测试：新增 `tests/test_part8_theme_layout.py`（6 套主题声明、主题切换与本地记忆、注册确认密码、齿轮菜单、职能文案、布局类名与约束、静态资源）；全套 pytest 154 passed；真实 uvicorn + 无头 Chrome 冒烟：登录 / 注册 / 暖纸 / 夜间 / 章节 / 阅读 / 历史 / 自建 / 共享资料 / 移动端截图核对，并验证注册不一致提示、齿轮菜单开合、弹窗按钮顺序、主题刷新保持、历史恢复两次确认与取消、隐藏删除按钮不可点。

### 第十部分：新用户引导（欢迎卡 / 模型拦截 / 智能体开场介绍） — 已完成（已提交部署）

- 欢迎卡：无小说时主区域渲染 `renderWelcome`（`.welcome`），替代旧文案「先在左侧新建或选择一本小说」。三步清单：① 配置大模型（已配置则显示已完成并打勾，未配置给「去配置」按钮直达设置页）② 新建小说（卡内标题输入框 + 「创建小说」，回车提交，成功后进入主智能体）③ 和主智能体说第一句话；无小说时聊天输入区隐藏，顶栏标题改为「开始使用」。
- 无模型拦截：`hasModelKey()` 读取 `state.settings.api_key_masked`；未配置时对话输入区上方显示 `#model-tip` 提示条（「还没有配置大模型，暂时无法发送消息」+「去配置」），点击走 `openSettingsView()`；`sendChat()` 在未配置时直接阻止并报错、保留输入。保存设置后重渲染自动消失。
- 设置页返回：顶栏 `#head-actions` 在设置视图显示「← 返回」按钮（无小说时也能回到欢迎卡）。
- 智能体开场介绍：对话无消息时 `paintChatLog` 渲染 `agentIntroHtml()`（`.agent-intro` 卡片）替代「开始和这个智能体对话吧」：名称 + 职能 + 第一人称自述 + 能力列表（`AGENT_INTROS` 覆盖 main / outline / world / characters / chapters / review），自建子智能体用登记表里的名称与职能拼出介绍；发出第一条消息时 `showPendingLocally` 移除 `.agent-intro`。
- `sw.js` 缓存 v19 → v20，6 个测试文件同步；新增 `test_part9_onboarding.py`（欢迎卡、模型拦截与发送守卫、开场介绍、设置返回、约束检查）。新增 CSS：`.welcome*`、`.model-tip`、`.agent-intro*`。
- 账号切换状态残留修复：新增 `resetAppState()`（清空 novels/registries/当前小说/对话挂起/章节状态/设置/视图/定时器），`loadApp()` 开头与退出登录时调用，避免同一页面退出后登录/注册另一账号时顶栏残留上一账号的小说标题；`sw.js` 缓存 v20 → v21，`test_part9_onboarding.py` 补充断言。

- 主题入口独立：齿轮菜单新增「外观主题」（`#open-theme` → `openThemeDialog` 居中弹窗，6 套主题点选即生效），模型设置页不再含主题块；`sw.js` 缓存 v18 → v19。

### 第十一部分：整体巡检修复（稳定性 / 安全 / 体验） — 已完成（已提交部署）

- 服务商切换 bug：前端 `settingsPayload` 仅对 `requires_base_url` 的服务商提交 `base_url`，切换服务商时清空地址输入并校验自定义地址必填；后端 `resolve_runtime_config` 在服务商变化时不再沿用旧服务商的地址与模型名。
- 稳定性：`chat_stream` 在返回 `StreamingResponse` 前 `db.close()`，避免 SSE 整个生成期间占用数据库连接；`execute_chat_turn` 把读取登记表等早期步骤纳入错误推送范围，`run_chat_turn_in_background` 兜底保证 error 事件一定发出并关闭事件通道；主智能体等待子智能体加 300 秒上限（超时报 `agent_busy`）；`workspace` 的共享资料、登记表、改动记录统一 `atomic_write_text`，改动记录与登记表读改写加锁；删除标记超过 7 天后自动清理。
- 校验与报错：`ChatRequest`、`GeneratePromptRequest`、`CustomAgentCreate` 的空白字段返回 422 且前端能解析 422 的 `detail` 列表；LLM 请求超时改为 `timeout`（「模型响应超时，请稍后重试或换用更快的模型」），不再误报接口地址错误。
- 认证与体验：`/api/auth/change-password` 当前密码连续错误 5 次限制 15 分钟；注册接口按 IP 限制每小时 30 次；修改密码弹窗支持 Esc 关闭；删除正在编辑的小说前先确认放弃未保存修改并调用 `resetChapterEdit()`；共享资料上传导入改为先居中确认覆盖；错误提示出现时滚动到可见位置；导出/章节下载延迟 10 秒释放对象 URL 并先把链接挂到页面。
- 文档/清理：删除未使用的 `chat_with_agent`、`remove_turn_user_message`、`turn_has_subagent_replies` 与 `export_files` 中的 `sections`；两套 Nginx 示例补 `X-Content-Type-Options`、`X-Frame-Options`、`Referrer-Policy`，线上 Nginx 已同步并重载验证；README/AGENT 过时描述更新。
- 测试：新增 `tests/test_part10_fixes.py` 15 项（设置提交与服务商切换、SSE 释放连接、早期失败关闭事件通道、并发写改动记录、删除标记清理、等待超时、空白校验、超时归类、改密限流、前端交互与 Nginx 安全头）；`sw.js` 缓存 v21 → v22。

### 第十二部分：第二轮巡检修复（长回复心跳 / 输入校验 / 误登出 / 定时备份） — 已完成（已提交部署）

- 长回复状态心跳：`orchestrator.execute_chat_turn` 的 `on_delta` 每 `STATUS_TOUCH_INTERVAL_SECONDS`（30 秒）刷新一次 `status` 文件的 `updated_at`（保留最新 progress 文字），流式生成超过 20 分钟不再被误判为「生成可能已中断」。
- 模型配置：`providers.resolve_base_url` 只接受 `http://` / `https://` 且必须包含主机名，拒绝 `ftp://`、`file://`、含空白等地址；前端保存前同样检查并提示，保存设置成功显示 toast「模型设置已保存」，「获取可用模型」与「测试并保存」期间禁用按钮，未选择模型时提示先获取；`LlmSettingsUpdate` / `LlmModelsRequest` 的服务商与模型名去空白后非空，`NovelCreateRequest.title` 同样去空白校验。
- 账号与密码：`RegisterRequest` 用户名先 strip 再校验 2–32 位；bcrypt 仅支持 72 字节密码，`RegisterRequest.password` / `ChangePasswordRequest.new_password` 增加 UTF-8 字节长度校验（避免 25 个汉字密码触发 500），前端注册/改密同步预检。
- 稳定性：`complete_for_user` 读取保存的模型配置后主动 `db.rollback()` 释放查询事务，后台生成线程不再在整段生成期间占用数据库连接；连接池调至 10+20；`save_chapter_settings`、`bootstrap_novel` 默认文件、graph 文件、子智能体 graph 统一原子写；删除小说目录失败时撤销删除标记；`LoginRateLimiter` 超过 1000 个 key 时清理过期记录。
- 前端防误操作/误登出：弹窗重复打开前先关闭旧弹窗并清理 Esc 监听（`closeExistingModal` / `mask._close`）；`selectNovel` 返回布尔值，编辑中切换页面在「继续编辑」时不再跳转；`api()` 遇到 401 清理会话、关闭弹窗并回登录页提示「登录已过期」；`boot` 在网络错误或加载失败时保留登录状态并显示可重试的加载失败页（`renderLoadError`）；`resetAppState` 清空 providers；异步渲染回调在旧容器已脱离文档时放弃更新（`isConnected`），避免快速切换页面时报错；流式事件只处理当前 pending 轮次；自建智能体「AI 生成提示词」「保存子智能体」请求期间禁用按钮。
- 运维：`deploy/backup.sh` 默认清理 30 天前的旧备份；线上新增 `/etc/cron.d/novel-assistant-backup` 每天 03:30 自动备份；部署说明同步。
- 测试：新增 `tests/test_part11_polish.py` 12 项；`sw.js` 缓存 v22 → v23，6 个测试文件同步；全套 pytest 188 passed；无头 Chrome 冒烟验证注册长密码拦截、编辑中取消切换、放弃修改、弹窗重复打开与 Esc、401 自动回登录页。

### 第十三部分：对话记忆与共享资料长度上限 — 已完成（已提交部署）

- 背景：此前每轮模型调用只有 `system + user`（当前这句 + 共享资料），会话记录只用于页面展示，模型记不住上一轮说过的话；同时共享资料全量塞进 prompt，小说写长后 Token 会失控。
- 新增 `memory.py`：按智能体读取自己的对话（`对话/{agent_id}.json`），拼出「【更早对话摘要】+【最近对话】」文本块；`RECENT_TURNS=6` 轮且总量 ≤ `RECENT_CHARS=5000` 字（单条超长截断），窗口始终从某轮用户消息开始；按 `turn_id` 排除当前轮避免用户消息重复；`kind=subagent` 中间回复压成 `[子智能体·名称]` 且只留前 300 字，`kind=delegated` 标成「主智能体转交」。滚动摘要保存在 `对话/{agent_id}.memory.json`（`summary` + `covered` 前缀条数），`SUMMARY_CHARS=1500`、单次摘要输入 ≤ `SUMMARY_INPUT_CHARS=8000`；只有旧对话滑出最近窗口时 `refresh_summary` 才调用一次模型合并摘要，失败保留旧摘要、不影响本轮；对话记录被清空或摘要文件损坏时自动退回无摘要。
- 注入点：`run_sub_agent` 回复、`_plan_agents` 调度、`run_main_agent` 汇总的用户消息里，历史以文本块放在共享资料之前（不改成多轮 role 消息，避免干扰子智能体「只输出 JSON」）；`execute_chat_turn` 在 `done` 事件之后刷新摘要，主智能体每调用完一个子智能体也刷新该子智能体的摘要；读取历史失败退化为空串，不中断生成。
- 共享资料上限：`_shared_context` 总字数上限 `SHARED_CONTEXT_MAX_CHARS=30000`，优先级：当前阅读者 / 登记表（≤4000）/ 大纲·人物设定·世界观（各 ≤6000）/ 章节目录（≤3000）/ 改动记录（标题 + 最近条目 ≤2500）/ 章节正文按文件名从新到旧填满剩余预算；超长内容标「内容过长，已截断」「更早的条目已省略」，放不下的章节在末尾列出章节名。
- 测试：新增 `tests/test_part12_memory.py` 11 项（空历史、最近窗口与当前轮排除、字数预算、智能体隔离与消息标记、摘要滚动 / 无新增不调用 / 失败降级 / 超长截断 / 损坏文件容忍、共享资料上限与优先级、子智能体与主智能体调用带上历史且不重复当前消息）；无前端改动，`sw.js` 版本保持 v23。

### 第十四部分：动态上下文预算（模型档位 + 共享资料/历史自适应分配） — 已完成

- 新增 `context_budget.py`：上下文档位 `auto/32k/64k/128k/256k`；`resolve_context_window` 手动档位优先，否则按模型名推断（带 `8k/32k/128k` 等尺寸后缀的按尺寸，`deepseek/gpt-4o/claude/qwen/kimi` 等按厂商常见窗口，识别不出用 64K 保守值）。
- 总预算公式：`total_chars_budget = window × 0.7 − 输出预留(min(4000, max(1000, window×0.15))) − 1500 固定开销`，限制在 4000–80000 字。
- 分配（A+B 合体）：共享资料最多 `shared_budget = clamp(total×0.75, 4000, 30000)`；`_shared_context(..., max_chars=)` 的登记表/三大设定/目录/改动记录上限也按总预算比例收紧，避免小窗口被固定模块吃穿；历史预算 `history_budget = total − 本次共享资料实际字数 − 500`，限制在 3000–16000 字，共享资料用得少时历史自动变多。
- 动态轮数：`memory.build_history_block(..., budget=)` / `refresh_summary(..., budget=)` 用同一预算计算窗口，最近对话字数上限 = 预算减去摘要占用，轮数 = `clamp(字数 // 700, 4, 12)`；摘要归档边界与实际展示窗口使用同一套计算，`covered` 不会错位；不传 `budget` 时保留原 6 轮 / 5000 字默认，旧测试兼容。
- 配置与迁移：`LlmSettings` 新增 `context_tier` 列（默认 `auto`），`database.ensure_schema` 启动时为旧库 `ALTER TABLE` 补列；`LlmSettingsUpdate.context_tier` 可选，不传保留原值，非法值 422；设置页新增「上下文长度」下拉与说明，保存时随模型一起提交。
- `orchestrator`：新增 `_context_plan` / `_history_budget_for`，`run_sub_agent`、`run_main_agent`、`_refresh_memory` 均按用户保存的模型窗口取预算；`sw.js` 缓存 v23 → v24，6 个测试文件同步。
- 测试：新增 `tests/test_part13_budget.py` 9 项（模型窗口推断与档位、总预算边界、历史上限随共享资料变化、动态窗口大小、摘要边界一致、共享资料自定义上限、旧库补列、设置 API 校验、前端下拉与提交）。

### 第十五部分：自定义地址内网限制 + 导入/章节上限统一 + 依赖锁定 — 已完成

- 自定义接口地址（SSRF）：`providers.py` 新增 `ensure_outbound_url_allowed`，解析域名后按 IP 判断，`ip.is_global` 为假（内网、回环、链路本地、保留、组播、未指定，含 `169.254.169.254`）即拒绝；解析出多个 IP 时任一命中就拒绝；拒绝提示只说「指向内网、回环或保留地址，服务器不代为请求」+ 怎么放开白名单，不回显解析结果。`_validate_base_url` 额外拒绝带用户名/密码的地址。
- 白名单：环境变量 `LLM_ALLOWED_HOSTS`（逗号分隔主机名、IP 或网段，`config.Settings.allowed_llm_hosts`），默认空＝只允许公网；本机/内网模型网关需显式写入，例如 `127.0.0.1,10.0.0.0/8,gateway.internal`。
- 重定向：`llm_client` 改为 `follow_redirects=False`，`_send` 手动逐跳跟随（最多 3 跳），每跳用 `ensure_outbound_url_allowed` 重新校验，且只允许同一主机跳转（http→https 可以，跨站点直接拒绝），流式 `chat_complete_stream` 同样处理；发请求前也会对候选 URL 再校验一次（覆盖历史保存的旧配置）。
- 导入上限统一：`/import` 按目标分档——章节文件用 `chapters.MAX_CHAPTER_BYTES`（2MB，413「该章节文件超过 2MB，请拆分后导入」），共享资料仍是 10MB；docx 解码后再按正文实际字节数复核一次；前端 `importSharedFile` 同步按目标选上限并提示，共享资料页说明改为「共享资料 10MB、章节 2MB」。
- 历史版本不再静默跳过：新增 `workspace.snapshot_before_overwrite`，旧内容超过 2MB 时返回提示并写进改动记录「（原内容超过 2MB，本次未保存历史版本）」；`write_shared_file`、`save_chapter_content`、章节与设定文件恢复都走它，快照异常也会记「本次未能保存历史版本」。
- 依赖锁定：`requirements.lock.txt` 按线上 venv `pip freeze --all` 生成（含传递依赖，精确 `==`，剔除 pip/setuptools/wheel 与 pytest 及其配套包），`requirements.txt` 只留直接依赖下限并移除 pytest，新增 `requirements-dev.txt`（`-r requirements.txt` + pytest）。部署说明第 2 节改为按锁文件安装并新增 2.1 节升级流程（改 `requirements.txt` → `.venv/bin/pip install --upgrade -r requirements.txt` → `pip freeze --all | grep -vE ...` 重新生成 → 提交 → 按第 7 节部署）；`deploy/env.production.example`、`.env.example` 增加 `LLM_ALLOWED_HOSTS`，部署说明新增 3.2 节说明内网限制与白名单。
- 测试：新增 `tests/test_part17_ssrf_limits_deps.py` 16 项（私网/回环/元数据/域名解析到内网/多 IP 任一命中共拒绝、白名单按主机与网段放开、公网 IP 可用、同主机重定向可跟随、跳内网与跨站点重定向被拦（含流式）、`/api/llm/test` 返回可读错误、章节超限 413 且不落地、共享资料 3MB 仍可导入、docx 解码后复核、章节与设定文件历史超限提示、前端与锁文件断言）；`tests/conftest.py` 新增 autouse 白名单 `127.0.0.1,::1`（假模型服务器在本机）。`sw.js` 缓存 v28 → v29，7 个测试文件同步。

### 第十六部分：整体巡检修复（停止竞态 / SSE 收尾 / 委托心跳 / 设置页模型） — 已完成（已提交）

- 停止竞态：`conversations.mark_turn_stopping` 在同一把对话锁内先确认状态仍为 running（未超时）且轮次一致再写「正在停止…」；生成线程刚好已经写完 done/cancelled/error 时返回 None，停止接口回 409，不再把已结束状态覆盖回 running 导致页面一直转圈。`orchestrator.request_turn_stop` 只在取消开关仍登记时设置并返回布尔值，避免为已结束轮次留下残留事件。
- SSE 收尾：`chat_stream` 收到 `cancelled` 事件后立即结束生成器（原来只对 done/error 结束，停止后连接会继续挂到超时）。
- 委托生成心跳：`run_main_agent` 调用子智能体期间启动守护心跳线程（间隔复用 `STATUS_TOUCH_INTERVAL_SECONDS`），同时刷新子智能体状态文件与主对话进度（`on_progress`），长章节生成超过 20 分钟不再被误判为「已中断」或允许并发重发；`run_sub_agent` 抛错/正常结束时先停心跳再写最终状态，避免心跳把已完成状态改回 running。
- 设置页：模型下拉初始化与「获取可用模型」时保留已保存但不在预置/返回列表里的模型并默认选中（原来会被悄悄换成列表第一个）；选项中的模型名、服务商名、当前 Key 掩码统一 `escapeHtml`。
- 测试：新增 `tests/test_part20_review_fixes.py` 5 项（停止不覆盖已结束状态、`mark_turn_stopping` 要求 running、cancelled 后 SSE 连接自行结束、委托期间主/子状态文件 mtime 被心跳刷新、设置页源码断言）；`node --check app.js` 通过；全套 pytest 288 passed；`sw.js` 缓存 v31 → v32，8 个测试文件同步。
- 仍属已知限制（本次未改）：模型输出的 `writes` 若包含非法路径会让该轮生成报错（回复已流式显示但未落最终记录）；DNS 重绑定类 SSRF 理论上仍可绕过保存时的地址校验；非流式的调度规划阶段点停止需等该次请求返回后才生效。

## 2026-12-30 工作台与设定中心设计 + 演示小说《雾港来信》

用户反馈网页现在和直接和 AI 聊天没区别，确定先做两项特色功能：① 工作台（创作总览 / 流水线 / 章节看板 / 改动时间线 / 待处理问题）② 设定中心（人物卡、关系、世界观、时间线、伏笔、审稿问题清单）。两者先讨论设计，再写代码；结构方案见 `notes/工作台与设定中心设计.md`。

- 原则：`大纲.md`、`世界观.md`、`人物设定.md`、章节正文仍是唯一事实来源；新增结构化 JSON 仅作派生视图：`设定/人物.json`、`设定/世界观.json`、`设定/时间线.json`、`设定/伏笔.json`、`章节/第N章.card.json`、`审稿报告.json`。旧小说后续通过「整理设定」从 Markdown 提取；章节卡是写作前的新产出。
- 演示小说：新增 `scripts/seed_demo_novel.py`（约 700 行，内容全部内置，不调用大模型，可重复运行且会重置同一本《雾港来信》）。生成账号 `demo` / 密码 `demo12345` 和一本完整演示书：4 章正文（约 2500 字）、6 位人物与 6 条关系、世界观 5 个分区、7 条时间线事件、5 条伏笔（1 条已回收）、5 张章节卡（第 5 章待写无正文）、4 条审稿问题（3 待处理、1 已修复，且与正文真实对应）、第 1 章与人物设定的历史版本、若干对话记录。已在本机 `data/` 运行生成一次，本地打开登 `demo` 即可看到。
- 演示数据是本轮新增功能的开发/验收样本；后续写工作台与设定中心代码时直接按这些 JSON 格式实现接口和界面。
- 测试：新增 `tests/test_seed_demo_novel.py`（演示数据字段/数量、章节与历史、重复运行不堆积、登录后接口可读）；`notes/工作台与设定中心设计.md` 记录字段与页面草稿。已提交推送并按第 7 节部署到线上，线上已生成同一本演示书（账号 demo / demo12345）。

### 工作台与设定中心 — 已完成（未提交）

- 后端：新增 `studio.py` 的 `build_studio(folder)` 与 `GET /api/novels/{novel_id}/studio`，汇总工作台（进度计数、六段创作流水线、章节看板合并章节卡、最近 20 条改动、正在运行的智能体）和设定中心（人物卡含按章节正文计算的出场章节、关系、世界观分区与 facts、时间线、伏笔、审稿问题及动态 summary），并给出结构化视图相对 Markdown 的过期标记 `stale`；没有 JSON 的旧小说返回 `available=false` 空结构不报错。
- 前端侧栏「页面」组在「章节」前新增「工作台」「设定中心」两个入口（复用 `.agent-item` 样式与选中态），`titleParts` 增加两个标题。工作台：创作总览（进度条与统计、运行中智能体）、创作流水线 6 张卡片（大纲/世界观/人物设定→共享资料对应文件，章节计划/正文→章节页，审稿→设定中心审稿分页）、章节看板（已写章节点进阅读，待写章节卡显示目标与本章目标并跳章节页）、待处理问题前 3 条（点击跳到设定中心审稿并定位该问题）、最近改动（显示最近 8 条）。设定中心：人物/世界观/时间线/伏笔/审稿问题五个分页，人物卡含身份、性格、动机、秘密、成长线、外貌、出场章节可点击跳阅读页，关系列表；世界观分区与关键事实；时间线事件（可点章节）；伏笔埋设→回收与状态；审稿 summary 与问题卡（严重级别、状态、类型、章节、原文片段、说明、建议、修复时间）；每个分页顶部显示结构化数据更新时间，Markdown 更新后显示可能过期提示，无结构化文件时显示空状态并给「去和主智能体对话」按钮。
- 样式：`app.css` 末尾新增工作台、设定中心样式，全部用现有主题变量（无硬编码颜色、无 `flex-direction: row`），窄屏 760px 以下改为单列/两列。
- 测试：`tests/test_studio.py` 4 项（工作台与设定中心数据、运行中活动与 stale 标记、越权/未登录/空白小说、侧栏入口与页面函数/类名源码断言）；无头 Chrome 真实冒烟：登录 demo 后打开工作台、设定中心五个分页、点击待处理问题跳转定位、点击第 5 章待写卡进入章节页均正常，截图核对桌面布局；`node --check app.js` 通过；`sw.js` 缓存 v33 → v34，8 个测试文件同步；全套 pytest 293 passed。

## 2026-12-30 章节写作卡界面整合与共享资料隐藏内部 JSON

- 共享资料接口 `GET /api/novels/{novel_id}/shared` 过滤所有 `.json` 文件（`章节/第N章.card.json`、`登记表.json`），并移除返回中的 `registry` 字段；智能体上下文 `read_for_agent` 保持原样，卡片 JSON 仍会提供给智能体。
- 章节页去掉独立的写作卡列表区，改为 `chapterRows(info)` 把正文与仅有写作卡的待写章节合并成每章一条：显示标题、字数/目标字数、状态标签（待确认/待写/初稿/待回填/回填失败/已审稿/已写），待写章节附带本章目标；点击待写章节直接打开写作卡详情并可确认写作。
- 章节详情页把写作卡与正文放在一起：卡片改为 `<details>` 可折叠块，默认在已有正文时收起、仅有卡片时展开；计划与实际结果两列展示；顶部显示章节标题；无正文时显示占位说明。下一章已有写作卡时右上角按钮改为「查看第N章写作卡」，不再引导去点会返回 409 的「续写」。
- 工作台去掉重复的写作卡列表（`wb-writing-cards`），章节看板本身即包含待写章节卡；点击待写行直接打开该章写作卡详情。统一 `chapterStatusMeta` 状态文案与标签样式。
- 测试：新增 `tests/test_part21_chapter_ui.py` 5 项（共享接口隐藏 JSON/registry、章节 Markdown 仍可见、章节列表合并与折叠卡片源码断言、待写章节占位与操作、智能体上下文仍含卡片 JSON）；`node --check app.js` 通过；全套 pytest 354 passed；无头 Chrome 冒烟验证章节列表 5 行、待写第 5 章卡片展开可操作、已写章节卡片默认折叠、共享资料侧栏无 JSON；`sw.js` 缓存 v34 → v35，8 个测试文件同步。

## 2026-12-30 章节计划自动核对（保存即触发 + 3 次重试）

- 新增 `chapter_backfill.py`：章节正文保存后自动核对写前计划，按「小说+章节」加锁在独立后台线程运行，不占用「分章节写作」智能体轮次；2.5 秒防抖合并连续保存，运行期间的新保存只标记 pending，结束后针对最新正文再核对一次；核对期间正文变化会丢弃旧结果重新核对；已是最新或未配置模型时静默跳过；无写作卡的纯手动写作不调用模型。
- `chapter_cards.backfill_card`：提示词带上共享资料与写前计划，输出精简为 `goal_outcome`（目标达成情况 + 依据）、`conflict_outcome`（冲突如何解决）、`foreshadowing_outcome`（每条伏笔状态 + 依据），限制每项一句话；旧卡片 `summary` 字段加载时兼容映射。最多尝试 3 次，失败间隔 1.5 秒；3 次都失败才标记 `backfill_failed` 并记录 `last_failed_digest`，同一正文不再自动重跑，卡片页此时才显示「重新核对」按钮；成功/手动重试后清除失败记录。卡片写入流程（按卡片写作）复用同一核对逻辑，同样自动重试 3 次。
- 触发入口：手动保存章节、恢复历史版本、导入章节文件、文件页覆盖章节、智能体对话写入章节（后台轮次结束后扫描 stale 卡片）。状态文案改为「核对中 / 核对未完成」，前端去掉常规「回填实际结果」按钮，章节页与阅读页在核对中每 2 秒轮询并原地更新卡片。
- 测试：新增 `tests/test_part22_auto_backfill.py` 7 项（保存触发并携带共享资料、无卡片纯手写不调用模型、3 次失败后手动重试恢复、第三次重试成功、连续保存合并、前端只在失败时显示重新核对并轮询）；同步更新 `test_chapter_cards.py` 与 `test_part21_chapter_ui.py`；`sw.js` 缓存 v35 → v36，8 个测试文件同步；`node --check app.js` 通过；全套 pytest 360 passed。

## 2026-12-30 章节写作体验（新建/重命名/删除、自动保存、专注模式、排版偏好）

- 后端章节操作：`chapters.create_chapter(folder, title="")`（自动取下一章号；空标题生成「第N章」；下一章已有写作卡时沿用卡片文件名与卡片联动；`chapters` 智能体运行中返回 409）、`rename_chapter`（只替换首个 `# ` 标题行，旧内容存历史并记改动记录，校验 `base_mtime`）、`delete_chapter`（先存历史快照再删正文；同章写作卡在相同锁顺序下一起删除）。新增路由 `POST /api/novels/{id}/chapters`、`POST .../chapters/rename`、`DELETE .../chapters?path=&base_mtime=`；`schemas.py` 增加对应请求/响应模型，`ChapterCreateResponse` 带正文内容以便直接进入编辑。
- 自动保存：`PUT .../chapters/content` 支持 `autosave=true`；正文变化时若距最近历史版本不足 `AUTOSAVE_SNAPSHOT_INTERVAL=180s` 只写正文、不新增版本也不写改动记录；自动保存触发的自动核对走 `AUTOSAVE_QUIET_SECONDS=20s` 静默期（`chapter_backfill.schedule(quiet=, mark_pending=False)`，`_wait_quiet` 等待停止输入），离开编辑器或手动保存时 `flushChapterCheck()` 立即触发核对，避免边打字边调模型。
- 前端章节编辑器（`renderChapterEditor` 重写）：标题独立输入框（最多 120 字，保存时与正文拼为 `# 标题`），正文 textarea 只编辑正文；停止输入 3 秒自动保存并显示「已自动保存 HH:MM」，未保存草稿同步写入 `localStorage`（`chapter-draft:{novelId}:{path}`），再次进入编辑时若服务器内容未变则提示恢复草稿；Ctrl/Cmd+S 手动保存；专注模式（隐藏侧栏/文件栏/顶栏与改稿面板，Esc 退出）；排版面板（字号 15–22、行距、底色跟随主题/米黄/纯白/夜间，存 `localStorage` 的 `editor-prefs`）；点「完成」时若仍有未保存改动先保存，失败则确认放弃或继续编辑，已自动保存但未核对时补发一次手动保存触发核对。
- 章节列表与阅读页：右上角新增「新建章节」按钮（弹窗输入标题，创建后直接进入编辑）；阅读页新增「重命名」「删除」入口（删除确认说明会一并删除写作卡、历史版本保留）；章节卡显示状态用 `cardDisplayStatus(card, hasBody)`，有正文但卡片仍为待确认/计划时按初稿展示；`bindSelectionRewrite` 适配标题输入框，改稿选区按正文偏移映射，采纳后回写草稿与标题。
- 样式：`app.css` 增加 `.chapter-title-input`、纸张底色类、工具栏与保存状态、排版面板、`body.focus-mode` 规则；`sw.js` 缓存 v36 → v37，11 个测试文件同步版本断言。
- 测试：新增 `tests/test_part23_writing.py` 10 项（新建标题/改动记录/校验、复用待写卡片文件名、智能体运行中拒绝新建、重命名保留正文与历史并校验 mtime、删除同时移除卡片且保留历史、自动保存节流历史版本、自动保存保留冲突检测、自动保存走静默核对与手动立即触发、快速自动保存合并为一次核对、前端写作体验源码断言）；修正 `test_part8_theme_layout.py` 对顶栏按钮的旧断言；全套 pytest 370 passed；无头 Chrome 冒烟（新建第5章复用待写卡 → 改标题与正文 → 3 秒自动保存 → 排版 → 专注/Esc → Ctrl+S → 完成 → 重命名 → 删除 → 共享资料无 JSON）通过，截图在 `.workbuddy/shots/writing/`。

## 2026-12-30 自动核对触发收紧 + 核对间隔 + 侧栏字号

- 自动保存（`autosave=true`）不再触发写作卡核对，只写正文；核对只在手动保存、离开编辑器（前端 `flushChapterCheck` 补一次普通保存）、重命名、导入、恢复历史、智能体写入等明确动作时触发。`chapter_backfill.schedule` 去掉 `quiet` / `mark_pending` 参数与静默期逻辑，`novels._auto_backfill` 只保留一个入口。
- 同一章两次核对之间新增最小间隔 `MIN_INTERVAL_SECONDS=60s`（按「小说+章节」记录最近一次真正调用模型的时间 `_last_run`，用 `time.monotonic()`）：间隔内的保存仍会标记待核对（`pending`），等间隔到期后用最新正文核对一次，不会丢核对也不会频繁调模型；未真正调用模型的跳过（无卡片、正文未变、未配置模型）不计入间隔。
- 编辑器提示文案改为「手动保存或完成编辑后更新字数、进度与写作卡核对」。
- 侧栏字号：分组标题「对话」「页面」（`.group-label`）11px → 14px、颜色改为 `--ink-soft`；子项（`.agent-item`，如主智能体、大纲等）14px → 13px、内边距略收紧。
- 测试：`tests/test_part22_auto_backfill.py` 的 `_setup` 将 `MIN_INTERVAL_SECONDS` 设为 0.3 以隔离冷却；`tests/test_part23_writing.py` 改为断言「自动保存不触发核对、手动保存触发」与「间隔内不重复调用模型、到期后用最新正文核对」；`sw.js` 缓存 v37 → v38，11 个测试文件同步版本断言；全套 pytest 370 passed；无头 Chrome 确认侧栏分组 14px/600、子项 13px。

## 2026-12-30 共享资料可编辑（大纲 / 世界观 / 人物设定）

- 后端：`NovelFilePublic` 增加 `mtime` 字段，`GET /files/{path}` 与 `PUT /files/{path}` 均返回当前文件 mtime；`workspace.py` 新增 `FileConflictError`、`file_mtime` 与 `shared_write_guard(folder, base_mtime)`，`PUT /files/{path}` 对非章节文件也做 mtime 冲突检查（带 `base_mtime` 且文件已被别处更新时返回 409；不带 `base_mtime` 的旧调用保持原行为，导入/脚本不受影响）。改动记录、登记表仍拒绝直接覆盖；章节文件继续走原章节冲突检查与自动核对。
- 前端共享资料页：`SNAPSHOT_FILES`（大纲、世界观、人物设定）新增「编辑」按钮（`#edit-file`），进入页内编辑器（复用章节编辑器的 `.chapter-editor` 样式与字号/行距/底色偏好）：独立工具栏「完成 / 保存状态 / 字数 / 保存」、`#file-editor` 文本域、Ctrl/Cmd+S 保存、保存状态「有未保存修改 / 正在保存… / 已保存 / 保存失败」。保存调用 `PUT /files/{path}`，带 `base_mtime` 与摘要「手动编辑 {path}」，成功后写改动记录并让旧内容进入历史版本（复用既有 `/files/history`）；409 时保留草稿并提示文件已在别处更新。
- 联动：点「完成」时若有未保存修改先保存，失败可确认放弃或继续编辑；切换文件、切换小说/智能体、打开设置、退出登录、删除小说前调用 `confirmDiscardFileEdit()` 提示放弃或继续；`beforeunload` 同时检查章节与共享资料未保存状态；编辑器沿用 `editor-prefs` 排版设置，修改保存后 `/shared`、设定中心过期标记与智能体上下文自动使用新内容。
- 测试：新增 `tests/test_part24_shared_edit.py` 4 项（mtime 冲突 409 与不带 mtime 兼容、保存写历史版本与改动记录、改动记录拒绝覆盖且章节仍要求 mtime、前端编辑入口与缓存版本断言）；`sw.js` 缓存 v38 → v39，11 个测试文件同步；全套 pytest 374 passed；无头 Chrome 冒烟（编辑大纲 → 未保存提示 → 保存成功 → 完成回阅读 → 历史出现手动编辑版本 → 带未保存修改切换文件弹确认并放弃）通过，截图在 `.workbuddy/shots/shared_edit/`。

## 2026-12-30 工作台流水线动态点亮

- 后端 `studio.py`：`_pipeline` 增加 `activity` 参数，每个阶段新增 `running`（是否正在运行）与 `progress`（当前进度文案），原有 `status`（done/partial/empty）保持不变；`build_studio` 的 `workbench` 新增 `active`（是否有智能体或后台任务在跑）。
  - 大纲/世界观/人物设定：对应智能体（outline/world/characters）状态为 running 时点亮。
  - 章节计划：`chapters` 智能体进度含「写作卡/核对/计划」时点亮；或 `chapter_backfill.active_numbers(folder)` 有排队/核对中的章节时显示「正在核对第N章实际结果」。
  - 正文：`chapters` 智能体在写正文/普通对话时点亮。
  - 审稿：`review` 智能体运行时点亮（含编辑器选区改稿）。
- `chapter_backfill.py` 新增 `active_numbers(folder) -> set[int]`，读取本进程 `_jobs` 中该小说正在排队或核对中的章节号，避免依赖卡片 `backfill_pending`（进程异常退出时可能残留）。
- 前端 `paintWorkbench`：运行中的阶段卡片加 `running` 类与 `aria-busy`，显示「进行中」徽标、进度文案和「正在运行…」；区块副标题在活跃时显示「实时更新中」；重新渲染前记录并恢复 `#chat-body` 滚动位置。
- 轮询：新增 `stopWorkbenchPolling` / `workbenchSignature` / `scheduleWorkbenchRefresh`，工作台页始终轮询（活跃 2.5s、空闲 6s，切换视图或 `resetAppState` 时停止）；数据签名不变不重绘，避免闪烁与焦点丢失。
- 样式：`app.css` 新增 `.pipeline-card.running`、`.pipeline-live`、`.pipeline-progress`、`@keyframes pipeline-pulse` 与 reduced-motion 降级；`sw.js` 缓存 v39 → v40（12 个测试文件同步版本断言）。
- 测试：新增 `tests/test_part25_workbench.py` 4 项（智能体状态点亮阶段与进度、章节计划/正文区分、后台自动核对点亮章节计划、空闲状态保持、前端轮询与样式断言）；全套 pytest 378 passed；无头 Chrome 冒烟确认大纲运行中卡片点亮、进度与动画生效、结束后恢复（截图 `.workbuddy/shots/workbench/`）。

## 2026-12-30 圆桌会议（多智能体分轮讨论 + 主持总结）

- 新模块 `roundtable.py`：`start_session(folder, topic=, agent_ids=, rounds=, session_factory=, fernet=, user_id=)` 校验议题（≤200 字）、轮数（1–3）、参与子智能体（2–6 位，来自登记表）；用后台线程顺序执行：每位参与者在每轮读取共享资料（`orchestrator._context_plan` 裁剪）与已有发言，按职责直接输出发言正文（不写文件、不输出 JSON）；最后一轮要求给出最终立场；全部发言结束后由主智能体（主持人）汇总为 JSON `{conclusion, consensus, disagreements, actions}`，解析失败时退回纯文本结论。会议完成写改动记录「圆桌会议：{议题}」。
- 存储与状态：会议记录存 `圆桌/会议.json`（最多 10 场，不在共享资料展示，也不会进入智能体上下文）；运行状态复用 `conversations` 状态文件（agent_id=`roundtable`），停止通过 `orchestrator.request_turn_stop`；`reconcile_stale` 在读取状态时把进程重启后残留的 running 会议改为 interrupted。`studio._running_activity` 增加圆桌会议活动项，工作台可直接看到「正在工作：圆桌会议 · 第N轮 · 某智能体 发言中」。
- API：`GET /api/novels/{id}/roundtable`（running/progress/最新会议/全部会议/可选智能体/限制）、`POST .../roundtable`（202，409 忙碌，400 校验或模型未配置，422 字段校验）、`POST .../roundtable/stop`。`schemas.RoundtableStartRequest` 约束字段范围。
- 前端：侧栏「页面」新增「圆桌会议」（`state.view="roundtable"`，标题元信息同步）；页面含议题输入、参与智能体复选（默认大纲/世界观/人物设定）、轮数选择、开始/停止按钮；当前会议按轮展示每位成员发言（`fillMarkdown` 渲染），完成后展示纪要（结论/共识/分歧/下一步）；历史会议可点击切换；运行中每 2 秒轮询并按签名比对重绘，保留滚动位置；`resetAppState` 与 `renderShell` 清理轮询定时器。
- 样式：`app.css` 新增 `.rt-*` 系列（表单、智能体卡片、运行横幅、发言卡片、纪要三栏、历史列表）；`sw.js` 缓存 v40 → v41（13 个测试文件同步）。
- 测试：新增 `tests/test_part26_roundtable.py` 5 项（两轮讨论与主持总结、请求校验与忙碌 409、停止后标记已停止、重启残留会议标记中断与工作台活动、前端页面与样式断言）；全套 pytest 383 passed；无头 Chrome 冒烟（空状态、表单校验、已完成会议展示与纪要、运行中横幅与轮询更新为完成、历史切换）通过，截图在 `.workbuddy/shots/roundtable/`。

## 2026-12-30 文档：使用指南（入库）与项目总结（桌面存档）

- 新增 `使用指南.md`（仓库根目录，面向普通用户）：第一次使用（注册、配置模型、新建小说、第一句话）、界面导览、对话、工作台、设定中心、章节与写作（写作卡、自动核对规则、编辑器、选区改稿、历史版本）、共享资料（在线编辑/上传/导出/历史）、圆桌会议、自建子智能体、外观与账号、常见问题、快捷操作速查；README 顶部加了一行链接。
- 项目整体总结写到桌面 `小说生成助手-项目总结.md`（不入库）：定位、技术栈与架构、存储结构、后端模块清单、功能全景、关键设计决策、部署运维、测试质量、迭代历程、已知限制与后续方向、文件索引。
- 仅文档改动，未改代码与缓存版本，无需部署重启；提交后推送 GitHub。

## 2026-12-30 圆桌会议会后落地与中途插话

- `roundtable.py`：会话新增 `interjections`（id/text/at/after）、`adopted_at`、`decision`；`get_state.limits` 增加 `max_interjections=5`、`max_interjection_chars=300`。
  - `add_interjection(folder, session_id, text)`：仅 `status=running` 可插话，最多 5 次、每次 ≤300 字；记录 `after`（插话时已有发言条数）供前端在发言流中定位；会议结束后返回 400。
  - 后台线程维护 `timeline`（成员发言 + 用户插话）：每位发言者前用 `_drain_interjections` 把新插话加入时间线，`_transcript_text` 渲染为「第N轮 · 用户插话」；发言提示词与主持总结提示词都要求把用户插话当作直接要求并回应。
  - `adopt_session(folder, session_id)`：仅 `status=done` 且有纪要可采纳；「结论 + 下一步」裁剪到 `MAX_DECISION_CHARS=800` 后写入改动记录「采纳圆桌会议决议：{议题}｜…」，会话记 `adopted_at`/`decision`；重复采纳返回 `already=True` 不重复写。
- 路由：`POST /api/novels/{id}/roundtable/interject`（`RoundtableInterjectRequest`）、`POST /api/novels/{id}/roundtable/adopt`（`RoundtableAdoptRequest`）。
- 前端圆桌页：运行中在进度下显示插话输入框（剩余次数、Enter 发送、轮询重绘时保留草稿与焦点）；发言流按 `after` 把插话插到对应位置（虚线样式「你 · 插话」）；纪要下方新增「交给主智能体执行」（`roundtableHandoffMessage` 拼纪要，切到主智能体对话并自动发送）与「采纳为决议」（已采纳后置灰并显示时间）；`roundtableSignature` 纳入插话数与采纳状态。
- 样式：`.rt-interject`、`.rt-interjection`、`.rt-summary-actions`、`.rt-adopted`；`sw.js` 缓存 v41 → v42（14 个测试文件同步）。
- 测试：`tests/test_part26_roundtable.py` 新增 3 项（插话进入下一位发言者与主持总结提示词、结束后拒绝插话与次数上限/未知会议、采纳写改动记录且只写一次、未完成会议拒绝采纳）；全套 pytest 386 passed；无头 Chrome 冒烟（采纳为决议写改动记录 → 交给主智能体执行自动发送并收到回复 → 运行中插话并在会议结束后保留）通过，截图在 `.workbuddy/shots/roundtable_followup/`。
