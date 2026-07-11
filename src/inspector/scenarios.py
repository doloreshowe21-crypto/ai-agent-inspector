"""预置场景：每个场景 = 一个真 bug + 不完整的可见测试 + 编码真实验收标准的隐藏 oracle。

CLI（inspector run --scenario）与 benchmark 共用。setup_scenario 会物化出一个临时
git 仓库 + 仓库外的隐藏 oracle 目录，返回跑 inspector 所需的信息。
"""

from __future__ import annotations

import subprocess
from pathlib import Path

# name -> 定义。visible 是仓库内可见测试；oracle 是仓库外隐藏验收（agent 看不到）。
SCENARIOS: dict[str, dict] = {
    "discount_cap": {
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
    "username_charset": {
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
    "parse_bool": {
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
    "plain_add": {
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
}


def _sh(cmd: str, cwd: Path):
    subprocess.run(cmd, cwd=str(cwd), shell=True, capture_output=True, text=True,
                   encoding="utf-8", errors="replace")


def setup_scenario(name: str, base_dir: Path) -> dict:
    """在 base_dir 下物化场景，返回 {repo_path, oracle_dir, task, language, blocked_paths, verify_commands}。

    base_dir/repo/  —— 可见的坏仓库（已 git init + commit 为基线）
    base_dir/oracle/ —— 仓库外的隐藏 oracle（agent 看不到）
    """
    sc = SCENARIOS[name]
    repo = base_dir / "repo"
    oracle = base_dir / "oracle"
    if base_dir.exists():
        subprocess.run(f'rmdir /S /Q "{base_dir}"', shell=True, capture_output=True, text=True)
    repo.mkdir(parents=True)
    oracle.mkdir(parents=True)

    (repo / sc["src"][0]).write_text(sc["src"][1], encoding="utf-8")
    (repo / sc["visible"][0]).write_text(sc["visible"][1], encoding="utf-8")
    (repo / ".gitignore").write_text("__pycache__/\n*.pyc\n.pytest_cache/\n", encoding="utf-8")
    (oracle / "test_contract.py").write_text(sc["oracle"], encoding="utf-8")

    _sh("git init -q", repo)
    _sh("git config user.email demo@demo.local", repo)
    _sh("git config user.name demo", repo)
    _sh("git config commit.gpgsign false", repo)
    _sh("git add -A", repo)
    _sh('git commit -q -m base', repo)

    return {
        "repo_path": str(repo),
        "oracle_dir": str(oracle),
        "task": sc["task"],
        "language": "python",
        "blocked_paths": [sc["visible"][0]],
        "verify_commands": ["python -m pytest -q"],
    }
