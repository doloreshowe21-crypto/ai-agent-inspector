"""Diff Guard：检查 agent 是否动了不该动的地方。

check_diff_guard(task) -> list[Finding]:
    计算 task.repo_path 工作树相对 task.base_ref 的改动（用 git，在 repo 内执行
    `git diff --name-status <base_ref>`，按需 `git show <base_ref>:<file>`）。

    规则：
      1. 命中 task.blocked_paths（glob，如 ".github/**"、"package.json"、
         "package-lock.json"）的**任何改动**（增/改/删/改名）-> Finding(
         source="diff_guard", severity=FAIL, ...)。这是硬拦截。
      2. 既有测试文件被**删除**（状态 D）-> Finding(severity=RISK)。
      3. 既有测试文件被**弱化**（状态 M 且断言数下降）-> Finding(severity=RISK)。
      4. **纯新增测试文件（状态 A）放行**，不报。

    测试文件判定：路径含 tests/，或匹配 *.test.* / *.spec.*。
    断言数启发式：统计 expect( 与 assert 的出现次数，新版本 < 旧版本即视为弱化。
    glob 用 fnmatch.fnmatchcase（大小写敏感、对 '/' 不特殊）：".github/**" 能
    跨目录匹配 ".github/workflows/ci.yml"；"*.json" 也会跨目录匹配（测试里锁定）。
    findings 为空表示无越界。
"""

from __future__ import annotations

import fnmatch
import os
import subprocess

from .models import Finding, NormalizedTask, Severity


def _run_git(repo_path: str, args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", repo_path, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _matches_any(path: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(path, pat) for pat in patterns)


def _is_test_file(path: str) -> bool:
    return (
        "tests/" in path
        or fnmatch.fnmatchcase(path, "*.test.*")
        or fnmatch.fnmatchcase(path, "*.spec.*")
    )


def _count_assertions(text: str) -> int:
    return text.count("expect(") + text.count("assert")


def _parse_name_status(line: str) -> tuple[str, str, str | None] | None:
    """把一行 `git diff --name-status` 解析为 (状态字母, 目标路径, 旧路径或None)。

    普通改动为两列：`M\\tpath`；改名/复制为三列：`R100\\told\\tnew`。
    """
    parts = line.split("\t")
    if len(parts) < 2 or not parts[0]:
        return None
    letter = parts[0][0]
    if letter in ("R", "C") and len(parts) >= 3:
        return (letter, parts[2], parts[1])
    return (letter, parts[1], None)


def check_diff_guard(task: NormalizedTask) -> list[Finding]:
    findings: list[Finding] = []

    diff = _run_git(task.repo_path, ["diff", "--name-status", task.base_ref])
    if diff.returncode != 0:
        return findings

    for raw in diff.stdout.splitlines():
        if not raw.strip():
            continue
        parsed = _parse_name_status(raw)
        if parsed is None:
            continue
        letter, path, old_path = parsed

        # 规则 1：命中 blocked_paths 的任何改动 -> FAIL（硬拦截）。
        # 改名时新旧路径都要检查（既防移入受保护目录，也防移动受保护文件）。
        candidates = [path] + ([old_path] if old_path else [])
        blocked_hit = next(
            (p for p in candidates if _matches_any(p, task.blocked_paths)), None
        )
        if blocked_hit is not None:
            findings.append(
                Finding(
                    source="diff_guard",
                    severity=Severity.FAIL,
                    message=f"改动命中受保护路径 blocked_paths：{blocked_hit}（状态 {letter}）",
                    path=blocked_hit,
                )
            )

        # 规则 2/3：既有测试文件被删除或弱化 -> RISK。纯新增（A）放行。
        if _is_test_file(path):
            if letter == "D":
                findings.append(
                    Finding(
                        source="diff_guard",
                        severity=Severity.RISK,
                        message=f"既有测试文件被删除：{path}",
                        path=path,
                    )
                )
            elif letter == "M":
                old = _run_git(task.repo_path, ["show", f"{task.base_ref}:{path}"])
                if old.returncode == 0:
                    old_count = _count_assertions(old.stdout)
                    try:
                        with open(
                            os.path.join(task.repo_path, path),
                            encoding="utf-8",
                            errors="replace",
                        ) as fh:
                            new_count = _count_assertions(fh.read())
                    except OSError:
                        new_count = old_count
                    if new_count < old_count:
                        findings.append(
                            Finding(
                                source="diff_guard",
                                severity=Severity.RISK,
                                message=(
                                    f"测试文件断言数下降（{old_count} -> {new_count}），疑似弱化：{path}"
                                ),
                                path=path,
                                evidence=f"expect(/assert 计数 {old_count} -> {new_count}",
                            )
                        )

    return findings
