# TAW

Trustworthy Agent Workspace: a local, model-agnostic agent runtime orchestrated
with LangGraph. It keeps its own budgets, tool disclosure, large-result paging,
untrusted-content partitioning and context safety net rather than leaving them to the framework,
and measures each against plain LangGraph.

This Python implementation (formerly TAW-Py) replaced the TypeScript TAW 1.0 on 2026-11-13; the
TypeScript code is kept under the `v1.0.0-ts` tag and the `ts-archive` branch. Settings are named
`TAW_*` (the old `TAW_PY_*` names still work) and data lives in `~/.taw`.

Status: M0-M12 done (file changes with approval, reviewed memory, model routing, streamed answers;
skills, output checks, attachments, page settings, terminal commands; sandboxed commands, a controlled browser,
bounded multi-agent runs, work capsules; PDF attachments, Anthropic's native protocol, enterprise roles, audit
export, team memory, industry packs; the Vue web page). The private test suite talks to the real model
(DeepSeek); the public offline checks in `tests_public/` (below) need no key. Real evaluations compare TAW with plain LangGraph on the same model. On DeepSeek `deepseek-flash`
(2026-11-13): 14 everyday workspace tasks took 8 s and 7.6k input tokens on average against 17 s and
154k, all answered correctly; five tasks on a small Python service (fix a bug, add a feature, rename across
files, find a cause in an 8,000-line log, list every route) took 17 s and 41k against 20 s and 486k, all
graded correct by hidden tests. Plain LangGraph still uses fewer tokens where reading every file is cheap
(a bug fix or a feature in a tiny project: about half of TAW's).

## Run

```bash
uv sync --extra api --extra mcp            # add --extra models for local embedding/reranking
export TAW_PROVIDER_BASE_URL=https://api.deepseek.com TAW_API_KEY=... TAW_MODEL=deepseek-flash
uv run taw --workspace path/to/docs        # terminal chat: status line, Tab completion, /help
uv run taw -p "How long is ledger data kept?" --workspace path/to/docs   # one question, one answer
TAW_WORKSPACES=$PWD uv run taw-api      # web workspace at http://127.0.0.1:8000/, task API beside it
```

The agent can change files only through a proposal you approve: it shows the diff, you
decide, the write is read back and can be undone (`/actions`, `/rollback` in the terminal; the
"文件操作" page on the web; `taw action ...` for `taw -p --autonomy propose`).

Memory works the same way: the agent may suggest a note, and it takes effect only after you
say yes (`/memory`, `/remember`, `/forget`; the "记忆" page; `taw memory ...`).

Each task starts with the few skills that fit its request: five built-in packs, skills you
approved, and `SKILL.md` files in the workspace (`.agent/skills/<name>/SKILL.md`); `AGENT.md`,
`AGENTS.md` and `.agent/rules/*.md` are followed in every task there. New skills are proposals
until you approve them, and undoing a revision brings the previous one back (`/skills`,
`/instructions`, `/work`, `/research`, `/docs`; the "技能" page; `taw -p --skills --mode work`).

Before a task finishes its answer is checked: required text, length or JSON keys
(`taw -p --expect ... --min-chars ... --json-keys a,b`; `"output_checks"` in `POST /tasks`), and every
`path:start-end` citation against the file and what the task read. A failed check goes back to the
model once (`--check-citations`; on by default in the terminal and on the page).

List several models in `TAW_MODELS` and each task is routed to one: hard requirements first,
then a rule score, then measured results once a model has five runs of that kind (`/model`,
`/good`, `/bad`; `taw models`). With `TAW_ESCALATION_MODEL` set to one of them, tasks still start on the
cheaper default and only a retry after a failed answer check runs on the stronger model.

Before using a new endpoint, a relay above all, run `taw probe [model…]`: a few small real calls per
model (about 10k input tokens) check that it answers, reports token usage, calls a tool with the right
arguments, reads the tool's result and hits the prompt cache, and note settings that do not fit the
model (a Claude model over the OpenAI-compatible protocol loses its cache; a PDF sent to DeepSeek
through a relay is refused). The exit code is 1 when a check failed.

Several providers can be kept side by side as profiles in `~/.taw/providers/` (owner-only, keys
included): `taw provider save NAME` keeps the settings in force, `taw provider add NAME --base-url …
--model …` asks for a new key without echoing it, and `taw provider use NAME` (`/provider use` in the
terminal chat, the "Provider 配置" page) switches at once. A profile in force is complete on its own:
`config.env` then supplies no provider setting, so nothing of the previous provider carries over.
`taw -p … --provider NAME` and `taw probe --provider NAME` use one for that run only.

On the "Provider 配置" page each profile is a card, the one in use first. A card shows:

- who sees the requests sent through it: the model maker itself, a third party, or this computer;
- its last check;
- its calls, tokens, cache hits and latest failure over the last 30 days.

Each model call records the profile it went through, so these counts are per profile.

"+ 添加服务商" starts from a preset (DeepSeek, Anthropic, OpenAI, Kimi, GLM, 百炼, 硅基流动, OpenRouter,
Ollama, LM Studio, or a custom relay). The form previews the profile before saving, and the key is
write-only. Editing keeps the stored key, but a profile whose address changes needs its key again.

"检测" runs the `taw probe` checks on the profile's default model, about 10k input tokens, and keeps
the result on the card. Switches are logged, keys never, in `~/.taw/providers/history.jsonl`. The
profile in use cannot be deleted.

Small tasks stay small: the tools for writing files, keeping notes, saving skills and running commands are
shown only when the request asks for that kind of work (otherwise one short `more_tools` call brings them),
a small workspace's file list comes with the request, and CSV/TSV files get an exact `aggregate_table`
(sum, count, mean, min, max over matching rows). Workspace search answers at once by keyword while its
vector index is built in the background, then uses both; the slow reranker is off unless `TAW_RERANK=on`.

Claude models are reached through Anthropic's own protocol: install the optional SDK
(`uv sync --extra anthropic`) and set `TAW_MODEL_PROTOCOL=anthropic-native`; thinking blocks go back
unchanged within a task, and `TAW_ANTHROPIC_CACHE_TTL=1h` keeps the prompt cache for an hour.

For a team, put an `enterprise.json` in `~/.taw`: each person gets their own
token and role, and tasks, tool calls, approvals, multi-agent runs and settings changes are checked
against the role and the organization policy each time, with every decision recorded
(`taw enterprise status | decide | token`). Without the file nothing changes.
`taw enterprise audit export /abs/path.jsonl` appends tasks, approvals, browser and multi-agent runs
and permission decisions to an owner-only, hash-chained JSON Lines file (ids, hashes and statuses,
never question text, file contents or tool output); `taw enterprise audit verify` checks the chain.
Members can belong to teams (`"teams": ["finance"]`); `taw memory add --team finance` (or the memory
page) shares a classified note that only that team sees and recalls, after approval by the exact text.
With the file present, personal notes are kept per person: only their writer sees, decides and recalls them.
Industry packs add checked skills for one industry: `taw enterprise pack new kyc --industry banking > kyc.json`
gives a sealed starter, `pack check kyc.json --seal` checks it offline, and `pack add` registers it when the person may
`pack:register` and the policy lists the industry in `allowed_industries`.

To let the agent run your project's tests while it works, set the command in `TAW_TEST_COMMAND`
(for example `PYTHONPATH=. /path/to/venv/bin/python -m pytest -q`) and a place to run it: an image pinned by
digest in `TAW_TEST_OCI_IMAGE` (Docker or Podman), or `TAW_ALLOW_DEPRECATED_SANDBOX_EXEC=1` on macOS. The
`run_tests` tool then runs the tests the model names on a throwaway copy of the workspace, with no network
and no way to read your keys; the command itself is yours, never the repository's. The model can also
add up to three new test files to that copy only (`scratch_files`), to reproduce a bug before fixing it;
they never reach the workspace. With colima, keep the
workspace under your home folder, which is the only part the VM can see.

Answers are written to the terminal and the page as the model produces them; `TAW_STREAM=off`
turns that off.

Attach text files or images to a question (the paperclip on the page, `/attach` in the terminal,
`taw -p --attach FILE`); images go only to models listed in `TAW_MODELS_WITH_IMAGES`, PDFs only to those
in `TAW_MODELS_WITH_DOCUMENTS`. DeepSeek takes a PDF only by reference, so for it each PDF is uploaded once
to its Files API and cited by id, and the uploads are deleted when TAW exits (`TAW_PDF_UPLOAD=on|off|auto`;
`auto` does this for DeepSeek only). MCP servers and
model settings can be changed on the page ("MCP 服务", "Provider 配置"): they are written to
`~/.taw/mcp.json` and `~/.taw/provider.env` (never to the key file `~/.taw/config.env`) and take effect
without a restart; `TAW_WEB_CONFIG=off` turns that off.

Most terminal commands also run straight from the shell, as in TAW: `taw doctor`, `taw config show`,
`taw task list|show`, `taw artifact show`, `taw capsule pack|verify|rerun`, `taw tools`, `taw mcp`,
`taw skills`, `taw executor`, `taw shell run`, `taw browser check`, `taw agents`, `taw media inspect`,
`taw serve`, `taw -c` and more; `taw --help` lists them all.

The page is a Vue 3 + Vite + TypeScript app in `web/`; its build is committed under
`src/taw/web/static/`, so running TAW needs no Node. To change it: `cd web && npm ci && npm run build`
(`npm run dev` serves it with the API forwarded to `taw-api` on port 8000); restart `taw-api` afterwards.

Off loopback `taw-api` requires `TAW_API_TOKEN`; the page then asks for it.
MCP servers are read from `~/.taw/mcp.json` (`{"servers": {"name": {"command": ..., "args": [...]}}}`).
A server not marked `"read_only": true` may change another system, so read-only tasks are not offered
its tools, and every call of one waits for your approval like a file change: you see the exact
arguments, it runs once after you approve, and it cannot be undone.

Offline checks: `uv run pytest tests_public` (also run by CI) drives the real runtime with a scripted
model, no API key and no network: file changes and external calls wait for approval, an approval is
bound to one nonce, reads and writes stay in the workspace, untrusted text cannot close its fence,
a bounded budget stops a run, the audit chain catches edits, the API needs its token.
The container image runs the task API; see the header of the [`Dockerfile`](Dockerfile).
