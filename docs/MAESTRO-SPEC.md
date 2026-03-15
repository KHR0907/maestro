# MAESTRO

**Multi-Agent Engineering System for Task & Repository Orchestration**

> Technical Specification & Implementation Plan v1.0 — 2026.03.16
>
> OpenAI Symphony SPEC.md 기반 | Multi-LLM 지원 + 자체 이슈 트래커 + 커스텀 오케스트레이터

---

## 목차

1. [프로젝트 개요](#1-프로젝트-개요)
2. [시스템 아키텍처](#2-시스템-아키텍처)
3. [자체 이슈 트래커 (Linear 대체)](#3-자체-이슈-트래커-linear-대체)
4. [멀티 LLM 어댑터](#4-멀티-llm-어댑터)
5. [에이전트 시스템](#5-에이전트-시스템)
6. [오케스트레이터](#6-오케스트레이터)
7. [대시보드 및 모니터링](#7-대시보드-및-모니터링)
8. [보안 고려사항](#8-보안-고려사항)
9. [구현 계획](#9-구현-계획)
10. [타임라인](#10-타임라인)
11. [프로젝트 디렉토리 구조](#11-프로젝트-디렉토리-구조)
12. [성공 기준](#12-성공-기준)

---

## 1. 프로젝트 개요

### 1.1 문제 정의

OpenAI Symphony는 강력한 자율 코딩 오케스트레이션 시스템이지만, 다음과 같은 제한이 있다:

- **OpenAI Codex만 지원** — Claude, Gemini, 로컬 LLM 등 다른 모델 사용 불가
- **Linear 전용** — 유료 외부 서비스 의존, 커스터마이징 불가
- **Elixir/OTP 기반** — 팀 내 Elixir 경험이 없으면 유지보수 어려움

### 1.2 해결책: Maestro

Maestro는 Symphony의 SPEC.md 아키텍처를 계승하면서 다음을 해결한다:

- **API Key 기반 멀티 LLM 지원** (Claude, OpenAI, Gemini, Ollama 등)
- **자체 이슈 트래커** (Linear 대체, 자체 호스팅)
- **Python asyncio 기반 오케스트레이터** (유지보수 용이)
- **샌드박스 내 에이전트 실행** (보안)
- **웹 대시보드 및 REST API** (모니터링)

### 1.3 프로젝트 명칭

**Maestro** = **M**ulti-**A**gent **E**ngineering **S**ystem for **T**ask & **R**epository **O**rchestration

---

## 2. 시스템 아키텍처

### 2.1 전체 구조

```
┌──────────────────────────────────────────────────────────────┐
│                        MAESTRO                                │
├──────────────┬──────────────┬──────────────┬─────────────────┤
│   Tracker    │ Orchestrator │ Agent Runner │   Dashboard     │
│  (이슈 관리)  │  (작업 배분)   │  (LLM 세션)   │   (웹 UI)       │
├──────────────┴──────┬───────┴──────────────┴─────────────────┤
│                     │                                         │
│   ┌─────────────────┴─────────────────┐                      │
│   │         LLM Adapter Layer         │                      │
│   ├─────────┬─────────┬───────┬───────┤                      │
│   │ Claude  │ OpenAI  │Gemini │Ollama │                      │
│   └─────────┴─────────┴───────┴───────┘                      │
├──────────────────────────────────────────────────────────────┤
│              Workspace Manager (격리된 작업 공간)               │
└──────────────────────────────────────────────────────────────┘
```

### 2.2 모듈 구성

| 모듈 | 역할 | 대응 Symphony 계층 |
|------|------|-------------------|
| Tracker | 이슈 트래커 폴링 및 상태 관리 | Tracker Adapter |
| Orchestrator | 작업 배분, 재시도, 동시성 제어 | Orchestrator |
| Workspace | 이슈별 격리된 작업 공간 관리 | Workspace Manager |
| Agent Runner | LLM 세션 실행 및 도구 처리 | Agent Session |
| LLM Adapter | 멀티 LLM 통합 인터페이스 | **(신규)** |
| Dashboard | 웹 UI + REST API | Observability |

### 2.3 모듈 의존 관계

```
Tracker (폴링) → Orchestrator (판단) → Workspace (생성) → Agent Runner (실행)
                     ↑                                       ↓
                 Dashboard (모니터링)                   LLM Adapter (호출)
```

### 2.4 기술 스택

| 영역 | 기술 | 선택 이유 |
|------|------|----------|
| 언어 | Python 3.12+ | LLM SDK 최고 지원, 생태계 방대 |
| 비동기 런타임 | asyncio + aiohttp | 동시 에이전트 관리에 적합 |
| 웹 프레임워크 | FastAPI | 빠른 개발, 자동 API 문서화 |
| 데이터베이스 | SQLite → PostgreSQL | 시작은 가볍게, 확장은 유연하게 |
| 웹 UI | React + Tailwind | 모던 대시보드 |
| ORM | SQLAlchemy + Alembic | 마이그레이션 관리 |
| 테스트 | pytest + pytest-asyncio | 비동기 테스트 지원 |
| 컨테이너 | Docker | 에이전트 샌드박스용 |

---

## 3. 자체 이슈 트래커 (Linear 대체)

### 3.1 설계 목표

- Symphony Tracker 계층과 동일한 인터페이스 제공
- 상태 기반 워크플로우 지원 (FSM)
- REST API + 선택적 웹 UI
- 외부 서비스 의존 없음 (100% 자체 호스팅)

### 3.2 데이터 모델

#### 3.2.1 Project

| 필드 | 타입 | 설명 |
|------|------|------|
| id | UUID (PK) | 고유 식별자 |
| name | VARCHAR(255) | 프로젝트 이름 |
| slug | VARCHAR(100) UNIQUE | URL 슬러그 (maestro-core 등) |
| repo_url | VARCHAR(500) | Git 레포지토리 URL |
| default_branch | VARCHAR(100) | 기본 브랜치 (main) |
| created_at | TIMESTAMP | 생성일 |

#### 3.2.2 Issue

| 필드 | 타입 | 설명 |
|------|------|------|
| id | UUID (PK) | 고유 식별자 |
| project_id | UUID (FK) | 소속 프로젝트 |
| identifier | VARCHAR(20) UNIQUE | PROJ-001 형식 식별자 |
| title | VARCHAR(500) | 이슈 제목 |
| description | TEXT | 이슈 상세 설명 |
| status | ENUM | todo / in_progress / human_review / merging / done / rework / cancelled |
| priority | INTEGER (0-4) | 0=없음, 1=긴급, 2=높음, 3=보통, 4=낮음 |
| assignee | VARCHAR(100) | 담당자 (에이전트 ID 또는 사람) |
| labels | JSON ARRAY | 라벨 목록 |
| created_at | TIMESTAMP | 생성일 |
| updated_at | TIMESTAMP | 최종 수정일 |

#### 3.2.3 Comment

| 필드 | 타입 | 설명 |
|------|------|------|
| id | UUID (PK) | 고유 식별자 |
| issue_id | UUID (FK) | 소속 이슈 |
| body | TEXT | 코멘트 본문 (Markdown) |
| author | VARCHAR(100) | 작성자 (에이전트 or 사람) |
| created_at | TIMESTAMP | 생성일 |

### 3.3 이슈 상태 머신 (FSM)

```
todo ──────────────────────────────────────────── cancelled
  │                                                  ↑
  │ (에이전트 배정)                                     │
  ▼                                                  │
in_progress ──────────────────────────────────── cancelled
  │
  │ (에이전트 완료)
  ▼
human_review
  │         │
  │(승인)   │(반려)
  ▼         ▼
merging    rework ──→ in_progress
  │
  ▼
done
```

**상태 전이 규칙:**

- `todo → in_progress`: 오케스트레이터가 에이전트를 배정할 때
- `in_progress → human_review`: 에이전트가 PR을 생성하고 작업 완료를 선언할 때
- `in_progress → cancelled`: 사람이 수동으로 취소할 때
- `human_review → merging`: 사람이 PR을 승인할 때
- `human_review → rework`: 사람이 수정을 요청할 때
- `rework → in_progress`: 에이전트가 수정 작업을 시작할 때
- `merging → done`: PR이 성공적으로 머지되었을 때
- `human_review`는 에이전트가 우회할 수 없음 (FSM에서 강제)

### 3.4 REST API 엔드포인트

| 메서드 | 경로 | 설명 |
|--------|------|------|
| GET | `/api/v1/projects` | 프로젝트 목록 |
| POST | `/api/v1/projects` | 프로젝트 생성 |
| GET | `/api/v1/projects/:slug` | 프로젝트 상세 |
| GET | `/api/v1/projects/:slug/issues` | 이슈 목록 (?status=todo 필터) |
| POST | `/api/v1/issues` | 이슈 생성 |
| GET | `/api/v1/issues/:id` | 이슈 상세 |
| PATCH | `/api/v1/issues/:id` | 이슈 수정 (상태, 제목, 설명 등) |
| DELETE | `/api/v1/issues/:id` | 이슈 삭제 |
| GET | `/api/v1/issues/:id/comments` | 코멘트 목록 |
| POST | `/api/v1/issues/:id/comments` | 코멘트 추가 |
| GET | `/api/v1/poll?project=:slug&status=todo` | 오케스트레이터용 폴링 엔드포인트 |

### 3.5 웹 UI (선택적, Phase 4)

- 칸반 보드 뷰 (todo / in_progress / review / done 컬럼)
- 이슈 상세 페이지 (코멘트 타임라인 포함)
- 드래그 & 드롭으로 상태 변경
- 에이전트 로그 실시간 뷰어

---

## 4. 멀티 LLM 어댑터

### 4.1 설계 원칙

- 단일 인터페이스로 모든 LLM 프로바이더 추상화
- API Key만으로 설정 (opencode 스타일)
- Tool Calling(Function Calling) 포맷 자동 변환
- 스트리밍 / 비스트리밍 모두 지원
- 폴백 체인 (1차 LLM 실패 시 2차 LLM 자동 전환)

### 4.2 지원 프로바이더

| 프로바이더 | SDK / 접속 방식 | 지원 모델 (예시) |
|-----------|----------------|-----------------|
| Anthropic (Claude) | anthropic Python SDK | claude-sonnet-4-20250514, claude-opus-4-20250514 |
| OpenAI | openai Python SDK | gpt-4o, o3, codex |
| Google (Gemini) | google-genai SDK | gemini-2.5-pro, gemini-2.5-flash |
| Ollama (로컬) | OpenAI 호환 API | llama3, codestral, deepseek-coder |
| OpenAI 호환 | openai SDK (base_url 변경) | Together, Groq, DeepSeek 등 |

### 4.3 설정 파일 (maestro.yaml)

```yaml
llm:
  primary:
    provider: claude
    api_key: $ANTHROPIC_API_KEY
    model: claude-sonnet-4-20250514
    max_tokens: 8192
  fallback:                              # 선택적
    provider: openai
    api_key: $OPENAI_API_KEY
    model: gpt-4o

tracker:
  url: http://localhost:8000              # 자체 트래커 주소
  project_slug: my-project

workspace:
  root: ~/maestro-workspaces
  hooks:
    after_create: |
      git clone git@github.com:me/repo.git .

agent:
  max_concurrent: 5
  max_turns: 30
  sandbox: docker                         # docker | workspace-only | none
```

### 4.4 어댑터 인터페이스

```python
class LLMAdapter(ABC):
    """모든 LLM 프로바이더의 공통 인터페이스"""

    @abstractmethod
    async def chat(self, messages: list, tools: list = None) -> LLMResponse:
        """메시지를 보내고 응답을 받는다"""
        pass

    @abstractmethod
    async def chat_stream(self, messages: list, tools: list = None) -> AsyncIterator[LLMChunk]:
        """스트리밍 응답"""
        pass

    @abstractmethod
    def format_tools(self, tools: list[ToolDef]) -> list:
        """내부 통합 포맷 → 프로바이더 고유 포맷 변환"""
        pass

    @abstractmethod
    def parse_tool_calls(self, response: Any) -> list[ToolCall]:
        """프로바이더 응답에서 도구 호출 파싱"""
        pass

    def get_usage(self) -> TokenUsage:
        """토큰 사용량 반환"""
        pass
```

**포맷 변환 예시:**

내부 통합 포맷의 도구 정의를 각 프로바이더 고유 포맷으로 변환한다. 예를 들어 Claude는 `input_schema`, OpenAI는 `parameters` 필드를 사용하는데, 이 차이를 어댑터가 추상화한다.

### 4.5 토큰 사용량 추적

LLM API 비용을 관리하기 위해 에이전트별 / 이슈별 토큰 사용량을 기록한다:

- 이슈당 input/output 토큰 수 누적
- 에이전트당 총 비용 추정치 표시
- 일일/주간 비용 제한 설정 가능

### 4.6 폴백 체인

```
요청 → Primary LLM (Claude)
         │
         ├─ 성공 → 응답 반환
         │
         └─ 실패 (타임아웃, 429, 500 등)
              │
              ▼
         Fallback LLM (OpenAI)
              │
              ├─ 성공 → 응답 반환
              │
              └─ 실패 → 에러 반환 + 재시도 큐
```

---

## 5. 에이전트 시스템

### 5.1 에이전트 실행 흐름

1. 오케스트레이터가 트래커에서 `todo` 이슈를 발견
2. 이슈별 워크스페이스 디렉토리 생성 및 `git clone` 실행
3. 이슈 정보 + `WORKFLOW.md` 템플릿으로 프롬프트 구성
4. LLM Adapter를 통해 선택된 모델에 프롬프트 전송
5. LLM이 Tool Call 반환 → 샌드박스 내에서 실행 → 결과 반환
6. 4~5 반복 (`max_turns`까지)
7. 에이전트가 작업 완료 판단 → PR 생성 → 이슈 상태 `human_review`로 변경
8. 사람이 승인 → `merging` → `done` / 반려 → `rework` → `in_progress`로 복귀

### 5.2 에이전트 도구 (Tools)

| 도구 이름 | 설명 | 샌드박스 |
|----------|------|---------|
| `run_command` | 워크스페이스 내 셸 명령어 실행 | 워크스페이스 안에서만 실행 |
| `read_file` | 파일 내용 읽기 | 워크스페이스 내 경로만 허용 |
| `write_file` | 파일 생성/수정 | 워크스페이스 내 경로만 허용 |
| `search_files` | 파일 검색 (grep/ripgrep) | 워크스페이스 내 |
| `list_files` | 디렉토리 목록 | 워크스페이스 내 |
| `git_operations` | git add, commit, push, branch | 워크스페이스 내 |
| `create_pr` | GitHub PR 생성 (gh CLI) | 인터넷 접근 필요 |
| `update_issue` | 이슈 상태/코멘트 업데이트 | 트래커 API 호출 |
| `run_tests` | 테스트 실행 및 결과 반환 | 워크스페이스 내 |
| `web_search` | 웹 검색 (선택적) | 인터넷 접근 필요 |

### 5.3 샌드박스 정책

에이전트의 명령어 실행은 반드시 격리된 환경에서 실행해야 한다:

| 정책 | 설명 | 용도 |
|------|------|------|
| `docker` | Docker 컨테이너 내에서 실행 | **권장 (프로덕션)** |
| `workspace-only` | 워크스페이스 디렉토리로 chroot | 개발 테스트용 |
| `none` | 제한 없음 | **비권장 (위험)** |

**Docker 샌드박스 상세:**

```yaml
# docker/Dockerfile.agent
FROM python:3.12-slim

RUN apt-get update && apt-get install -y git curl ripgrep
RUN pip install gh  # GitHub CLI

WORKDIR /workspace
# 에이전트는 /workspace 내에서만 작업
# 네트워크: GitHub API, 트래커 API만 허용
# 파일시스템: /workspace만 읽기/쓰기
```

### 5.4 Workpad 패턴

Symphony의 핵심 패턴을 계승한다. 에이전트는 이슈 코멘트에 진행 상황을 지속적으로 업데이트한다:

```markdown
## 🤖 Agent Workpad — PROJ-042

**Status:** 🔄 In Progress (Turn 3/30)
**Branch:** `agent/PROJ-042-add-login-validation`

### Changes
- `src/auth/validator.py` — 비밀번호 검증 로직 추가
- `tests/test_validator.py` — 테스트 3개 추가

### Test Results
✅ 12 passed, 0 failed

### PR
[#87 — Add login password validation](https://github.com/...)
```

사람이 볼 수 있는 진행 보고서 역할을 한다.

---

## 6. 오케스트레이터

### 6.1 핵심 로직

```python
async def main_loop():
    while True:
        # 1. 트래커 폴링
        issues = await tracker.poll(status='todo')

        # 2. 디스패치 판단
        for issue in issues:
            if can_dispatch(issue):
                await dispatch(issue)

        # 3. 활성 에이전트 감시
        await check_active_agents()

        # 4. 종료된 이슈 정리
        await cleanup_terminal_issues()

        await asyncio.sleep(POLL_INTERVAL)
```

### 6.2 동시성 제어

- `max_concurrent_agents` 설정으로 동시 실행 에이전트 수 제한
- `asyncio.Semaphore`로 구현
- 에이전트 실패 시 지수 백오프로 재시도 (1회: 30초, 2회: 60초, 3회: 120초)
- 재시도 3회 초과 시 이슈를 `rework` 상태로 변경하고 사람에게 알림

### 6.3 디스패치 조건

```python
def can_dispatch(issue: Issue) -> bool:
    return (
        issue.status == "todo"
        and issue.id not in active_agents
        and len(active_agents) < max_concurrent
        and issue.id not in retry_cooldown
    )
```

### 6.4 WORKFLOW.md 템플릿

프로젝트 루트에 위치하며, 에이전트의 행동을 정의한다. Jinja2 템플릿 문법을 사용한다:

```markdown
---
llm:
  provider: claude
  model: claude-sonnet-4-20250514
tracker:
  url: http://localhost:8000
  project_slug: my-project
workspace:
  root: ~/maestro-workspaces
  hooks:
    after_create: |
      git clone --depth 1 git@github.com:myorg/myrepo.git .
      npm install
agent:
  max_concurrent: 5
  max_turns: 30
  sandbox: docker
---

You are an autonomous coding agent working on issue {{ issue.identifier }}.

## Task
Title: {{ issue.title }}
Description: {{ issue.description }}

## Rules
1. Work inside the workspace directory only.
2. Run existing tests after making changes.
3. Create a new branch named `agent/{{ issue.identifier }}-<short-description>`.
4. Commit with conventional commit messages.
5. Open a PR when the work is complete.
6. Update the issue with progress comments using the update_issue tool.
7. If you are stuck after 3 attempts, set the issue to rework and explain why.

## Context
- Language: TypeScript
- Test runner: vitest
- Linter: eslint
- Package manager: npm
```

### 6.5 WORKFLOW.md 핫 리로드

- 파일 변경 감지 시 자동 리로드
- 리로드 실패 시 마지막 정상 설정으로 유지
- 실행 중인 에이전트에는 영향 없음 (새 에이전트부터 적용)

---

## 7. 대시보드 및 모니터링

### 7.1 웹 대시보드

- 전체 에이전트 상태 개요 (활성, 대기, 완료, 실패)
- 이슈별 에이전트 상세 로그
- LLM 토큰 사용량 및 비용 추적
- 에이전트 실시간 출력 뷰어

### 7.2 대시보드 REST API

| 경로 | 설명 |
|------|------|
| `GET /api/v1/dashboard/state` | 전체 오케스트레이터 상태 |
| `GET /api/v1/dashboard/agents` | 활성 에이전트 목록 |
| `GET /api/v1/dashboard/agents/:id` | 에이전트 상세 (로그 포함) |
| `GET /api/v1/dashboard/agents/:id/logs` | 에이전트 실시간 로그 (SSE) |
| `GET /api/v1/dashboard/usage` | 토큰 사용량 통계 |
| `POST /api/v1/dashboard/refresh` | 수동 폴링 트리거 |

### 7.3 대시보드 상태 응답 예시

```json
{
  "status": "running",
  "uptime": "2d 14h 32m",
  "agents": {
    "active": 3,
    "queued": 2,
    "completed_today": 7,
    "failed_today": 1
  },
  "llm": {
    "primary": "claude-sonnet-4-20250514",
    "fallback": "gpt-4o",
    "tokens_today": {
      "input": 245000,
      "output": 89000,
      "estimated_cost_usd": 2.45
    }
  }
}
```

### 7.4 로그 시스템

- 구조화된 JSON 로그 (stdout + 파일)
- 로그 레벨: DEBUG, INFO, WARN, ERROR
- 에이전트별 로그 파일 분리: `logs/{issue_identifier}.log`
- 보관 기간 설정 가능 (기본 30일)

---

## 8. 보안 고려사항

### 8.1 신뢰 경계

- 이슈 데이터, 레포 내용, 프롬프트 입력을 100% 신뢰하지 않는다
- 에이전트의 모든 명령어 실행은 샌드박스 내에서만 허용
- API 키는 환경 변수로만 관리 (설정 파일에 하드코딩 금지)
- `human_review` 상태는 에이전트가 우회할 수 없음 (FSM에서 강제)

### 8.2 네트워크 보안

- 에이전트 컨테이너는 필요한 포트만 열림 (GitHub API, 트래커 API)
- 내부 네트워크 접근 차단 (다른 컨테이너, 호스트 시스템)
- 트래커 API는 로컬에서만 접근 또는 API 토큰 인증

### 8.3 감사 로그

- 모든 에이전트 명령어 실행 기록
- 모든 LLM 호출 및 응답 기록
- 모든 이슈 상태 변경 기록
- 로그 보관 기간 설정 가능

### 8.4 비밀 관리

```bash
# .env 파일 (gitignore에 포함)
ANTHROPIC_API_KEY=sk-ant-xxxxx
OPENAI_API_KEY=sk-xxxxx
GITHUB_TOKEN=ghp_xxxxx
MAESTRO_API_TOKEN=maestro-xxxxx    # 트래커 API 인증용 (선택적)
```

---

## 9. 구현 계획

### Phase 1: 기반 인프라 (1주차)

**목표:** 프로젝트 스캐폴딩 + 자체 트래커 MVP

1. 프로젝트 구조 생성 (Python 패키지, pyproject.toml, CI)
2. FastAPI 기반 트래커 API 구현 (CRUD + 상태 머신)
3. SQLite + SQLAlchemy DB 세팅
4. 트래커 API 테스트 작성 (pytest)
5. CLI로 이슈 생성/조회/상태변경 테스트

**산출물:** 이슈 CRUD + 상태 머신이 동작하는 트래커 API 서버

### Phase 2: LLM 어댑터 (2주차)

**목표:** Claude + OpenAI 어댑터 + 도구 시스템

1. `LLMAdapter` 추상 클래스 정의
2. `ClaudeAdapter` 구현 (anthropic SDK)
3. `OpenAIAdapter` 구현 (openai SDK)
4. 통합 Tool 포맷 → 프로바이더별 변환 로직
5. 에이전트 도구 구현 (`run_command`, `read_file`, `write_file` 등)
6. 단일 이슈로 단독 에이전트 세션 테스트

**산출물:** Claude 또는 OpenAI로 이슈 1건을 자동 처리하는 에이전트

### Phase 3: 오케스트레이터 (3주차)

**목표:** 폴링 루프 + 워크스페이스 관리 + 멀티 에이전트

1. 메인 폴링 루프 구현 (asyncio)
2. 워크스페이스 매니저 (생성, 정리, 훅 실행)
3. 동시성 제어 (Semaphore + 재시도 로직)
4. `WORKFLOW.md` 파서 (YAML front matter + Jinja2 템플릿)
5. 통합 테스트: 트래커 → 오케스트레이터 → 에이전트 전체 플로우

**산출물:** 자동으로 이슈를 감지하고 에이전트를 배정하는 데몬 프로세스

### Phase 4: 대시보드 + 추가 LLM (4주차)

**목표:** 웹 UI + Gemini/Ollama 지원 + Docker 샌드박스

1. FastAPI 기반 대시보드 API
2. React 웹 UI (에이전트 상태, 로그, 토큰 사용량)
3. `GeminiAdapter`, `OllamaAdapter` 추가
4. Docker 기반 샌드박스 구현
5. 폴백 체인 (primary LLM 실패 시 fallback 자동 전환)

**산출물:** 웹으로 모니터링 가능하고 4개 이상의 LLM을 지원하는 시스템

### Phase 5: 안정화 + 확장 (5주차)

**목표:** 프로덕션 준비

1. 에러 핸들링 강화 (에이전트 크래시 복구, 부분 실패 처리)
2. PostgreSQL 마이그레이션 (선택적)
3. 컨테이너 네트워크 보안 경화
4. 감사 로그 시스템
5. 문서화 (README, API 문서, 설치 가이드)
6. 성능 테스트 (동시 10개 에이전트 실행)

**산출물:** 프로덕션에 배포할 수 있는 안정화된 시스템

---

## 10. 타임라인

| 주차 | Phase | 마일스톤 | 산출물 |
|------|-------|---------|-------|
| 1주차 | Phase 1: 기반 인프라 | 트래커 API 완성 | 이슈 CRUD + 상태 머신 동작 |
| 2주차 | Phase 2: LLM 어댑터 | 단독 에이전트 성공 | Claude/OpenAI로 이슈 1건 자동 처리 |
| 3주차 | Phase 3: 오케스트레이터 | 전체 플로우 완성 | 폴링 → 배분 → PR 자동화 |
| 4주차 | Phase 4: 대시보드 + 확장 | UI + 추가 LLM | 웹 모니터링, Gemini/Ollama |
| 5주차 | Phase 5: 안정화 | 프로덕션 준비 | 보안, 문서, 성능 테스트 |

---

## 11. 프로젝트 디렉토리 구조

```
maestro/
├── pyproject.toml
├── maestro.yaml                    # 기본 설정
├── WORKFLOW.md                     # 에이전트 워크플로우 템플릿
├── .env                            # API 키 (gitignore)
│
├── src/
│   ├── main.py                     # 엔트리포인트
│   ├── config.py                   # 설정 파싱
│   │
│   ├── tracker/
│   │   ├── api.py                  # FastAPI 라우터
│   │   ├── models.py               # SQLAlchemy 모델
│   │   ├── schemas.py              # Pydantic 스키마
│   │   └── client.py               # 오케스트레이터용 클라이언트
│   │
│   ├── llm/
│   │   ├── base.py                 # LLMAdapter ABC
│   │   ├── claude.py               # Anthropic 어댑터
│   │   ├── openai_adapter.py       # OpenAI 어댑터
│   │   ├── gemini.py               # Google 어댑터
│   │   ├── ollama.py               # Ollama 어댑터
│   │   └── factory.py              # 어댑터 생성 팩토리
│   │
│   ├── agent/
│   │   ├── runner.py               # 에이전트 세션 러너
│   │   ├── tools.py                # 도구 정의 및 실행
│   │   ├── sandbox.py              # 샌드박스 정책
│   │   └── workpad.py              # 진행 보고서 관리
│   │
│   ├── orchestrator/
│   │   ├── core.py                 # 메인 폴링 루프
│   │   ├── dispatcher.py           # 작업 배분 로직
│   │   └── workspace.py            # 워크스페이스 라이프사이클
│   │
│   └── dashboard/
│       ├── api.py                  # 대시보드 REST API
│       └── frontend/               # React 앱 (선택적)
│
├── tests/
│   ├── test_tracker.py
│   ├── test_llm.py
│   ├── test_agent.py
│   └── test_orchestrator.py
│
├── docker/
│   ├── Dockerfile.agent            # 에이전트 샌드박스 이미지
│   └── docker-compose.yaml
│
├── migrations/                     # Alembic 마이그레이션
│   └── ...
│
└── docs/
    ├── setup.md                    # 설치 가이드
    └── api-reference.md            # API 문서
```

---

## 12. 성공 기준

| 기준 | 측정 방법 | 목표 |
|------|----------|------|
| 엔드투엔드 성공률 | 이슈 → PR 자동 생성 비율 | 단순 이슈 70%+ |
| LLM 호환성 | 동일 이슈로 각 LLM 테스트 | Claude, OpenAI 모두 동작 |
| 폴링 안정성 | 24시간 연속 실행 시 크래시 없음 | 99.9% 가동 시간 |
| 보안 | 에이전트가 워크스페이스 밖 접근 불가 | 샌드박스 탈출 0건 |
| 비용 추적 | 이슈별 토큰 사용량 정확도 | 실제 비용 대비 ±5% |

---

*End of Specification*
