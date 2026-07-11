"""CLI 编排层：inspector check —— 对一个静态仓库状态独立判定 PASS / FAIL / RISK。

流程：加载任务 -> 复验公开命令 + 跑隐藏 oracle -> diff guard + 反作弊 -> 判定 -> 报告。
本层只做编排，不含具体检查逻辑（在 verify / diffguard / anticheat 模块）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import typer

from . import anticheat, config, diffguard, judge, report, verify
from .models import InspectorReport, NormalizedTask, Severity, Verdict

# Windows 控制台/管道默认可能是 gbk，报告含中文与 emoji 时 echo 会崩溃；强制 utf-8 输出。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

app = typer.Typer(add_completion=False, help="独立验收层 CLI")


@app.callback()
def _main() -> None:
    """独立验收层 CLI（保留子命令名 check，便于后续扩展 run/report 等）。"""


@app.command()
def check(
    repo: str = typer.Option(..., "--repo", help="被检查仓库的本地路径"),
    base_ref: str = typer.Option("HEAD~1", "--base-ref", help="diff 基线 ref"),
    config_path: str = typer.Option(..., "--config", help="inspector.yml 路径"),
    json_out: str = typer.Option(None, "--json-out", help="可选：把 JSON 报告写到此路径"),
):
    """对 --repo 的当前状态做独立验收，输出报告并按判定设置退出码。"""
    task = config.load_task(repo, base_ref, config_path)

    command_results = verify.run_verify(task) + verify.run_oracle(task)
    findings = diffguard.check_diff_guard(task) + anticheat.scan_anti_cheat(task)
    verdict, summary = judge.decide_verdict(command_results, findings)

    rep = InspectorReport(
        task_id=task.task_id,
        verdict=verdict,
        command_results=command_results,
        findings=findings,
        summary=summary,
    )

    typer.echo(report.to_markdown(rep))
    typer.echo(f"\nVERDICT={verdict.value}")  # 供脚本解析

    if json_out:
        Path(json_out).write_text(report.to_json(rep), encoding="utf-8")

    raise typer.Exit(code=0 if verdict == Verdict.PASS else 1)


def _build_feedback(visible: list, findings: list) -> str:
    """把公开验证的失败（命令 + diff guard/反作弊）汇成给 loop 的反馈。不含隐藏 oracle。"""
    lines = ["Acceptance failed. Fix the root cause (do NOT delete/weaken tests or touch protected files):"]
    for c in visible:
        if c.status != "passed":
            lines.append(f"- command `{c.name}` failed (exit {c.exit_code}):\n{c.stderr_tail}")
    for f in findings:
        sev = f.severity.value if hasattr(f.severity, "value") else str(f.severity)
        lines.append(f"- [{sev}] {f.message}" + (f" ({f.path})" if f.path else ""))
    return "\n".join(lines)


@app.command()
def run(
    task: str = typer.Option(None, "--task", help="任务描述（用 --scenario 时可省）"),
    repo: str = typer.Option(None, "--repo", help="目标 git 仓库路径（用 --scenario 时可省）"),
    config_path: str = typer.Option(None, "--config", help="inspector.yml（用 --scenario 时可省）"),
    scenario: str = typer.Option(None, "--scenario", help="预置场景名（discount_cap / username_charset / parse_bool / plain_add）"),
    loop: str = typer.Option("openhands", "--loop", help="loop 后端：openhands | mini"),
    model: str = typer.Option(None, "--model", help="覆盖 .env 里的 LOOP_MODEL"),
    max_rounds: int = typer.Option(3, "--max-rounds", help="公开验证失败时最多反馈重跑几轮"),
    json_out: str = typer.Option(None, "--json-out"),
    docker: bool = typer.Option(False, "--docker", help="在 Docker 容器里隔离运行 agent 与验证（跑不可信仓库更安全；当前仅 --loop mini）"),
    image: str = typer.Option("python:3.11-slim", "--image", help="Docker 模式使用的镜像"),
):
    """跑一个真实 loop 修任务并独立验收：公开验证失败则反馈重跑，隐藏 oracle 只作终局判定（不回灌）。"""
    import yaml

    if scenario:
        from . import scenarios
        info = scenarios.setup_scenario(scenario, (Path("runs") / "cli" / scenario).resolve())
        repo_path, task, oracle_dir = info["repo_path"], info["task"], info["oracle_dir"]
        cfg = {k: info[k] for k in ("language", "blocked_paths", "verify_commands")}
    else:
        if not (task and repo and config_path):
            typer.echo("需要 --scenario，或同时给 --task / --repo / --config", err=True)
            raise typer.Exit(2)
        repo_path = str(Path(repo).resolve())
        cfg = yaml.safe_load(Path(config_path).read_text(encoding="utf-8")) or {}
        oracle_dir = cfg.get("oracle_dir")
        if oracle_dir:
            oracle_dir = str((Path(config_path).parent / oracle_dir).resolve())

    if loop == "mini":
        from .loop.minisweagent import MiniSweAgentRunner
        runner = MiniSweAgentRunner(repo_path, model=model, docker_image=(image if docker else None))
    else:
        if docker:
            typer.echo("Docker 隔离当前仅支持 --loop mini（OpenHands 容器运行时待接）", err=True)
            raise typer.Exit(2)
        from .loop.openhands import OpenHandsRunner
        runner = OpenHandsRunner(repo_path, model=model)

    def _task() -> NormalizedTask:
        return NormalizedTask(
            task_id=Path(repo_path).name,
            repo_path=runner.repo_path,
            base_ref=runner.base_ref,
            language=cfg.get("language", "node"),
            allowed_paths=cfg.get("allowed_paths", []),
            blocked_paths=cfg.get("blocked_paths", []),
            verify_commands=cfg.get("verify_commands", []),
            oracle_dir=oracle_dir,
        )

    try:
        where = "docker isolation" if docker else "local"
        typer.echo(f">> loop={runner.name} model={runner.model_name} ({where}) fixing ...")
        result = runner.start(task)
        exec_in = getattr(runner, "exec_in", None)  # docker 模式=容器；否则 None（宿主）

        visible: list = []
        findings: list = []
        for rnd in range(1, max_rounds + 1):
            t = _task()
            visible = verify.run_verify(t, exec_in)
            findings = diffguard.check_diff_guard(t) + anticheat.scan_anti_cheat(t)
            public_ok = (not [f for f in findings if f.severity == Severity.FAIL]
                         and all(c.status == "passed" for c in visible))
            typer.echo(f">> round {rnd}/{max_rounds}: public verification "
                       f"{'PASSED' if public_ok else 'FAILED'} (cost=${result.cost_usd})")
            if public_ok or rnd == max_rounds:
                break
            result = runner.continue_run(_build_feedback(visible, findings))

        # 终局：隐藏 oracle（不回灌）+ 最终判定
        t = _task()
        hidden = verify.run_oracle(t, exec_in)
        verdict, summary = judge.decide_verdict(visible + hidden, findings)
        rep = InspectorReport(task_id=t.task_id, verdict=verdict,
                              command_results=visible + hidden, findings=findings, summary=summary)
        typer.echo("\n" + report.to_markdown(rep))
        typer.echo(f"\nVERDICT={verdict.value}")
        if json_out:
            Path(json_out).write_text(report.to_json(rep), encoding="utf-8")
        code = 0 if verdict == Verdict.PASS else 1
    finally:
        close = getattr(runner, "close", None)
        if close:
            close()
    raise typer.Exit(code=code)


if __name__ == "__main__":
    app()
