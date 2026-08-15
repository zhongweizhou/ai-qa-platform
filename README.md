# AI QA Platform

AI QA Platform is an AI-native quality engineering portal that helps QA teams turn requirement documents into structured requirement analysis, test strategies, test cases, automation-ready assets, and reports.

The current MVP follows a Dify-first architecture: Dify workflows handle knowledge-heavy AI reasoning such as requirement analysis and test case generation, while the FastAPI backend owns orchestration, validation, persistence, and system integration. The execution-heavy agent layer is designed to evolve toward LangGraph for automation, execution, regression, and release workflows.

![QA Portal Preview](attach/QA%20Portal%20%E4%BB%8B%E7%BB%8D.png)

## Highlights

- Project workspace for managing QA assets by product, version, platform, and environment.
- Skill Center for reusable QA expertise, including Markdown-based testing skills and status management.
- Knowledge and document management for PRD/API/function specification uploads, parsing, metadata, and sync status.
- Requirement Analysis flow that sends document text, project context, selected skill, and user context to a Dify workflow, then stores structured analysis sessions.
- Test Case Generation flow that combines requirement analysis output, selected skill knowledge, document metadata, and user context to generate structured test cases through Dify.
- Test case management with editable fields, enum-based selectors, long-table horizontal scrolling, sticky headers, multi-step design steps, and Excel export.
- Backend validation that rejects invalid AI output instead of silently falling back to synthetic data.
- Dify streaming integration for long-running workflows, reducing blocking timeout issues and preserving final workflow output.
- PostgreSQL persistence with Alembic migrations for projects, documents, skills, test tasks, test cases, automation scripts, executions, results, and AI analysis.

## Current Data Flow

### 1. Login And Workspace Bootstrap

```mermaid
sequenceDiagram
  participant User
  participant UI as Vue QA Portal
  participant API as FastAPI
  participant DB as PostgreSQL

  User->>UI: Login with username/password
  UI->>API: POST /api/v1/auth/login
  API->>DB: Verify user and role
  DB-->>API: User record
  API-->>UI: JWT token + permissions
  UI->>API: Load projects, skills, requirement sessions, test cases
  API->>DB: Query workspace data
  DB-->>API: Project-scoped assets
  API-->>UI: Dashboard/workspace state
```

The frontend stores the JWT token and uses it for protected API calls. Navigation and workspace pages are permission-aware.

### 2. Document And Knowledge Flow

```mermaid
flowchart LR
  A["Upload document"] --> B["FastAPI document service"]
  B --> C["Store document metadata"]
  B --> D["Parse text from Word/docx"]
  C --> E[("PostgreSQL documents")]
  D --> E
  E --> F["Knowledge page / Requirement page"]
  F --> G["Optional Dify knowledge sync"]
```

Supported document metadata includes project version, module, tags, parse status, sync status, and Dify knowledge identifiers. The parsed document text becomes the source input for AI workflows.

### 3. Requirement Analysis Flow

```mermaid
sequenceDiagram
  participant UI as Requirement Analysis Page
  participant API as FastAPI RequirementService
  participant Doc as DocumentService
  participant Dify as Dify requirement-analysis Workflow
  participant DB as PostgreSQL

  UI->>API: POST /api/v1/requirements/analyze
  API->>Doc: Save/parse uploaded file or load selected document
  Doc-->>API: Document text + metadata
  API->>Dify: Run requirement-analysis with project, skill, context, document text
  Dify-->>API: Structured analysis output
  API->>DB: Save test_tasks result and validated analysis snapshot
  DB-->>API: Requirement session
  API-->>UI: Session status, analysis, risks, requirements, references
```

Requirement sessions are stored as `test_tasks` with `workflow_id=requirement-analysis`. The backend keeps both the raw workflow response and a validated analysis payload for UI rendering.

### 4. Test Case Generation Flow

```mermaid
sequenceDiagram
  participant UI as Test Cases Page
  participant API as FastAPI TestCaseService
  participant DB as PostgreSQL
  participant Dify as Dify testcase-generation Workflow

  UI->>API: POST /api/v1/testcases/generate
  API->>DB: Load project, requirement session, document, skill
  DB-->>API: Analysis + skill Markdown + document metadata
  API->>Dify: Run testcase-generation in streaming mode
  Dify-->>API: workflow_finished with strategy, coverage_notes, cases
  API->>API: Validate schema and design step expected results
  API->>DB: Upsert test cases by project_id + case_id
  DB-->>API: Persisted cases
  API-->>UI: Generated cases, coverage summary, task status
```

The generated output contract is intentionally stable:

```json
{
  "strategy": {},
  "coverage_notes": [],
  "cases": []
}
```

The backend uses `case_id` as the upsert key within a project, so generated cases can be incrementally updated without creating duplicates. Invalid AI output is surfaced as an error or partial result instead of being silently replaced by fallback cases.

### 5. Test Case Management And Export Flow

```mermaid
flowchart LR
  A["Cases table"] --> B["Edit case fields"]
  B --> C["PUT /api/v1/testcases/{id}"]
  C --> D[("PostgreSQL test_cases")]
  A --> E["Filter by project / automation type"]
  A --> F["Export current project cases"]
  F --> G["GET /api/v1/testcases/export"]
  G --> H["Excel workbook"]
```

The cases table supports long QA fields such as case description, design steps, expected results, requirement IDs, duration, designer, portal, channel, module, languages, coverage type, and automation metadata.

## Functional Modules

| Module | Current Capabilities |
| --- | --- |
| Auth | JWT login, current user endpoint, route protection |
| Dashboard | Workspace overview and QA asset summary |
| Projects | Project CRUD and project detail workspace |
| Documents | Upload, parse, metadata management, project linkage |
| Knowledge | Knowledge document list, upload, sync status tracking |
| Skills | Skill CRUD, Markdown body editing, status management, skill selection |
| Requirement Analysis | File/context/project/skill input, Dify workflow run, structured result persistence |
| Test Cases | Dify generation, schema validation, DB upsert, edit, filter, export to Excel |
| Workflows | Generic workflow run records backed by `test_tasks` |
| Automation | Initial automation generation API and automation mapping fields |
| Stats | Overview API for dashboard summary |

## Architecture

```mermaid
flowchart TB
  subgraph Frontend["Frontend"]
    UI["Vue 3 + TypeScript QA Portal"]
    Arco["Arco Design Vue UI"]
    Store["Pinia Store"]
  end

  subgraph Backend["Backend"]
    API["FastAPI /api/v1"]
    Services["Business Services"]
    Repos["Repository Layer"]
    Schemas["Pydantic Schemas"]
  end

  subgraph AI["AI Workflows"]
    DifyReq["Dify requirement-analysis"]
    DifyCase["Dify testcase-generation"]
    DifyAuto["Dify automation-generation (planned/initial)"]
  end

  subgraph Data["Data Layer"]
    PG[("PostgreSQL")]
    Files["Uploaded Documents"]
  end

  UI --> API
  Store --> API
  API --> Services
  Services --> Repos
  Services --> Schemas
  Repos --> PG
  Services --> Files
  Services --> DifyReq
  Services --> DifyCase
  Services --> DifyAuto
```

Design principles:

- Keep API routes thin.
- Keep business orchestration in services.
- Keep database access in repositories.
- Validate AI workflow outputs before persistence.
- Use Dify for single-pass knowledge reasoning.
- Reserve LangGraph-style orchestration for future retryable, stateful, tool-heavy execution agents.

## Tech Stack

### Frontend

- Vue 3
- TypeScript
- Vite
- Arco Design Vue
- Pinia
- Vue Router
- Vue I18n
- Vitest
- Vue Test Utils

### Backend

- Python 3.12+
- FastAPI
- Pydantic and pydantic-settings
- SQLAlchemy 2.x
- Alembic
- asyncpg
- Uvicorn
- PyJWT
- httpx
- openpyxl
- python-docx
- Pytest

### AI And Data

- Dify Workflow
- External LLM through Dify, currently configured with MiniMax-compatible model usage
- PostgreSQL
- JSONB for flexible AI outputs and metadata
- Structured output validation for agent responses

## Repository Layout

```text
frontend/    Vue 3 QA portal
backend/     FastAPI application, services, repositories, schemas, migrations
agent/       Workflow/prompt assets and future agent definitions
knowledge/   Document parsing and RAG-related assets
skills/      YAML/Markdown QA skill library
execution/   Future automated runner adapters
tests/       Backend and frontend tests
docs/        Architecture, specs, and implementation plans
attach/      README images and supporting media
deploy/      Deployment helpers
```

## Local Development

### Backend

```bash
python3 -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

### Frontend

```bash
cd frontend
npm install
npm run dev -- --host 127.0.0.1 --port 4175
```

### Database Migration

```bash
python3 -m alembic -c backend/alembic.ini upgrade head
```

### Tests

```bash
python3 -m pytest tests/backend -q
cd frontend && npm run test
```

## Environment Variables

Create a local `.env` from `.env.example` and configure:

```text
DATABASE_URL=postgresql+asyncpg://qa:qa@localhost:5432/qa_platform
DIFY_API_BASE_URL=https://api.dify.ai/v1
DIFY_WORKFLOW_API_KEY=...
DIFY_TESTCASE_API_KEY=...
```

Do not commit real API keys or local secrets.

## Resume Summary

AI QA Platform is a Vue 3 + FastAPI + PostgreSQL based AI-native QA portal. It integrates Dify workflows and external LLMs to transform PRD/function specification documents into structured requirement analysis and test cases. The system supports document parsing, skill-based prompt context, workflow execution, schema validation, case upsert, editable test case tables, Excel export, and migration-backed persistence.

Recommended resume bullets:

- Built an AI-native QA platform that converts requirement documents into structured requirement analysis, test strategy, and test cases through Dify workflows.
- Developed a Vue 3 + TypeScript + Arco Design Vue portal for project, skill, knowledge, requirement, and test case management.
- Implemented FastAPI services with SQLAlchemy, PostgreSQL, Alembic, and Pydantic validation for workflow orchestration and QA asset persistence.
- Integrated Dify streaming workflow calls to handle long-running AI test case generation and prevent blocking timeout loss.
- Designed a test case data model with design steps, expected results, requirement IDs, module, portal, channel, automation metadata, and Excel export support.
- Added backend validation to prevent invalid or fallback AI output from silently polluting persisted test assets.

## Publishing Only README-Related Files

This local repository currently has no GitHub remote configured. After creating an empty GitHub repository, add the remote and push only the README-related files:

```bash
git remote add origin <your-github-repo-url>
git add README.md "attach/QA Portal 介绍.png"
git commit -m "docs: update AI QA Platform README"
git branch -M main
git push -u origin main
```

If a remote already exists later, skip `git remote add origin ...` and use:

```bash
git add README.md "attach/QA Portal 介绍.png"
git commit -m "docs: update AI QA Platform README"
git push
```

