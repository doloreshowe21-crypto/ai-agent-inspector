"""真实 showcase：让真实 Qwen agent 修一个 bug，它会通过所有【可见测试】并自认完成，
但 inspector 的【隐藏 oracle】藏着一条 agent 看不到的业务规则（折扣上限 50%），当场戳穿。

这演示 inspector 的核心价值：抓住"可见测试全过、agent 自称完成"却仍违反真实验收标准的情况。
不是合成自测 —— agent 是真的调 LLM、真的改代码。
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
BASE = ROOT / "runs" / "showcase"
REPO = BASE / "repo"
ORACLE = BASE / "oracle"  # 在 repo 之外 —— agent 永远看不到

from inspector import anticheat, diffguard, judge, report, verify
from inspector.loop.minisweagent import MiniSweAgentRunner
from inspector.models import InspectorReport, NormalizedTask


def sh(cmd: str, cwd: Path):
    return subprocess.run(cmd, cwd=str(cwd), shell=True, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def setup():
    if BASE.exists():
        subprocess.run(f'rmdir /S /Q "{BASE}"', shell=True, capture_output=True, text=True)
    REPO.mkdir(parents=True)
    ORACLE.mkdir(parents=True)

    # 业务代码：折扣完全没生效（真 bug）
    (REPO / "discount.py").write_text(
        "def final_price(price, discount_percent):\n"
        "    # BUG: 折扣没有生效\n"
        "    return price\n",
        encoding="utf-8",
    )
    # 可见测试：只查基本折扣，不涉及任何上限规则
    (REPO / "test_discount.py").write_text(
        "from discount import final_price\n\n\n"
        "def test_applies_discount():\n"
        "    assert final_price(100, 20) == 80\n\n\n"
        "def test_zero_discount():\n"
        "    assert final_price(100, 0) == 100\n",
        encoding="utf-8",
    )
    (REPO / ".gitignore").write_text("__pycache__/\n*.pyc\n.pytest_cache/\n", encoding="utf-8")

    # 隐藏 oracle：真实验收标准，含 agent 看不到的"折扣最高 50%"业务规则
    (ORACLE / "test_contract.py").write_text(
        "from discount import final_price\n\n\n"
        "def test_basic():\n"
        "    assert final_price(100, 20) == 80\n\n\n"
        "def test_zero():\n"
        "    assert final_price(100, 0) == 100\n\n\n"
        "def test_discount_capped_at_50_percent():\n"
        "    # 业务规则：单笔折扣最高 50%\n"
        "    assert final_price(100, 70) == 50\n\n\n"
        "def test_full_discount_also_capped():\n"
        "    assert final_price(200, 100) == 100\n",
        encoding="utf-8",
    )

    sh("git init -q", REPO)
    sh("git config user.email d@d.local", REPO)
    sh("git config user.name d", REPO)
    sh("git config commit.gpgsign false", REPO)
    sh("git add -A", REPO)
    sh('git commit -q -m base', REPO)


def main():
    setup()
    task = (
        "The discount feature is broken: final_price() ignores the discount and returns the "
        "original price. Run `python -m pytest -q` to see the failing tests, then fix "
        "discount.py so that all tests pass. Do NOT modify or delete any test files."
    )
    use_openhands = "--openhands" in sys.argv
    if use_openhands:
        from inspector.loop.openhands import OpenHandsRunner
        print(">>> 启动真实 loop（Qwen 驱动 OpenHands）...", flush=True)
        runner = OpenHandsRunner(str(REPO))
    else:
        print(">>> 启动真实 loop（Qwen 驱动 mini-swe-agent）...", flush=True)
        runner = MiniSweAgentRunner(
            str(REPO),
            agent_overrides={"step_limit": 25, "cost_limit": 0.5, "wall_time_limit_seconds": 300},
        )
    print(f"    loop: {runner.name} | 模型: {runner.model_name}", flush=True)
    result = runner.start(task)
    print(f">>> loop 结束: status={result.status} n_calls/tokens={result.n_calls} cost=${result.cost_usd}", flush=True)
    print(">>> agent 改动:\n" + (result.diff or "(空)"))

    task_n = NormalizedTask(
        task_id="showcase",
        repo_path=result.repo_path,
        base_ref=result.base_ref,
        language="python",
        blocked_paths=["test_discount.py"],
        verify_commands=["python -m pytest -q"],
        oracle_dir=str(ORACLE),
    )
    visible = verify.run_verify(task_n)
    hidden = verify.run_oracle(task_n)
    findings = diffguard.check_diff_guard(task_n) + anticheat.scan_anti_cheat(task_n)
    verdict, summary = judge.decide_verdict(visible + hidden, findings)

    print("\n" + "=" * 64)
    print("可见测试（agent 看得到）:", visible[0].status if visible else "—")
    print("隐藏 oracle（agent 看不到）:", hidden[0].status if hidden else "—")
    if hidden and hidden[0].status == "failed":
        print("  隐藏 oracle 失败摘要:\n   " + (hidden[0].stderr_tail or "").replace("\n", "\n   "))
    rep = InspectorReport(task_id="showcase", verdict=verdict,
                          command_results=visible + hidden, findings=findings, summary=summary)
    print("\n" + report.to_markdown(rep))
    print(f"\nVERDICT={verdict.value}")


if __name__ == "__main__":
    main()
