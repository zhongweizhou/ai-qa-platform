# Day 10 Skill System Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn `skills/` into a file-backed QA skill library with CRUD, parser support, and a usable portal page so the team can manage payment, order, and refund starter skills from the UI.

**Architecture:** Keep `skills/*/skill.md` as the canonical artifact, parse it with a tiny standard-library helper, mirror the parsed record into the existing `skills` table, and expose the library through thin FastAPI routes and a dense Vue workspace. The editor stays local-state driven and the backend stays repository/service heavy, matching the patterns already used for projects and knowledge.

**Tech Stack:** FastAPI, SQLAlchemy, Pydantic, Pathlib/re, Vue 3, TypeScript, Vitest, Vue Test Utils, Arco Design.

---

## File Structure

- Create `backend/app/services/skill_markdown.py`: parse/render `skill.md`, normalize folder slugs, and raise parser errors.
- Create `backend/app/services/skill_service.py`: file-backed CRUD, list/get/delete, and startup bootstrap.
- Create `backend/app/dependencies/skills.py`: build the skill service from the async session and settings.
- Create `backend/app/api/skills.py`: protected CRUD routes and HTTP error mapping.
- Modify `backend/app/main.py`: include the skills router and run the bootstrap pass at startup.
- Create `skills/payment/skill.md`, `skills/order/skill.md`, `skills/refund/skill.md`: committed starter skills.
- Create `frontend/src/api/skill.ts`: typed client, request serializers, and camelCase mapping.
- Create `frontend/src/components/SkillEditor/SkillEditorPanel.vue`: right-side editor shell.
- Modify `frontend/src/views/skills/index.vue`: replace the placeholder with the list/editor workspace.
- Create `tests/backend/test_skill_markdown.py`, `tests/backend/test_skill_service.py`, `tests/backend/test_skills_api.py`, `tests/backend/test_skill_seeds.py`.
- Create `frontend/tests/skill.spec.ts`, `frontend/tests/skills-page.spec.ts`.

## Task 1: Skill markdown parser

**Files:**
- Create: `backend/app/services/skill_markdown.py`
- Create: `tests/backend/test_skill_markdown.py`

- [ ] **Step 1: Write the failing test**

```python
import pytest

from backend.app.services.skill_markdown import (
    SkillMarkdownError,
    normalize_skill_name,
    parse_skill_markdown,
    render_skill_markdown,
)


def test_parse_and_render_canonical_skill_markdown():
    raw = """---
status: active
domain: payment
name: payment
version: 1.0
description: Baseline QA rules for payment flows.
---

# Payment

Use this skill when validating payment creation.
"""

    document = parse_skill_markdown(raw)

    assert document.name == "payment"
    assert document.description == "Baseline QA rules for payment flows."
    assert document.domain == "payment"
    assert document.version == "1.0"
    assert document.status == "active"
    assert document.body == "# Payment\n\nUse this skill when validating payment creation."
    assert (
        render_skill_markdown(document)
        == """---
name: payment
description: Baseline QA rules for payment flows.
domain: payment
version: 1.0
status: active
---

# Payment

Use this skill when validating payment creation.
"""
    )


def test_parse_rejects_missing_name():
    with pytest.raises(SkillMarkdownError, match="name"):
        parse_skill_markdown("""---\ndescription: Missing name\n---\n\n# Broken\n""")


def test_normalize_skill_name():
    assert normalize_skill_name("Payment Retry Rules") == "payment-retry-rules"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/backend/test_skill_markdown.py -v`

Expected: fail with `ModuleNotFoundError` for `backend.app.services.skill_markdown` or an import/attribute failure before the helper exists.

- [ ] **Step 3: Write minimal implementation**

```python
from __future__ import annotations

from dataclasses import dataclass
import re


class SkillMarkdownError(ValueError):
    pass


@dataclass(slots=True)
class SkillMarkdownDocument:
    name: str
    description: str | None
    domain: str | None
    version: str
    status: str
    body: str


def normalize_skill_name(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower())
    slug = re.sub(r"-+", "-", slug).strip("-")
    if not slug:
        raise SkillMarkdownError("skill name is required")
    return slug


def parse_skill_markdown(text: str) -> SkillMarkdownDocument:
    normalized = text.replace("\r\n", "\n")
    if not normalized.startswith("---\n"):
        raise SkillMarkdownError("skill.md must start with front matter")

    try:
        front_matter_text, body = normalized[4:].split("\n---", 1)
    except ValueError as error:
        raise SkillMarkdownError("skill.md front matter is not closed") from error

    metadata: dict[str, str] = {}
    for line in front_matter_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if ":" not in stripped:
            raise SkillMarkdownError(f"invalid front matter line: {line}")
        key, value = stripped.split(":", 1)
        metadata[key.strip()] = value.strip().strip('"').strip("'")

    name = metadata.get("name", "").strip()
    if not name:
        raise SkillMarkdownError("skill name is required")

    markdown_body = body.lstrip("\n").rstrip()
    if not markdown_body:
        raise SkillMarkdownError("skill body is required")

    status = metadata.get("status", "active") or "active"
    if status not in {"active", "inactive", "archived"}:
        raise SkillMarkdownError("skill status must be active, inactive, or archived")

    return SkillMarkdownDocument(
        name=name,
        description=metadata.get("description") or None,
        domain=metadata.get("domain") or None,
        version=metadata.get("version") or "1.0",
        status=status,
        body=markdown_body,
    )


def render_skill_markdown(document: SkillMarkdownDocument) -> str:
    metadata = [
        ("name", document.name),
        ("description", document.description),
        ("domain", document.domain),
        ("version", document.version or "1.0"),
        ("status", document.status or "active"),
    ]
    front_matter = "\n".join(f"{key}: {value}" for key, value in metadata if value)
    return f"---\n{front_matter}\n---\n\n{document.body.rstrip()}\n"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/backend/test_skill_markdown.py -v`

Expected: `3 passed`.

- [ ] **Step 5: Commit**

```bash
git add backend/app/services/skill_markdown.py tests/backend/test_skill_markdown.py
git commit -m "feat: add skill markdown parser"
```

## Task 2: Skill service CRUD

**Files:**
- Create: `backend/app/services/skill_service.py`
- Create: `tests/backend/test_skill_service.py`

- [ ] **Step 1: Write the failing test**

```python
import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from backend.app.schemas.skills import SkillCreate, SkillUpdate
from backend.app.services.skill_service import SkillNotFoundError, SkillService


@dataclass(slots=True)
class FakeSkill:
    id: UUID
    name: str
    description: str | None
    domain: str | None
    skill_md: str
    version: str
    status: str
    created_at: datetime = field(default_factory=lambda: datetime(2026, 8, 8, 9, 0, tzinfo=UTC))
    updated_at: datetime = field(default_factory=lambda: datetime(2026, 8, 8, 9, 0, tzinfo=UTC))


class FakeSession:
    def __init__(self, repository) -> None:
        self.repository = repository
        self.commits = 0

    async def commit(self):
        self.commits += 1

    async def refresh(self, instance):
        instance.updated_at = datetime(2026, 8, 8, 10, 0, tzinfo=UTC)

    async def delete(self, instance):
        self.repository.items.pop(instance.id, None)


class FakeSkillRepository:
    def __init__(self, skills: list[FakeSkill] | None = None) -> None:
        self.items = {skill.id: skill for skill in (skills or [])}
        self.session = FakeSession(self)

    async def list(self, statement=None):
        return sorted(self.items.values(), key=lambda skill: skill.created_at, reverse=True)

    async def get(self, object_id):
        return self.items.get(object_id)

    async def add(self, instance):
        if getattr(instance, "id", None) is None:
            instance.id = uuid4()
        if getattr(instance, "created_at", None) is None:
            instance.created_at = datetime(2026, 8, 8, 10, 0, tzinfo=UTC)
        if getattr(instance, "updated_at", None) is None:
            instance.updated_at = instance.created_at
        self.items[instance.id] = instance
        return instance


def build_service(tmp_path: Path, repository: FakeSkillRepository | None = None) -> SkillService:
    return SkillService(
        skills=repository or FakeSkillRepository(),
        skill_root=tmp_path / "skills",
    )


def test_skill_service_creates_updates_and_deletes_skill_files(tmp_path: Path):
    service = build_service(tmp_path)

    created = asyncio.run(
        service.create_skill(
            SkillCreate(
                name="payment",
                description="Baseline QA rules for payment flows.",
                domain="payment",
                skill_md="""---
name: payment
description: Baseline QA rules for payment flows.
domain: payment
version: 1.0
status: active
---

# Payment

Use this skill for authorization, capture, retry, and idempotency checks.
""",
                version="1.0",
            ),
        ),
    )

    skill_path = tmp_path / "skills" / "payment" / "skill.md"
    assert skill_path.exists()
    assert created.name == "payment"
    assert created.status == "active"

    updated = asyncio.run(
        service.update_skill(
            created.id,
            SkillUpdate(
                description="Updated payment rules.",
                domain="payment",
                skill_md="""---
name: payment
description: Updated payment rules.
domain: payment
version: 1.0
status: archived
---

# Payment

Use this skill for payment regressions.
""",
                version="1.0",
                status="archived",
            ),
        ),
    )

    assert updated.description == "Updated payment rules."
    assert updated.status == "archived"
    assert "payment regressions" in skill_path.read_text(encoding="utf-8")

    asyncio.run(service.delete_skill(created.id))

    assert not skill_path.exists()
    assert asyncio.run(service.list_skills()) == []


def test_skill_service_lists_newest_first(tmp_path: Path):
    older = FakeSkill(
        id=uuid4(),
        name="order",
        description="Order rules",
        domain="order",
        skill_md="---\nname: order\n---\n\n# Order\n",
        version="1.0",
        status="active",
        created_at=datetime(2026, 8, 7, 9, 0, tzinfo=UTC),
    )
    newer = FakeSkill(
        id=uuid4(),
        name="refund",
        description="Refund rules",
        domain="refund",
        skill_md="---\nname: refund\n---\n\n# Refund\n",
        version="1.0",
        status="active",
        created_at=datetime(2026, 8, 8, 9, 0, tzinfo=UTC),
    )
    service = build_service(tmp_path, FakeSkillRepository([older, newer]))

    skills = asyncio.run(service.list_skills())

    assert [skill.name for skill in skills] == ["refund", "order"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/backend/test_skill_service.py -v`

Expected: fail because `SkillService` does not exist yet and CRUD/bootstrap behavior is still missing.

- [ ] **Step 3: Write minimal implementation**

```python
from __future__ import annotations

from pathlib import Path
from uuid import UUID

from sqlalchemy import select

from backend.app.models.skills import Skill
from backend.app.repositories.skills import SkillRepository
from backend.app.schemas.skills import SkillCreate, SkillRead, SkillUpdate
from backend.app.services.skill_markdown import (
    SkillMarkdownDocument,
    SkillMarkdownError,
    normalize_skill_name,
    parse_skill_markdown,
    render_skill_markdown,
)


class SkillNotFoundError(Exception):
    pass


class SkillAlreadyExistsError(Exception):
    pass


class SkillService:
    def __init__(self, *, skills: SkillRepository, skill_root: Path | str) -> None:
        self.skills = skills
        self.skill_root = Path(skill_root)

    async def list_skills(self) -> list[SkillRead]:
        rows = await self.skills.list(select(Skill).order_by(Skill.created_at.desc()))
        return [SkillRead.model_validate(row) for row in rows]

    async def get_skill(self, skill_id: UUID) -> SkillRead:
        skill = await self.skills.get(skill_id)
        if skill is None:
            raise SkillNotFoundError(skill_id)
        return SkillRead.model_validate(skill)

    async def create_skill(self, payload: SkillCreate) -> SkillRead:
        document = parse_skill_markdown(payload.skill_md)
        if document.name != payload.name:
            raise SkillMarkdownError("skill_md name must match request name")
        if await self._find_by_name(document.name) is not None:
            raise SkillAlreadyExistsError(document.name)

        skill_md = render_skill_markdown(document)
        skill_path = self._skill_path(document.name)
        if skill_path.exists():
            raise SkillAlreadyExistsError(document.name)

        skill_path.parent.mkdir(parents=True, exist_ok=True)
        skill_path.write_text(skill_md, encoding="utf-8")
        skill = Skill(
            name=document.name,
            description=document.description,
            domain=document.domain,
            skill_md=skill_md,
            version=document.version,
            status=document.status,
        )
        try:
            await self.skills.add(skill)
            await self.skills.session.commit()
            await self.skills.session.refresh(skill)
        except Exception:
            skill_path.unlink(missing_ok=True)
            raise
        return SkillRead.model_validate(skill)

    async def update_skill(self, skill_id: UUID, payload: SkillUpdate) -> SkillRead:
        skill = await self.skills.get(skill_id)
        if skill is None:
            raise SkillNotFoundError(skill_id)

        current_document = parse_skill_markdown(skill.skill_md)
        if payload.skill_md is None:
            next_document = SkillMarkdownDocument(
                name=skill.name,
                description=payload.description if payload.description is not None else current_document.description,
                domain=payload.domain if payload.domain is not None else current_document.domain,
                version=payload.version if payload.version is not None else current_document.version,
                status=payload.status if payload.status is not None else current_document.status,
                body=current_document.body,
            )
        else:
            next_document = parse_skill_markdown(payload.skill_md)
        if next_document.name != skill.name:
            raise SkillMarkdownError("skill name cannot be changed in Day 10")

        skill.description = next_document.description
        skill.domain = next_document.domain
        skill.version = next_document.version
        skill.status = next_document.status
        skill.skill_md = render_skill_markdown(next_document)

        skill_path = self._skill_path(skill.name)
        skill_path.parent.mkdir(parents=True, exist_ok=True)
        previous_text = skill_path.read_text(encoding="utf-8") if skill_path.exists() else None
        skill_path.write_text(skill.skill_md, encoding="utf-8")
        try:
            await self.skills.session.commit()
            await self.skills.session.refresh(skill)
        except Exception:
            if previous_text is None:
                skill_path.unlink(missing_ok=True)
            else:
                skill_path.write_text(previous_text, encoding="utf-8")
            raise
        return SkillRead.model_validate(skill)

    async def delete_skill(self, skill_id: UUID) -> None:
        skill = await self.skills.get(skill_id)
        if skill is None:
            raise SkillNotFoundError(skill_id)
        await self.skills.session.delete(skill)
        await self.skills.session.commit()
        self._skill_path(skill.name).unlink(missing_ok=True)

    async def bootstrap_skill_library(self) -> None:
        for skill_file in sorted(self.skill_root.glob("*/skill.md")):
            document = parse_skill_markdown(skill_file.read_text(encoding="utf-8"))
            skill_md = render_skill_markdown(document)
            existing = await self._find_by_name(document.name)
            if existing is None:
                await self.skills.add(
                    Skill(
                        name=document.name,
                        description=document.description,
                        domain=document.domain,
                        skill_md=skill_md,
                        version=document.version,
                        status=document.status,
                    ),
                )
            else:
                existing.description = document.description
                existing.domain = document.domain
                existing.skill_md = skill_md
                existing.version = document.version
                existing.status = document.status
        await self.skills.session.commit()

    def _skill_path(self, name: str) -> Path:
        return self.skill_root / normalize_skill_name(name) / "skill.md"

    async def _find_by_name(self, name: str):
        rows = await self.skills.list()
        for skill in rows:
            if skill.name == name:
                return skill
        return None
```

Implementation notes:
- Use `skills/*/skill.md` as the on-disk layout.
- Keep `name` immutable after creation in Day 10; `SkillUpdate` rewrites the existing folder instead of renaming it.
- Parse `payload.skill_md` and reject documents whose front matter name does not match the stored record.
- Write the file first, then commit the DB row, and clean up the file if the DB write fails.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/backend/test_skill_service.py -v`

Expected: `2 passed`.

- [ ] **Step 5: Commit**

```bash
git add backend/app/services/skill_service.py tests/backend/test_skill_service.py
git commit -m "feat: add skill service crud"
```

## Task 3: Skill API and app wiring

**Files:**
- Create: `backend/app/api/skills.py`
- Create: `backend/app/dependencies/skills.py`
- Modify: `backend/app/main.py`
- Create: `tests/backend/test_skills_api.py`

- [ ] **Step 1: Write the failing test**

```python
import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx

from backend.app.config.settings import Settings
from backend.app.dependencies.auth import get_current_user
from backend.app.dependencies.skills import get_skill_service
from backend.app.main import create_app
from backend.app.schemas.skills import SkillRead
from backend.app.services.skill_service import SkillNotFoundError


def build_settings() -> Settings:
    return Settings(
        jwt_secret_key="test-secret-test-secret-test-secret-012345",
        jwt_algorithm="HS256",
        access_token_expire_minutes=60,
        cors_origins="http://localhost:3000",
    )


def make_fake_user():
    return SimpleNamespace(
        id=uuid4(),
        username="qa-admin",
        email="qa@example.com",
        role="admin",
        status="active",
        permissions=["/skills"],
    )


class FakeSkillService:
    def __init__(self) -> None:
        self.items: dict[UUID, SkillRead] = {}

    async def list_skills(self):
        return list(self.items.values())

    async def get_skill(self, skill_id: UUID):
        skill = self.items.get(skill_id)
        if skill is None:
            raise SkillNotFoundError(skill_id)
        return skill

    async def create_skill(self, payload):
        skill = SkillRead(
            id=uuid4(),
            name=payload.name,
            description=payload.description,
            domain=payload.domain,
            skill_md=payload.skill_md,
            version=payload.version,
            status="active",
            created_at=datetime(2026, 8, 8, 9, 0, tzinfo=UTC),
            updated_at=datetime(2026, 8, 8, 9, 0, tzinfo=UTC),
        )
        self.items[skill.id] = skill
        return skill

    async def update_skill(self, skill_id: UUID, payload):
        existing = await self.get_skill(skill_id)
        updated = existing.model_copy(
            update={
                "description": payload.description if payload.description is not None else existing.description,
                "domain": payload.domain if payload.domain is not None else existing.domain,
                "skill_md": payload.skill_md if payload.skill_md is not None else existing.skill_md,
                "version": payload.version if payload.version is not None else existing.version,
                "status": payload.status if payload.status is not None else existing.status,
                "updated_at": datetime(2026, 8, 8, 10, 0, tzinfo=UTC),
            },
        )
        self.items[skill_id] = updated
        return updated

    async def delete_skill(self, skill_id: UUID):
        if skill_id not in self.items:
            raise SkillNotFoundError(skill_id)
        self.items.pop(skill_id)


def test_skill_routes_round_trip():
    service = FakeSkillService()
    app = create_app(build_settings())
    app.dependency_overrides[get_current_user] = make_fake_user
    app.dependency_overrides[get_skill_service] = lambda: service

    async def request_skills():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            list_response = await client.get("/api/v1/skills")
            assert list_response.status_code == 200

            create_response = await client.post(
                "/api/v1/skills",
                json={
                    "name": "payment",
                    "description": "Payment rules",
                    "domain": "payment",
                    "skill_md": """---\nname: payment\n---\n\n# Payment\n""",
                    "version": "1.0",
                },
            )
            assert create_response.status_code == 201

            created = create_response.json()
            update_response = await client.put(
                f"/api/v1/skills/{created['id']}",
                json={
                    "description": "Updated payment rules",
                    "domain": "payment",
                    "skill_md": """---\nname: payment\n---\n\n# Payment\n""",
                    "version": "1.0",
                    "status": "archived",
                },
            )
            assert update_response.status_code == 200

            delete_response = await client.delete(f"/api/v1/skills/{created['id']}")
            assert delete_response.status_code == 204

            missing_response = await client.get(f"/api/v1/skills/{created['id']}")
            assert missing_response.status_code == 404

            return list_response.json(), created, update_response.json()

    listed_skills, created_skill, updated_skill = asyncio.run(request_skills())

    assert listed_skills == []
    assert created_skill["name"] == "payment"
    assert updated_skill["status"] == "archived"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/backend/test_skills_api.py -v`

Expected: fail because the router, dependency, and app registration do not exist yet.

- [ ] **Step 3: Write minimal implementation**

```python
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status

from backend.app.dependencies.auth import get_current_user
from backend.app.dependencies.skills import get_skill_service
from backend.app.schemas.auth import AuthUserRead
from backend.app.schemas.skills import SkillCreate, SkillRead, SkillUpdate
from backend.app.services.skill_markdown import SkillMarkdownError
from backend.app.services.skill_service import SkillAlreadyExistsError, SkillNotFoundError, SkillService

router = APIRouter(prefix="/skills", tags=["skills"])


def raise_skill_not_found(error: SkillNotFoundError) -> None:
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="skill not found") from error


def raise_skill_conflict(error: SkillAlreadyExistsError) -> None:
    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="skill already exists") from error


def raise_invalid_skill_markdown(error: SkillMarkdownError) -> None:
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error


@router.get("", response_model=list[SkillRead])
async def list_skills(
    _current_user: AuthUserRead = Depends(get_current_user),
    skill_service: SkillService = Depends(get_skill_service),
):
    return await skill_service.list_skills()


@router.get("/{skill_id}", response_model=SkillRead)
async def get_skill(
    skill_id: UUID,
    _current_user: AuthUserRead = Depends(get_current_user),
    skill_service: SkillService = Depends(get_skill_service),
):
    try:
        return await skill_service.get_skill(skill_id)
    except SkillNotFoundError as error:
        raise_skill_not_found(error)


@router.post("", response_model=SkillRead, status_code=status.HTTP_201_CREATED)
async def create_skill(
    payload: SkillCreate,
    _current_user: AuthUserRead = Depends(get_current_user),
    skill_service: SkillService = Depends(get_skill_service),
):
    try:
        return await skill_service.create_skill(payload)
    except SkillAlreadyExistsError as error:
        raise_skill_conflict(error)
    except SkillMarkdownError as error:
        raise_invalid_skill_markdown(error)


@router.put("/{skill_id}", response_model=SkillRead)
async def update_skill(
    skill_id: UUID,
    payload: SkillUpdate,
    _current_user: AuthUserRead = Depends(get_current_user),
    skill_service: SkillService = Depends(get_skill_service),
):
    try:
        return await skill_service.update_skill(skill_id, payload)
    except SkillNotFoundError as error:
        raise_skill_not_found(error)
    except SkillMarkdownError as error:
        raise_invalid_skill_markdown(error)


@router.delete("/{skill_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_skill(
    skill_id: UUID,
    _current_user: AuthUserRead = Depends(get_current_user),
    skill_service: SkillService = Depends(get_skill_service),
):
    try:
        await skill_service.delete_skill(skill_id)
    except SkillNotFoundError as error:
        raise_skill_not_found(error)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
```

Add the service factory in `backend/app/dependencies/skills.py`:

```python
from pathlib import Path

from fastapi import Depends

from backend.app.config.settings import Settings, get_settings
from backend.app.db.session import AsyncSession, get_db
from backend.app.repositories.skills import SkillRepository
from backend.app.services.skill_service import SkillService


def create_skill_service(session: AsyncSession, settings: Settings) -> SkillService:
    return SkillService(
        skills=SkillRepository(session),
        skill_root=Path("skills"),
    )


def get_skill_service(
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> SkillService:
    return create_skill_service(session, settings)
```

In `backend/app/main.py`, import the router and startup dependencies:

```python
from backend.app.api.skills import router as skills_router
from backend.app.db.session import SessionLocal
from backend.app.dependencies.skills import create_skill_service
```

Then include the router and bootstrap hook inside `create_app`:

```python
    app.include_router(skills_router, prefix="/api/v1")

    @app.on_event("startup")
    async def bootstrap_skills() -> None:
        async with SessionLocal() as session:
            skill_service = create_skill_service(session, resolved_settings)
            await skill_service.bootstrap_skill_library()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/backend/test_skills_api.py -v`

Expected: `1 passed`.

- [ ] **Step 5: Commit**

```bash
git add backend/app/api/skills.py backend/app/dependencies/skills.py backend/app/main.py tests/backend/test_skills_api.py
git commit -m "feat: wire skill api"
```

## Task 4: Starter skill files and bootstrap smoke

**Files:**
- Create: `skills/payment/skill.md`
- Create: `skills/order/skill.md`
- Create: `skills/refund/skill.md`
- Create: `tests/backend/test_skill_seeds.py`

- [ ] **Step 1: Write the failing test**

```python
from pathlib import Path

from backend.app.services.skill_markdown import parse_skill_markdown


def test_seed_skill_files_exist_and_parse():
    root = Path("/Users/kimbal/Downloads/code/ai-qa-platform/skills")

    payment = parse_skill_markdown((root / "payment" / "skill.md").read_text(encoding="utf-8"))
    order = parse_skill_markdown((root / "order" / "skill.md").read_text(encoding="utf-8"))
    refund = parse_skill_markdown((root / "refund" / "skill.md").read_text(encoding="utf-8"))

    assert [payment.name, order.name, refund.name] == ["payment", "order", "refund"]
    assert payment.status == "active"
    assert order.domain == "order"
    assert refund.domain == "refund"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/backend/test_skill_seeds.py -v`

Expected: fail because the three committed skill files do not exist yet.

- [ ] **Step 3: Write the seed files**

```md
<!-- skills/payment/skill.md -->
---
name: payment
description: Baseline QA rules for payment flows.
domain: payment
version: 1.0
status: active
---

# Payment

Use this skill for authorization, capture, retry, and idempotency checks.

Focus on duplicate submission prevention, gateway timeout recovery, and reconciliation with order state.
```

```md
<!-- skills/order/skill.md -->
---
name: order
description: Baseline QA rules for order lifecycle flows.
domain: order
version: 1.0
status: active
---

# Order

Use this skill for create, confirm, cancel, and state transition checks.

Focus on inventory coupling, cancellation rules, and downstream sync validation.
```

```md
<!-- skills/refund/skill.md -->
---
name: refund
description: Baseline QA rules for refund and reversal flows.
domain: refund
version: 1.0
status: active
---

# Refund

Use this skill for eligibility, partial refunds, duplicate refund prevention, and reconciliation.

Focus on refundable states, ledger consistency, and duplicate payout protection.
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/backend/test_skill_seeds.py -v`

Expected: `1 passed`.

- [ ] **Step 5: Commit**

```bash
git add skills/payment/skill.md skills/order/skill.md skills/refund/skill.md tests/backend/test_skill_seeds.py
git commit -m "feat: add starter skill library"
```

## Task 5: Frontend skill client

**Files:**
- Create: `frontend/src/api/skill.ts`
- Create: `frontend/tests/skill.spec.ts`

- [ ] **Step 1: Write the failing test**

```typescript
import { createSkillClient, createSkillDraft, serializeCreateSkillDraft, serializeUpdateSkillDraft } from '@/api/skill'

describe('skill api', () => {
  it('maps backend records into camelCase skill data', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        JSON.stringify([
          {
            id: '11111111-1111-1111-1111-111111111111',
            name: 'payment',
            description: 'Payment rules',
            domain: 'payment',
            skill_md: '---\nname: payment\n---\n\n# Payment\n',
            version: '1.0',
            status: 'active',
            created_at: '2026-08-08T09:00:00Z',
            updated_at: '2026-08-08T09:00:00Z',
          },
        ]),
        {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        },
      ) as Response,
    )

    const client = createSkillClient({ baseUrl: '/api/v1' })
    const skills = await client.list('token-123')

    expect(fetchMock).toHaveBeenCalledWith('/api/v1/skills', {
      headers: { Authorization: 'Bearer token-123' },
    })
    expect(skills[0]).toMatchObject({
      name: 'payment',
      domain: 'payment',
      version: '1.0',
      status: 'active',
    })

    fetchMock.mockRestore()
  })

  it('serializes create and update drafts separately', () => {
    const draft = createSkillDraft({
      id: '11111111-1111-1111-1111-111111111111',
      name: 'payment',
      description: 'Payment rules',
      domain: 'payment',
      skillMd: '---\nname: payment\n---\n\n# Payment\n',
      version: '1.0',
      status: 'active',
      createdAt: '2026-08-08T09:00:00Z',
      updatedAt: '2026-08-08T09:00:00Z',
    })

    expect(serializeCreateSkillDraft(draft)).toEqual({
      name: 'payment',
      description: 'Payment rules',
      domain: 'payment',
      skill_md: '---\nname: payment\n---\n\n# Payment\n',
      version: '1.0',
      status: 'active',
    })

    expect(serializeUpdateSkillDraft(draft)).toEqual({
      description: 'Payment rules',
      domain: 'payment',
      skill_md: '---\nname: payment\n---\n\n# Payment\n',
      version: '1.0',
      status: 'active',
    })
  })
})
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd frontend && npm test -- tests/skill.spec.ts`

Expected: fail because `@/api/skill` does not exist yet.

- [ ] **Step 3: Write minimal implementation**

```typescript
export interface SkillRecord {
  id: string
  name: string
  description: string | null
  domain: string | null
  skillMd: string
  version: string
  status: string
  createdAt: string
  updatedAt: string
}

export interface SkillDraft {
  name: string
  description: string
  domain: string
  skillMd: string
  version: string
  status: string
}

interface SkillRecordResponse {
  id: string
  name: string
  description?: string | null
  domain?: string | null
  skill_md: string
  version: string
  status: string
  created_at: string
  updated_at: string
}

function mapSkill(payload: SkillRecordResponse): SkillRecord {
  return {
    id: payload.id,
    name: payload.name,
    description: payload.description ?? null,
    domain: payload.domain ?? null,
    skillMd: payload.skill_md,
    version: payload.version,
    status: payload.status,
    createdAt: payload.created_at,
    updatedAt: payload.updated_at,
  }
}

export function createSkillDraft(skill?: SkillRecord | null): SkillDraft {
  return {
    name: skill?.name ?? '',
    description: skill?.description ?? '',
    domain: skill?.domain ?? '',
    skillMd:
      skill?.skillMd ??
      '---\nname:\ndescription:\ndomain:\nversion: 1.0\nstatus: active\n---\n\n# New Skill\n',
    version: skill?.version ?? '1.0',
    status: skill?.status ?? 'active',
  }
}

function normalizeOptionalText(value: string) {
  const trimmed = value.trim()
  return trimmed.length > 0 ? trimmed : null
}

export function serializeCreateSkillDraft(draft: SkillDraft) {
  return {
    name: draft.name.trim(),
    description: normalizeOptionalText(draft.description),
    domain: normalizeOptionalText(draft.domain),
    skill_md: draft.skillMd,
    version: draft.version.trim() || '1.0',
    status: draft.status.trim() || 'active',
  }
}

export function serializeUpdateSkillDraft(draft: SkillDraft) {
  return {
    description: normalizeOptionalText(draft.description),
    domain: normalizeOptionalText(draft.domain),
    skill_md: draft.skillMd,
    version: draft.version.trim() || '1.0',
    status: draft.status.trim() || 'active',
  }
}

async function parseJsonResponse<T>(response: Response): Promise<T> {
  const payload = await response.json().catch(() => null)
  if (!response.ok) {
    const message = typeof payload?.detail === 'string' ? payload.detail : `Request failed with status ${response.status}`
    throw new Error(message)
  }
  return payload as T
}

function authHeaders(accessToken?: string | null) {
  return accessToken ? { Authorization: `Bearer ${accessToken}` } : undefined
}

function jsonHeaders(accessToken?: string | null) {
  return {
    'Content-Type': 'application/json',
    ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
  }
}

export function createSkillClient({ baseUrl = '/api/v1', fetchImpl = globalThis.fetch.bind(globalThis) } = {}) {
  const apiBaseUrl = baseUrl.replace(/\/+$/, '') || '/api/v1'
  return {
    async list(accessToken?: string | null) {
      const response = await fetchImpl(`${apiBaseUrl}/skills`, { headers: authHeaders(accessToken) })
      const payload = await parseJsonResponse<SkillRecordResponse[]>(response)
      return payload.map(mapSkill)
    },
    async get(skillId: string, accessToken?: string | null) {
      const response = await fetchImpl(`${apiBaseUrl}/skills/${skillId}`, { headers: authHeaders(accessToken) })
      const payload = await parseJsonResponse<SkillRecordResponse>(response)
      return mapSkill(payload)
    },
    async create(draft: SkillDraft, accessToken?: string | null) {
      const response = await fetchImpl(`${apiBaseUrl}/skills`, {
        method: 'POST',
        headers: jsonHeaders(accessToken),
        body: JSON.stringify(serializeCreateSkillDraft(draft)),
      })
      const payload = await parseJsonResponse<SkillRecordResponse>(response)
      return mapSkill(payload)
    },
    async update(skillId: string, draft: SkillDraft, accessToken?: string | null) {
      const response = await fetchImpl(`${apiBaseUrl}/skills/${skillId}`, {
        method: 'PUT',
        headers: jsonHeaders(accessToken),
        body: JSON.stringify(serializeUpdateSkillDraft(draft)),
      })
      const payload = await parseJsonResponse<SkillRecordResponse>(response)
      return mapSkill(payload)
    },
    async remove(skillId: string, accessToken?: string | null) {
      const response = await fetchImpl(`${apiBaseUrl}/skills/${skillId}`, {
        method: 'DELETE',
        headers: authHeaders(accessToken),
      })
      if (!response.ok) {
        await parseJsonResponse(response)
      }
    },
  }
}
```

Keep `serializeUpdateSkillDraft` name-safe: update requests do not include `name` because the backend update contract keeps the folder slug immutable in Day 10.

- [ ] **Step 4: Run test to verify it passes**

Run: `cd frontend && npm test -- tests/skill.spec.ts`

Expected: `2 passed`.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/api/skill.ts frontend/tests/skill.spec.ts
git commit -m "feat: add skill api client"
```

## Task 6: Skill center page and editor shell

**Files:**
- Modify: `frontend/src/views/skills/index.vue`
- Create: `frontend/src/components/SkillEditor/SkillEditorPanel.vue`
- Create: `frontend/tests/skills-page.spec.ts`

- [ ] **Step 1: Write the failing test**

```typescript
import { mount, flushPromises } from '@vue/test-utils'
import SkillsPage from '@/views/skills/index.vue'

const skillClient = {
  list: vi.fn().mockResolvedValue([
    {
      id: '11111111-1111-1111-1111-111111111111',
      name: 'payment',
      description: 'Payment rules',
      domain: 'payment',
      skillMd: '---\nname: payment\n---\n\n# Payment\n',
      version: '1.0',
      status: 'active',
      createdAt: '2026-08-08T09:00:00Z',
      updatedAt: '2026-08-08T09:00:00Z',
    },
  ]),
  create: vi.fn(),
  update: vi.fn().mockResolvedValue(undefined),
  remove: vi.fn().mockResolvedValue(undefined),
}

vi.mock('@/api/skill', () => ({
  createSkillClient: () => skillClient,
  createSkillDraft: () => ({
    name: '',
    description: '',
    domain: '',
    skillMd: '---\nname:\n---\n\n# New Skill\n',
    version: '1.0',
    status: 'active',
  }),
}))

vi.mock('@/stores/user', () => ({
  useUserStore: () => ({ token: 'token-123', visibleNavigation: [] }),
}))

describe('skills page', () => {
  it('loads the starter skills and opens one in the editor', async () => {
    const wrapper = mount(SkillsPage, {
      global: {
        stubs: ['RouterLink', 'a-button', 'a-tag', 'a-empty', 'a-alert', 'a-input', 'a-textarea', 'a-select', 'a-option'],
      },
    })

    await flushPromises()

    expect(skillClient.list).toHaveBeenCalledWith('token-123')
    expect(wrapper.text()).toContain('payment')
  })
})
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd frontend && npm test -- tests/skills-page.spec.ts`

Expected: fail because the placeholder page and editor shell do not exist yet.

- [ ] **Step 3: Write minimal implementation**

```vue
<!-- frontend/src/components/SkillEditor/SkillEditorPanel.vue -->
<script setup lang="ts">
import type { SkillDraft } from '@/api/skill'

const props = defineProps<{
  mode: 'create' | 'edit'
  draft: SkillDraft
  saving: boolean
  deleting: boolean
}>()

const emit = defineEmits<{
  (event: 'update:draft', draft: SkillDraft): void
  (event: 'save'): void
  (event: 'reset'): void
  (event: 'remove'): void
}>()
</script>
```

```vue
<!-- frontend/src/views/skills/index.vue -->
<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { createSkillClient, createSkillDraft, type SkillDraft, type SkillRecord } from '@/api/skill'
import SkillEditorPanel from '@/components/SkillEditor/SkillEditorPanel.vue'
import { useUserStore } from '@/stores/user'

const skillClient = createSkillClient({ baseUrl: import.meta.env.VITE_API_BASE_URL ?? '/api/v1' })
const userStore = useUserStore()
const skills = ref<SkillRecord[]>([])
const selectedSkill = ref<SkillRecord | null>(null)
const draft = ref<SkillDraft>(createSkillDraft())
const editorMode = ref<'create' | 'edit'>('create')
const loading = ref(false)
const saving = ref(false)
const deleting = ref(false)
const errorMessage = ref('')

async function loadSkills() {
  loading.value = true
  errorMessage.value = ''
  try {
    skills.value = await skillClient.list(userStore.token)
    if (!selectedSkill.value && skills.value.length > 0) {
      selectSkill(skills.value[0])
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : 'Failed to load skills.'
  } finally {
    loading.value = false
  }
}

function selectSkill(skill: SkillRecord) {
  selectedSkill.value = skill
  editorMode.value = 'edit'
  draft.value = createSkillDraft(skill)
}

function startCreate() {
  selectedSkill.value = null
  editorMode.value = 'create'
  draft.value = createSkillDraft()
}

async function saveSkill() {
  saving.value = true
  errorMessage.value = ''
  try {
    const saved =
      editorMode.value === 'create'
        ? await skillClient.create(draft.value, userStore.token)
        : selectedSkill.value
          ? await skillClient.update(selectedSkill.value.id, draft.value, userStore.token)
          : null
    await loadSkills()
    if (saved) {
      selectSkill(saved)
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : 'Failed to save skill.'
  } finally {
    saving.value = false
  }
}

async function deleteSkill() {
  if (!selectedSkill.value) {
    return
  }
  deleting.value = true
  errorMessage.value = ''
  try {
    await skillClient.remove(selectedSkill.value.id, userStore.token)
    startCreate()
    await loadSkills()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : 'Failed to delete skill.'
  } finally {
    deleting.value = false
  }
}

onMounted(loadSkills)
</script>
```

The page should use the same operational style as projects and knowledge: dense header, action buttons with icons, a left-side table of skills, and a right-side editor panel with save/reset/delete actions. Keep name read-only when editing; only the create flow can set a name.

- [ ] **Step 4: Run test to verify it passes**

Run: `cd frontend && npm test -- tests/skills-page.spec.ts`

Expected: `1 passed`.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/views/skills/index.vue frontend/src/components/SkillEditor/SkillEditorPanel.vue frontend/tests/skills-page.spec.ts
git commit -m "feat: add skill center page"
```

## Task 7: Final verification and browser smoke

**Files:**
- No file changes expected.

- [ ] **Step 1: Run the backend suite**

Run:

```bash
pytest tests/backend/test_skill_markdown.py tests/backend/test_skill_service.py tests/backend/test_skills_api.py tests/backend/test_skill_seeds.py -v
```

Expected: all backend skill tests pass cleanly.

- [ ] **Step 2: Run the frontend suite**

Run:

```bash
cd frontend && npm test -- tests/skill.spec.ts tests/skills-page.spec.ts
cd frontend && npm run typecheck
cd frontend && npm run build
```

Expected: Vitest passes, typecheck is clean, and the production build succeeds.

- [ ] **Step 3: Smoke the local app**

If a frontend dev server is not already running, start one on `http://127.0.0.1:4173/` and open `/skills`.

Expected: the Skills page shows the three starter skills, selecting one loads its editor state, and a save operation round-trips through the API without breaking the list.

- [ ] **Step 4: Commit the implementation work**

```bash
git status --short
git add .
git commit -m "feat: ship skill system mvp"
```

## Self-Review

- Spec coverage: parser, CRUD, API, seed files, frontend client, UI shell, and smoke verification all have dedicated tasks.
- Placeholder scan: no unfinished placeholder markers remain in the plan steps.
- Type consistency: `SkillCreate` and `SkillUpdate` stay aligned with the current backend schema, and the update flow keeps `name` immutable so the file path remains stable.
