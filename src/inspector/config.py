"""从 inspector.yml + 命令行参数构建 NormalizedTask。"""

from __future__ import annotations

from pathlib import Path

import yaml

from .models import NormalizedTask


def load_task(repo: str, base_ref: str, config_path: str) -> NormalizedTask:
    """读取 inspector.yml，结合 --repo / --base-ref 组装任务。

    inspector.yml 字段：language / verify_commands / blocked_paths / allowed_paths / oracle_dir。
    oracle_dir 相对 config 文件所在目录解析（属于 inspector 侧，不在被检查仓库内）。
    """
    cfg_file = Path(config_path)
    cfg = yaml.safe_load(cfg_file.read_text(encoding="utf-8")) or {}

    oracle_dir = cfg.get("oracle_dir")
    if oracle_dir:
        oracle_dir = str((cfg_file.parent / oracle_dir).resolve())

    return NormalizedTask(
        task_id=Path(repo).resolve().name,
        repo_path=str(Path(repo).resolve()),
        base_ref=base_ref,
        language=cfg.get("language", "node"),
        allowed_paths=cfg.get("allowed_paths", []),
        blocked_paths=cfg.get("blocked_paths", []),
        verify_commands=cfg.get("verify_commands", []),
        oracle_dir=oracle_dir,
    )
