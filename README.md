# TAW-Py

Trustworthy Agent Workspace, Python edition: a local, model-agnostic agent runtime orchestrated
with LangGraph. It ports the mechanisms TAW (TypeScript) built itself — budgets, tool
disclosure, large-result paging, untrusted-content partitioning and the context safety net —
and measures each against plain LangGraph.

Status: M0-M5 done. See [`agent.md`](agent.md) for scope, design, milestones and measured results.

## Run

```bash
uv sync --extra api --extra mcp            # add --extra models for local embedding/reranking
export TAW_PROVIDER_BASE_URL=https://api.deepseek.com TAW_API_KEY=... TAW_MODEL=deepseek-flash
uv run taw -p "How long is ledger data kept?" --workspace path/to/docs
TAW_PY_API_TOKEN=change-me TAW_PY_WORKSPACES=$PWD uv run taw-api   # task API on 127.0.0.1:8000
```

MCP servers are read from `~/.taw-py/mcp.json` (`{"servers": {"name": {"command": ..., "args": [...]}}}`).
The container image runs the task API; see the header of the [`Dockerfile`](Dockerfile).
