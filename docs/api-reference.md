# API Reference

Base URL: `http://localhost:8000`

## Tracker API

### Projects

#### `GET /api/v1/projects`
List all projects.

**Response:** `200 OK`
```json
[
  {
    "id": "uuid",
    "slug": "my-project",
    "name": "My Project",
    "description": "...",
    "issue_seq": 5,
    "created_at": "2024-01-01T00:00:00"
  }
]
```

#### `POST /api/v1/projects`
Create a project.

**Body:**
```json
{
  "slug": "my-project",
  "name": "My Project",
  "description": "Optional description"
}
```

**Response:** `201 Created`

#### `GET /api/v1/projects/{slug}`
Get project by slug.

**Response:** `200 OK` | `404 Not Found`

#### `GET /api/v1/projects/{slug}/issues`
List issues for a project.

**Query params:**
- `status` (optional): Filter by status (`todo`, `in_progress`, `human_review`, `merging`, `done`, `rework`, `cancelled`)

**Response:** `200 OK`

---

### Issues

#### `POST /api/v1/issues`
Create an issue. Identifier is auto-generated (e.g. `MY-PROJECT-001`).

**Body:**
```json
{
  "project_id": "uuid",
  "title": "Fix login bug",
  "description": "Users can't log in with special characters",
  "priority": 1,
  "assignee": "agent",
  "labels": "bug,auth"
}
```

**Response:** `201 Created`
```json
{
  "id": "uuid",
  "project_id": "uuid",
  "identifier": "MY-PROJECT-001",
  "title": "Fix login bug",
  "description": "...",
  "status": "todo",
  "priority": 1,
  "assignee": "agent",
  "labels": "bug,auth",
  "created_at": "2024-01-01T00:00:00",
  "updated_at": "2024-01-01T00:00:00"
}
```

#### `GET /api/v1/issues/{id}`
Get issue by ID.

#### `PATCH /api/v1/issues/{id}`
Update an issue. Status changes are FSM-enforced.

**Body (all fields optional):**
```json
{
  "title": "Updated title",
  "status": "in_progress",
  "priority": 2,
  "assignee": "agent",
  "labels": "bug"
}
```

**Valid status transitions:**
| From | Allowed To |
|------|-----------|
| `todo` | `in_progress`, `cancelled` |
| `in_progress` | `human_review`, `rework`, `cancelled` |
| `human_review` | `merging`, `rework`, `cancelled` |
| `merging` | `done`, `rework` |
| `rework` | `in_progress`, `cancelled` |

Invalid transitions return `400 Bad Request`.

#### `DELETE /api/v1/issues/{id}`
Delete an issue.

**Response:** `204 No Content`

---

### Comments

#### `GET /api/v1/issues/{id}/comments`
List comments on an issue.

#### `POST /api/v1/issues/{id}/comments`
Add a comment.

**Body:**
```json
{
  "body": "Progress update: tests passing",
  "author": "agent"
}
```

**Response:** `201 Created`

---

### Polling

#### `GET /api/v1/poll`
Polling endpoint for the orchestrator.

**Query params (required):**
- `project`: Project slug
- `status`: Issue status to poll (default: `todo`)

**Response:** `200 OK` — array of matching issues sorted by priority

---

## Dashboard API

#### `GET /api/v1/dashboard/state`
Full orchestrator state snapshot.

**Response:**
```json
{
  "status": "running",
  "uptime": "0d 2h 15m",
  "agents": {
    "active": 2,
    "queued": 1,
    "completed_today": 5
  },
  "llm": {
    "primary": "gpt-4o",
    "fallback": null,
    "tokens_today": {
      "input": 50000,
      "output": 20000,
      "estimated_cost_usd": 0.45
    }
  }
}
```

#### `GET /api/v1/dashboard/agents`
List running agents.

#### `GET /api/v1/dashboard/agents/{id}`
Agent detail with workspace path, turn count, token usage.

#### `GET /api/v1/dashboard/agents/{id}/logs`
SSE stream of agent events. Events include `session_started`, `tool_executed`, `turn_completed`, `turn_failed`, `finished`, `agent_finished`.

#### `GET /api/v1/dashboard/usage`
Token usage statistics and cost estimate.

#### `POST /api/v1/dashboard/refresh`
Manually trigger an orchestrator poll cycle.

---

## Health Check

#### `GET /health`
```json
{"status": "ok"}
```

## Dashboard UI

#### `GET /`
Serves the single-page dashboard HTML.
