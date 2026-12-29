你正在为本地 macOS 桌面应用 **Personal OS**（一个以「晴」「砚」两位私人伙伴为前台、调度多个本地 CLI Agent 在隔离副本中干活的个人工作台）设计一套全新的高审美 UI 视觉稿。

请先阅读仓库里的以下参考材料，理解产品气质与现有问题：
1. 概念原画与高审美排版参考：`docs/reference-assets/2026-12-20-qing-yan/interfaces/`（重点看 `02-chat.jpg`、`03-handoff.jpg`、`04-progress.jpg`、`05-assignment.jpg`、`06-review.jpg`）和 `src/private-theme/` 中的真实插画。
2. 审美诊断与设计方案：`plan_/12.21/UI审美诊断与重构方案.md`。
3. 现有前端入口与功能清单：`src/desk/Desk.jsx`、`src/desk/Companion.jsx`、`src/desk/Sessions.jsx`、`src/desk/Dispatch.jsx`、`src/desk/Sections.jsx`、`src/desk/ConversationWork.jsx`。

### 本轮任务目标（只做设计原型，暂不修改现有业务代码）
请**不要修改** `src/`、`server/`、`desktop/` 下的正式代码。
请在 `plan_/12.21/` 下产出一份**可直接双击打开、可真实点击交互的高保真单文件 HTML 视觉原型**，并生成**高清页面截图**，方便我与审稿助手直接肉眼验收审美质量：

1. **交互式单文件 HTML 原型**：`plan_/12.21/ui-preview.html`
   - 必须完全自包含（单文件内联 CSS + 原生 JS，零构建、零外部 CDN 依赖，避免断网或跨域问题）。
   - 直接通过相对路径 `../../src/private-theme/` 引用仓库内真实插画（`Qing-Yan.png`、`Studio-Day.png`、`Studio-Evening.png`、`House.png`、`House-Night.png`、`Lounge.png`、`Qing-Room.png`、`Yan-Room.png`），同时为图片提供优雅的加载兜底。
   - **必须模拟真实的 macOS 桌面窗口外观**（1380×860 推荐视口体验，自适应全屏，左侧栏顶部留出 38px macOS 红绿灯交通灯安全区与窗口一体化融合，无突兀双顶栏）。
   - **必须支持一键切换三套主题**（可在右上角或演示条快速切换，并支持收起演示条查看纯净界面）：
     - `日间 · 海盐宣纸`（默认：`--bg-canvas: #FAF8F3`, `--bg-rail: #F2EEE6`, `--bg-surface: #FFFFFF`, `--ink-primary: #172325`, `--accent: #1C4E4B`, `--cta-bg: #1C4E4B`）
     - `午后 · 暖阳书页`（`--bg-canvas: #F5EFE3`, `--bg-rail: #ECE4D5`, `--bg-surface: #FDFBF6`）
     - `夜间 · 海湾夜灯`（`--bg-canvas: #0F1B22`, `--bg-rail: #0B141A`, `--bg-surface: #16252F`, `--ink-primary: #EDE9E0`, `--accent: #7CC6BE`, `--cta-bg: #ECC182` + `--cta-ink: #0F1B22`）
   - **必须完整可交互地切换并展示以下 8 个核心视图**（使用逼真、克制的中文示例数据，贴合 Personal OS 真实使用场景）：
     1. **欢迎主入口（Welcome）**：顶部柔和海湾工作室画幅（底部渐变羽化自然融入画布底色，绝非硬边框贴图）+ 衬线问候语 + 居中温润纸质感主输入框；模型/思考强度/项目必须收敛为输入框底部低调的 **Chip Popover**（点击弹出精致浮层，平时画面极度干净）；支持切换晴/砚及对应昼夜插画。
     2. **伙伴私聊与任务回执（Dialog）**：清爽的顶部伙伴细条（不占高屏大图）+ 用户轻胶囊消息 + 伙伴无气泡杂志流正文 + **重构后的任务进度回执卡片**（包含类似 `04-progress.jpg` 的垂直步骤节点时间轴、简洁主次操作按钮，彻底抛弃左侧 2px 粗竖线堆文字）。
     3. **等你处理 / 决策收件箱（Attention）**：按「需要回复 / 等你验收 / 暂时停下」分组的轻盈行卡片，语义化状态微点（呼吸青点 / 赤陶空心双环 / 青苔勾），单一清晰行动按钮，无多余右上角小图。
     4. **任务总览与成果验收（Mission Overview）**：借鉴 `04-progress.jpg` + `06-review.jpg`，宽屏杂志双栏（主区：任务标题 + 节点分工进度 + **日夜/前后双图画廊式对照预览** + 代码风格文件变更列表；侧栏：伙伴 Serif 核心旁白 + 清晰决策操作 + 底部快捷补充）。
     5. **双栏会话工作区（Split Sessions）**：极轻薄 Pane 头 + 1px 隐形可拖拽分割线（hover 出现精致手柄）+ 合并精简后的底部微工具条与独立输入框，支持真实拖拽调宽、专注单栏切换。
     6. **分派新任务（Dispatch）**：目标卡 + 5 种协作模式的可视化分段卡片（不再是简陋原生 `<select>`）+ 折叠式高级验收与引用区 + 底部温和信任栏。
     7. **待办与项目（Todos & Projects，独立可切）**：
        - **消灭三层侧栏套娃**！顶部用干净的水平分段/下划线切换，主内容宽敞有呼吸感；
        - 待办参照 Things 3 轻盈列表 + 温润纸质间隔复习学习卡片（无厚重黑影与生硬 3D 渐变）；
        - 项目页**禁止使用压扁的房子横幅**，用干净的工程档案头 + 项目脉搏 + 有效约定 + 最近工作。
     8. **晴砚居（HomeBase）**：大画幅沉浸式私人空间，顶部极简房间切换胶囊（门前/客厅/工作室/晴的房间/砚的书房），底部半透明浮层呈现一句衬线诗句与「和晴/砚聊聊」。

### 严格的“去 AI 味”视觉纪律（必须逐条遵守）
- **绝对禁止**：`✧ / ✨` 等星星装饰符、紫蓝渐变、发光霓虹边框、无意义重阴影、卡片套卡片、2px 左侧粗彩条当万能容器、满屏暴露的原生 `<select>` 表单、铺满主视野的法律免责声明小字、三层侧栏套娃。
- **排印纪律**：
  - 衬线体（`'Source Han Serif SC', 'Noto Serif SC', 'Songti SC', Georgia, serif`，字重严格限制 `500–600`，禁止 `700`）**仅限用于**欢迎问候语、任务主标题、伙伴核心旁白语录、晴砚居诗句。
  - 所有导航、按钮、功能页标题、表单、列表、对话正文统一用 `-apple-system, BlinkMacSystemFont, 'SF Pro Text', 'PingFang SC', sans-serif`，数字统一 `font-variant-numeric: tabular-nums`。
- **空间与克制**：
  - 全站只使用 4 档圆角（`6px / 10px / 16px / 999px`）与极细半透明边框（`rgba(..., 0.08)`），所有下拉菜单与弹出选择器自定义为精致的 Popover（不用粗糙 CSS 渐变三角）。
  - 彻底消灭 13px 粗体感叹号 `!` 状态圈，全部改用语义化微点与轻胶囊。
  - 侧栏 hover 不允许引起文字跳动或宽度挤压。

### 2. 自动输出高清验收截图（让审稿助手和用户都能直接看到渲染效果）
完成 `plan_/12.21/ui-preview.html` 后，请使用本机可用的无头浏览器（如 Playwright / Chromium / Chrome `--headless --screenshot` 或 Swift WebKit 截图脚本）在 `1440×900`（2x 或高清）分辨率下自动截取关键界面，并保存到 `plan_/12.21/preview-shots/` 目录：
- `01-welcome-light.png`（日间欢迎页 + 干净主输入框）
- `02-welcome-night.png`（夜间欢迎页 · 海湾夜灯 + 暖杏金按钮）
- `03-welcome-popover.png`（展开模型/项目 Popover 的状态）
- `04-dialog-receipt.png`（与晴私聊 + 重构后的任务进展回执卡）
- `05-mission-overview.png`（任务总览 + 双图对照验收 + 砚的旁白）
- `06-split-sessions.png`（双栏会话工作区）
- `07-todos-study.png`（待办 + 纸质学习卡片，无三层套娃）
- `08-projects.png`（项目档案页，无压扁横幅）
- `09-homebase.png`（晴砚居沉浸式空间）

如果本机无现成截图工具，请同时在 `plan_/12.21/ui-preview.html` 顶部提供一个「导出/切换视图说明」，并把截图命令或失败原因如实报告，**不要伪造截图**。

完成后，请简要汇报：
1. `plan_/12.21/ui-preview.html` 的打开方式与已实现的可交互点；
2. `plan_/12.21/preview-shots/` 中生成的截图清单；
3. 本次视觉稿相比现有 `src/desk/desk.css` 在色彩、排版、布局、信息降噪上的核心改变。
