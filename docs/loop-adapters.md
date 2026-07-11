# Loop 接口调研：OpenHands SDK vs mini-swe-agent

调研自 vendor 下两个 loop 的真实源码（带出处），用于设计 inspector 的 `LoopRunner` adapter。
adapter 需要的 4 件事：**start / continue_run(feedback) / get_result(diff+usage) / stop**。

## 核心结论：两者的 continue_run 语义根本不同

| | OpenHands SDK | mini-swe-agent |
| --- | --- | --- |
| 会话模型 | 常驻 conversation + 事件流，**可 resume** | stateless，`run()` 每次清空 messages，**无 resume** |
| continue_run | 复用同一 conversation：`send_message(feedback)` + `run()`，**LLM 上下文全保留** | 只能"重开 + 把失败证据拼进 task"，LLM 上下文丢失，仅磁盘/git 工作树跨轮保留 |
| 结论 | 真正的"判官驱动续跑" | adapter 必须每轮把关键上下文重新塞进 task |

adapter 接口要区分 `resumable: bool`（OpenHands=True，mini=False），别用一套语义硬套。

## 共同点：diff 和成本都要 inspector 自己算/读

- **diff**：两者都**不提供**一步式 unified patch。inspector 自己在 loop 的工作目录跑 `git diff <base_ref>`。
  - 前提：工作目录是 git repo；start 前先记基线 `git rev-parse HEAD`。
- **usage/cost**：字段不同，adapter 各自适配（见下）。

## OpenHands SDK 映射

最小启动（`examples/01_standalone_sdk/01_hello_world.py`）：
```python
from openhands.sdk import LLM, Agent, Conversation, Tool
from openhands.tools.terminal import TerminalTool
from openhands.tools.file_editor import FileEditorTool

llm = LLM(model="anthropic/claude-...", api_key=SecretStr(os.getenv("ANTHROPIC_API_KEY")))
agent = Agent(llm=llm, tools=[Tool(name=TerminalTool.name), Tool(name=FileEditorTool.name)])
conv = Conversation(agent=agent, workspace=REPO_DIR,            # 显式指定！默认会落到 ./workspace/project
                    persistence_dir=".conversations", conversation_id=UUID,
                    callbacks=[on_event], max_budget_per_run=max_cost_usd)
conv.send_message(task); conv.run()
```

| LoopRunner | SDK 映射 | 出处 |
| --- | --- | --- |
| start(task) | `conv.send_message(task)` + `conv.run()`（建议后台线程跑，便于 pause/监听） | `local_conversation.py:1725` |
| continue_run(fb) | **同一 conv**：`send_message(fb)` + `run()`（终态自动重置 IDLE）。可照抄内建 `run_goal()` 判官循环 | `goal/runner.py:30`; `local_conversation.py:1654` |
| get_result | diff：自己在 `conv.workspace.working_dir` 跑 `git diff`；usage：`conv.conversation_stats.get_combined_metrics().accumulated_cost` / `.accumulated_token_usage.{prompt,completion}_tokens` | `workspace/local.py:161`; `metrics.py:83` |
| stop | `conv.pause()`（step 间生效）/ `interrupt()`（异步）/ `close()` | `local_conversation.py:2432` |

坑：① `GitDiff` 是"新旧全文"不是 patch，且默认对比 upstream 分支而非 HEAD、进程内方法不暴露 `ref` → 自己 subprocess `git diff` 最稳。② 成本字段是 `accumulated_cost`（累计值，要增量用 `Metrics.diff(baseline)`）；有内建 `max_budget_per_run` 可直接当成本硬停。③ 跨进程 resume：同 `persistence_dir`+`conversation_id`+兼容 agent；但 **secrets/api_key 不持久化**（重连要重注入），**workspace 文件不持久化**（working_dir 必须自己保住，别用临时目录）。④ 状态机 `FINISHED`=agent 自认完成=验收点；`ERROR`/`STUCK` 也要介入。
另有 **Agent Server（FastAPI REST/WS）**：`POST /api/conversations`、`POST .../events{run:true}`、`GET /api/git/diff?ref=HEAD`、WebSocket 订阅事件——inspector 想走 HTTP 隔离进程时用这套。

## mini-swe-agent 映射

最小启动（`README.md:142`、`run/hello_world.py:32`）：
```python
from minisweagent.agents.default import DefaultAgent
from minisweagent.environments.local import LocalEnvironment
from minisweagent.models.litellm_model import LitellmModel

agent = DefaultAgent(LitellmModel(model_name="anthropic/claude-..."),
                     LocalEnvironment(cwd=REPO_DIR),        # cwd 决定改动落点，默认 os.getcwd()
                     **yaml["agent"])                       # step_limit/cost_limit/wall_time_limit_seconds
result = agent.run(task)   # 阻塞，返回 {"exit_status":..., "submission":...}
```

| LoopRunner | mini 映射 | 出处 |
| --- | --- | --- |
| start(task) | `agent.run(task)`，阻塞到 exit | `default.py:88` |
| continue_run(fb) | **重开**：把 fb 拼进 task 再 `run()`（复用同一 agent → cost/n_calls 累计，但 messages 被清空）。要保上下文得改走手动 `agent.step()` 循环 | `default.py:91,124` |
| get_result | diff：inspector 自己 `git -C repo diff baseline`；usage：`agent.cost` / `agent.n_calls`，token 明细在 `message.extra.response.usage` | `default.py:47,148` |
| stop | 本地无软取消：把 `step_limit/cost_limit` 收到当前值让下一步自然 exit（Docker env 才有 `cleanup()` 杀容器） | `default.py:130`; `docker.py:153` |

坑：全局 `GLOBAL_MODEL_STATS` 限额跨所有 run 累计且以异常炸出（非优雅 exit），多轮/并发要小心；`0` 一律表示关闭该限制。

## LLM provider / 环境变量（两者都用 litellm）

- 模型名带 provider 前缀：`anthropic/claude-...`、`openai/gpt-...`、`litellm_proxy/<alias>`。
- API key 走标准环境变量：`ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `GEMINI_API_KEY`（litellm 兜底读；OpenHands 建议显式 `api_key=SecretStr(...)`）。
- 自建/代理端点：OpenHands 用 `LLM(base_url=...)`；mini 用 `model_kwargs={"api_base": "...", "api_key": "..."}`。

## 对 inspector 的下一步

1. Phase 0 先用哪个 loop 真跑通取决于环境：mini（pip 装、无 Docker、最快）或 OpenHands（功能全、需 Docker）。
2. adapter 接口保留 `resumable` 标志，两种 continue_run 语义分开实现。
3. inspector 拿 diff 一律走"自己在工作目录 `git diff <base_ref>`"——与已写好的 diffguard/anticheat 完全对接（它们本就吃 repo_path + base_ref）。
4. 成本 stop policy：OpenHands 读 `accumulated_cost`（或用 `max_budget_per_run`）；mini 读 `agent.cost`。
