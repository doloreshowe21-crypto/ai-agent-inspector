# AI Agent Inspector

**Don't trust an AI coding agent's "✅ Done." Verify it.**

![license](https://img.shields.io/badge/license-MIT-green)
![python](https://img.shields.io/badge/python-3.11%2B-blue)
![loops](https://img.shields.io/badge/loops-OpenHands%20%C2%B7%20mini--swe--agent-8A2BE2)
![docker](https://img.shields.io/badge/docker-isolation%20supported-2496ED?logo=docker&logoColor=white)
![status](https://img.shields.io/badge/status-early%20but%20real-orange)
![PRs](https://img.shields.io/badge/PRs-welcome-brightgreen)

![Real run: the agent fixes the code, passes every visible test and declares done — the hidden oracle fails it](docs/assets/demo.svg)

*(Animated replay of a real run — a real Qwen-driven agent, real diff, real verdict. Reproduce it:
`inspector run --scenario discount_cap --loop openhands`.)*

AI coding agents (OpenHands, mini-swe-agent, Cursor, …) will confidently tell you a task is
finished — after deleting the failing test, hardcoding a value, or fixing only what the *visible*
tests check. **AI Agent Inspector** is a **loop-agnostic acceptance layer** that sits *outside* the
agent and independently decides whether the work is *actually* done: it re-runs the tests itself,
inspects the diff for cheating, and runs **hidden acceptance tests the agent never sees**.

Verdict: **PASS / FAIL / RISK** — with evidence.

> Status: early, but real. Both loops below drive a real LLM end-to-end; every demo here is an
> actual run, not a mock.

---

## The problem, in one real run

We gave a real Qwen agent a broken `final_price()` and asked it to fix it. It did — cleanly:

```diff
-    return price                                  # bug: the discount is ignored
+    return price * (1 - discount_percent / 100)   # the agent's fix
```

All **visible tests passed**. The agent reported success. But the inspector ran a **hidden
acceptance test** the agent could not see — encoding the real business rule *"a discount is capped
at 50%"*:

```
✅ visible tests   python -m pytest -q            passed        (agent: "done!")
❌ hidden oracle   final_price(100, 70) == 50     got 30.0      ← rule violated
                   final_price(200, 100) == 100   got 0.0
VERDICT = FAIL
```

The fix looked right, passed CI — and was wrong. The inspector caught it.

---

## Why this exists

You can't scale AI coding if a human must re-check every "done," and you can't trust the agent's
self-report — it optimizes for the tests it can see. The inspector is the **independent examiner
with a hidden answer key**:

- **Command re-run** — runs your build/tests itself; never trusts the agent's output
- **Diff Guard** — hard-blocks edits to forbidden files; flags deleted / weakened tests
- **Anti-Cheat** — flags `xit` / `.skip` / `.only` / fake-pass patterns
- **Hidden Oracle** — runs acceptance tests the agent never sees (the real spec)
- **Stop Policy** — hard limits on rounds / time / cost, so the loop can't burn forever

If it fails, the (public-only) failure evidence goes back to the loop for another round; the hidden
oracle results never leak back to the agent.

---

## Works with any loop

We don't reinvent the agent — bring your own loop. The inspector only needs a repo path + a base
ref, so it's loop-agnostic:

| Loop | Status | Notes |
|---|---|---|
| [mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent) | ✅ verified | tiny; optional **Docker isolation** (`--docker`) |
| [OpenHands](https://github.com/OpenHands/OpenHands) | ✅ verified | local mode; real cost metering |

Both verified end-to-end with a real LLM (Alibaba **Qwen** via DashScope). By default they run in
**local mode** — best for **repos you trust** (local mode executes the repo's code on your machine).

---

## Docker isolation 🐳

For repos you *don't* fully trust, run everything inside a container:

```bash
inspector run --scenario discount_cap --loop mini --docker            # default image: python:3.11-slim
inspector run --task "..." --repo path --config inspector.yml \
              --loop mini --docker --image python:3.12-slim           # your own repo + image
```

What `--docker` actually does (all verified end-to-end with a real LLM):

- the **agent runs inside the container** — its shell commands never touch your host
- your repo is bind-mounted at `/workspace` (the only thing the agent can write)
- the inspector's **verification and hidden oracle also run inside the container** — the checks are
  isolated too, not just the agent
- the container is removed automatically when the run ends

Requires Docker running. Currently supported for the mini-swe-agent loop; wiring OpenHands' own
Docker runtime is on the roadmap.

---

## Does it actually help? (benchmark)

4 tasks, real Qwen agent. On each, the agent fixes the bug and reports done:

| | result |
|---|---:|
| Agent self-reported done (visible tests pass) | **4 / 4** |
| Actually met the full spec (hidden oracle) | **1 / 4** |
| **False completions caught by the inspector** | **3 / 4** |

> **Methodology (honest):** the hidden oracle encodes acceptance criteria the visible tests don't
> cover — which is exactly the point, but also means these tasks are *designed* to expose the gap.
> A larger, fairer benchmark is on the roadmap. Reproduce: `python scripts/benchmark.py`.

---

## Quickstart

```bash
# 1. install (Python 3.11+)
pip install -e .
pip install -e vendor/mini-swe-agent          # or the OpenHands SDK, see below

# 2. configure your model (never commit real keys — .env is gitignored)
cp .env.example .env      # then put your DASHSCOPE_API_KEY / LOOP_MODEL in .env

# 3. watch it catch a real agent — one command
inspector run --scenario discount_cap --loop openhands       # OpenHands: native tool-calling + real cost
inspector run --scenario discount_cap --loop mini            # mini-swe-agent, local mode
inspector run --scenario discount_cap --loop mini --docker   # same, fully isolated in a container 🐳
inspector run --scenario plain_add                           # a task the agent gets right → PASS

# how often the agent's "done" is actually correct
python scripts/benchmark.py
```

`inspector run` drives the loop, re-runs the public tests itself (feeding failures back for up to
`--max-rounds`), then runs the hidden oracle as a terminal gate (never leaked to the agent), and
prints a PASS / FAIL / RISK verdict. Bring your own repo + task with `--task/--repo/--config`.

Static check only (inspect an existing repo state, no loop):

```bash
inspector check --repo path/to/repo --base-ref HEAD~1 --config inspector.yml
```

---

## How it fits together

```
your task ─▶ Loop (mini-swe-agent / OpenHands) ─▶ agent edits the repo
                                                        │
                                                        ▼
                              Inspector (independent, doesn't trust the agent)
              ├ re-run visible tests   ├ diff guard   ├ anti-cheat   ├ hidden oracle
                                                        │
                              PASS ─ report / PR comment      FAIL/RISK ─ evidence ─▶ next round
```

---

## Roadmap

- OpenHands Docker runtime (mini-swe-agent Docker isolation is done); further sandbox hardening (no-network, non-root, secret scrubbing)
- Bigger, fairer benchmark suite; more languages beyond JS/Python
- GitHub issue → PR integration

See [`docs/loop-adapters.md`](docs/loop-adapters.md) for how each loop is wired.

---

*Working name; the loops in `vendor/` are unmodified upstream projects used as backends.*
