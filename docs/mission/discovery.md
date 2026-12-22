# 开发基线与可用通道

以下为 0.4.0 的历史基线。0.5.0 的通道核验和范围见[最新验收记录](verification.md#晴砚持续统筹与原生交接)，换机时按[当前说明](../../README.md#原生客户端与换机)重新检查本机能力。

2026-12-21，Mac 本地日期。升级从 `db6f033` 建立 `codex/personal-os-upgrade` 独立工作树。原分支为 main，本地领先跟踪分支 4 个提交，工作树干净。原版应用已有进程，网页与 Mac 客户端各有数据目录。本轮只确认边界，不向原应用附加服务，不打开真实项目库来做试验。

## 为什么能直接复用现有项目

| 位置 | 基线观察 | 取舍 |
|---|---|---|
| [桌面壳](../../desktop/PersonalOSApp.swift)和[打包脚本](../../scripts/build-macos-app.sh) | Swift 启动 Python，再用 WKWebView 打开本机页面。常规构建会重建同名包 | 增设独立预览标识、目录与会话，保留旧构建入口 |
| [Store](../../server/store.py) 和 [助手](../../server/assistant.py) | 已有 SQLite 对象、任务运行、备份和回调。单条写入会提交，助手回调可能继续派单 | 同库新增目标和伙伴对象。组合写入显式使用事务。受管目标与旧手动任务分流 |
| [执行通道](../../server/runtime.py) | 已有命令发现、进程进度和原生会话编号。历史记录不能证明现在仍登录 | 复用启动和响应解析。检查实际进程回执、命令变化和会话归属 |
| [前端](../../src/App.jsx) | 手动任务、学习、记录、审核与日报已有用户数据 | 工作台作为新入口，保留原有页面与导航回路 |

复用现有 React 19.2.8、Vite 7.3.2、Python SQLite 和系统框架。未新增软件包或修改锁文件。测试机为 Apple Silicon，macOS 26.6.2，Swift 6.3.3，Python 3.12.7，Node 24.16。隔离归档基线的 `npm run check` 通过前端 27 项和 Python 193 项。系统沙箱内嵌套使用本机端口和沙箱的检查曾被阻断，复验使用获准的本机测试环境、临时 HOME、测试库和本地回环端口。

## 订阅通道的实测边界

| 通道 | 当时观察 | 本次实际验证 |
|---|---|---|
| GPT / Codex | 终端 0.174.0，Mac 应用搜索路径优先命中 0.179.0-alpha.5.1。终端登录状态报告 ChatGPT | 两套路径各用实际客户端运行本地模拟推理。私聊、结构化分工、双向接力和主会话续接通过。未访问云端模型 |
| Kimi | 找到 2.1.1 | 与两版 Codex 分别做交叉续接。未验证真实账号与额度 |
| Gemini | 发现 Antigravity 桌面应用，未找到 `agy` | 已有命令适配与回执测试。真实执行未验证 |
| GLM | 未配置专用启动器 | 只接受独立的 Claude Code 兼容入口。普通 Claude 登录不代表 GLM 权益 |
| Cursor | 找到本机 CLI | 受管任务使用沙箱模式，不代替用户信任项目。真实执行未验证 |
| WorkBuddy | 找到其自带的 CodeBuddy | 进程适配与空回复检查已测。桌面登录能否用于自动执行尚未验证 |
| 其他 | 本机另有 Claude，终端可发现 Multica | 未让它们接管任务。远端 Multica 仅保留在旧手动入口 |

[Google 关于个人版接入变化的说明](https://developers.google.com/gemini-code-assist/docs/deprecations/code-assist-individuals)与 [Antigravity 无界面调用方式](https://antigravity.google/docs/cli/headless/)影响了 Gemini 的通道选择。[智谱的工具接入说明](https://docs.z.ai/devpack/tool/claude)说明了 GLM 兼容客户端的配置方式。受管任务使用用户已有的客户端配置，不代填密钥，无法保证当前配置只消耗包月额度。

## 远端与第三方工具

已核实的入口为本机桌面和主动授权的 Unix socket。未确认 personal-server 有能代表用户向此实例发送请求并回收结果的授权通道。未声称 dot、手机、远端 Mac 已互通。未安装登录项，未改个人站、部署服务或推送分支。上游取舍见[技术说明](architecture.md)。
