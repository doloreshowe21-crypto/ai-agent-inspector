# Inspector Live —— 实时监控 GUI 设计 (v1)

日期：2026-07-11
状态：设计已与用户确认（React 炫 UI + 两个 loop 都直播 + 全部预置场景），待 spec review → 实现。

## 1. 目标

本地起一个服务，发起一个任务后，在浏览器里**实时直播**：
- 左侧：AI agent（OpenHands 或 mini-swe-agent，Qwen 驱动）一步步干活——思考、执行的命令、改的文件、跑的测试。
- 右侧：agent 一"完成"，**inspector 实时接手独立验收**——可见测试 → 隐藏 oracle → Diff Guard/Anti-Cheat → 大字 **PASS / FAIL / RISK**。

核心卖点（拿星）：把"agent 过了所有可见测试、自称完成，却被隐藏 oracle 当场戳穿"这一刻做成**一眼可见、可录 GIF** 的直播。

这是 3 个子项目里的第 1 个（GUI）。另两个（可扩展 inspector、平台整合）后续单独 spec。

## 2. Hero UX（这一下就是门面）

一屏，暗色主题，三区：
- **顶部 HUD**：loop 名 / 模型 / 实时成本($)+token（OpenHands 有真成本；mini 显示步数）/ 计时。
- **左栏「Agent 直播」**：一条时间线，逐条流入 agent 的 THOUGHT + Action（命令/文件编辑，带语法高亮），及其 Observation（returncode/输出，可折叠）。新事件带淡入动画。
- **右栏「Inspector 验收」**：loop 结束后依次亮起——
  1. 可见测试逐个变绿 ✅（配文案"agent: done!"）
  2. **隐藏 oracle 亮红 ❌**，展开显示违反了哪条规则（如 `final_price(100,70)==50 → got 30`）
  3. Diff Guard / Anti-Cheat 发现（若有）
  4. 中央大字 **VERDICT** 翻牌动画：PASS(绿)/FAIL(红)/RISK(黄) + 一句理由。

"可见全绿 → 隐藏爆红 → FAIL 翻牌"这个节奏就是要录进 README 顶部的 GIF。

## 3. 架构

```
浏览器 (React SPA)  ◀── WebSocket ──▶  FastAPI 后端  ──▶  Loop（OpenHands / mini）
                                            │
                                            └──▶  Inspector（verify/oracle/diffguard/anticheat/judge）
```

后端在后台线程跑 loop+inspector，通过统一事件模型把过程实时推给前端。前端只负责渲染事件流。

## 4. 组件（职责单一，可独立测）

### 4.1 后端 `src/inspector/web/server.py`（FastAPI）
- `POST /api/run` —— body: `{scenario?: str, task?: str, repo?: str, loop: "openhands"|"mini"}`。创建 run_id，起后台线程执行，立即返回 run_id。
- `WS /ws/{run_id}` —— 客户端连上后，把该 run 的事件队列实时推过来（含已产生的历史事件，便于中途连上）。
- `GET /api/scenarios` —— 返回预置场景列表。
- 静态资源：serve 前端 build 产物（`src/inspector/web/frontend/dist/`）。
- 启动入口 `python -m inspector.web`（uvicorn，自动开浏览器）。

### 4.2 事件桥 / orchestrator `src/inspector/web/orchestrator.py`
- 输入：一个 run 规格（loop 类型、task、repo）。
- 建 loop runner（现有 `OpenHandsRunner` / `MiniSweAgentRunner`），**加 `on_event` 回调**把 loop 过程转成统一事件推进队列。
- loop 结束后，按序跑 inspector（verify → oracle → diffguard/anticheat → judge），每步推一个事件。
- 每个 run 一个线程安全队列（`queue.Queue`），WS 端 drain。

### 4.3 统一事件模型 `src/inspector/web/events.py`
一个 `Event = {type, ts, run_id, payload}`，type 约 9 种：
- `loop.action`（thought + 命令/文件编辑）、`loop.observation`（结果）、`loop.cost`（cost/token）、`loop.status`（running/finished/error）
- `inspect.start`、`inspect.verify`（一条命令结果）、`inspect.oracle`（隐藏用例结果）、`inspect.finding`（diff guard/anti-cheat）、`inspect.verdict`（最终 PASS/FAIL/RISK + summary）

### 4.4 两个 loop 的直播接入
- **OpenHands**：原生事件流。给 `OpenHandsRunner` 加可选 `on_event`，在 `Conversation(callbacks=[...])` 里挂回调，把 OpenHands 的 `ActionEvent/ObservationEvent/MessageEvent/状态/成本` 映射成统一事件。
- **mini-swe-agent**：同步阻塞、无原生事件。在后台线程跑 `agent.run()`，另用一个轮询把新增的 `agent.messages`（assistant→`loop.action`，user/observation→`loop.observation`）转成事件。成本 $0（dashscope 限制）时展示步数。
- 两条线喂同一套事件模型，前端无差别渲染。

### 4.5 前端 `src/inspector/web/frontend/`（React + Vite + Tailwind，炫）
- 单页：HUD + Agent 直播栏 + Inspector 验收栏。
- WebSocket 客户端，按事件类型 reducer 更新状态并渲染。
- 动画：事件淡入、测试变绿、oracle 爆红、verdict 翻牌（Tailwind + 少量 CSS/framer-motion 可选）。
- 首屏一排「预置场景」按钮 + 一个「自定义任务」输入；选 loop（OpenHands/mini）。
- **构建产物 commit 进 `dist/`**（或提供 `npm run build`），使最终用户 `pip install` + `python -m inspector.web` 即可跑，无需 npm。

## 5. 预置场景
复用 benchmark 的 4 个（`discount_cap` / `username_charset` / `parse_bool` / `plain_add`），做成一键 demo；plain_add 用来展示 PASS（不是每个都 FAIL，诚实）。场景定义抽到 `src/inspector/web/scenarios.py`（后端生成临时 git repo + 隐藏 oracle，跑完清理）。

## 6. 技术栈
- 后端：FastAPI + uvicorn（已装 fastapi，随 openhands 进来）。
- 前端：React + Vite + Tailwind（`src/inspector/web/frontend/`，Node 构建）。
- 通信：WebSocket。
- 复用：现有 `inspector.loop.*`、`inspector.verify/diffguard/anticheat/judge/report`、`inspector.models`。

## 7. 错误处理
- loop 出错 → `loop.status:error` 事件，前端显示错误态，仍进入 inspector（可能判 FAIL/无 diff）。
- WS 断线 → 前端自动重连；重连后从队列历史补齐。
- inspector 某步异常 → 作为 `inspect.finding`(error) 推出，不中断整条。
- 每个 run 隔离在自己线程/队列，单 run 出错不影响服务。
- key 只从 `.env` 读，绝不出现在事件/日志里（脱敏）。

## 8. 测试
- `events.py` / OpenHands 事件→统一事件的映射：单测（喂假事件，断言输出事件）。
- orchestrator：用假 runner + 假 inspector 结果，断言事件序列正确（含 verdict）。
- 复用 inspector 现有 28 单测。
- 端到端：一个脚本化真实 run（mini，便宜），断言最终收到 `inspect.verdict` 且值正确；live UI 手动/录屏验证。
- 前端：核心 reducer（事件→状态）单测；视觉靠手动。

## 9. 范围（YAGNI）
- **做**：单 run 实时直播；OpenHands + mini 都支持；4 个预置场景 + 自定义任务；PASS/FAIL/RISK 全展示。
- **不做**（留给后续子项目）：多 run 历史库/管理、登录/多用户、持久化 DB、反馈闭环多轮的 UI（v1 展示单轮）、GitHub 集成。localhost only。

## 10. 文件布局
```
src/inspector/web/
  __init__.py          # python -m inspector.web 入口（起 uvicorn + 开浏览器）
  server.py            # FastAPI 路由 + 静态 serve
  orchestrator.py      # 跑 loop+inspector，产事件
  events.py            # 事件模型 + OpenHands/mini 事件映射
  scenarios.py         # 预置场景（建临时 repo + oracle）
  frontend/            # React+Vite+Tailwind 源码
    dist/              # 构建产物（commit，供后端 serve）
```

## 11. 运行体验
- 开发：`cd frontend && npm run dev`（Vite）+ 后端 `python -m inspector.web`（Vite 代理到后端）。
- 用户：`npm run build` 一次（或用 commit 的 dist）→ `python -m inspector.web` → 自动开 `localhost:8000`。
