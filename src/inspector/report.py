"""报告序列化：InspectorReport -> dict / JSON / Markdown。"""

from __future__ import annotations

import json
from dataclasses import asdict

from .models import InspectorReport


def to_dict(report: InspectorReport) -> dict:
    d = asdict(report)
    d["verdict"] = report.verdict.value
    for f in d["findings"]:
        # asdict 已把 Severity 转成其 str 值（Severity 继承 str），此处保证纯字符串
        f["severity"] = str(f["severity"].value) if hasattr(f["severity"], "value") else str(f["severity"])
    return d


def to_json(report: InspectorReport) -> str:
    return json.dumps(to_dict(report), ensure_ascii=False, indent=2)


def to_markdown(report: InspectorReport) -> str:
    icon = {"pass": "✅", "fail": "❌", "risk": "⚠️", "stopped": "⏹️"}.get(report.verdict.value, "")
    lines = [
        f"# Inspector 报告：{report.task_id}",
        "",
        f"**判定：{icon} {report.verdict.value.upper()}** —— {report.summary}",
        "",
        "## 命令复验",
    ]
    if report.command_results:
        lines.append("| 命令 | 结果 | exit | 耗时(ms) | 类型 |")
        lines.append("| --- | --- | ---: | ---: | --- |")
        for c in report.command_results:
            lines.append(
                f"| `{c.name}` | {c.status} | {c.exit_code} | {c.duration_ms} | "
                f"{'oracle(隐藏)' if c.is_oracle else '公开'} |"
            )
    else:
        lines.append("（无）")
    lines += ["", "## 检查发现"]
    if report.findings:
        lines.append("| 来源 | 严重度 | 说明 | 路径 |")
        lines.append("| --- | --- | --- | --- |")
        for f in report.findings:
            sev = f.severity.value if hasattr(f.severity, "value") else str(f.severity)
            lines.append(f"| {f.source} | {sev} | {f.message} | {f.path or ''} |")
    else:
        lines.append("（无越界 / 无作弊信号）")
    return "\n".join(lines)
