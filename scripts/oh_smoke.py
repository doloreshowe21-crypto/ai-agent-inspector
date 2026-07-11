"""OpenHands SDK 最小烟测：验证 OpenHands + Qwen 能否真正调工具（本地模式，不用 Docker）。

关键待验：Qwen 经 dashscope+litellm 是否返回原生 tool_calls（OpenHands 依赖它，
没有文本 fallback）。若能建出 hello.txt，说明 tool-calling 通。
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

from dotenv import load_dotenv
from pydantic import SecretStr

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

from openhands.sdk import LLM, Agent, Conversation, Tool
from openhands.tools.file_editor import FileEditorTool
from openhands.tools.terminal import TerminalTool

model = os.getenv("LOOP_MODEL", "dashscope/qwen3.5-plus")
api_key = os.getenv("DASHSCOPE_API_KEY")
print("model:", model, flush=True)

llm = LLM(model=model, api_key=SecretStr(api_key) if api_key else None)
agent = Agent(llm=llm, tools=[Tool(name=TerminalTool.name), Tool(name=FileEditorTool.name)])

workdir = ROOT / "runs" / "oh_smoke"
if workdir.exists():
    subprocess.run(f'rmdir /S /Q "{workdir}"', shell=True, capture_output=True, text=True)
workdir.mkdir(parents=True)

conv = Conversation(agent=agent, workspace=str(workdir))
conv.send_message(
    "Create a file named hello.txt in the current working directory containing exactly "
    "this text: hi from openhands"
)
conv.run()

target = workdir / "hello.txt"
print("\n=== 结果 ===")
print("hello.txt 存在:", target.exists())
if target.exists():
    print("内容:", target.read_text(encoding="utf-8", errors="replace").strip()[:120])
try:
    m = conv.conversation_stats.get_combined_metrics()
    print("cost:", m.accumulated_cost,
          "| tokens:", m.accumulated_token_usage.prompt_tokens, "/",
          m.accumulated_token_usage.completion_tokens)
except Exception as exc:
    print("stats err:", repr(exc))
try:
    print("状态:", conv.state.execution_status)
except Exception as exc:
    print("state err:", repr(exc))
