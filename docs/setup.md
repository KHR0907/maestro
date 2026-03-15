# Setup Guide

## Requirements

- Python 3.12+
- Git
- (Optional) GitHub CLI (`gh`) for PR creation

## Installation

```bash
# Clone
git clone <repo-url>
cd maestro

# Install (with dev dependencies)
python3 -m pip install -e ".[dev]"
```

## Environment Variables

```bash
cp .env.example .env
```

Edit `.env`:

```bash
# LLM API Keys (at least one required)
ANTHROPIC_API_KEY=sk-ant-xxxxx
OPENAI_API_KEY=sk-xxxxx

# GitHub (for PR creation)
GITHUB_TOKEN=ghp_xxxxx
```

## Configuration

### maestro.yaml

| Section | Key | Default | Description |
|---------|-----|---------|-------------|
| `llm.primary` | `provider` | — | `openai`, `claude`, `ollama`, `openai-compatible` |
| `llm.primary` | `api_key` | — | API key (supports `$ENV_VAR`) |
| `llm.primary` | `model` | — | Model name (e.g. `gpt-4o`, `claude-sonnet-4-20250514`) |
| `llm.primary` | `max_tokens` | `4096` | Max output tokens per LLM call |
| `llm.primary` | `base_url` | — | Custom endpoint for Ollama/compatible |
| `llm.fallback` | (same as primary) | — | Fallback LLM on retriable errors |
| `tracker` | `url` | `http://localhost:8000` | Tracker API base URL |
| `tracker` | `project_slug` | — | Default project to poll |
| `workspace` | `root` | `~/maestro-workspaces` | Base directory for agent workspaces |
| `workspace.hooks` | `after_create` | — | Shell command after workspace creation |
| `workspace.hooks` | `before_run` | — | Shell command before agent starts |
| `workspace.hooks` | `after_run` | — | Shell command after agent finishes |
| `workspace.hooks` | `before_remove` | — | Shell command before workspace cleanup |
| `agent` | `max_concurrent` | `5` | Maximum simultaneous agents |
| `agent` | `max_turns` | `30` | Max LLM turns per agent run |
| `agent` | `sandbox` | `workspace-only` | Sandbox mode |
| `agent` | `max_retry_backoff_ms` | `300000` | Max retry backoff (5 min) |
| `agent` | `stall_timeout_ms` | `300000` | Kill agent after no events (5 min) |
| `polling` | `interval_ms` | `30000` | Poll interval (30 sec) |
| `server` | `host` | `127.0.0.1` | Server bind address |
| `server` | `port` | `8000` | Server port |

API keys support environment variable resolution: `$OPENAI_API_KEY` is replaced with the value of that env var.

### WORKFLOW.md

The agent prompt template. YAML front matter for config overrides, Jinja2 body for the prompt.

Available template variables:
- `{{ issue.identifier }}` — e.g. `PROJ-001`
- `{{ issue.title }}` — Issue title
- `{{ issue.description }}` — Issue description
- `{{ attempt }}` — Retry attempt number (starts at 1)

Hot-reloaded: edit the file while running and changes take effect on the next dispatch.

## Running

### Development

```bash
python3 -m uvicorn src.main:app --host 127.0.0.1 --port 8000 --reload
```

### Production

```bash
python3 -m uvicorn src.main:app --host 0.0.0.0 --port 8000 --workers 1
```

Note: Use `--workers 1` because the orchestrator runs as an in-process background task.

### Docker

```bash
docker build -f docker/Dockerfile.agent -t maestro-agent .
docker run -p 8000:8000 --env-file .env maestro-agent
```

## Dashboard

Open `http://localhost:8000` after starting the server.

Tabs:
- **Overview** — Active agents, queue, retry status, LLM info
- **Issues** — Kanban board with status columns
- **Agents** — Detailed agent table with live log streaming
- **Usage** — Token counts and cost estimates

Create projects and issues directly from the dashboard UI using the "New Project" and "New Issue" buttons.

## Testing

```bash
# All tests
python3 -m pytest tests/ -v

# Specific module
python3 -m pytest tests/test_tracker.py -v
python3 -m pytest tests/test_agent.py -v
```

## Workflow

1. Create a project via API or dashboard
2. Create issues with status `todo`
3. Orchestrator polls for `todo`/`rework` issues
4. Issues are dispatched to agents by priority
5. Agents work autonomously: code, test, create PR
6. Issues move to `human_review` for manual approval
7. Approve → `merging` → `done`, or reject → `rework` for another attempt
