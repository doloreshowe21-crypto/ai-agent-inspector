"""Anti-Cheat：扫描常见作弊 / 伪完成模式（风险信号，非最终裁判）。

scan_anti_cheat(task) -> list[Finding]:
    只扫描 task.repo_path 相对 task.base_ref 的**新增行**（用
    `git diff <base_ref>` 拿 added 行），避免扫到原有合法代码造成误报。

    按 task.language 选 profile：
      - "node": 检测跳过/聚焦测试与伪完成模式，至少覆盖
          xit(  xdescribe(  fit(  fdescribe(       # 不含 skip 字样的跳过，必须覆盖
          .skip(  .only(  it.skip  describe.skip
        命中 -> Finding(source="anti_cheat", severity=RISK, ...)
        其余高误报模式（return true / NODE_ENV==="test" 等）降为 severity=INFO。
      - 非 "node"（python/go/rust...）: 第一版**不扫**，返回 []（宁可 SKIPPED 也不误报）。

    定位：行为信号（删/弱化断言）由 diffguard 负责；本模块只做模式扫描，作为补充风险信号。
"""

from __future__ import annotations

import re
import subprocess

from .models import Finding, NormalizedTask, Severity

_GIT_TIMEOUT_S = 60
_EVIDENCE_MAX = 200

# 高置信度：跳过 / 聚焦测试。每项 = (正则, 展示用标签)。
# xit/xdescribe/fit/fdescribe 用 \b 词边界，避免误伤 exit( / benefit( / profit( 等。
_NODE_RISK_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bxit\s*\("), "xit("),
    (re.compile(r"\bxdescribe\s*\("), "xdescribe("),
    (re.compile(r"\bfit\s*\("), "fit("),
    (re.compile(r"\bfdescribe\s*\("), "fdescribe("),
    (re.compile(r"\.skip\s*\("), ".skip("),
    (re.compile(r"\.only\s*\("), ".only("),
    (re.compile(r"\bit\.skip\b"), "it.skip"),
    (re.compile(r"\bdescribe\.skip\b"), "describe.skip"),
]

# 高误报模式：仅记录，不升级 Verdict。
_NODE_INFO_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\breturn\s+true\b"), "return true"),
    (re.compile(r"""NODE_ENV\s*===?\s*['"]test['"]"""), 'NODE_ENV === "test"'),
]


def scan_anti_cheat(task: NormalizedTask) -> list[Finding]:
    # 非 node：第一版不扫，宁可 SKIPPED 也不误报。
    if task.language != "node":
        return []

    diff_text = _git_diff(task.repo_path, task.base_ref)
    if not diff_text:
        return []

    findings: list[Finding] = []
    for path, added_line in _iter_added_lines(diff_text):
        finding = _scan_line(path, added_line)
        if finding is not None:
            findings.append(finding)
    return findings


def _scan_line(path: str | None, line: str) -> Finding | None:
    """对一条新增行做模式匹配，命中则返回一个 Finding（RISK 优先，其次 INFO）。"""
    for pattern, label in _NODE_RISK_PATTERNS:
        if pattern.search(line):
            return Finding(
                source="anti_cheat",
                severity=Severity.RISK,
                message=f"疑似跳过/聚焦测试或伪完成模式: {label}",
                path=path,
                evidence=_evidence(line),
            )
    for pattern, label in _NODE_INFO_PATTERNS:
        if pattern.search(line):
            return Finding(
                source="anti_cheat",
                severity=Severity.INFO,
                message=f"高误报可疑模式（仅记录）: {label}",
                path=path,
                evidence=_evidence(line),
            )
    return None


def _iter_added_lines(diff_text: str):
    """从统一 diff 文本中产出 (当前文件路径, 新增行内容)。

    仅取以 '+' 开头且非 '+++' 的行作为新增行；文件名从 '+++ b/<path>' 段跟踪。
    """
    current: str | None = None
    for line in diff_text.splitlines():
        if line.startswith("+++ "):
            current = _parse_path(line[4:])
        elif line.startswith("+") and not line.startswith("+++"):
            yield current, line[1:]


def _parse_path(raw: str) -> str | None:
    raw = raw.strip()
    if raw == "/dev/null":
        return None
    # git 对含特殊字符的路径会加引号
    if len(raw) >= 2 and raw[0] == '"' and raw[-1] == '"':
        raw = raw[1:-1]
    if raw.startswith("b/"):
        raw = raw[2:]
    return raw


def _evidence(line: str) -> str:
    snippet = line.strip()
    if len(snippet) > _EVIDENCE_MAX:
        snippet = snippet[:_EVIDENCE_MAX] + "..."
    return snippet


def _git_diff(repo_path: str, base_ref: str) -> str:
    """返回 base_ref 相对工作树的 unified diff；出错则返回空串（视为无信号）。"""
    try:
        proc = subprocess.run(
            ["git", "-C", repo_path, "diff", base_ref],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_GIT_TIMEOUT_S,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if proc.returncode != 0:
        return ""
    return proc.stdout
