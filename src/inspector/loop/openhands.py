"""OpenHands SDK 的 LoopRunner adapter（本地模式，不需 Docker；Docker 为可选隔离）。

语义：resumable=True —— continue_run 复用同一 conversation，LLM 上下文全保留（真 resume）。
相比 mini 的优点（已实测）：Qwen 原生 tool-calling 可用、成本可计量、FileEditor 在 Windows 原生工作。
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from pydantic import SecretStr

from . import config as loop_config
from .base import LoopRunResult


class OpenHandsRunner:
    name = "openhands"
    resumable = True

    def __init__(self, repo_path: str, model: str | None = None):
        loop_config.load_env()
        self.repo_path = str(Path(repo_path).resolve())
        self.model_name = model or loop_config.get_model()
        self.base_ref = self._git("rev-parse", "HEAD").strip()
        if not self.base_ref:
            raise RuntimeError(f"{self.repo_path} 不是 git 仓库或没有提交，无法确定 diff 基线")
        self._ensure_ignore()
        self._conv = None

    def _git(self, *args: str) -> str:
        return subprocess.run(
            ["git", "-C", self.repo_path, *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        ).stdout

    def _ensure_ignore(self) -> None:
        exclude = Path(self.repo_path) / ".git" / "info" / "exclude"
        patterns = ["__pycache__/", "*.pyc", ".pytest_cache/", "node_modules/", ".mypy_cache/"]
        existing = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
        missing = [p for p in patterns if p not in existing]
        if missing:
            exclude.parent.mkdir(parents=True, exist_ok=True)
            with exclude.open("a", encoding="utf-8") as fh:
                fh.write("\n# inspector: 忽略构建产物\n" + "\n".join(missing) + "\n")

    def _build_conversation(self):
        from openhands.sdk import LLM, Agent, Conversation, Tool
        from openhands.tools.file_editor import FileEditorTool
        from openhands.tools.terminal import TerminalTool

        api_key = os.getenv("DASHSCOPE_API_KEY")
        llm = LLM(model=self.model_name, api_key=SecretStr(api_key) if api_key else None)
        agent = Agent(llm=llm, tools=[Tool(name=TerminalTool.name), Tool(name=FileEditorTool.name)])
        return Conversation(agent=agent, workspace=self.repo_path)

    def start(self, task: str) -> LoopRunResult:
        self._conv = self._build_conversation()
        self._conv.send_message(task)
        self._conv.run()
        return self.get_result()

    def continue_run(self, feedback: str) -> LoopRunResult:
        # resumable：复用同一 conversation，agent 记得全部历史（真 resume）
        self._conv.send_message(feedback)
        self._conv.run()
        return self.get_result()

    def get_result(self) -> LoopRunResult:
        self._git("add", "-A")
        diff = self._git("diff", self.base_ref)
        cost = None
        n_tokens = None
        try:
            m = self._conv.conversation_stats.get_combined_metrics()
            cost = m.accumulated_cost
            n_tokens = (m.accumulated_token_usage.prompt_tokens
                        + m.accumulated_token_usage.completion_tokens)
        except Exception:
            pass
        try:
            name = getattr(self._conv.state.execution_status, "name", "").upper()
        except Exception:
            name = ""
        if "FINISHED" in name:
            status = "finished"
        elif "ERROR" in name:
            status = "error"
        elif name in ("PAUSED", "STUCK"):
            status = "stopped"
        else:
            status = "finished"
        return LoopRunResult(
            run_id=self.base_ref[:12],
            status=status,
            repo_path=self.repo_path,
            base_ref=self.base_ref,
            diff=diff,
            cost_usd=cost,
            n_calls=n_tokens,  # OpenHands 无步数概念，这里放 token 总数供参考
            raw={"execution_status": name},
        )

    def stop(self) -> None:
        if self._conv is not None:
            try:
                self._conv.pause()
            except Exception:
                pass
