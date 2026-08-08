# Day 10 Skill System Design

## Goal

Turn `skills/` into a file-backed QA skill library with CRUD, parser/renderer support, and a usable portal page so the team can manage payment, order, and refund starter skills from the UI.

## Scope

- Treat `skills/*/skill.md` as the canonical artifact for each skill.
- Mirror parsed skill metadata into the existing `skills` table for API queries and the portal.
- Expose protected skill CRUD endpoints under `/api/v1/skills`.
- Add a skill center page with a skill list, an editor shell, and save/delete actions.
- Seed three starter skills: payment, order, and refund.
- Keep Day 10 focused on the library itself; do not add project-to-skill assignment or agent usage yet.

## Non-Goals

- No skill tagging system.
- No pagination or server-side search.
- No rich markdown renderer or side-by-side diff tool.
- No project-scoped skill binding in the project detail page.
- No external YAML dependency for the parser.

## Skill File Format

Each skill lives in its own folder under `skills/` and exposes a single `skill.md` file. The file uses a small YAML front matter block followed by markdown body content.

Example:

```md
---
name: payment
description: Baseline QA rules for payment flows.
domain: payment
version: 1.0
status: active
---

# Payment

Use this skill when validating payment creation, capture, retries, and duplicate submission handling.
```

Rules:

- `name` is required and unique.
- `description` is optional.
- `domain` is optional.
- `version` defaults to `1.0` when omitted.
- `status` defaults to `active` when omitted.
- Supported status values are `active`, `inactive`, and `archived`.
- The markdown body is required and is stored as part of `skill_md`.
- Front matter values are single-line scalars only; multi-line guidance belongs in the markdown body.

The file path is derived from a normalized folder slug based on `name`, for example `skills/payment/skill.md`. If a rename would collide with an existing normalized folder name, the service rejects the write rather than guessing a suffix.

## Backend Design

The backend keeps the existing `Skill` model and `skills` table. No new migration is required for Day 10.

The existing `backend/app/schemas/skills.py` remains the public request/response contract: `SkillCreate` and `SkillUpdate` carry the editor payload, `skill_md` is the canonical full file text, and `SkillRead` returns the mirrored metadata.

The repo already uses plural `skills` paths for the model, schema, and UI entry point, so this work keeps that naming instead of renaming it to singular files.

`backend/app/services/skill_markdown.py` will own the file format. It parses `skill.md` into structured metadata plus body text, validates required fields, and renders a canonical file with stable key order. The parser is intentionally small and uses the standard library only.

`backend/app/services/skill_service.py` becomes the orchestration layer. It will:

- list skills from the database, newest first
- read a single skill by id
- create a skill by validating the markdown, writing the file, and inserting the row
- update a skill by rewriting the file and row together
- delete a skill by removing the row and cleaning up the file
- bootstrap the library by scanning `skills/*/skill.md` and seeding missing rows on startup

`backend/app/dependencies/skills.py` will build a `SkillRepository`, the markdown helper, and the `SkillService`, following the same dependency pattern used for projects and knowledge.

`backend/app/api/skills.py` will stay thin and map service errors to HTTP errors:

- `404` for missing skills
- `409` for duplicate names or slug collisions
- `400` for malformed `skill.md`

The public API remains simple CRUD:

- `GET /api/v1/skills`
- `GET /api/v1/skills/{skill_id}`
- `POST /api/v1/skills`
- `PUT /api/v1/skills/{skill_id}`
- `DELETE /api/v1/skills/{skill_id}`

`backend/app/main.py` will include the new router and trigger the bootstrap pass at startup so the seeded library appears in a fresh database.

## Frontend Design

`frontend/src/api/skill.ts` will mirror the backend response shape in camelCase and expose `list`, `get`, `create`, `update`, and `remove`.

`frontend/src/views/skills/index.vue` becomes the working surface. The page will use a dense split layout:

- left side: skill list with name, domain, version, status, and updated time
- top actions: refresh and create new
- right side: `SkillEditor` shell for the selected skill
- footer actions: save, reset, delete

The editor shell will live under `frontend/src/components/SkillEditor/`. Its job is to present the editable fields, manage the raw markdown text, and serialize the final `skill.md` document before saving. The page itself keeps local state; no new global store is needed.

The existing navigation already points `/skills` at this page, so no router change is needed beyond making the page real. The project detail Skills tab stays a placeholder for now.

## Seed Skills

The committed seed files will be:

- `skills/payment/skill.md`
- `skills/order/skill.md`
- `skills/refund/skill.md`

Each seed should contain a short but useful rule set:

- payment: authorization, capture, retries, idempotency, duplicate submission
- order: create, confirm, cancel, and state transitions
- refund: eligibility, partial refunds, duplicate refund prevention, and reconciliation

The bootstrap pass should insert these into the database on first run and keep them visible in the portal without manual setup.

## Testing

Backend tests will cover:

- parser round-trip for front matter plus markdown body
- create/update/delete CRUD against a fake repository plus temporary skill files
- 404 and 409 route mapping
- bootstrap seeding from the three committed skill files

Frontend tests will cover:

- skill API mapping and request serialization
- the skills page loading and selecting records
- create/update/delete flows from the editor shell

The browser smoke should validate that `/skills` shows the three starter skills in a fresh local run and that a selected skill can be edited and saved back to the library.
