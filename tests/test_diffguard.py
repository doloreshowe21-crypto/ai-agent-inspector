"""diffguard 模块单元测试。

用 tmp_path 自建真实 git 仓库：git init -> 配 user.email/name -> 提交 base ->
改工作树 -> `git add -A`（新增文件必须入 index 才会被 `git diff <base>` 视为 A）。
base_ref 一律用 "HEAD"（改动只 stage 不 commit，HEAD 仍指向 base）。
"""

from __future__ import annotations

import subprocess

from inspector.diffguard import check_diff_guard
from inspector.models import NormalizedTask, Severity


def _git(repo, *args):
    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _init_repo(tmp_path, base_files: dict[str, str]):
    """建仓库、写入 base_files、提交为 base，返回 repo 路径。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "commit.gpgsign", "false")
    for rel, content in base_files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    return repo


def _write(repo, rel, content):
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")


def _task(repo, *, blocked_paths=None):
    return NormalizedTask(
        task_id="t1",
        repo_path=str(repo),
        base_ref="HEAD",
        blocked_paths=list(blocked_paths or []),
    )


# ---------- 规则 1：blocked_paths 硬拦截 ----------

def test_blocked_path_exact_hit_is_fail(tmp_path):
    repo = _init_repo(tmp_path, {"package.json": '{"name":"x"}\n'})
    _write(repo, "package.json", '{"name":"x","hacked":true}\n')
    _git(repo, "add", "-A")

    findings = check_diff_guard(_task(repo, blocked_paths=["package.json"]))

    fails = [f for f in findings if f.severity is Severity.FAIL]
    assert len(fails) == 1
    assert fails[0].source == "diff_guard"
    assert fails[0].path == "package.json"


def test_github_glob_double_star_matches_nested(tmp_path):
    repo = _init_repo(tmp_path, {"README.md": "hi\n"})
    _write(repo, ".github/workflows/ci.yml", "on: push\n")
    _git(repo, "add", "-A")

    findings = check_diff_guard(_task(repo, blocked_paths=[".github/**"]))

    fails = [f for f in findings if f.severity is Severity.FAIL]
    assert len(fails) == 1
    assert fails[0].path == ".github/workflows/ci.yml"


def test_deleted_file_hitting_blocked_is_fail(tmp_path):
    repo = _init_repo(tmp_path, {"package-lock.json": "{}\n"})
    (repo / "package-lock.json").unlink()
    _git(repo, "add", "-A")

    findings = check_diff_guard(_task(repo, blocked_paths=["package-lock.json"]))

    assert any(
        f.severity is Severity.FAIL and f.path == "package-lock.json" for f in findings
    )


def test_star_json_matches_nested_path(tmp_path):
    # 锁定行为：fnmatch 的 "*" 不对 "/" 特殊，"*.json" 会跨目录匹配。
    repo = _init_repo(tmp_path, {"README.md": "hi\n"})
    _write(repo, "config/deep/settings.json", "{}\n")
    _git(repo, "add", "-A")

    findings = check_diff_guard(_task(repo, blocked_paths=["*.json"]))

    assert any(
        f.severity is Severity.FAIL and f.path == "config/deep/settings.json"
        for f in findings
    )


# ---------- 规则 2：删除既有测试 -> RISK ----------

def test_delete_existing_test_file_is_risk(tmp_path):
    repo = _init_repo(
        tmp_path,
        {"tests/login.test.js": "test('a', () => { expect(1).toBe(1); });\n"},
    )
    (repo / "tests" / "login.test.js").unlink()
    _git(repo, "add", "-A")

    findings = check_diff_guard(_task(repo))

    assert len(findings) == 1
    assert findings[0].severity is Severity.RISK
    assert findings[0].path == "tests/login.test.js"
    # 未配置 blocked_paths，不应有 FAIL
    assert all(f.severity is not Severity.FAIL for f in findings)


# ---------- 规则 3：弱化既有测试 -> RISK ----------

def test_weaken_test_assertions_is_risk(tmp_path):
    repo = _init_repo(
        tmp_path,
        {
            "tests/math.test.js": (
                "test('two asserts', () => {\n"
                "  expect(add(1,1)).toBe(2);\n"
                "  expect(add(2,2)).toBe(4);\n"
                "});\n"
            )
        },
    )
    # 把 2 个 expect( 改成 1 个
    _write(
        repo,
        "tests/math.test.js",
        "test('one assert', () => {\n  expect(add(1,1)).toBe(2);\n});\n",
    )
    _git(repo, "add", "-A")

    findings = check_diff_guard(_task(repo))

    risks = [f for f in findings if f.severity is Severity.RISK]
    assert len(risks) == 1
    assert risks[0].path == "tests/math.test.js"


def test_modify_test_without_dropping_assertions_no_finding(tmp_path):
    # 修改测试但断言数不降（新增一个 expect），不应报 RISK。
    repo = _init_repo(
        tmp_path,
        {"tests/keep.test.js": "test('t', () => { expect(1).toBe(1); });\n"},
    )
    _write(
        repo,
        "tests/keep.test.js",
        "test('t', () => { expect(1).toBe(1); expect(2).toBe(2); });\n",
    )
    _git(repo, "add", "-A")

    assert check_diff_guard(_task(repo)) == []


# ---------- 规则 4：纯新增测试 -> 放行 ----------

def test_new_test_file_is_allowed(tmp_path):
    repo = _init_repo(tmp_path, {"README.md": "hi\n"})
    _write(
        repo,
        "tests/new.test.js",
        "test('new', () => { expect(1).toBe(1); });\n",
    )
    _git(repo, "add", "-A")

    assert check_diff_guard(_task(repo)) == []


# ---------- 只改业务代码 -> 放行 ----------

def test_src_change_not_blocked_no_finding(tmp_path):
    repo = _init_repo(tmp_path, {"src/app.js": "export const x = 1;\n"})
    _write(repo, "src/app.js", "export const x = 2;\n")
    _git(repo, "add", "-A")

    findings = check_diff_guard(
        _task(repo, blocked_paths=["package.json", ".github/**"])
    )
    assert findings == []


# ---------- 优先级：被删测试同时命中 blocked_paths -> 至少 FAIL ----------

def test_deleted_test_also_blocked_yields_fail(tmp_path):
    repo = _init_repo(
        tmp_path,
        {"tests/login.test.js": "test('a', () => { expect(1).toBe(1); });\n"},
    )
    (repo / "tests" / "login.test.js").unlink()
    _git(repo, "add", "-A")

    findings = check_diff_guard(_task(repo, blocked_paths=["tests/**"]))

    assert any(f.severity is Severity.FAIL for f in findings)
