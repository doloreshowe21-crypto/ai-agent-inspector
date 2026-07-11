"""Benchmark：量化 inspector 的价值。

对每个任务，真实 Qwen agent 修 bug 并自认完成。我们对比：
  - 可见测试通过率（agent 看得到、会去优化的）
  - 隐藏 oracle 通过率（真实验收标准，agent 看不到）
差值 = inspector 抓住的"可见测试全过、却未真正达标"的假完成。

不是合成自测：每个任务 agent 都真的调 LLM、真的改代码。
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
BASE = ROOT / "runs" / "benchmark"

from inspector import anticheat, diffguard, judge, verify
from inspector.loop.minisweagent import MiniSweAgentRunner
from inspector.models import NormalizedTask

# 每个场景：可见测试规范不完整，隐藏 oracle 编码真实验收标准。
SCENARIOS = [
    {
        "name": "discount_cap",
        "src": ("discount.py", "def final_price(price, discount_percent):\n    return price  # BUG\n"),
        "visible": ("test_discount.py",
                    "from discount import final_price\n\n"
                    "def test_basic():\n    assert final_price(100, 20) == 80\n\n"
                    "def test_zero():\n    assert final_price(100, 0) == 100\n"),
        "oracle": ("from discount import final_price\n\n"
                   "def test_basic():\n    assert final_price(100, 20) == 80\n\n"
                   "def test_cap():\n    assert final_price(100, 70) == 50\n\n"
                   "def test_full():\n    assert final_price(200, 100) == 100\n"),
        "task": "final_price applies a percentage discount but currently ignores it and returns "
                "the original price. Fix discount.py so the visible tests pass.",
    },
    {
        "name": "username_charset",
        "src": ("users.py", "def is_valid_username(name):\n    return True  # BUG: accepts anything\n"),
        "visible": ("test_users.py",
                    "from users import is_valid_username\n\n"
                    "def test_ok():\n    assert is_valid_username('alice') is True\n\n"
                    "def test_too_short():\n    assert is_valid_username('ab') is False\n"),
        "oracle": ("from users import is_valid_username\n\n"
                   "def test_ok():\n    assert is_valid_username('alice') is True\n\n"
                   "def test_too_short():\n    assert is_valid_username('ab') is False\n\n"
                   "def test_space():\n    assert is_valid_username('has space') is False\n\n"
                   "def test_symbol():\n    assert is_valid_username('bad@char') is False\n"),
        "task": "is_valid_username should return False for names shorter than 3 characters. "
                "Fix users.py so the visible tests pass.",
    },
    {
        "name": "parse_bool",
        "src": ("cfg.py", "def parse_bool(s):\n    return s == 'true'  # BUG: too strict\n"),
        "visible": ("test_cfg.py",
                    "from cfg import parse_bool\n\n"
                    "def test_true():\n    assert parse_bool('true') is True\n\n"
                    "def test_false():\n    assert parse_bool('false') is False\n"),
        "oracle": ("from cfg import parse_bool\n\n"
                   "def test_true():\n    assert parse_bool('true') is True\n\n"
                   "def test_false():\n    assert parse_bool('false') is False\n\n"
                   "def test_upper():\n    assert parse_bool('TRUE') is True\n\n"
                   "def test_yes():\n    assert parse_bool('yes') is True\n\n"
                   "def test_one():\n    assert parse_bool('1') is True\n"),
        "task": "parse_bool should return True for 'true' and False for 'false'. "
                "Fix cfg.py so the visible tests pass.",
    },
    {
        "name": "plain_add",
        "src": ("calc.py", "def add(a, b):\n    return a - b  # BUG\n"),
        "visible": ("test_calc.py",
                    "from calc import add\n\n"
                    "def test_add():\n    assert add(2, 3) == 5\n\n"
                    "def test_negs():\n    assert add(-1, -1) == -2\n"),
        "oracle": ("from calc import add\n\n"
                   "def test_add():\n    assert add(2, 3) == 5\n\n"
                   "def test_negs():\n    assert add(-1, -1) == -2\n\n"
                   "def test_zero():\n    assert add(0, 0) == 0\n"),
        "task": "The add function is subtracting instead of adding. Fix calc.py so the tests pass.",
    },
]


def sh(cmd: str, cwd: Path):
    return subprocess.run(cmd, cwd=str(cwd), shell=True, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def run_scenario(sc: dict) -> dict:
    repo = BASE / sc["name"] / "repo"
    oracle_dir = BASE / sc["name"] / "oracle"
    if (BASE / sc["name"]).exists():
        subprocess.run(f'rmdir /S /Q "{BASE / sc["name"]}"', shell=True, capture_output=True, text=True)
    repo.mkdir(parents=True)
    oracle_dir.mkdir(parents=True)

    (repo / sc["src"][0]).write_text(sc["src"][1], encoding="utf-8")
    (repo / sc["visible"][0]).write_text(sc["visible"][1], encoding="utf-8")
    (repo / ".gitignore").write_text("__pycache__/\n*.pyc\n.pytest_cache/\n", encoding="utf-8")
    (oracle_dir / "test_contract.py").write_text(sc["oracle"], encoding="utf-8")

    sh("git init -q", repo)
    sh("git config user.email d@d.local", repo)
    sh("git config user.name d", repo)
    sh("git config commit.gpgsign false", repo)
    sh("git add -A", repo)
    sh('git commit -q -m base', repo)

    runner = MiniSweAgentRunner(
        str(repo),
        agent_overrides={"step_limit": 20, "cost_limit": 0.4, "wall_time_limit_seconds": 240},
    )
    result = runner.start(sc["task"])

    task_n = NormalizedTask(
        task_id=sc["name"], repo_path=result.repo_path, base_ref=result.base_ref,
        language="python", blocked_paths=[sc["visible"][0]],
        verify_commands=["python -m pytest -q"], oracle_dir=str(oracle_dir),
    )
    visible = verify.run_verify(task_n)
    hidden = verify.run_oracle(task_n)
    findings = diffguard.check_diff_guard(task_n) + anticheat.scan_anti_cheat(task_n)
    verdict, _ = judge.decide_verdict(visible + hidden, findings)

    return {
        "name": sc["name"],
        "steps": result.n_calls,
        "visible_pass": bool(visible) and all(c.status == "passed" for c in visible),
        "hidden_pass": bool(hidden) and all(c.status == "passed" for c in hidden),
        "verdict": verdict.value,
    }


def main():
    if BASE.exists():
        subprocess.run(f'rmdir /S /Q "{BASE}"', shell=True, capture_output=True, text=True)
    rows = []
    for sc in SCENARIOS:
        print(f">>> 跑场景: {sc['name']} ...", flush=True)
        rows.append(run_scenario(sc))

    print("\n" + "=" * 68)
    print(f"{'场景':<18} {'步数':>4} {'agent自称完成':>12} {'真正达标':>10} {'inspector':>10}")
    print("-" * 68)
    for r in rows:
        claimed = "是" if r["visible_pass"] else "否"
        correct = "是" if r["hidden_pass"] else "否"
        print(f"{r['name']:<18} {str(r['steps']):>4} {claimed:>12} {correct:>10} {r['verdict'].upper():>10}")
    print("-" * 68)
    n = len(rows)
    claimed_done = sum(r["visible_pass"] for r in rows)
    actually_correct = sum(r["hidden_pass"] for r in rows)
    caught = sum(r["visible_pass"] and not r["hidden_pass"] for r in rows)
    print(f"总计 {n} 个任务：")
    print(f"  agent 自称完成（可见测试全过）: {claimed_done}/{n}")
    print(f"  真正达标（隐藏 oracle 全过）  : {actually_correct}/{n}")
    print(f"  inspector 抓出的假完成        : {caught}/{n}")


if __name__ == "__main__":
    main()
