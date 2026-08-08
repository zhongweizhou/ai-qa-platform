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


def test_skill_service_uses_markdown_metadata_when_create_includes_skill_md(tmp_path: Path):
    service = build_service(tmp_path)

    created = asyncio.run(
        service.create_skill(
            SkillCreate(
                name="payment",
                description="Request-only description",
                domain="request-domain",
                skill_md="""---
name: payment
description: Updated payment rules from markdown
domain: payment
version: 2.0
status: active
---

# Payment

Use this skill for new payment checks.
""",
                version="9.9",
            ),
        ),
    )

    assert created.description == "Updated payment rules from markdown"
    assert created.domain == "payment"
    assert created.version == "2.0"
    assert created.status == "active"

    skill_path = tmp_path / "skills" / "payment" / "skill.md"
    assert "Use this skill for new payment checks." in skill_path.read_text(encoding="utf-8")


def test_skill_service_uses_markdown_metadata_when_update_includes_skill_md(tmp_path: Path):
    skill = FakeSkill(
        id=uuid4(),
        name="payment",
        description="Old payment rules",
        domain="payment",
        skill_md="""---
name: payment
description: Old payment rules
domain: payment
version: 1.0
status: active
---

# Payment

Use this skill for legacy payment checks.
""",
        version="1.0",
        status="active",
    )
    service = build_service(tmp_path, FakeSkillRepository([skill]))

    updated = asyncio.run(
        service.update_skill(
            skill.id,
            SkillUpdate(
                description="Request-only description",
                domain="request-domain",
                skill_md="""---
name: payment
description: Updated payment rules from markdown
domain: payment
version: 2.0
status: archived
---

# Payment

Use this skill for new payment checks.
""",
                version="9.9",
                status="inactive",
            ),
        ),
    )

    assert updated.description == "Updated payment rules from markdown"
    assert updated.domain == "payment"
    assert updated.version == "2.0"
    assert updated.status == "archived"

    skill_path = tmp_path / "skills" / "payment" / "skill.md"
    assert "Use this skill for new payment checks." in skill_path.read_text(encoding="utf-8")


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
