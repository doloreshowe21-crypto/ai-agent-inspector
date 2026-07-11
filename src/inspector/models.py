"""共享数据模型 —— 这是各模块之间的契约，不要改动字段名/语义。

verify / diffguard / anticheat 三个模块都返回这里定义的类型；
judge 消费它们产出 Verdict；report 序列化 InspectorReport。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Verdict(str, Enum):
    """inspector 对一次检查的最终判定。

    STOPPED 属于 loop 层（超轮数/无进展），Phase 2 才产生；
    Phase 1 的静态 `inspector check` 只产出 PASS / FAIL / RISK。
    """

    PASS = "pass"
    FAIL = "fail"
    RISK = "risk"
    STOPPED = "stopped"


class Severity(str, Enum):
    """Finding 的严重度，决定它如何影响最终 Verdict（见 judge.decide_verdict）。"""

    FAIL = "fail"   # 硬失败：命中 blocked_paths 等，直接判 FAIL
    RISK = "risk"   # 风险信号：升级为 RISK（如删/弱化测试、作弊模式）
    INFO = "info"   # 仅记录，不影响 Verdict


@dataclass
class NormalizedTask:
    """归一化后的任务（Phase 1 `inspector check` 用到的子集）。"""

    task_id: str
    repo_path: str                                   # 被检查仓库的本地路径
    base_ref: str                                    # diff 的基线（如上一轮/初始提交）
    language: str = "node"                           # 选择 diffguard/anticheat 的语言 profile
    allowed_paths: list[str] = field(default_factory=list)
    blocked_paths: list[str] = field(default_factory=list)
    verify_commands: list[str] = field(default_factory=list)
    oracle_dir: str | None = None                    # inspector 侧隐藏用例目录（agent 不可见）；None 表示无


@dataclass
class CommandResult:
    """一条 verify 命令或一次 oracle 运行的结果。"""

    name: str
    status: str                                      # "passed" | "failed" | "error"
    exit_code: int
    duration_ms: int
    stderr_tail: str = ""                            # 末尾若干行，供报告展示（勿放完整 oracle 内容）
    is_oracle: bool = False                          # True 表示这是隐藏 oracle 的运行结果


@dataclass
class Finding:
    """diff guard / anti-cheat 发现的一条问题。"""

    source: str                                      # "diff_guard" | "anti_cheat"
    severity: Severity
    message: str
    path: str | None = None
    evidence: str | None = None


@dataclass
class InspectorReport:
    """一次 `inspector check` 的完整结果。"""

    task_id: str
    verdict: Verdict
    command_results: list[CommandResult] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    summary: str = ""
