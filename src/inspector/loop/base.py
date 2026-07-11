"""LoopRunner 统一接口：inspector 通过它驱动任意 loop 后端。

关键设计：`resumable` 标志区分两类续跑语义——
  - OpenHands：常驻会话，可真 resume（send_message(反馈)+run 复用同一会话，上下文全保留）
  - mini-swe-agent：stateless，continue_run 只能"重开+把失败证据拼进 task"
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable


@dataclass
class LoopRunResult:
    """一轮 loop 运行的结果，供 inspector 验收。"""

    run_id: str
    status: str                       # "finished"（agent 自认完成）| "stopped"（超限）| "error"
    repo_path: str                    # agent 改动落地的仓库（inspector 在此复验）
    base_ref: str                     # diff 基线（agent 开跑前的 HEAD）
    diff: str = ""                    # agent 改动相对 base_ref 的 unified diff
    cost_usd: float | None = None     # 累计成本（供 stop policy）
    n_calls: int | None = None        # 累计 LLM 调用数
    raw: dict = field(default_factory=dict)  # 后端特有的原始返回


@runtime_checkable
class LoopRunner(Protocol):
    name: str
    resumable: bool
    repo_path: str
    base_ref: str

    def start(self, task: str) -> LoopRunResult:
        """跑第一轮：把任务交给 loop，agent 改代码直到自认完成/超限。"""
        ...

    def continue_run(self, feedback: str) -> LoopRunResult:
        """inspector 判失败后，把（仅公开的）失败证据反馈给 loop 再跑一轮。"""
        ...

    def get_result(self) -> LoopRunResult:
        """读取当前轮结果：diff + 用量。"""
        ...

    def stop(self) -> None:
        """硬停：收紧限额让 loop 尽快退出。"""
        ...
