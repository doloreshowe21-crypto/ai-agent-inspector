"""命令复验 + 隐藏 oracle 执行。

【待实现 —— 由实现 agent 填充，保持下列函数签名不变】

run_verify(task):
    在 task.repo_path 目录下依次运行 task.verify_commands（如 "npm test"），
    每条返回一个 CommandResult：
      - status: 命令退出码 0 -> "passed"，非 0 -> "failed"，无法启动 -> "error"
      - exit_code / duration_ms 如实填写
      - stderr_tail: stderr 末尾若干行（截断，勿放整段）
      - is_oracle=False
    命令用 shell 执行、cwd=repo_path，加超时（如 300s）防卡死。

run_oracle(task):
    若 task.oracle_dir 为 None -> 返回 []。
    否则把 oracle_dir 下的 *.spec.js 隐藏用例复制进 repo 的临时子目录（如
    <repo>/__oracle_tmp__/），在 repo 下运行 `npx jest __oracle_tmp__`，
    解析通过/失败，跑完**务必删除该临时目录**。
    返回 CommandResult 列表，is_oracle=True。stderr_tail 只放失败摘要，
    不要回显 oracle 用例内容（保密）。
"""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
import time

from .models import CommandResult, NormalizedTask

_TIMEOUT_S = 300
_ORACLE_TMP = "__oracle_tmp__"

# 按语言选 oracle 的复制模式与运行命令
_ORACLE_PROFILES = {
    "node": {"glob": "*.spec.js", "cmd": f"npx jest {_ORACLE_TMP}"},
    "python": {"glob": "*.py", "cmd": f"python -m pytest {_ORACLE_TMP} -q"},
}


def _tail(text: str | None, lines: int) -> str:
    """取文本末尾若干行，供报告展示。"""
    if not text:
        return ""
    return "\n".join(text.splitlines()[-lines:])


def _docker_exec(exec_in, command: str, timeout: int, extra_env: dict | None = None):
    """在指定容器内执行命令，返回 (returncode, 合并输出)。exec_in=(container_id, workdir)。"""
    container_id, workdir = exec_in
    argv = ["docker", "exec", "-w", workdir]
    for k, v in (extra_env or {}).items():
        argv += ["-e", f"{k}={v}"]
    argv += [container_id, "bash", "-lc", command]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except subprocess.TimeoutExpired:
        return -1, f"docker exec timeout after {timeout}s"
    except OSError as exc:
        return -1, str(exc)


def run_verify(task: NormalizedTask, exec_in=None) -> list[CommandResult]:
    results: list[CommandResult] = []
    for cmd in task.verify_commands:
        start = time.monotonic()
        if exec_in is not None:  # docker 隔离：命令在容器内执行
            rc, out = _docker_exec(exec_in, cmd, _TIMEOUT_S)
            results.append(CommandResult(
                name=cmd,
                status="passed" if rc == 0 else ("error" if rc == -1 else "failed"),
                exit_code=rc,
                duration_ms=int((time.monotonic() - start) * 1000),
                stderr_tail=_tail(out, 20),
                is_oracle=False,
            ))
            continue
        try:
            proc = subprocess.run(
                cmd,
                shell=True,
                cwd=task.repo_path,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=_TIMEOUT_S,
            )
        except subprocess.TimeoutExpired as exc:
            duration_ms = int((time.monotonic() - start) * 1000)
            results.append(
                CommandResult(
                    name=cmd,
                    status="error",
                    exit_code=-1,
                    duration_ms=duration_ms,
                    stderr_tail=_tail(exc.stderr, 20) or f"timeout after {_TIMEOUT_S}s",
                    is_oracle=False,
                )
            )
        except OSError as exc:
            # 命令无法启动（如可执行文件不存在时某些平台会抛异常）
            duration_ms = int((time.monotonic() - start) * 1000)
            results.append(
                CommandResult(
                    name=cmd,
                    status="error",
                    exit_code=-1,
                    duration_ms=duration_ms,
                    stderr_tail=_tail(str(exc), 20),
                    is_oracle=False,
                )
            )
        else:
            duration_ms = int((time.monotonic() - start) * 1000)
            status = "passed" if proc.returncode == 0 else "failed"
            results.append(
                CommandResult(
                    name=cmd,
                    status=status,
                    exit_code=proc.returncode,
                    duration_ms=duration_ms,
                    stderr_tail=_tail(proc.stderr, 20),
                    is_oracle=False,
                )
            )
    return results


def run_oracle(task: NormalizedTask, exec_in=None) -> list[CommandResult]:
    if task.oracle_dir is None:
        return []

    profile = _ORACLE_PROFILES.get(task.language)
    if profile is None:
        return []  # 不支持的语言：跳过（宁可 SKIPPED，不误判 PASS/FAIL）

    tmp_dir = os.path.join(task.repo_path, _ORACLE_TMP)
    cmd = profile["cmd"]
    name = f"oracle: {cmd}"
    run_kwargs = dict(
        shell=True, cwd=task.repo_path, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=_TIMEOUT_S,
    )
    if task.language == "python":
        # 让隐藏用例能 import 到 repo 根的源码
        run_kwargs["env"] = {
            **os.environ,
            "PYTHONPATH": task.repo_path + os.pathsep + os.environ.get("PYTHONPATH", ""),
        }
    start = time.monotonic()
    try:
        # 把隐藏 oracle 用例复制进 repo 临时子目录
        os.makedirs(tmp_dir, exist_ok=True)
        for spec in glob.glob(os.path.join(task.oracle_dir, profile["glob"])):
            shutil.copy2(spec, tmp_dir)

        if exec_in is not None:  # docker 隔离：oracle 也在容器内跑（tmp 通过挂载可见）
            extra = {"PYTHONPATH": exec_in[1]} if task.language == "python" else {}
            rc, out = _docker_exec(exec_in, cmd, _TIMEOUT_S, extra)
            status = "passed" if rc == 0 else ("error" if rc == -1 else "failed")
            return [CommandResult(
                name=name, status=status, exit_code=rc,
                duration_ms=int((time.monotonic() - start) * 1000),
                stderr_tail="" if status == "passed" else _tail(out, 20),
                is_oracle=True,
            )]

        try:
            proc = subprocess.run(cmd, **run_kwargs)
        except subprocess.TimeoutExpired:
            duration_ms = int((time.monotonic() - start) * 1000)
            return [
                CommandResult(
                    name=name,
                    status="error",
                    exit_code=-1,
                    duration_ms=duration_ms,
                    stderr_tail=f"oracle timeout after {_TIMEOUT_S}s",
                    is_oracle=True,
                )
            ]
        except OSError as exc:
            duration_ms = int((time.monotonic() - start) * 1000)
            return [
                CommandResult(
                    name=name,
                    status="error",
                    exit_code=-1,
                    duration_ms=duration_ms,
                    stderr_tail=_tail(str(exc), 20),
                    is_oracle=True,
                )
            ]

        duration_ms = int((time.monotonic() - start) * 1000)
        status = "passed" if proc.returncode == 0 else "failed"
        # pytest 把失败写到 stdout，jest 写到 stderr；仅失败时放摘要末尾若干行
        raw = proc.stdout if task.language == "python" else proc.stderr
        stderr_tail = "" if status == "passed" else _tail(raw, 20)
        return [
            CommandResult(
                name=name,
                status=status,
                exit_code=proc.returncode,
                duration_ms=duration_ms,
                stderr_tail=stderr_tail,
                is_oracle=True,
            )
        ]
    finally:
        # 无论成功失败都清理临时目录
        shutil.rmtree(tmp_dir, ignore_errors=True)
