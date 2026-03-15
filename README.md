# Maestro

Multi-Agent Engineering System for Task & Repository Orchestration.

Maestro is a self-hosted platform that automatically assigns coding tasks to LLM-powered agents, manages their execution in isolated workspaces, and tracks progress through a built-in issue tracker and real-time dashboard.

## Features

- **Self-hosted Issue Tracker** — Full REST API with projects, issues, comments, and FSM-based status transitions
- **Multi-LLM Support** — Claude, OpenAI, and OpenAI-compatible APIs (Ollama, etc.) with automatic fallback
- **Autonomous Agent Loop** — Agents read files, write code, run tests, create PRs, and update issues
- **Workspace Isolation** — Each issue gets a sandboxed directory with path containment validation
- **WORKFLOW.md** — Customizable agent behavior via YAML front matter + Jinja2 prompt templates with hot reload
- **Orchestrator** — Async polling loop with priority dispatch, retry with exponential backoff, stall detection
- **Dashboard** — Real-time web UI with overview stats, kanban board, agent monitoring, and token usage tracking

## Quick Start

```bash
# Clone and install
git clone <repo-url> && cd maestro
python3 -m pip install -e ".[dev]"

# Configure
cp .env.example .env
# Edit .env with your API keys

# Run
python3 -m uvicorn src.main:app --host 127.0.0.1 --port 8000

# Open dashboard
open http://localhost:8000
```

## Project Structure

```
maestro/
├── src/
│   ├── main.py                  # FastAPI entry point + lifespan
│   ├── config.py                # Configuration (maestro.yaml loader)
│   ├── tracker/
│   │   ├── models.py            # SQLAlchemy models (Project, Issue, Comment)
│   │   ├── schemas.py           # Pydantic request/response schemas
│   │   ├── api.py               # REST API router (12 endpoints)
│   │   └── client.py            # Async HTTP client for orchestrator
│   ├── llm/
│   │   ├── base.py              # LLMAdapter ABC + shared types
│   │   ├── claude.py            # Anthropic Claude adapter
│   │   ├── openai_adapter.py    # OpenAI / Ollama adapter
│   │   └── factory.py           # Adapter factory + fallback manager
│   ├── agent/
│   │   ├── tools.py             # 9 workspace-scoped agent tools
│   │   ├── runner.py            # Agentic loop (prompt → LLM → tools → repeat)
│   │   └── workpad.py           # Markdown progress reports
│   ├── orchestrator/
│   │   ├── core.py              # Main polling loop + dispatch + reconciliation
│   │   ├── dispatcher.py        # Priority sorting + eligibility checking
│   │   ├── workflow.py          # WORKFLOW.md parser (YAML + Jinja2)
│   │   └── workspace.py         # Per-issue workspace manager + hooks
│   └── dashboard/
│       ├── api.py               # Dashboard REST API + SSE streaming
│       └── frontend/
│           └── index.html       # Single-page dashboard UI
├── tests/
│   ├── conftest.py              # Test fixtures (in-memory SQLite)
│   ├── test_tracker.py          # Tracker API tests (12 tests)
│   ├── test_llm.py              # LLM adapter tests (14 tests)
│   ├── test_agent.py            # Agent tool tests (14 tests)
│   └── test_orchestrator.py     # Orchestrator tests (22 tests)
├── docs/
│   ├── setup.md                 # Detailed setup guide
│   ├── api-reference.md         # Full API documentation
│   └── architecture.md          # System architecture
├── maestro.yaml                 # Runtime configuration
├── WORKFLOW.md                  # Agent prompt template
├── .env.example                 # Environment variable template
├── pyproject.toml               # Python project definition
└── docker/
    └── Dockerfile.agent         # Agent sandbox image
```

## Configuration

### maestro.yaml

```yaml
llm:
  primary:
    provider: openai          # openai | claude | ollama | openai-compatible
    api_key: $OPENAI_API_KEY  # Supports $ENV_VAR resolution
    model: gpt-4o
    max_tokens: 8192

tracker:
  url: http://localhost:8000
  project_slug: my-project

workspace:
  root: ~/maestro-workspaces
  hooks:
    after_create: |
      echo "Workspace created"

agent:
  max_concurrent: 5
  max_turns: 30
  sandbox: workspace-only
  max_retry_backoff_ms: 300000
  stall_timeout_ms: 300000

polling:
  interval_ms: 30000
```

### WORKFLOW.md

Agent behavior is defined in `WORKFLOW.md` with YAML front matter and Jinja2 templates:

```markdown
---
agent:
  max_turns: 30
---
You are an autonomous coding agent working on {{ issue.identifier }}.

## Task
Title: {{ issue.title }}
Description: {{ issue.description }}

## Rules
1. Work inside the workspace directory only.
2. Run tests after making changes.
3. Create a branch named `agent/{{ issue.identifier }}-fix`.
```

Changes to `WORKFLOW.md` are hot-reloaded automatically.

## Issue Status Flow

```
todo → in_progress → human_review → merging → done
          ↓                ↓
        rework ←──────── rework
          ↓
       cancelled
```

## Testing

```bash
python3 -m pytest tests/ -v
```

62 tests covering tracker API, LLM adapters, agent tools, and orchestrator logic.

## Documentation

- [Setup Guide](docs/setup.md) — Installation, configuration, and running
- [API Reference](docs/api-reference.md) — Full REST API documentation
- [Architecture](docs/architecture.md) — System design and component interaction

## License

MIT
