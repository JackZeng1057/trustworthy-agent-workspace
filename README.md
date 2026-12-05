# TAW — Trustworthy Agent Workspace

**A local AI agent for your code and documents: it uses far fewer tokens, changes nothing without
your OK, and works with the model you choose.**

You point TAW at a folder. It reads, searches, answers and proposes changes there, from the terminal
or a web page. Everything runs on your machine and stays in `~/.taw`. The license is Apache-2.0, with no
account and no SaaS behind it.

> First release (`0.1.0`, alpha). The terminal and the web page speak English and Simplified Chinese: switch
> with `taw lang en|zh`, `/lang` in the chat, or the selector at the bottom of the page's sidebar
> ([Language](#language)).

![A real run on the web page: the agent proposes a change to invoice/totals.py and waits; nothing is written until "批准并写入" ("Approve and write" in English) is clicked.](media/approval.png)

## Why TAW

- **Fewer tokens, faster answers.** On the same model as plain LangGraph, TAW used about 20× fewer input
  tokens on everyday workspace tasks and about 12× fewer on coding tasks in a small project, and was
  faster on both. On a large repository (SWE-bench) the cost is about the same
  (numbers [below](#measured-not-claimed)).
- **You approve every change.** File edits, notes the agent wants to remember, new skills and calls to
  MCP servers that may change things are all proposals. You see the exact diff or arguments first. File
  writes are read back after you approve, and they can be undone.
- **Answers you can check.** Every `path:start-end` citation is checked against the file and against what
  the task actually read. A wrong citation goes back to the model once before you see the answer.
- **Any model.** OpenAI-compatible endpoints and Anthropic's native protocol, with presets for DeepSeek,
  Anthropic, OpenAI, Kimi, GLM, 百炼, 硅基流动, OpenRouter, Ollama and LM Studio. Several models can share
  the work, each task routed to the one that fits.
- **Built to be extended.** Drop a `SKILL.md` or an `AGENTS.md` into your project, connect MCP servers, or
  script it through `taw -p` and the task API.

## Quick start

Needs Python 3.12+. Node is not needed: the web page ships prebuilt.

```bash
git clone https://github.com/JackZeng1057/trustworthy-agent-workspace.git
cd trustworthy-agent-workspace
uv sync --extra api --extra mcp            # add --extra models for local embedding/reranking
```

No [uv](https://docs.astral.sh/uv/)? Plain pip works too (about a minute and a half on a fresh cache);
then drop `uv run` from the commands below, or run them as `.venv/bin/taw`:

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[api,mcp]"
source .venv/bin/activate                  # now `taw` and `taw-api` work directly
```

Point it at a model. Paste your API key when asked: TAW works out whose key it is (DeepSeek, 百炼,
Kimi, …), picks a model the key can call and switches to it when you press Enter:

```bash
uv run taw provider add                    # the key is not echoed and never lands in shell history
uv run taw doctor                          # shows the model, key source, workspace and optional tools
```

Prefer environment variables? `export TAW_PROVIDER_BASE_URL=https://api.deepseek.com TAW_API_KEY=...
TAW_MODEL=deepseek-flash` works the same for any OpenAI-compatible endpoint.

Then use it:

```bash
uv run taw --workspace path/to/project     # terminal chat: status line, Tab completion, /help
uv run taw -p "Where is the retry logic?" --workspace path/to/project   # one question, one answer
TAW_WORKSPACES=$PWD uv run taw-api         # web page at http://127.0.0.1:8000/, task API beside it
```

Trying a new endpoint, especially a relay? Run `uv run taw probe` first (see
[Models and providers](#models-and-providers)).

## Measured, not claimed

Real runs on DeepSeek `deepseek-flash` (2026-11-13). TAW and plain LangGraph used the same model on the
same tasks:

| Task set | TAW | Plain LangGraph | Correct |
| --- | --- | --- | --- |
| 14 everyday workspace tasks (average per task) | 8 s, 7.6k input tokens | 17 s, 154k | all, both |
| 5 tasks on a small Python service: fix a bug, add a feature, rename across files, find a cause in an 8,000-line log, list every route (average) | 17 s, 41k | 20 s, 486k | all, graded by hidden tests |

Where reading every file is cheap, for example a bug fix or a feature in a tiny project, plain LangGraph
still uses fewer tokens: about half of TAW's. These numbers are DeepSeek only.

On a large real repository the saving mostly disappears. On the 25 django tasks of SWE-bench Verified
Mini (2026-11-19, same model, neither side may run code, graded locally by the official rules), TAW
resolved 22 and plain LangGraph 21, at about the same cost: 211k against 238k input tokens per task, most
of it cached, about 1.5 US cents per task for both, 66 s against 62 s on average. Letting TAW run the
existing tests, or first write a test that reproduces the issue, did not resolve more across three
rounds (65 of 75 runs reading only, 67 of 75 reproducing first; 2026-12-05) and took about three times as long.

A second provider, Qwen (`qwen-plus` through 阿里云百炼, 2026-11-30): `taw probe` passed all five checks,
97% of a repeated request's input hit the cache, and on the small project above 4 of 5 edit tasks proposed
the right diff in 4–16 s; the fix was approved, written, read back, and the project's tests passed. The
fifth run found the cause but only described the fix: say "fix it" with `--mode work` (the "Edit files" mode on
the page) when you want the change itself. A local model through Ollama was tried too
(see [Local models](#local-models)).

Where the saving comes from: tools for writing, notes, skills and commands are shown only when a request
asks for that kind of work (otherwise one short `more_tools` call brings them). A small workspace's file
list comes with the request. Large tool results are stored aside and paged back in. Old read-only results
are folded away only when the context is nearly full. CSV/TSV files get an exact `aggregate_table` (sum,
count, mean, min, max over matching rows), so the model does not count by reading. Workspace search
answers at once by keyword while its vector index is built in the background, then uses both. On a
1,442-file project the first search indexes it in about 5 s, and each later one takes about 50 ms.
The slow reranker is off unless `TAW_RERANK=on`.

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

- `domain/` holds the rules (task contract, budget, approval policy, citation checks) and imports no
  framework or vendor SDK. LangGraph only runs the loop and keeps checkpoints.
- Everything with a side effect is a proposal: a file write, a call to an MCP server that may change
  things, a memory note, a new skill. The model cannot approve its own proposal; an approval is bound to
  the exact diff it was shown.
- Every event is stored, so a task stopped for approval or cut off midway resumes where it was.

## Guide

### Changes wait for you

The agent can change files only through a proposal you approve. It shows the diff and you decide. The
write is read back afterwards and can be undone (`/actions`, `/rollback` in the terminal; the "File changes"
page on the web; `taw action ...` for `taw -p --autonomy propose`).

MCP servers are read from `~/.taw/mcp.json` (`{"servers": {"name": {"command": ..., "args": [...]}}}`).
A server not marked `"read_only": true` may change another system. Read-only tasks are therefore not
offered its tools, and every call to one waits for your approval like a file change: you see the exact
arguments, it runs once after you approve, and it cannot be undone.

### Memory

The agent may suggest a note, and the note takes effect only after you say yes (`/memory`, `/remember`,
`/forget`; the "Memory" page; `taw memory ...`).

### Skills and project rules

Each task starts with the few skills that fit its request: five built-in packs, skills you approved, and
`SKILL.md` files in the workspace (`.agent/skills/<name>/SKILL.md`). `AGENT.md`, `AGENTS.md` and
`.agent/rules/*.md` are followed in every task there. New skills are proposals until you approve them,
and undoing a revision brings the previous one back (`/skills`, `/instructions`, `/work`, `/research`,
`/docs`; the "Skills" page; `taw -p --skills --mode work`).

### Checked answers

Before a task finishes, its answer is checked: required text, length or JSON keys
(`taw -p --expect ... --min-chars ... --json-keys a,b`; `"output_checks"` in `POST /tasks`), and every
`path:start-end` citation against the file and what the task read. A failed check goes back to the model
once. This is on by default in the terminal, on the page and for `taw -p` (`--no-check-citations`
turns it off there); the task API takes `"check_citations": true`.
A citation of a file the conversation never opened counts as failed: the model has to read it and
answer again, so a guess about a file's contents does not reach you as fact. Lines it did not read in a
file it did open are only noted, since an earlier turn may have shown them.

![The finished answer: each path:line it cites was checked against the file ("引用核对：4 处都对上了", all 4 citations match), with the run's model calls, tokens and cache hits underneath.](media/answer.png)

### Running your tests

To let the agent run your project's tests while it works, set the command in `TAW_TEST_COMMAND` (for
example `PYTHONPATH=. /path/to/venv/bin/python -m pytest -q`) and a place to run it: an image pinned by
digest in `TAW_TEST_OCI_IMAGE` (Docker or Podman), or `TAW_ALLOW_DEPRECATED_SANDBOX_EXEC=1` on macOS.

The `run_tests` tool then runs the tests the model names on a throwaway copy of the workspace, with no
network and no way to read your keys. The command itself is always yours, never the repository's. The
model can also add up to three new test files to that copy only (`scratch_files`), to reproduce a bug
before fixing it; they never reach the workspace. With colima, keep the workspace under your home folder,
the only part the VM can see.

### Models and providers

Which providers have been run for real (2026-11-30). TAW speaks the OpenAI-compatible protocol and
Anthropic's own, so any provider with one of them should work; only the rows marked tested have been:

| Provider | Status |
| --- | --- |
| DeepSeek | Tested: the full real-model suite, the benchmarks above, probe 5/5 |
| Qwen (阿里云百炼) | Tested: probe 5/5, real edit tasks, the full real-model suite (the tests that need DeepSeek's own endpoints are skipped) |
| Ollama (local) | Tested on an 8 GB M1: connects and calls tools; small models get edits wrong (see [Local models](#local-models)) |
| OpenAI, Anthropic, Kimi, GLM, 硅基流动, OpenRouter, LM Studio | Preset only, not run yet. Their known differences (where cached tokens and thinking are reported) are handled and covered by offline tests |

Some models write a tool call as plain JSON text instead of a real call; TAW reads that as the call when
the whole reply is the call and the tool was offered. Run `taw probe` on a new provider before relying on it.

List several models in `TAW_MODELS` and each task is routed to one: hard requirements first, then a rule
score, then measured results once a model has five runs of that kind (`/model`, `/good`, `/bad`;
`taw models`). With `TAW_ESCALATION_MODEL` set to one of them, tasks still start on the cheaper default,
and only a retry after a failed answer check runs on the stronger model.

Before using a new endpoint, a relay above all, run `taw probe [model…]`. It makes a few small real calls
per model (about 10k input tokens). They check that the model answers, reports token usage, calls a tool
with the right arguments, reads the tool's result and hits the prompt cache. The probe also notes
settings that do not fit the model: a Claude model over the OpenAI-compatible protocol loses its cache,
and a PDF sent to DeepSeek through a relay is refused. The exit code is 1 when a check failed.

Several providers can be kept side by side as profiles in `~/.taw/providers/` (owner-only, keys
included):

- `taw provider add [NAME]` asks for the key without echoing it and works out the rest: which maker
  the key belongs to, its address, and a default model from the models the key can call
  (`--base-url … --model …` to say them yourself). Then it asks whether to switch to the new
  profile now (`--use` or `--no-use` decides in a script). Left out, NAME is the maker's
  (`dashscope`, `deepseek`, …, numbered when taken). More on what it checks below;
- `taw provider detect` only says whose a key is, without saving it (`--check` to confirm and list
  its models);
- `taw provider save NAME` keeps the settings in force;
- `taw provider use NAME` (`/provider use` in the terminal chat, the "Providers" page) switches at once.

How a key is recognised: OpenAI (`sk-proj-`…), Anthropic (`sk-ant-`) and OpenRouter (`sk-or-v1-`) keys
name their maker, and only that maker is asked for its model list. DeepSeek, 百炼, Kimi, 智谱 and
硅基流动 keys only look alike, so TAW lists the official addresses it would ask (their free
`GET /models`, no tokens used, stopping at the first that accepts the key) and waits for your yes, in
the terminal or with "Agree and check" on the page. The key goes nowhere else and is never shown back.

When the key's shape names no maker, `taw provider add` shows a numbered list of makers, and only the
one you pick is asked. With `--base-url`, that address's model list is asked first, so a key it refuses
is not saved. Each prompt gives up after five minutes and saves nothing, so a forgotten prompt does not
stay open.

Each maker's own request rules come from its docs: OpenAI gets `max_completion_tokens` (its reasoning
models refuse `max_tokens`); `TAW_THINKING=on|off` turns thinking on or off with DeepSeek, 智谱 and
Kimi (`thinking.type`), 百炼 and 硅基流动 (`enable_thinking`) and OpenRouter (`reasoning.enabled`);
left empty, each model keeps its default. 百炼, Kimi, 智谱 and 硅基流动 have separate China and
international addresses, each with its own keys; both are presets.

A profile in force is complete on its own: `config.env` then supplies no provider setting, so nothing of
the previous provider carries over. `taw -p … --provider NAME` and `taw probe --provider NAME` use one
profile for that run only.

On the "Providers" page each profile is a card, the one in use first. A card shows:

- who sees the requests sent through it: the model maker itself, a third party, or this computer;
- its last check;
- its calls, tokens, cache hits and latest failure over the last 30 days.

Each model call records the profile it went through, so these counts are per profile.

"+ Add provider" starts from a preset or a custom relay. The form previews the profile before saving, and
the key is write-only. Editing keeps the stored key, but a profile whose address changes needs its key
again. "Check" runs the `taw probe` checks on the profile's default model (about 10k input tokens) and keeps
the result on the card. Switches are logged in `~/.taw/providers/history.jsonl`; keys never are. The
profile in use cannot be deleted.

Claude models are reached through Anthropic's own protocol: install the optional SDK
(`uv sync --extra anthropic`) and set `TAW_MODEL_PROTOCOL=anthropic-native`. Thinking blocks go back
unchanged within a task, and `TAW_ANTHROPIC_CACHE_TTL=1h` keeps the prompt cache for an hour.

### Local models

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

### Attachments and streaming

Attach text files or images to a question (the paperclip on the page, `/attach` in the terminal,
`taw -p --attach FILE`). Images go only to models listed in `TAW_MODELS_WITH_IMAGES`, PDFs only to those
in `TAW_MODELS_WITH_DOCUMENTS`. DeepSeek takes a PDF only by reference, so for it each PDF is uploaded once
to its Files API and cited by id, and the uploads are deleted when TAW exits (`TAW_PDF_UPLOAD=on|off|auto`;
`auto` does this for DeepSeek only).

Answers are written to the terminal and the page as the model produces them; `TAW_STREAM=off` turns that
off.

### Long tasks: sleep, the network and running out of credit

A task should not be lost because the computer slept, the Wi-Fi dropped or a provider ran out of
credit:

- **The computer stays awake while a task runs.** TAW holds off idle sleep for the length of a run only
  (`caffeinate -i` on macOS, `systemd-inhibit` on Linux, `SetThreadExecutionState` on Windows); the screen
  may still turn off. `taw doctor` shows whether it is on; `TAW_KEEP_AWAKE=off` turns it off.
- **Closing the lid pauses the task. It does not stop it.** On battery, macOS sleeps when the lid
  closes, whatever an app asks, and the same holds for other local coding agents. When the computer wakes,
  the task carries on from where it was. Measured on 2026-12-01: a task on Qwen ran for about 28 s after
  the lid closed, slept 2 min 37 s, and finished 50 s after the lid opened, with no retry and nothing
  lost. To keep running with the lid closed, use mains power with an external display, or run TAW on
  a machine that stays on.
- **A model call cut by the network is tried again**, after 2, 5, 15 and 30 s (about a minute in all,
  enough for Wi-Fi to come back after a wake). A refused key or a call that ran too long is not
  retried. Each retry is recorded as `model.retrying`.
- **A provider out of credit hands the task to another saved profile.** When the provider answers that the
  balance or quota is used up (HTTP 402, or its own wording such as "Insufficient Balance", "insufficient_quota",
  "Arrearage", "余额不足"), the same call goes to the default model of another profile in
  `~/.taw/providers/` that has a key, and new tasks start there for the next 30 minutes. Local profiles
  are not used for this. The page says so in orange in the task's steps and under the answer
  ("deepseek is out of credit; switched to qwen…"), and the terminal prints it with a `!`. The switch is recorded as
  `model.switched`, and every later call records the profile it went through, so you can see who was
  billed. A network retry shows as a step too. `TAW_PROVIDER_FALLBACK=off` makes the task fail
  instead.
- **A failure says what to do.** A refused key, a model the provider does not have, a request it will
  not take (an image to a model that cannot see), a lost network and a busy provider each come with
  their own advice under the error. Only the model's own failures (busy, refused, missing) make TAW
  route the next tasks to another model for five minutes; a refused request or a lost network does not.
- **A task runs in one process at a time.** The terminal and the page share `~/.taw`. A task running in
  one of them shows as running in the other, and resuming it there is refused instead of running it twice.

### Settings on the page

MCP servers and model settings can be changed on the page ("MCP servers", "Providers"). They are written
to `~/.taw/mcp.json` and `~/.taw/provider.env` (never to the key file `~/.taw/config.env`) and take effect
without a restart; `TAW_WEB_CONFIG=off` turns that off. Off loopback, `taw-api` requires `TAW_API_TOKEN`,
and the page then asks for it.

### Language

The terminal and the page speak English and Simplified Chinese. In the terminal, `taw lang zh` (or `/lang zh`
in the chat) switches and remembers the choice in `~/.taw/ui.json`; `--lang en` on any command applies to
that run only, and `TAW_LANG=en|zh` wins over the saved choice. With none of these, TAW follows the system
locale (`LANG`): Chinese for `zh_*`, English otherwise. The page has its own selector at the bottom of the
sidebar: it is kept in the browser, follows the browser's language on the first visit, and makes the
server answer that page in the same language. The language the model answers in is separate: it follows
the language of each question.

### Commands

Most terminal commands also run straight from the shell: `taw init`, `taw doctor`, `taw config show`,
`taw task list|show`, `taw artifact show`, `taw capsule pack|verify|rerun`, `taw tools`, `taw mcp`,
`taw skills`, `taw executor`, `taw shell run`, `taw browser check`, `taw agents`, `taw media inspect`,
`taw serve`, `taw -c` and more; `taw --help` lists them all.

### Teams and organizations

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

## Contributing

Offline checks: `uv run pytest tests_public` (also run by CI) drives the real runtime with a scripted
model, with no API key and no network. They cover these rules: file changes and external calls wait for
approval, an approval is bound to one nonce, reads and writes stay in the workspace, untrusted text
cannot close its fence, a bounded budget stops a run, the audit chain catches edits, and the API needs
its token.

The page is a Vue 3 + Vite + TypeScript app in `web/`. Its build is committed under
`src/taw/web/static/`, so running TAW needs no Node. To change it: `cd web && npm ci && npm run build`
(`npm run dev` serves it with the API forwarded to `taw-api` on port 8000), then restart `taw-api`.

The container image runs the task API; see the header of the [`Dockerfile`](Dockerfile).

## Security

TAW runs a model against your files, so a flaw in its approval, workspace boundary or sandbox rules is a
security bug. Please report one privately through
[GitHub's private vulnerability reporting](https://github.com/JackZeng1057/trustworthy-agent-workspace/security/advisories/new)
rather than in a public issue. Other bugs and ideas are welcome as
[issues](https://github.com/JackZeng1057/trustworthy-agent-workspace/issues).

## History

This Python implementation (formerly TAW-Py) replaced the TypeScript TAW 1.0 on 2026-11-13. The
TypeScript version is not published. Settings are named `TAW_*`
(the old `TAW_PY_*` names still work) and data lives in `~/.taw`.
