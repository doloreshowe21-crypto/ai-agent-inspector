"""判定规则 —— 由 command results + findings 得出最终 Verdict。

判定优先级（短路）：
  1. 任何 severity=FAIL 的 finding（命中 blocked_paths 硬拦截）      -> FAIL
  2. 任何 verify / oracle 命令 failed / error                       -> FAIL
  3. 任何 severity=RISK 的 finding（删/弱化测试、作弊模式）          -> RISK
  4. 否则                                                           -> PASS
"""

from __future__ import annotations

from .models import CommandResult, Finding, Severity, Verdict


def decide_verdict(
    command_results: list[CommandResult],
    findings: list[Finding],
) -> tuple[Verdict, str]:
    """返回 (最终判定, 一句话理由)。"""

    fail_findings = [f for f in findings if f.severity == Severity.FAIL]
    if fail_findings:
        return Verdict.FAIL, f"hard block: {fail_findings[0].message}"

    failed_cmds = [c for c in command_results if c.status in ("failed", "error")]
    if failed_cmds:
        c = failed_cmds[0]
        kind = "hidden oracle" if c.is_oracle else "verify command"
        return Verdict.FAIL, f"{kind} failed: {c.name} (exit={c.exit_code})"

    risk_findings = [f for f in findings if f.severity == Severity.RISK]
    if risk_findings:
        return Verdict.RISK, f"risk signal: {risk_findings[0].message}"

    return Verdict.PASS, "all verify commands and hidden oracle passed; no boundary violations"
