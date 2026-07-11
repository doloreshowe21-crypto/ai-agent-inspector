# 发布文案（可直接复制粘贴）

> 使用说明：三个平台三种口味。发之前把 GIF 放进 README 顶部（见 docs/recording-gif.md），
> 没有 GIF 的帖子效果减半。发 HN 用 Show HN 格式；标题不要带感叹号、不要营销腔，HN 反感。

---

## 1) Hacker News — Show HN

**Title（选一个，≤80 字符）:**

- Show HN: Catch AI coding agents lying about "done" with hidden acceptance tests
- Show HN: An acceptance layer that verifies AI coding agents actually did the work

**URL:** https://github.com/doloreshowe21-crypto/ai-agent-inspector

**Text（正文，第一人称、诚实、无营销腔）:**

I've been using AI coding agents (OpenHands, mini-swe-agent) and kept hitting the same problem:
the agent says "done", all tests pass — and the fix is still wrong. Agents optimize for the tests
they can see. If the visible tests are incomplete (they always are), "all green" means very little.

So I built an independent acceptance layer that sits outside the agent loop. It:

- re-runs your tests itself (never trusts the agent's output)
- diffs the repo and hard-blocks edits to forbidden files (CI config, lockfiles, the tests themselves)
- flags cheating patterns (deleted/weakened tests, .skip/.only, xit/xdescribe)
- runs *hidden* acceptance tests the agent never sees, as a terminal gate
- verdict: PASS / FAIL / RISK, with evidence

Example run: a real Qwen-driven agent fixed a broken discount function with the obvious
`price * (1 - pct/100)`. Visible tests: all green. Hidden oracle: FAIL — the real spec caps
discounts at 50%, which the visible tests didn't encode. The inspector caught it; CI wouldn't have.

Small honest benchmark (4 tasks, real LLM): agent self-reported done 4/4, actually met the full
spec 1/4. The tasks are designed to have under-specified visible tests — that's the point, but I
note it openly; a bigger fairer benchmark is on the roadmap.

Works with OpenHands and mini-swe-agent (loop-agnostic — it only needs a repo path and a git base
ref). mini loop can run fully inside Docker (agent + verification both isolated). MIT licensed.

Would love feedback on the hidden-oracle approach — especially failure modes I haven't thought of.

---

## 2) Reddit — r/LocalLLaMA（也可改投 r/programming / r/MachineLearning）

**Title:**

Your AI coding agent says "done" and all tests pass. 3 out of 4 times the fix was still wrong — so
I built an independent inspector with hidden acceptance tests

**Body:**

AI coding agents optimize for the tests they can see. If your test suite is incomplete (it always
is), "all green + agent says done" tells you almost nothing.

I built **AI Agent Inspector** — a loop-agnostic acceptance layer that doesn't trust the agent:

- 🔁 re-runs tests itself, never trusts agent output
- 🛡️ diff guard: hard-blocks edits to CI/lockfiles/tests; catches deleted or weakened tests
- 🕵️ anti-cheat: .skip/.only/xit patterns in new code
- 🔒 **hidden oracle**: acceptance tests the agent never sees, run as a final gate (results never
  fed back, so the agent can't optimize against them)
- verdict: PASS / FAIL / RISK with evidence

Real example (Qwen agent): fixed a discount function the "obvious" way, passed all visible tests,
declared done. Hidden oracle failed it — the real business rule caps discounts at 50%. That's
exactly the class of bug that sails through CI.

Mini benchmark (4 tasks, real LLM runs, honestly caveated in the README): self-reported done 4/4,
actually correct 1/4.

Works with OpenHands & mini-swe-agent. Docker isolation supported for the mini loop. MIT.

GitHub: https://github.com/doloreshowe21-crypto/ai-agent-inspector

Feedback welcome — especially "here's how an agent would defeat your oracle" takes.

---

## 3) X / Twitter（可拆成 thread）

**Tweet 1:**

Your AI coding agent: "Done ✅ all tests pass"

The truth (4-task benchmark, real LLM): actually correct 1/4.

Agents optimize for the tests they can SEE. So I built an inspector with hidden acceptance tests
they can't. PASS/FAIL/RISK, with evidence.

🔗 github.com/doloreshowe21-crypto/ai-agent-inspector

**Tweet 2（跟一条放 GIF）:**

Watch it catch a real agent: fixes the code, passes every visible test, declares victory — then the
hidden oracle runs the REAL spec (discounts cap at 50%) and fails it. This is the bug class that
sails through CI. [GIF]

**Tweet 3:**

Loop-agnostic: works with OpenHands + mini-swe-agent today (bring your own loop — it only needs a
repo + git ref). Docker isolation for untrusted repos. MIT. Feedback + "here's how I'd cheat your
oracle" replies very welcome.

---

## 发帖注意（重要）

1. **先把 GIF 放进 README 再发**。没有视觉证据，转化率断崖式下跌。
2. HN 发帖时间：工作日美西早上（北京时间 22:00–24:00 左右）流量最好。
3. 发完 HN 后**留在评论区答疑几个小时**——HN 的排名靠互动，作者失踪=帖子沉底。
4. 有人质疑 benchmark 公平性时，直接认（README 已写明），并说 roadmap 有更大更公平的套件——
   诚实回应比辩解拿分。
5. 不要同一天全平台轰炸；HN 先发，看反应，隔天再 Reddit/X。
