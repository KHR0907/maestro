# Architecture

## Overview

Maestro runs as a single Python process with three layers:

```
┌──────────────────────────────────────────────┐
│                  FastAPI Server               │
│  ┌────────────┐  ┌────────────┐  ┌────────┐ │
│  │ Tracker API │  │ Dashboard  │  │ Health │ │
│  │ /api/v1/*  │  │ /api/v1/   │  │  /     │ │
│  │            │  │ dashboard/*│  │        │ │
│  └─────┬──────┘  └─────┬──────┘  └────────┘ │
│        │               │                     │
│  ┌─────┴───────────────┴──────────────────┐  │
│  │           Orchestrator (background)     │  │
│  │  poll → reconcile → dispatch → monitor  │  │
│  └─────┬──────────────┬───────────────────┘  │
│        │              │                      │
│  ┌─────┴──────┐ ┌─────┴──────┐              │
│  │ Agent Loop │ │ Agent Loop │  ...          │
│  │ (asyncio)  │ │ (asyncio)  │              │
│  └────────────┘ └────────────┘              │
└──────────────────────────────────────────────┘
```

## Components

### Tracker (`src/tracker/`)

Self-hosted issue tracker replacing external services like Linear/Jira.

- **models.py** — SQLAlchemy async models: `Project`, `Issue`, `Comment`
  - SQLite via aiosqlite (production: PostgreSQL)
  - Issue identifier auto-generated: `{SLUG}-{SEQ:03d}`
  - Status FSM with `VALID_TRANSITIONS` enforced at API level
- **schemas.py** — Pydantic v2 schemas for request validation and response serialization
- **api.py** — FastAPI router with 12 endpoints (CRUD + polling)
- **client.py** — `TrackerClient` async HTTP client used by the orchestrator

### LLM Layer (`src/llm/`)

Adapter pattern for multiple LLM providers.

- **base.py** — `LLMAdapter` ABC defining the interface:
  - `chat(messages, tools)` → `LLMResponse`
  - `format_tools(tool_defs)` → provider-specific format
  - `parse_tool_calls(response)` → unified `ToolCall` list
  - Shared types: `Message`, `ToolDef`, `ToolCall`, `TokenUsage`, `LLMResponse`
- **claude.py** — Anthropic Claude adapter (system prompt extraction, `tool_use` blocks)
- **openai_adapter.py** — OpenAI adapter (also works for Ollama via `base_url`)
- **factory.py** — `create_adapter()` factory + `LLMManager` with fallback chain
  - Retriable errors: 429, 500, 502, 503, timeouts
  - Falls back to secondary LLM on retriable errors

### Agent (`src/agent/`)

Autonomous coding agents that execute in isolated workspaces.

- **tools.py** — 9 tools, all workspace-scoped:
  - `run_command` — shell execution with timeout
  - `read_file`, `write_file` — file I/O with path validation
  - `search_files`, `list_files` — code navigation
  - `git_operations` — git commands
  - `create_pr` — GitHub PR via `gh` CLI
  - `update_issue` — tracker status/comment updates
  - `run_tests` — test execution
  - Path containment: all paths must resolve within workspace root
- **runner.py** — `AgentRunner` agentic loop:
  1. Send system prompt + issue context to LLM
  2. LLM responds with text and/or tool calls
  3. Execute tool calls, collect results
  4. Feed results back as tool_result messages
  5. Repeat until LLM stops calling tools or max_turns reached
  6. Post workpad summary as issue comment
- **workpad.py** — Markdown progress reports (changes, test results, PR link)

### Orchestrator (`src/orchestrator/`)

Manages the lifecycle of agent runs.

- **core.py** — `Orchestrator` class with main loop:
  ```
  while running:
    sleep(polling_interval)
    reconcile()    # Check tracker for state changes, detect stalls
    load_workflow() # Hot-reload WORKFLOW.md
    fetch_candidates() # Poll tracker for todo + rework issues
    select_eligible()  # Filter by running/claimed/concurrency
    dispatch()     # Launch agent tasks
  ```
  - State tracking: running agents, claimed issues, retry attempts, token totals
  - Retry: exponential backoff `min(10000 * 2^(attempt-1), max_backoff)`
  - Stall detection: kill agents with no events for > `stall_timeout_ms`
- **dispatcher.py** — Candidate selection:
  - Sort: priority ASC, created_at ASC, identifier ASC (null priority last)
  - Eligibility: not terminal, not running, not claimed, concurrency slots available
- **workflow.py** — `WorkflowLoader`:
  - Parses YAML front matter + Jinja2 prompt body from WORKFLOW.md
  - Hot reload on every poll cycle
  - Falls back to last known good config on parse errors
- **workspace.py** — `WorkspaceManager`:
  - Creates per-issue directories under `workspace.root`
  - Key sanitization: `[A-Za-z0-9._-]` only
  - Lifecycle hooks: `after_create`, `before_run`, `after_run`, `before_remove`
  - Cleanup on hook failure

### Dashboard (`src/dashboard/`)

- **api.py** — REST endpoints for orchestrator state + SSE log streaming
- **frontend/index.html** — Single-page app (no build step):
  - Dark theme, 4 tabs: Overview, Issues, Agents, Usage
  - 5-second auto-refresh polling
  - SSE log streaming for individual agents
  - Modal forms for creating projects and issues

## Data Flow

```
1. User creates issue (API or dashboard)
   POST /api/v1/issues  →  Issue(status=todo)

2. Orchestrator polls
   GET /api/v1/poll?project=slug&status=todo  →  [issues]

3. Dispatch
   Orchestrator → update issue to in_progress
                → create workspace
                → render WORKFLOW.md prompt
                → launch AgentRunner as asyncio task

4. Agent loop
   AgentRunner → LLM.chat(prompt + tools)
              → execute tool calls (in workspace)
              → feed results back to LLM
              → repeat until done
              → post workpad comment
              → create PR
              → update issue to human_review

5. Human review
   Developer reviews PR → approve → merging → done
                        → reject → rework (orchestrator retries)
```

## Database

SQLite (aiosqlite) by default. Tables:

| Table | Key Columns |
|-------|------------|
| `projects` | id, slug, name, issue_seq |
| `issues` | id, project_id, identifier, title, status, priority |
| `comments` | id, issue_id, body, author |

All IDs are UUIDs. Timestamps are auto-managed.

## Concurrency Model

- FastAPI handles HTTP requests via async/await
- Orchestrator runs as a background `asyncio.Task` started in the app lifespan
- Each agent runs as a separate `asyncio.Task`
- `max_concurrent` controls the number of simultaneous agent tasks
- No threads or multiprocessing — pure asyncio
