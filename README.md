# TAW — Trustworthy Agent Workspace

**A local AI agent for your code and documents. It proposes, you approve. Its citations are checked.
Bring any model.**

**English** · [简体中文](https://github.com/JackZeng1057/trustworthy-agent-workspace/blob/master/README.zh-CN.md)

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](https://github.com/JackZeng1057/trustworthy-agent-workspace/blob/master/LICENSE)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)
![Status: alpha](https://img.shields.io/badge/status-alpha%200.2.2-orange.svg)

Point TAW at a folder. It reads, searches and answers questions about what is there, and proposes
changes you approve one by one, from the terminal or a web page. It runs on your machine with your own
API key: no account, no hosted service, and everything it keeps stays in `~/.taw`.

The terminal and the page speak English and Simplified Chinese (`taw lang en|zh`).

![The web page fixing a bug: the agent reads the project, explains the cause, proposes a one-line change to invoice/totals.py and waits; after "Approve and write" is clicked it writes the file and answers with four line citations, all checked.](https://raw.githubusercontent.com/JackZeng1057/trustworthy-agent-workspace/master/media/demo.gif)

*A real run with qwen3.6-plus, replayed from its log for the recording. The run took 23 seconds; the waits are
shortened here.*

**Contents:** [Why TAW](#why-taw) · [Is it for you?](#is-it-for-you) · [Quick start](#quick-start) ·
[First five minutes](#your-first-five-minutes) · [Common commands](#common-commands) ·
[Measured results](#measured-not-claimed) ·
[How it works](#how-it-works) · [Guide](#guide) · [Contributing](#contributing) · [Security](#security)

## Why TAW

| | What it means for you |
| --- | --- |
| **Nothing changes without your OK** | File edits, memory notes, new skills and MCP calls that may change things are *proposals*. You see the exact diff or arguments first. An approval is bound to that diff; the write is read back afterwards and can be undone. |
| **Answers you can check** | Every `path:start-end` citation is checked against the file and against what the task actually read. A wrong citation, or one to a file it never opened, goes back to the model once before you see the answer. |
| **Any model, including Chinese providers** | OpenAI-compatible endpoints and Anthropic's native protocol. Presets for DeepSeek, Qwen (百炼), Kimi, GLM, 硅基流动, OpenAI, Anthropic, OpenRouter, Ollama and LM Studio. Paste a key and TAW works out whose it is. |
| **Fewer tokens on everyday work** | About 20× fewer input tokens than plain LangGraph on everyday workspace tasks, same model. On a large repository the cost is about the same ([numbers](#measured-not-claimed)). |
| **Helpers when a question is big** | The model can hand separate parts of a question to up to three read-only helpers that work at once, or you switch them on or off yourself. You watch each one and can open its report ([how it works](#guide)). |
| **Does not lose your work** | Every step is stored. A task stopped for approval, cut off by the network, the laptop lid or an empty provider balance resumes where it was, or moves to another saved provider. |
| **Yours to extend** | Drop a `SKILL.md` or `AGENTS.md` into a project, connect MCP servers, or script it with `taw -p --json` and the HTTP task API. |

## Is it for you?

**A good fit if you want:**

- an agent that works on your own files with your own key, and never writes without asking;
- answers about a codebase or a folder of documents that point at real lines you can open;
- to use DeepSeek, Qwen or a local model as easily as OpenAI or Claude;
- a small, readable Python codebase to build your own agent on.

**Not the right tool yet if you need:**

- long unattended coding runs on big repositories: there it solves about as many tasks as a plain
  LangGraph agent, not more ([SWE-bench below](#measured-not-claimed));
- a provider other than DeepSeek, Qwen or Ollama that is proven in practice: the other presets are
  covered by offline tests only so far;
- Windows as a daily tool: TAW starts there and its offline checks pass on Windows in CI, but that run
  does not gate a change yet and nobody has used TAW on Windows for real work.

## Quick start

Needs Python 3.12+. Node is not needed: the web page ships prebuilt.

**1. Install**

```bash
git clone https://github.com/JackZeng1057/trustworthy-agent-workspace.git
cd trustworthy-agent-workspace
uv sync --extra all                         # terminal chat + web page + MCP (recommended)
```

Only want one of the two? Install just that part:

| You want | uv | pip |
|---|---|---|
| Terminal chat and web page (with MCP) | `uv sync --extra all` | `pip install -e ".[all]"` |
| Terminal chat only | `uv sync --extra cli` | `pip install -e ".[cli]"` |
| Web page only | `uv sync --extra web` | `pip install -e ".[web]"` |

The agent itself is the same in all three; the parts differ by a few MB. Without a part, every other
`taw` command still works (`taw -p`, `taw provider`, …), and the missing one prints the line that adds it.
Add `--extra mcp` to `cli` or `web` for MCP servers, and `--extra models` for local embedding/reranking.

No [uv](https://docs.astral.sh/uv/)? Plain pip works too; then drop `uv run` from the commands below:

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[all]"
source .venv/bin/activate
```

No Python at all? Take the zip for your platform (macOS, Linux, Windows) from the
[releases](https://github.com/JackZeng1057/trustworthy-agent-workspace/releases): it has its own Python inside.
Unzip it anywhere and run `taw/taw` (`taw\taw.cmd` on Windows); its `README.txt` says what to do when macOS
refuses to open it. To build the zips yourself: `uv run python scripts/build_portable.py all`.

**2. Connect a model.** Paste your API key when asked. TAW works out whose key it is (DeepSeek, 百炼,
Kimi, …), picks a model the key can call, and switches to it when you press Enter:

```bash
uv run taw provider add                    # the key is not echoed and never lands in shell history
uv run taw doctor                          # shows the model, key source, workspace and optional tools
```

Prefer environment variables? `export TAW_PROVIDER_BASE_URL=https://api.deepseek.com TAW_API_KEY=...
TAW_MODEL=deepseek-flash` works for any OpenAI-compatible endpoint. Trying a relay or a new endpoint?
Run `uv run taw probe` first: a few small real calls (about 10k tokens) check that tools and the cache work.

**3. Use it**

```bash
uv run taw --workspace path/to/project     # terminal chat: Tab completion, /help
uv run taw -p "Where is the retry logic?" --workspace path/to/project   # one question, one answer
TAW_WORKSPACES=$PWD uv run taw serve       # web page at http://127.0.0.1:8000/, task API beside it
```

`taw serve` and `taw-api` are the same thing. `TAW_WORKSPACES` lists the folders the page may work in
(several are joined with `:`).

## Your first five minutes

1. **Ask about the code.** `taw -p "How does login work?" --workspace .` The answer cites lines such as
   `src/auth.py:40-58`, and a line under it says whether every citation matched the file.
2. **Ask for a change.** In the chat, switch to the work mode with `/work`, then say "fix the off-by-one in
   paginate()". The agent stops at a proposal with the diff. Approve or reject it; nothing is written before.
3. **Take it back.** `/actions` lists what was written; `/rollback` undoes one. On the page this is
   "File changes"; from a script, `taw action list | rollback ID`.
4. **Teach it your project.** Put rules in `AGENTS.md`, or a playbook in `.agent/skills/<name>/SKILL.md`.
   Both are picked up in the next task.
5. **Script it.** `taw -p "..." --json` prints the answer, status, error, task id and token counts as JSON.
   `--expect`, `--min-chars` and `--json-keys` make it fail when the answer lacks what you need.

## Common commands

The commands you will use most. In the terminal chat they start with `/`; many also run straight from
the shell as `taw …`. `/help` in the chat and `taw --help` list everything, and so does
[All commands](#guide) under the guide.

**From the shell**

| Command | What it does |
|---|---|
| `taw` | Start the terminal chat in the current folder (`--workspace PATH` for another one) |
| `taw -c` | Continue the latest chat |
| `taw -p "QUESTION"` | Ask one question and print the answer; add `--json` for scripts |
| `taw serve` | Open the web page at `http://127.0.0.1:8000/` |
| `taw provider add` | Connect a model: paste a key, TAW recognises the provider and picks a model |
| `taw provider list` / `use NAME` | List saved providers / switch to one |
| `taw config` | Show where each model setting comes from (the key itself is never printed) |
| `taw doctor` | Check the setup: model, key, workspace and optional parts |
| `taw probe` | A few small real calls (about 10k tokens) to check that a provider works |
| `taw mcp add NAME COMMAND [ARGS…]` | Add an MCP server; `add-readonly` for one that only reads, `remove NAME` to drop it |
| `taw action list` / `rollback ID` | List the file changes TAW wrote / undo one |
| `taw lang zh` | Switch the interface to Chinese (`en` for English) |

**In the terminal chat**

| Command | What it does |
|---|---|
| `/work TASK` | Do a task that changes files; by default each change waits for your approval |
| `/research TASK` · `/docs TASK` | Look something up with sources · write documentation |
| `/permissions observe\|propose\|execute-safe` | Read only · every change needs approval (default) · new plain documents are written directly, everything else still waits |
| `/actions` · `/rollback ID` | List the file changes · undo one |
| `/model` · `/model NAME` · `/model auto` | Show models and their results · pin one · let TAW choose again |
| `/agents auto\|on\|off` | Helpers: the model decides (default) · every question sends them · never |
| `/provider` · `/provider use NAME` | Show saved providers · switch provider |
| `/attach PATH` | Send a file (text or image) with the next question |
| `/memory` · `/remember TEXT` · `/forget ID` | What TAW remembers · add a note · drop one |
| `/skills` · `/instructions` | Skills in use · the project rules every task carries |
| `/mcp` · `/tools` | MCP servers and their state · every tool the agent can use |
| `/chats` · `/switch N` · `/new` | Saved chats (shared with the page) · open one · start fresh |
| `/workspace PATH` | Change the folder TAW works in (`/workspace off` for none) |
| `/context` · `/status` | How full the context is · what this session has used |
| `/good` · `/bad` | Rate the last answer; it steers which model is picked next time |
| `/help` · `/exit` | Every command · leave |

## Measured, not claimed

Real runs, same model and same tasks for both sides:

| Task set | TAW | Plain LangGraph | Solved |
| --- | --- | --- | --- |
| 14 everyday workspace tasks (DeepSeek, 2026-11-13; average per task) | 8 s, 7.6k input tokens | 17 s, 154k | all, both |
| 5 tasks on a small Python service: fix a bug, add a feature, rename across files, find a cause in an 8,000-line log, list every route (average) | 17 s, 41k | 20 s, 486k | all, by hidden tests |
| 25 django tasks of SWE-bench Verified Mini (DeepSeek, 2026-11-19; neither side may run code; graded locally by the official rules) | 66 s, 211k, ≈1.5 US cents | 62 s, 238k, ≈1.5 US cents | **22** vs 21 |

<details>
<summary>What these numbers do and do not show</summary>

- The saving comes from what TAW leaves out of the context: tools for writing, notes, skills and
  commands are offered only when a request asks for that kind of work. Large tool results are stored aside
  and paged back in. Old results are folded away only when the context is nearly full. CSV/TSV files get
  an exact `aggregate_table`, so the model does not count by reading.
- Where reading every file is cheap, for example a fix in a tiny project, plain LangGraph still uses
  fewer tokens: about half of TAW's.
- On a large repository the saving mostly disappears: most input there is cached either way.
- Letting TAW run the existing tests, or first write a test that reproduces the issue, did not solve
  more SWE-bench tasks over three rounds (65 of 75 runs reading only, 67 of 75 reproducing first;
  2026-12-05). It took about three times as long.
- Qwen (`qwen-plus`, 2026-11-30): `taw probe` passed all five checks, 97% of a repeated request's input
  hit the cache, and on the small project 4 of 5 edit tasks proposed the right diff in 4–16 s. The fifth
  found the cause but only described the fix. Say "fix it" with `--mode work` when you want the change.
- Workspace search answers at once by keyword while a vector index builds in the background. On a
  1,442-file project the first search indexes it in about 5 s, and each later one takes about 50 ms.

</details>

### Against other open-source agents

Same model, same 17 django tasks of SWE-bench Verified Mini, graded locally by the official rules.
TAW and plain LangGraph can only read the code; mini-swe-agent, Hermes and pi also have a shell.

| Model, date | TAW | Plain LangGraph | [Hermes Agent](https://github.com/NousResearch/hermes-agent) 1.0 | [pi](https://github.com/earendil-works/pi) | [mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent) |
| --- | --- | --- | --- | --- | --- |
| DeepSeek flash, 2026-12-09: solved, average cost per task | **16/17**, 1.46 US¢ | 16/17, 1.63¢ | not run | not run | 14/17, 1.75¢ |
| Qwen `qwen-plus`: solved (TAW 0.2.1 on 2026-12-24, the others on 2026-12-10) | 9/17 | **12/17** | **12/17** | **12/17** | not run |
| … average cost per task | ¥0.053 | **¥0.052** | ¥0.128 | ¥0.054 | |
| … cost per solved task | ¥0.101 | **¥0.074** | ¥0.182 | ¥0.076 | |
| … input served from cache | **94.0%** | 53.3% | 37.4% | 63.8% | |

<details>
<summary>What the comparison does and does not show</summary>

- With `qwen-plus`, TAW still solved the fewest tasks. On 2026-12-10 it solved 4: in 9 of the 17 the
  model only described a fix and never proposed one, and TAW accepted that answer as done. TAW now sends
  such an answer back once (since 0.2.0), and on 2026-12-24 it solved 9. Of the other 8, two still ended
  without a change (one at the 100-call limit) and six had a wrong one, once with a syntax error.
- That fix was made by looking at those 9 failures, so TAW may do worse on tasks it has not seen.
  Two tasks solved on 2026-12-10 failed on 2026-12-24. With one run each, neither the gain nor the
  remaining gap to the others is statistically significant.
- TAW sent the least uncached input with Qwen, 52–82% less than the others, because it marks
  百炼's explicit prompt cache. But it made more model calls (median 18 against 7–10) and sent the most
  input in total, so a task costs about the same as with plain LangGraph or pi. It cost ¥0.037 on
  2026-12-10, when many tasks ended early without a change.
- Hermes and pi ran with full network and file access. Neither used the network in any of the 17 tasks.
- Limits: 17 tasks from one repository, one run per agent, two models, and the Qwen runs of TAW and the
  others two weeks apart. Hermes is a general assistant, not a coding agent. Hermes and pi were not
  run with DeepSeek.

</details>

## How it works

```mermaid
flowchart LR
  subgraph you["You"]
    T["terminal: taw"]
    P["taw -p / task API"]
    W["web page: taw-api"]
  end
  subgraph loop["One task (LangGraph loop, resumable)"]
    M["model call"] --> TL["tools: read, search, count, run tests"]
    TL --> A{"change or external call?"}
    A -- "yes: waits for you" --> AP["approve / reject"]
    A -- no --> C
    AP --> C["context: fold old results only when nearly full"]
    C --> M
    M -- "answer" --> K["check: citations, required output"]
    K -- "wrong: once more" --> M
  end
  you --> loop
  K --> D["answer + citations"]
  loop <--> S[("~/.taw: SQLite events, checkpoints, proposals, audit")]
  M <--> R["model router: DeepSeek, Anthropic, OpenAI-compatible, Ollama…"]
```

Three ideas hold it together:

1. **The rules live apart from the framework.** `domain/` holds the task contract, budget, approval
   policy and citation checks, and imports no framework or vendor SDK. LangGraph only runs the loop and
   keeps checkpoints.
2. **Every side effect is a proposal.** A file write, an MCP call that may change things, a memory note,
   a new skill. The model cannot approve its own proposal.
3. **Every event is stored.** That is what lets a task resume, be audited, or be packed into a
   "capsule" and re-run on another model.

Where to find things in `src/taw/`:

| Folder | What is in it |
| --- | --- |
| `domain/` | The rules: task contract, budget, approval policy, citation and output checks |
| `harness/` | The LangGraph loop, one file per step: model call, tools, approval, checks, context |
| `adapters/` | Everything outside: model protocols (OpenAI-compatible, Anthropic), SQLite stores, provider profiles, sandbox, test runner, search indexes |
| `tools/` | The tools the model can call, and when each is offered |
| `actions/` | File changes: propose, approve, apply, read back, undo |
| `models/` | Model registry, routing between models, `taw probe` |
| `retrieval/`, `memory/`, `skills/` | Workspace search; approved notes; skill packs and `SKILL.md` |
| `orchestration/`, `capsules/`, `enterprise/` | Multi-agent runs; packed tasks; team roles, policy and audit |
| `web/` | The page server; its Vue source is in the repository's top-level `web/` |
| `cli*.py`, `chat*.py`, `api.py` | The `taw` command, the terminal chat, and `taw-api` |

## Guide

Click a topic to open it.

<details>
<summary><b>Changes, approvals and MCP</b></summary>

The agent can change files only through a proposal you approve. It shows the diff and you decide. The
write is read back afterwards and can be undone (`/actions`, `/rollback` in the terminal; the "File changes"
page on the web; `taw action ...` for `taw -p --autonomy propose`).

MCP servers are read from `~/.taw/mcp.json` (`{"servers": {"name": {"command": ..., "args": [...]}}}`).
A server not marked `"read_only": true` may change another system. Read-only tasks are therefore not
offered its tools, and every call to one waits for your approval like a file change: you see the exact
arguments, it runs once after you approve, and it cannot be undone.

</details>

<details>
<summary><b>Memory, skills and project rules</b></summary>

**Memory.** The agent may suggest a note, and the note takes effect only after you say yes (`/memory`,
`/remember`, `/forget`; the "Memory" page; `taw memory ...`).

**Skills and rules.** Each task starts with the few skills that fit its request: five built-in packs,
skills you approved, and `SKILL.md` files in the workspace (`.agent/skills/<name>/SKILL.md`). `AGENT.md`,
`AGENTS.md` and `.agent/rules/*.md` are followed in every task there. New skills are proposals until you
approve them, and undoing a revision brings the previous one back (`/skills`, `/instructions`, `/work`,
`/research`, `/docs`; the "Skills" page; `taw -p --skills --mode work`).

</details>

<details>
<summary><b>Checked answers</b></summary>

Before a task finishes, its answer is checked: required text, length or JSON keys
(`taw -p --expect ... --min-chars ... --json-keys a,b`; `"output_checks"` in `POST /tasks`), and every
`path:start-end` citation against the file and what the task read. A failed check goes back to the model
once. This is on by default in the terminal, on the page and for `taw -p` (`--no-check-citations`
turns it off there); the task API takes `"check_citations": true`.

A citation of a file the conversation never opened counts as failed: the model has to read it and
answer again, so a guess about a file's contents does not reach you as fact. Lines it did not read in a
file it did open are only noted, since an earlier turn may have shown them.

![The finished answer: each path:line it cites was checked against the file ("Citations: all 4 match"), with the run's model calls, tokens and cache hits underneath.](https://raw.githubusercontent.com/JackZeng1057/trustworthy-agent-workspace/master/media/answer.png)

</details>

<details>
<summary><b>Helpers: several agents on one question</b></summary>

A question with separate parts ("how do approvals, memory and routing each work?") can be shared among up
to three helpers. Each is a task of its own with a fresh context; the main agent reads their short reports
and writes the answer. Citations are checked in that answer as usual.

| Setting | What happens |
|---|---|
| **Auto** (default in the chat and on the page) | The model decides. It is told to send helpers only when two or three parts each need several files read |
| **On** | Every question sends helpers; an answer given without them goes back to the model once |
| **Off** | One agent does all of it (default for `taw -p` and the task API, so scripts cost what they did) |

Set it with the "Helpers" menu in the message box, `/agents auto|on|off` in the terminal (`TAW_HELPERS` sets the
default there), `taw -p --helpers auto`, or `"helpers"` in `POST /tasks`. `TAW_MULTI_AGENT_ENABLED=false`
removes helpers for everyone.

Helpers can only read: they cannot propose changes, remember things or send helpers themselves. One task
gives them at most 300,000 tokens and three rounds. Stopping the task (the stop button, Ctrl+C) stops them too.

**Helpers are not faster or cheaper.** On one three-part security question about this repository
(qwen3.6-plus, one run each), one agent took 66 s and about 30k uncached and output tokens; with helpers it
took 124-138 s and about 91k-129k. What you get is a closer reading of each part and a main context that stays small.

![A real run with helpers on Auto: the model split the question into three, one helper is done and two are still reading.](https://raw.githubusercontent.com/JackZeng1057/trustworthy-agent-workspace/master/media/helpers.png)

</details>

<details>
<summary><b>Running your tests</b></summary>

To let the agent run your project's tests while it works, set the command in `TAW_TEST_COMMAND` (for
example `PYTHONPATH=. /path/to/venv/bin/python -m pytest -q`) and a place to run it: an image pinned by
digest in `TAW_TEST_OCI_IMAGE` (Docker or Podman), or `TAW_ALLOW_DEPRECATED_SANDBOX_EXEC=1` on macOS.

The `run_tests` tool then runs the tests the model names on a throwaway copy of the workspace, with no
network and no way to read your keys. The command itself is always yours, never the repository's. The
model can also add up to three new test files to that copy only (`scratch_files`), to reproduce a bug
before fixing it; they never reach the workspace. With colima, keep the workspace under your home folder,
the only part the VM can see.

</details>

<details>
<summary><b>Models and providers</b></summary>

Which providers have been run for real (2026-11-30). TAW speaks the OpenAI-compatible protocol and
Anthropic's own, so any provider with one of them should work; only the rows marked tested have been:

| Provider | Status |
| --- | --- |
| DeepSeek | Tested: the full real-model suite, the benchmarks above, probe 5/5 |
| Qwen (阿里云百炼) | Tested: probe 5/5, real edit tasks, the full real-model suite (the tests that need DeepSeek's own endpoints are skipped) |
| Ollama (local) | Tested on an 8 GB M1: connects and calls tools; small models get edits wrong (see "Local models") |
| OpenAI, Anthropic, Kimi, GLM, 硅基流动, OpenRouter, LM Studio | Preset only, not run yet. Their known differences (where cached tokens and thinking are reported) are handled and covered by offline tests |

Some models write a tool call as plain JSON text instead of a real call; TAW reads that as the call when
the whole reply is the call and the tool was offered.

**Several models.** List them in `TAW_MODELS` and each task is routed to one: hard requirements first,
then a rule score, then measured results once a model has five runs of that kind (`/model`, `/good`,
`/bad`; `taw models`). With `TAW_ESCALATION_MODEL` set to one of them, tasks still start on the cheaper
default, and only a retry after a failed answer check runs on the stronger model.

**`taw probe [model…]`.** Before using a new endpoint, a relay above all. It makes a few small real calls
per model (about 10k input tokens). They check that the model answers, reports token usage, calls a tool
with the right arguments, reads the tool's result and hits the prompt cache. The probe also notes
settings that do not fit the model: a Claude model over the OpenAI-compatible protocol loses its cache,
and a PDF sent to DeepSeek through a relay is refused. The exit code is 1 when a check failed.

**Profiles.** Several providers can be kept side by side in `~/.taw/providers/` (owner-only, keys
included):

- `taw provider add [NAME]` asks for the key without echoing it and works out the rest: which maker
  the key belongs to, its address, and a default model from the models the key can call
  (`--base-url … --model …` to say them yourself). Then it asks whether to switch to the new
  profile now (`--use` or `--no-use` decides in a script). Left out, NAME is the maker's
  (`dashscope`, `deepseek`, …, numbered when taken);
- `taw provider detect` only says whose a key is, without saving it (`--check` to confirm and list
  its models);
- `taw provider save NAME` keeps the settings in force;
- `taw provider use NAME` (`/provider use` in the terminal chat, "Settings → Providers" on the page) switches at once.

How a key is recognised: OpenAI (`sk-proj-`…), Anthropic (`sk-ant-`) and OpenRouter (`sk-or-v1-`) keys
name their maker, and only that maker is asked for its model list. DeepSeek, 百炼, Kimi, 智谱 and
硅基流动 keys only look alike, so TAW lists the official addresses it would ask (their free
`GET /models`, no tokens used, stopping at the first that accepts the key) and waits for your yes, in
the terminal or with "Agree and check" on the page. The key goes nowhere else and is never shown back.
When the key's shape names no maker, `taw provider add` shows a numbered list of makers, and only the
one you pick is asked. With `--base-url`, that address's model list is asked first, so a key it refuses
is not saved. Each prompt gives up after five minutes and saves nothing.

Each maker's own request rules come from its docs: OpenAI gets `max_completion_tokens` (its reasoning
models refuse `max_tokens`); `TAW_THINKING=on|off` turns thinking on or off with DeepSeek, 智谱 and
Kimi (`thinking.type`), 百炼 and 硅基流动 (`enable_thinking`) and OpenRouter (`reasoning.enabled`);
left empty, each model keeps its default. 百炼, Kimi, 智谱 and 硅基流动 have separate China and
international addresses, each with its own keys; both are presets.

A profile in force is complete on its own: `config.env` then supplies no provider setting, so nothing of
the previous provider carries over. `taw -p … --provider NAME` and `taw probe --provider NAME` use one
profile for that run only.

On the "Settings → Providers" page each profile is a card, the one in use first. A card shows who sees the requests
sent through it (the model maker itself, a third party, or this computer), its last check, and its calls,
tokens, cache hits and latest failure over the last 30 days. "Add provider" starts from a preset or a
custom relay; the form previews the profile before saving, and the key is write-only. Editing keeps the
stored key, but a profile whose address changes needs its key again. "Check" runs the `taw probe` checks
on the profile's default model. Switches are logged in `~/.taw/providers/history.jsonl`; keys never are.
The profile in use cannot be deleted.

**Claude** models are reached through Anthropic's own protocol: install the optional SDK
(`uv sync --extra anthropic`) and set `TAW_MODEL_PROTOCOL=anthropic-native`. Thinking blocks go back
unchanged within a task, and `TAW_ANTHROPIC_CACHE_TTL=1h` keeps the prompt cache for an hour.

</details>

<details>
<summary><b>Local models (Ollama, LM Studio)</b></summary>

Ollama and LM Studio work without a key: `taw provider add ollama --protocol ollama --base-url
http://127.0.0.1:11434/v1 --model qwen2.5:3b` (press Enter at the key prompt, and again to switch to
it). A local runtime may take minutes before its first byte, so TAW waits up to 10 minutes for it
(120 s for cloud endpoints).

What happened on an 8 GB Apple M1 (2026-11-30), so you know what to expect from a small model:

- `qwen3:4b`: `taw probe` passed connection, token usage, tool call and tool result; the cache check timed
  out. It thinks before every answer and wrote 2–5 tokens a second, so one task call ran past 10 minutes.
- `qwen2.5:3b` (no thinking): each task took 4–17 s once loaded, on the same one-line edit run 4 times.
  None of the 4 got the edit right. Two proposed a wrong diff (one renamed the variable, one left out the
  `#`), both stopped at approval and were rejected, so the file was never touched. One asked for more
  context. One, before a fix in this release, claimed a change it never proposed.

A small local model is fine for reading and searching your files privately. For changes, use a stronger
model, and read the diff before you approve it.

</details>

<details>
<summary><b>Attachments and streaming</b></summary>

Attach text files or images to a question (the paperclip on the page, `/attach` in the terminal,
`taw -p --attach FILE`). Images go only to models listed in `TAW_MODELS_WITH_IMAGES`, PDFs only to those
in `TAW_MODELS_WITH_DOCUMENTS`. DeepSeek takes a PDF only by reference, so for it each PDF is uploaded once
to its Files API and cited by id, and the uploads are deleted when TAW exits (`TAW_PDF_UPLOAD=on|off|auto`;
`auto` does this for DeepSeek only).

Answers are written to the terminal and the page as the model produces them; `TAW_STREAM=off` turns that
off.

</details>

<details>
<summary><b>Long tasks: sleep, the network and running out of credit</b></summary>

- **The computer stays awake while a task runs.** TAW holds off idle sleep for the length of a run only
  (`caffeinate -i` on macOS, `systemd-inhibit` on Linux, `SetThreadExecutionState` on Windows); the screen
  may still turn off. `taw doctor` shows whether it is on; `TAW_KEEP_AWAKE=off` turns it off.
- **Closing the lid pauses the task. It does not stop it.** On battery, macOS sleeps when the lid
  closes, whatever an app asks. When the computer wakes, the task carries on from where it was. Measured
  on 2026-12-01: a task on Qwen ran for about 28 s after the lid closed, slept 2 min 37 s, and finished
  50 s after the lid opened, with no retry and nothing lost.
- **A model call cut by the network is tried again**, after 2, 5, 15 and 30 s. A refused key or a call
  that ran too long is not retried. Each retry is recorded as `model.retrying`.
- **A task that circles is stopped.** A task may make up to 100 model calls (most finish in about 10; the
  longest solved SWE-bench task took 61). The 100th call asks the model to answer with what it found and say
  what is unfinished; a task that still has no answer ends as over budget, keeping what the model last said.
  `TAW_MAX_MODEL_CALLS=250` allows more, `off` lifts the limit.
- **A provider out of credit hands the task to another saved profile.** When the provider answers that the
  balance or quota is used up (HTTP 402, or its own wording such as "Insufficient Balance",
  "insufficient_quota", "Arrearage", "余额不足"), the same call goes to the default model of another profile
  in `~/.taw/providers/` that has a key, and new tasks start there for the next 30 minutes. Local profiles
  are not used for this. The page and the terminal say so ("deepseek is out of credit; switched to
  qwen…"), and the switch is recorded as `model.switched`. `TAW_PROVIDER_FALLBACK=off` makes the task fail
  instead.
- **A failure says what to do.** A refused key, a model the provider does not have, a request it will
  not take (an image to a model that cannot see), a lost network and a busy provider each come with
  their own advice under the error.
- **A task runs in one process at a time.** The terminal and the page share `~/.taw`. A task running in
  one of them shows as running in the other, and resuming it there is refused instead of running it twice.

</details>

<details>
<summary><b>The web page and its settings</b></summary>

`TAW_WORKSPACES=/path/a:/path/b uv run taw-api` serves the page and the task API on
`http://127.0.0.1:8000/`. MCP servers and model settings can be changed on the page ("MCP servers",
"Providers"). They are written to `~/.taw/mcp.json` and `~/.taw/provider.env` (never to the key file
`~/.taw/config.env`) and take effect without a restart; `TAW_WEB_CONFIG=off` turns that off. Off
loopback, `taw-api` requires `TAW_API_TOKEN`, and the page then asks for it. The container image runs the
task API; see the header of the [`Dockerfile`](https://github.com/JackZeng1057/trustworthy-agent-workspace/blob/master/Dockerfile).

</details>

<details>
<summary><b>Language</b></summary>

In the terminal, `taw lang zh` (or `/lang zh` in the chat) switches and remembers the choice in
`~/.taw/ui.json`; `--lang en` on any command applies to that run only, and `TAW_LANG=en|zh` wins over the
saved choice. With none of these, TAW follows the system locale (`LANG`): Chinese for `zh_*`, English
otherwise. The page has its own selector at the bottom of the sidebar: it is kept in the browser, follows
the browser's language on the first visit, and makes the server answer that page in the same language.
The language the model answers in is separate: it follows the language of each question.

</details>

<details>
<summary><b>All commands</b></summary>

Most terminal chat commands also run straight from the shell. `taw --help` lists them all:

```text
conversation  taw · taw -c (continue the latest chat) · taw -p QUESTION · taw --resume TASK
setup         taw init · taw doctor · taw probe [MODEL…] · taw config [show] · taw serve
              taw version · taw lang [en|zh]
tasks         taw task list | show | run | resume · taw ask QUESTION… · taw artifact show
              taw capsule pack TASK [PATH] | verify PATH | rerun MODEL PATH
file changes  taw action list | show | approve | reject | rollback ID
models, tools taw models · taw tools · taw provider list | add | detect | save | use | show | remove
              taw mcp status | add | add-readonly | remove
memory        taw memory list | add | approve | reject | forget
skills        taw skills list | yes | no | undo | on | off · taw packs · taw instructions · taw files
controlled    taw executor · taw shell run · taw browser check URL · taw agents run "A | B"
              taw media inspect FILE
enterprise    taw enterprise status | decide | token | audit export | audit verify
```

</details>

<details>
<summary><b>Teams and organizations</b></summary>

For a team, put an `enterprise.json` in `~/.taw`. Without the file nothing changes. With it:

- each person gets their own token and role, and tasks, tool calls, approvals, multi-agent runs and
  settings changes are checked against the role and the organization policy every time, with every
  decision recorded (`taw enterprise status | decide | token`);
- `taw enterprise audit export /abs/path.jsonl` appends tasks, approvals, browser and multi-agent runs and
  permission decisions to an owner-only, hash-chained JSON Lines file (ids, hashes and statuses, never
  question text, file contents or tool output); `taw enterprise audit verify` checks the chain;
- members can belong to teams (`"teams": ["finance"]`): `taw memory add --team finance` (or the memory
  page) shares a classified note that only that team sees and recalls, after approval of the exact text.
  Personal notes are kept per person: only their writer sees, decides and recalls them;
- industry packs add checked skills for one industry: `taw enterprise pack new kyc --industry banking >
  kyc.json` gives a sealed starter, `pack check kyc.json --seal` checks it offline, and `pack add`
  registers it when the person may `pack:register` and the policy lists the industry in
  `allowed_industries`.

</details>

## Contributing

Issues and pull requests are welcome. To get a working setup:

```bash
uv sync --all-extras                       # everything CI type-checks
uv run pytest tests_public                 # offline: a scripted model, no API key, no network, seconds
```

Before you open a pull request, run what CI runs:

```bash
uv run ruff format --check . && uv run ruff check . && uv run mypy && uv run python scripts/check_size.py && uv run pytest tests_public
```

House rules:

- **Keep files small.** At most 300 lines per file and 50 per function; CI checks this with
  `scripts/check_size.py`. Split by responsibility (`x.py` + `x_support.py`), not into fragments that
  call back into each other.
- **Keep rules out of the framework.** `domain/` imports no LangGraph, model SDK or web stack (Pydantic
  only).
- **Every safety rule has an offline test.** `tests_public/` drives the real runtime with a scripted
  model: approvals, the workspace boundary, untrusted-text fences, budgets, the audit chain, the API token.
  A change to one of those rules comes with a test that fails without it.
- **Every user-facing string is bilingual**, written as `t("English", "中文")` (`taw/i18n.py`;
  `web/src/i18n.ts` on the page). Prompts sent to the model stay in English.

The page is a Vue 3 + Vite + TypeScript app in `web/`. Its build is committed under
`src/taw/web/static/`, so running TAW needs no Node. To change it: `cd web && npm ci && npm run build`
(`npm run dev` serves it with the API forwarded to `taw-api` on port 8000), then commit the rebuilt files;
CI fails if they are stale.

## Security

TAW runs a model against your files, so a flaw in its approval, workspace boundary or sandbox rules is a
security bug. Please report one privately through
[GitHub's private vulnerability reporting](https://github.com/JackZeng1057/trustworthy-agent-workspace/security/advisories/new)
rather than in a public issue. Other bugs and ideas are welcome as
[issues](https://github.com/JackZeng1057/trustworthy-agent-workspace/issues).

## License and history

Apache-2.0. This Python implementation (formerly TAW-Py) replaced the TypeScript TAW 1.0 on 2026-11-13;
the TypeScript version is not published. Settings are named `TAW_*` (the old `TAW_PY_*` names still work)
and data lives in `~/.taw`.
