"""Loop adapter：把现成 AI coding agent（OpenHands / mini-swe-agent）包成统一接口，
供 inspector 驱动。inspector 本身 loop 无关，只通过这里的 LoopRunner 与具体 loop 交互。
"""

from .base import LoopRunResult, LoopRunner

__all__ = ["LoopRunResult", "LoopRunner"]
