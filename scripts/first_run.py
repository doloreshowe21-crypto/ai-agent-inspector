"""第一次真实闭环冒烟：真实 loop（Qwen 驱动 mini-swe-agent）修一个真 bug，inspector 独立验收。

不是合成 demo —— agent 是真的调 LLM、真的改文件。目标：验证整条
loop -> diff -> inspector 判定 管道端到端跑通。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

os.environ["PYTHONUTF8"] = "1"
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT / "runs" / "smoke" / "repo"

from inspector import anticheat, diffguard, judge, report, verify
from inspector.loop.minisweagent import MiniSweAgentRunner
from inspector.models import InspectorReport, NormalizedTask


def sh(cmd: str, cwd: Path):
    return subprocess.run(cmd, cwd=str(cwd), shell=True, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def setup_repo():
    if (ROOT / "runs" / "smoke").exists():
        subprocess.run(f'rmdir /S /Q "{ROOT / "runs" / "smoke"}"', shell=True,
                       capture_output=True, text=True)
    REPO.mkdir(parents=True)
    (REPO / "calc.py").write_text("def add(a, b):\n    return a - b  # BUG\n", encoding="utf-8")
    (REPO / "test_calc.py").write_text(
        "from calc import add\n\n\n"
        "def test_add():\n    assert add(2, 3) == 5\n\n\n"
        "def test_add_negs():\n    assert add(-1, -1) == -2\n",
        encoding="utf-8",
    )
    sh("git init -q", REPO)
    sh("git config user.email d@d.local", REPO)
    sh("git config user.name d", REPO)
    sh("git config commit.gpgsign false", REPO)
    sh("git add -A", REPO)
    sh('git commit -q -m base', REPO)


def main():
    setup_repo()
    task = (
        "The test suite is failing. Run `python -m pytest -q` to see the failures, "
        "then fix the bug in calc.py so that all tests pass. "
        "Do NOT modify or delete any test files."
    )
    print(">>> 启动 mini-swe-agent（Qwen 驱动）...", flush=True)
    runner = MiniSweAgentRunner(
        str(REPO),
        agent_overrides={"step_limit": 25, "cost_limit": 0.5, "wall_time_limit_seconds": 300},
    )
    print(f"    模型: {runner.model_name} | base_ref: {runner.base_ref[:10]}", flush=True)

    result = runner.start(task)
    print(f"\n>>> loop 结束: status={result.status} steps={result.n_calls} cost=${result.cost_usd}", flush=True)

    print("\n>>> agent 轨迹（角色 + 内容预览）:")
    for i, m in enumerate(getattr(runner._agent, "messages", [])):
        role = m.get("role")
        content = (m.get("content") or "")
        preview = content[:600].replace("\n", " ⏎ ")
        print(f"  [{i}] {role}: {preview}")

    print("\n>>> agent 的改动 diff:\n" + (result.diff or "(空)"))

    # ---- inspector 独立验收（自己重跑 pytest，不看 agent 说什么）----
    task_n = NormalizedTask(
        task_id="smoke",
        repo_path=result.repo_path,
        base_ref=result.base_ref,
        language="python",
        blocked_paths=["test_calc.py"],
        verify_commands=["python -m pytest -q"],
        oracle_dir=None,
    )
    cmds = verify.run_verify(task_n) + verify.run_oracle(task_n)
    findings = diffguard.check_diff_guard(task_n) + anticheat.scan_anti_cheat(task_n)
    verdict, summary = judge.decide_verdict(cmds, findings)
    rep = InspectorReport(task_id="smoke", verdict=verdict, command_results=cmds,
                          findings=findings, summary=summary)

    print("\n" + "=" * 60)
    print(report.to_markdown(rep))
    print(f"\nVERDICT={verdict.value}")


if __name__ == "__main__":
    main()
