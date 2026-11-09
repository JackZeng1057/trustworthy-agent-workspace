# TAW-Py

Trustworthy Agent Workspace, Python edition: a local, model-agnostic agent runtime orchestrated
with LangGraph. It ports the mechanisms TAW (TypeScript) built itself — budgets, tool
disclosure, large-result paging, untrusted-content partitioning and the context safety net —
and measures each against plain LangGraph.

Status: in development (M0-M4 done; local embedding and reranking models optional via the `models` extra). See [`agent.md`](agent.md) for scope, design and milestones.
