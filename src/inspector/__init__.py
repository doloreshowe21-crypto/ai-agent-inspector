"""ai-agent-inspector：loop 无关的独立验收层。

核心原则：不相信 agent 自报完成，由 inspector 自己重跑命令、检查 diff、扫作弊、
跑隐藏 oracle，独立给出 PASS / FAIL / RISK 判定。
"""

__version__ = "0.0.1"
