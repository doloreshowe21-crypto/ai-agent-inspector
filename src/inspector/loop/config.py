"""从项目根 .env 加载 loop 所需环境（模型、API key）。

key 只从环境变量/.env 读，绝不硬编码。mini-swe-agent 只加载它自己的全局 .env，
不认我们项目的 .env，所以这里显式 load_dotenv 让 DASHSCOPE_API_KEY 进 os.environ。
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# src/inspector/loop/config.py -> parents[3] = 项目根
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_MODEL = "dashscope/qwen3-max"


def load_env() -> None:
    """把项目根 .env 加载进 os.environ（不覆盖已存在的真实环境变量）。"""
    load_dotenv(_PROJECT_ROOT / ".env", override=False)


def get_model() -> str:
    load_env()
    return os.getenv("LOOP_MODEL", _DEFAULT_MODEL)
