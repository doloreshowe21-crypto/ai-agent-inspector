"""mini-swe-agent 的 LoopRunner adapter。

语义：stateless（resumable=False）。continue_run = 重开 + 把失败证据拼进 task；
复用同一 agent 对象 → cost/n_calls 累计。diff 由 inspector 侧自己 git 计算。

Windows：mini 的提示词是 bash 风格（sed/cat/ls），而它默认用 subprocess(shell=True)=cmd.exe。
本 adapter 在 Windows 上改走 git-bash，使 agent 的 Unix 命令可用。
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import yaml
from minisweagent import package_dir
from minisweagent.agents.default import DefaultAgent
from minisweagent.environments.local import LocalEnvironment
# 用文本解析模型（从 ```mswea_bash_command 块抠命令），而非原生 tool-calling —
# 后者要求模型返回 tool_calls，Qwen 经 dashscope+litellm 不返回 → 空转。
from minisweagent.models.litellm_textbased_model import LitellmTextbasedModel

from . import config as loop_config
from .base import LoopRunResult

# 第一版安全护栏：不显式覆盖时给 loop 兜底的步数/成本上限，避免首跑烧钱。
_DEFAULT_LIMITS = {"step_limit": 40, "cost_limit": 1.0}


def _find_bash() -> str | None:
    found = shutil.which("bash")
    if found:
        return found
    git = shutil.which("git")
    if git:
        for anc in Path(git).resolve().parents:
            for rel in ("usr/bin/bash.exe", "bin/bash.exe"):
                if (anc / rel).exists():
                    return str(anc / rel)
    for p in (r"C:\Program Files\Git\usr\bin\bash.exe", r"C:\Program Files\Git\bin\bash.exe"):
        if Path(p).exists():
            return p
    return None


class _BashLocalEnvironment(LocalEnvironment):
    """在 Windows 上用 git-bash 执行命令，使 agent 的 Unix 命令（sed/cat/ls）可用。"""

    def __init__(self, *, bash_path: str, **kwargs):
        super().__init__(**kwargs)
        self._bash = bash_path

    def execute(self, action: dict, cwd: str = "", *, timeout: int | None = None) -> dict:
        command = action.get("command", "")
        cwd = cwd or self.config.cwd or os.getcwd()
        try:
            proc = subprocess.run(
                [self._bash, "-c", command],
                cwd=cwd,
                env={**os.environ, **self.config.env},
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout or self.config.timeout,
            )
            output = {"output": proc.stdout, "returncode": proc.returncode, "exception_info": ""}
        except Exception as exc:  # 超时等
            raw = getattr(exc, "output", "") or ""
            output = {
                "output": raw,
                "returncode": -1,
                "exception_info": f"An error occurred while executing the command: {exc}",
            }
        self._check_finished(output)  # 复用父类的 Submitted 判定
        return output


def _build_environment(cwd: str, env_vars: dict):
    if os.name == "nt":
        bash = _find_bash()
        if bash:
            return _BashLocalEnvironment(bash_path=bash, cwd=cwd, env=env_vars)
    return LocalEnvironment(cwd=cwd, env=env_vars)


class MiniSweAgentRunner:
    name = "mini-swe-agent"
    resumable = False

    def __init__(self, repo_path: str, model: str | None = None, agent_overrides: dict | None = None,
                 docker_image: str | None = None):
        loop_config.load_env()
        self.repo_path = str(Path(repo_path).resolve())
        self.model_name = model or loop_config.get_model()
        self.docker_image = docker_image
        self.exec_in = None       # docker 模式下 =(container_id, workdir)，供 inspector 在容器内验证
        self._docker_env = None
        self.base_ref = self._git("rev-parse", "HEAD").strip()
        if not self.base_ref:
            raise RuntimeError(f"{self.repo_path} 不是 git 仓库或没有提交，无法确定 diff 基线")
        self._ensure_ignore()  # 本地屏蔽构建产物，避免 git add -A 把 pyc 等噪音带进 diff
        self._agent_overrides = dict(_DEFAULT_LIMITS)
        self._agent_overrides.update(agent_overrides or {})
        self._agent = None
        self._task = ""
        self._last: dict = {}

    def _git(self, *args: str) -> str:
        return subprocess.run(
            ["git", "-C", self.repo_path, *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        ).stdout

    def _ensure_ignore(self) -> None:
        """把常见构建产物写进 .git/info/exclude（本地、不改用户 .gitignore、不提交）。"""
        exclude = Path(self.repo_path) / ".git" / "info" / "exclude"
        patterns = ["__pycache__/", "*.pyc", ".pytest_cache/", "node_modules/", ".mypy_cache/"]
        existing = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
        missing = [p for p in patterns if p not in existing]
        if missing:
            exclude.parent.mkdir(parents=True, exist_ok=True)
            with exclude.open("a", encoding="utf-8") as fh:
                fh.write("\n# inspector: 忽略构建产物\n" + "\n".join(missing) + "\n")

    def _build_agent(self):
        full = yaml.safe_load((package_dir / "config" / "default.yaml").read_text(encoding="utf-8"))
        agent_cfg = full["agent"]
        agent_cfg.update(self._agent_overrides)
        env_vars = dict(full.get("environment", {}).get("env", {}))
        env_vars.setdefault("GIT_PAGER", "cat")  # 防止 agent 跑 git 时分页器卡住
        env_vars.setdefault("PAGER", "cat")
        # 传入 default.yaml 的 model 段（observation/format_error 模板、drop_params）
        model = LitellmTextbasedModel(model_name=self.model_name, **full.get("model", {}))
        env = self._build_docker_env(env_vars) if self.docker_image else _build_environment(self.repo_path, env_vars)
        return DefaultAgent(model, env, **agent_cfg)

    def _build_docker_env(self, env_vars: dict):
        """在容器里跑 agent：把仓库挂到 /workspace，装 pytest，暴露容器供 inspector 验证。"""
        from minisweagent.environments.docker import DockerEnvironment

        workdir = "/workspace"
        env = DockerEnvironment(
            image=self.docker_image,
            cwd=workdir,
            env=env_vars,
            run_args=["--rm", "-v", f"{self.repo_path}:{workdir}"],
        )
        subprocess.run(  # 供 agent 与 inspector 在容器内跑测试
            ["docker", "exec", env.container_id, "pip", "install", "-q", "pytest"],
            capture_output=True, text=True, timeout=180,
        )
        self._docker_env = env
        self.exec_in = (env.container_id, workdir)
        return env

    def close(self) -> None:
        """docker 模式：删掉容器。用直接 docker rm（mini 自带 cleanup 是 bash 语法，Windows cmd 会失败）。"""
        env = self._docker_env
        cid = getattr(env, "container_id", None) if env else None
        if cid:
            subprocess.run(["docker", "rm", "-f", cid], capture_output=True, text=True)
            env.container_id = None  # 防止 mini 的 __del__ 再用坏命令清理

    def start(self, task: str) -> LoopRunResult:
        self._task = task
        self._agent = self._build_agent()
        self._run_agent(self._task)
        return self.get_result()

    def continue_run(self, feedback: str) -> LoopRunResult:
        # stateless：LLM 上下文不跨 run 保留，证据只能塞进 task（磁盘/git 改动会保留）。
        self._task = f"{self._task}\n\n## 上一轮验收失败证据（请据此修复根因，勿删/改测试）\n{feedback}"
        self._run_agent(self._task)
        return self.get_result()

    def _run_agent(self, task: str) -> None:
        try:
            self._last = self._agent.run(task)
        except Exception as exc:  # mini 的 run() 会 re-raise 未处理异常
            self._last = {"exit_status": "error", "error": repr(exc)}

    def get_result(self) -> LoopRunResult:
        # 把改动（含新增文件）纳入可 diff 状态，供 inspector 的 git-diff 检查
        self._git("add", "-A")
        diff = self._git("diff", self.base_ref)
        exit_status = (self._last or {}).get("exit_status")
        if exit_status == "error":
            status = "error"
        elif exit_status in ("LimitsExceeded", "TimeExceeded"):
            status = "stopped"
        else:
            status = "finished"
        return LoopRunResult(
            run_id=self.base_ref[:12],
            status=status,
            repo_path=self.repo_path,
            base_ref=self.base_ref,
            diff=diff,
            cost_usd=getattr(self._agent, "cost", None),
            n_calls=getattr(self._agent, "n_calls", None),
            raw=self._last or {},
        )

    def stop(self) -> None:
        if self._agent is not None:
            self._agent.config.step_limit = self._agent.n_calls
            self._agent.config.cost_limit = self._agent.cost
