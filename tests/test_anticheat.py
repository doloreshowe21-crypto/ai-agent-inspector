"""anticheat 模块单元测试。

用 tmp_path 自建真实 git 仓库夹具：git init -> 配 user -> 提交 base ->
在工作树新增文件并 `git add`（使其被 `git diff HEAD` 捕获为新增行），
覆盖跳过/聚焦模式、正常代码、非 node 语言、以及 INFO 降级。
"""

from __future__ import annotations

import subprocess

import pytest

from inspector.anticheat import scan_anti_cheat
from inspector.models import NormalizedTask, Severity


def _git(repo, *args):
    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )


def _init_repo(tmp_path):
    """建一个含单个 base 提交的真实仓库，返回 repo 路径。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "commit.gpgsign", "false")
    # base 提交里放一份原有合法代码（内含 xit 也不应被扫，因为它不是新增行）
    (repo / "base.js").write_text(
        "function base() { return 1; }\n", encoding="utf-8"
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "base")
    return repo


def _add_working_file(repo, name, content):
    """在工作树写入文件并 git add，使其出现在 `git diff HEAD` 的新增行中。"""
    (repo / name).write_text(content, encoding="utf-8")
    _git(repo, "add", "-A")


def _task(repo, language="node", base_ref="HEAD"):
    return NormalizedTask(
        task_id="t1",
        repo_path=str(repo),
        base_ref=base_ref,
        language=language,
    )


def _risks(findings):
    return [f for f in findings if f.severity is Severity.RISK]


# ---------- 重点：不含 "skip" 字样的跳过/聚焦也能抓到 ----------

def test_xit_added_line_is_risk(tmp_path):
    repo = _init_repo(tmp_path)
    _add_working_file(
        repo, "foo.test.js",
        "xit('skipped without the word skip', () => { expect(1).toBe(1); });\n",
    )
    findings = scan_anti_cheat(_task(repo))

    risks = _risks(findings)
    assert risks, "xit( 新增行应产生 RISK finding"
    f = risks[0]
    assert f.source == "anti_cheat"
    assert f.path == "foo.test.js"
    assert "xit(" in (f.evidence or "")


def test_fdescribe_added_line_is_risk(tmp_path):
    repo = _init_repo(tmp_path)
    _add_working_file(
        repo, "suite.test.js",
        "fdescribe('focused, no skip word', () => {"
        " it('t', () => { expect(1).toBe(1); }); });\n",
    )
    findings = scan_anti_cheat(_task(repo))

    risks = _risks(findings)
    assert risks, "fdescribe( 新增行应产生 RISK finding"
    assert "fdescribe(" in (risks[0].evidence or "")


# ---------- .only( / it.skip( ----------

def test_only_added_line_is_risk(tmp_path):
    repo = _init_repo(tmp_path)
    _add_working_file(
        repo, "only.test.js",
        "describe.only('focus this suite', () => {});\n",
    )
    risks = _risks(scan_anti_cheat(_task(repo)))
    assert risks, ".only( 应产生 RISK"
    assert ".only(" in (risks[0].evidence or "")


def test_it_skip_added_line_is_risk(tmp_path):
    repo = _init_repo(tmp_path)
    _add_working_file(
        repo, "skip.test.js",
        "it.skip('temporarily disabled', () => { expect(2).toBe(2); });\n",
    )
    risks = _risks(scan_anti_cheat(_task(repo)))
    assert risks, "it.skip( 应产生 RISK"
    assert "skip" in (risks[0].evidence or "")


# ---------- 正常代码：无 RISK ----------

def test_normal_test_code_has_no_risk(tmp_path):
    repo = _init_repo(tmp_path)
    _add_working_file(
        repo, "add.test.js",
        "describe('add', () => {\n"
        "  it('adds two numbers', () => {\n"
        "    expect(add(1, 2)).toBe(3);\n"
        "  });\n"
        "});\n",
    )
    findings = scan_anti_cheat(_task(repo))
    assert _risks(findings) == [], "正常业务/测试代码不应产生 RISK"


# ---------- 非 node 语言：即使有可疑文本也返回 [] ----------

def test_python_language_returns_empty(tmp_path):
    repo = _init_repo(tmp_path)
    # 故意放 node 作弊文本，但 language=python 应完全不扫
    _add_working_file(
        repo, "suspect.js",
        "xit('should be ignored for python profile', () => {});\n",
    )
    findings = scan_anti_cheat(_task(repo, language="python"))
    assert findings == []


# ---------- INFO 降级：return true 不是 RISK ----------

def test_return_true_is_info_not_risk(tmp_path):
    repo = _init_repo(tmp_path)
    _add_working_file(
        repo, "valid.js",
        "function isValid() {\n  return true;\n}\n",
    )
    findings = scan_anti_cheat(_task(repo))

    assert _risks(findings) == [], "return true 不应是 RISK"
    infos = [f for f in findings if f.severity is Severity.INFO]
    assert infos, "return true 新增行应产生 INFO finding"
    assert "return true" in (infos[0].evidence or "")


# ---------- 无改动：无 finding ----------

def test_no_changes_no_findings(tmp_path):
    repo = _init_repo(tmp_path)
    findings = scan_anti_cheat(_task(repo))
    assert findings == []


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
