"""verify 模块单元测试。

不依赖真实 npm / jest：
  - run_verify 用跨平台的 Python 子进程命令测 passed/failed/error。
  - run_oracle 只测可控行为：oracle_dir=None 返回 []，以及
    临时目录 __oracle_tmp__ 建了又删（subprocess.run 用桩函数替换）。
"""

from __future__ import annotations

import os
import subprocess
import sys

from inspector import verify
from inspector.models import NormalizedTask


PY = sys.executable


def _pycmd(code: str) -> str:
    """构造一条跨平台可执行的 python 命令行（shell=True 下运行）。"""
    return f'"{PY}" -c "{code}"'


def _task(repo_path: str, *, verify_commands=None, oracle_dir=None) -> NormalizedTask:
    return NormalizedTask(
        task_id="t1",
        repo_path=repo_path,
        base_ref="HEAD",
        verify_commands=list(verify_commands or []),
        oracle_dir=oracle_dir,
    )


# ---------- run_verify ----------

def test_run_verify_passed(tmp_path):
    task = _task(str(tmp_path), verify_commands=[_pycmd("import sys; sys.exit(0)")])
    results = verify.run_verify(task)

    assert len(results) == 1
    r = results[0]
    assert r.status == "passed"
    assert r.exit_code == 0
    assert r.is_oracle is False
    assert r.duration_ms >= 0


def test_run_verify_failed(tmp_path):
    task = _task(str(tmp_path), verify_commands=[_pycmd("import sys; sys.exit(1)")])
    results = verify.run_verify(task)

    assert len(results) == 1
    r = results[0]
    assert r.status == "failed"
    assert r.exit_code == 1
    assert r.is_oracle is False


def test_run_verify_nonexistent_command(tmp_path):
    # 一个不存在的命令：shell 一般返回非 0（-> failed），某些平台可能抛异常（-> error）。
    task = _task(str(tmp_path), verify_commands=["this_command_should_not_exist_xyz123"])
    results = verify.run_verify(task)

    assert len(results) == 1
    r = results[0]
    assert r.status in ("failed", "error")
    assert r.exit_code != 0


def test_run_verify_multiple_commands_in_order(tmp_path):
    task = _task(
        str(tmp_path),
        verify_commands=[
            _pycmd("import sys; sys.exit(0)"),
            _pycmd("import sys; sys.exit(2)"),
        ],
    )
    results = verify.run_verify(task)

    assert [r.status for r in results] == ["passed", "failed"]
    assert results[1].exit_code == 2


def test_run_verify_stderr_tail_truncated(tmp_path):
    # 打印 100 行 stderr，stderr_tail 只应保留末尾约 20 行。
    code = "import sys\\nfor i in range(100): sys.stderr.write('L%d\\\\n' % i)\\nsys.exit(1)"
    task = _task(str(tmp_path), verify_commands=[f'"{PY}" -c "exec(\\"{code}\\")"'])
    results = verify.run_verify(task)

    r = results[0]
    assert r.status == "failed"
    # 末尾行应在，开头行应被截掉
    tail_lines = r.stderr_tail.splitlines()
    assert len(tail_lines) <= 20
    assert "L99" in r.stderr_tail
    assert "L0\n" not in r.stderr_tail


# ---------- run_oracle ----------

def test_run_oracle_none_returns_empty(tmp_path):
    task = _task(str(tmp_path), oracle_dir=None)
    assert verify.run_oracle(task) == []


def _make_oracle_dir(tmp_path):
    oracle_dir = tmp_path / "oracle"
    oracle_dir.mkdir()
    (oracle_dir / "a.spec.js").write_text("test('secret', () => {});", encoding="utf-8")
    (oracle_dir / "b.spec.js").write_text("test('secret2', () => {});", encoding="utf-8")
    # 非 spec 文件不应被复制
    (oracle_dir / "readme.txt").write_text("ignore me", encoding="utf-8")
    return oracle_dir


def test_run_oracle_copies_then_cleans_up_on_pass(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    oracle_dir = _make_oracle_dir(tmp_path)
    tmp_marker = os.path.join(str(repo), "__oracle_tmp__")

    seen = {}

    def fake_run(cmd, **kwargs):
        # 运行 jest 时，临时目录应已存在并含复制过来的 spec 文件
        seen["existed"] = os.path.isdir(tmp_marker)
        seen["specs"] = sorted(
            f for f in os.listdir(tmp_marker) if f.endswith(".spec.js")
        )
        seen["copied_txt"] = os.path.exists(os.path.join(tmp_marker, "readme.txt"))
        seen["cwd"] = kwargs.get("cwd")
        seen["shell"] = kwargs.get("shell")

        class R:
            returncode = 0
            stdout = ""
            stderr = ""

        return R()

    monkeypatch.setattr(verify.subprocess, "run", fake_run)

    task = _task(str(repo), oracle_dir=str(oracle_dir))
    results = verify.run_oracle(task)

    # 桩函数被调用时确认了临时目录与复制内容
    assert seen["existed"] is True
    assert seen["specs"] == ["a.spec.js", "b.spec.js"]
    assert seen["copied_txt"] is False  # 只复制 *.spec.js
    assert seen["cwd"] == str(repo)
    assert seen["shell"] is True

    # 结果正确
    assert len(results) == 1
    r = results[0]
    assert r.status == "passed"
    assert r.exit_code == 0
    assert r.is_oracle is True

    # 关键：跑完后临时目录必须被删除
    assert not os.path.exists(tmp_marker)


def test_run_oracle_cleans_up_on_fail(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    oracle_dir = _make_oracle_dir(tmp_path)
    tmp_marker = os.path.join(str(repo), "__oracle_tmp__")

    def fake_run(cmd, **kwargs):
        class R:
            returncode = 1
            stdout = ""
            stderr = "Tests: 1 failed\nsome failure summary\n"

        return R()

    monkeypatch.setattr(verify.subprocess, "run", fake_run)

    task = _task(str(repo), oracle_dir=str(oracle_dir))
    results = verify.run_oracle(task)

    r = results[0]
    assert r.status == "failed"
    assert r.exit_code == 1
    assert r.is_oracle is True
    assert "failure summary" in r.stderr_tail
    # 失败也要清理
    assert not os.path.exists(tmp_marker)


def test_run_oracle_cleans_up_when_subprocess_raises(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    oracle_dir = _make_oracle_dir(tmp_path)
    tmp_marker = os.path.join(str(repo), "__oracle_tmp__")

    def fake_run(cmd, **kwargs):
        raise OSError("npx not found")

    monkeypatch.setattr(verify.subprocess, "run", fake_run)

    task = _task(str(repo), oracle_dir=str(oracle_dir))
    results = verify.run_oracle(task)

    r = results[0]
    assert r.status == "error"
    assert r.is_oracle is True
    # 无法启动也要清理
    assert not os.path.exists(tmp_marker)


def test_run_oracle_timeout_is_error(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    oracle_dir = _make_oracle_dir(tmp_path)
    tmp_marker = os.path.join(str(repo), "__oracle_tmp__")

    def fake_run(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=1)

    monkeypatch.setattr(verify.subprocess, "run", fake_run)

    task = _task(str(repo), oracle_dir=str(oracle_dir))
    results = verify.run_oracle(task)

    r = results[0]
    assert r.status == "error"
    assert r.exit_code == -1
    assert not os.path.exists(tmp_marker)
