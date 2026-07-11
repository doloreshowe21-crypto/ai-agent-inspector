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
        f"# Inspector report: {report.task_id}",
        "",
        f"**VERDICT: {icon} {report.verdict.value.upper()}** — {report.summary}",
        "",
        "## Command re-runs",
    ]
    if report.command_results:
        lines.append("| command | result | exit | ms | kind |")
        lines.append("| --- | --- | ---: | ---: | --- |")
        for c in report.command_results:
            lines.append(
                f"| `{c.name}` | {c.status} | {c.exit_code} | {c.duration_ms} | "
                f"{'hidden oracle' if c.is_oracle else 'public'} |"
            )
    else:
        lines.append("(none)")
    failed = [c for c in report.command_results if c.status != "passed" and c.stderr_tail]
    if failed:
        lines += ["", "### Failure evidence"]
        for c in failed:
            kind = "hidden oracle" if c.is_oracle else "public"
            lines.append(f"**{c.name}** ({kind}):")
            lines.append("```")
            lines.append(c.stderr_tail)
            lines.append("```")
    lines += ["", "## Findings"]
    if report.findings:
        lines.append("| source | severity | message | path |")
        lines.append("| --- | --- | --- | --- |")
        for f in report.findings:
            sev = f.severity.value if hasattr(f.severity, "value") else str(f.severity)
            lines.append(f"| {f.source} | {sev} | {f.message} | {f.path or ''} |")
    else:
        lines.append("(no boundary violations / no cheating signals)")
    return "\n".join(lines)
