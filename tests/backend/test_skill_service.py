import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from backend.app.schemas.skills import SkillCreate, SkillUpdate
from backend.app.services.skill_service import (
    SkillAlreadyExistsError,
    SkillMarkdownError,
    SkillNotFoundError,
    SkillService,
)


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
    def __init__(self, repository, *, fail_commits: int = 0, fail_refreshes: int = 0) -> None:
        self.repository = repository
        self.commits = 0
        self.fail_commits = fail_commits
        self.fail_refreshes = fail_refreshes
        self.pending_adds: list[FakeSkill] = []
        self.pending_deletes: list[FakeSkill] = []

    async def commit(self):
        if self.fail_commits:
            self.fail_commits -= 1
            self.pending_adds.clear()
            self.pending_deletes.clear()
            raise RuntimeError("database commit failed")

        for instance in self.pending_adds:
            self.repository.items[instance.id] = instance
        for instance in self.pending_deletes:
            self.repository.items.pop(instance.id, None)
        self.pending_adds.clear()
        self.pending_deletes.clear()
        self.commits += 1

    async def refresh(self, instance):
        if self.fail_refreshes:
            self.fail_refreshes -= 1
            raise RuntimeError("database refresh failed")
        if instance.id in self.repository.items:
            instance.updated_at = datetime(2026, 8, 8, 10, 0, tzinfo=UTC)

    async def delete(self, instance):
        self.pending_deletes.append(instance)


class FakeSkillRepository:
    def __init__(
        self,
        skills: list[FakeSkill] | None = None,
        *,
        fail_commits: int = 0,
        fail_refreshes: int = 0,
        fail_gets: int = 0,
        list_delay: float = 0,
    ) -> None:
        self.items = {skill.id: skill for skill in (skills or [])}
        self.session = FakeSession(self, fail_commits=fail_commits, fail_refreshes=fail_refreshes)
        self.fail_gets = fail_gets
        self.list_delay = list_delay
        self.active_lists = 0
        self.max_active_lists = 0

    async def list(self, statement=None):
        if statement is not None:
            raise TypeError("FakeSkillRepository.list does not accept SQLAlchemy statements")
        self.active_lists += 1
        self.max_active_lists = max(self.max_active_lists, self.active_lists)
        try:
            if self.list_delay:
                await asyncio.sleep(self.list_delay)
            return sorted(self.items.values(), key=lambda skill: skill.created_at, reverse=True)
        finally:
            self.active_lists -= 1

    async def get(self, object_id):
        if self.fail_gets:
            self.fail_gets -= 1
            raise RuntimeError("database get failed")
        return self.items.get(object_id)

    async def add(self, instance):
        if getattr(instance, "id", None) is None:
            instance.id = uuid4()
        if getattr(instance, "created_at", None) is None:
            instance.created_at = datetime(2026, 8, 8, 10, 0, tzinfo=UTC)
        if getattr(instance, "updated_at", None) is None:
            instance.updated_at = instance.created_at
        self.session.pending_adds.append(instance)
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


def test_skill_service_cleans_up_staged_create_file_on_commit_failure(tmp_path: Path):
    service = build_service(tmp_path, FakeSkillRepository(fail_commits=1))

    with pytest.raises(RuntimeError, match="database commit failed"):
        asyncio.run(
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

Use this skill when validating payment creation.
""",
                    version="1.0",
                ),
            ),
        )

    skill_path = tmp_path / "skills" / "payment" / "skill.md"
    skill_dir = tmp_path / "skills" / "payment"
    assert not skill_path.exists()
    assert not skill_dir.exists()


def test_skill_service_preserves_staged_update_file_on_commit_failure(tmp_path: Path):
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
    repository = FakeSkillRepository([skill], fail_commits=1)
    service = build_service(tmp_path, repository)

    skill_path = tmp_path / "skills" / "payment" / "skill.md"
    skill_path.parent.mkdir(parents=True, exist_ok=True)
    skill_path.write_text(skill.skill_md, encoding="utf-8")
    old_skill_md = skill.skill_md

    with pytest.raises(RuntimeError, match="database commit failed"):
        asyncio.run(
            service.update_skill(
                skill.id,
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

    assert skill_path.read_text(encoding="utf-8") == old_skill_md
    assert skill.skill_md == old_skill_md
    assert sorted(path.name for path in skill_path.parent.iterdir()) == ["skill.md"]


def test_skill_service_preserves_skill_file_on_delete_commit_failure(tmp_path: Path):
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
    repository = FakeSkillRepository([skill], fail_commits=1)
    service = build_service(tmp_path, repository)

    skill_path = tmp_path / "skills" / "payment" / "skill.md"
    skill_path.parent.mkdir(parents=True, exist_ok=True)
    skill_path.write_text(skill.skill_md, encoding="utf-8")

    with pytest.raises(RuntimeError, match="database commit failed"):
        asyncio.run(service.delete_skill(skill.id))

    assert skill_path.exists()
    assert skill_path.read_text(encoding="utf-8") == skill.skill_md


def test_skill_service_survives_create_refresh_failure(tmp_path: Path):
    repository = FakeSkillRepository(fail_refreshes=1)
    service = build_service(tmp_path, repository)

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

Use this skill when validating payment creation.
""",
                version="1.0",
            ),
        ),
    )

    skill_path = tmp_path / "skills" / "payment" / "skill.md"
    assert skill_path.exists()
    assert created.name == "payment"
    assert created.description == "Baseline QA rules for payment flows."


def test_skill_service_survives_create_refresh_and_fallback_get_failure(tmp_path: Path):
    repository = FakeSkillRepository(fail_refreshes=1, fail_gets=1)
    service = build_service(tmp_path, repository)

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

Use this skill when validating payment creation.
""",
                version="1.0",
            ),
        ),
    )

    skill_path = tmp_path / "skills" / "payment" / "skill.md"
    assert skill_path.exists()
    assert created.name == "payment"
    assert created.id in repository.items


def test_skill_service_survives_update_refresh_failure(tmp_path: Path):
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
    repository = FakeSkillRepository([skill], fail_refreshes=1)
    service = build_service(tmp_path, repository)

    skill_path = tmp_path / "skills" / "payment" / "skill.md"
    skill_path.parent.mkdir(parents=True, exist_ok=True)
    skill_path.write_text(skill.skill_md, encoding="utf-8")

    updated = asyncio.run(
        service.update_skill(
            skill.id,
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


def test_skill_service_rejects_create_name_mismatch(tmp_path: Path):
    service = build_service(tmp_path)

    with pytest.raises(SkillMarkdownError, match="name must match"):
        asyncio.run(
            service.create_skill(
                SkillCreate(
                    name="payment",
                    description="Payment rules",
                    domain="payment",
                    skill_md="""---
name: refund
description: Refund rules
domain: refund
version: 1.0
status: active
---

# Refund

Use this skill for refund checks.
""",
                    version="1.0",
                ),
            ),
        )

    assert not (tmp_path / "skills" / "payment" / "skill.md").exists()


def test_skill_service_rejects_duplicate_create(tmp_path: Path):
    service = build_service(tmp_path)
    payload = SkillCreate(
        name="payment",
        description="Payment rules",
        domain="payment",
        skill_md="""---
name: payment
description: Payment rules
domain: payment
version: 1.0
status: active
---

# Payment

Use this skill for payment checks.
""",
        version="1.0",
    )

    asyncio.run(service.create_skill(payload))

    with pytest.raises(SkillAlreadyExistsError):
        asyncio.run(service.create_skill(payload))


def test_skill_service_serializes_concurrent_same_name_create(tmp_path: Path):
    repository = FakeSkillRepository(list_delay=0.01)
    service = build_service(tmp_path, repository)
    payload = SkillCreate(
        name="payment",
        description="Payment rules",
        domain="payment",
        skill_md="""---
name: payment
description: Payment rules
domain: payment
version: 1.0
status: active
---

# Payment

Use this skill for payment checks.
""",
        version="1.0",
    )

    async def create_twice():
        return await asyncio.gather(
            service.create_skill(payload),
            service.create_skill(payload),
            return_exceptions=True,
        )

    results = asyncio.run(create_twice())

    created = [result for result in results if not isinstance(result, Exception)]
    failures = [result for result in results if isinstance(result, SkillAlreadyExistsError)]
    assert len(created) == 1
    assert len(failures) == 1
    assert repository.max_active_lists == 1
    assert (tmp_path / "skills" / "payment" / "skill.md").exists()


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


def test_skill_service_rejects_update_name_mismatch(tmp_path: Path):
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

    with pytest.raises(SkillMarkdownError, match="name must match"):
        asyncio.run(
            service.update_skill(
                skill.id,
                SkillUpdate(
                    skill_md="""---
name: refund
description: Refund rules
domain: refund
version: 1.0
status: active
---

# Refund

Use this skill for refund checks.
""",
                ),
            ),
        )

    assert not (tmp_path / "skills" / "payment" / "skill.md").exists()


def test_skill_service_raises_for_missing_skill_operations(tmp_path: Path):
    service = build_service(tmp_path)
    missing_id = uuid4()

    with pytest.raises(SkillNotFoundError):
        asyncio.run(service.get_skill(missing_id))

    with pytest.raises(SkillNotFoundError):
        asyncio.run(service.update_skill(missing_id, SkillUpdate(description="Missing")))

    with pytest.raises(SkillNotFoundError):
        asyncio.run(service.delete_skill(missing_id))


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


def test_skill_service_bootstrap_deletes_stale_rows_when_root_is_absent(tmp_path: Path):
    orphan = FakeSkill(
        id=uuid4(),
        name="orphan",
        description="Orphan skill",
        domain="ops",
        skill_md="""---
name: orphan
description: Orphan skill
domain: ops
version: 1.0
status: active
---

# Orphan
""",
        version="1.0",
        status="active",
    )
    repository = FakeSkillRepository([orphan])
    service = build_service(tmp_path, repository)

    assert not service.skill_root.exists()

    asyncio.run(service.bootstrap_skill_library())

    assert repository.items == {}


def test_skill_service_bootstrap_deletes_stale_rows(tmp_path: Path):
    orphan = FakeSkill(
        id=uuid4(),
        name="orphan",
        description="Orphan skill",
        domain="ops",
        skill_md="""---
name: orphan
description: Orphan skill
domain: ops
version: 1.0
status: active
---

# Orphan
""",
        version="1.0",
        status="active",
    )
    repository = FakeSkillRepository([orphan])
    service = build_service(tmp_path, repository)
    service.skill_root.mkdir(parents=True, exist_ok=True)

    asyncio.run(service.bootstrap_skill_library())

    assert repository.items == {}


def test_skill_service_bootstrap_creates_and_updates_file_backed_rows(tmp_path: Path):
    stale_payment = FakeSkill(
        id=uuid4(),
        name="payment",
        description="Old payment rules",
        domain="legacy",
        skill_md="""---
name: payment
description: Old payment rules
domain: legacy
version: 0.1
status: inactive
---

# Payment

Old content.
""",
        version="0.1",
        status="inactive",
    )
    repository = FakeSkillRepository([stale_payment])
    service = build_service(tmp_path, repository)

    payment_dir = service.skill_root / "payment"
    refund_dir = service.skill_root / "refund"
    payment_dir.mkdir(parents=True, exist_ok=True)
    refund_dir.mkdir(parents=True, exist_ok=True)
    payment_dir.joinpath("skill.md").write_text(
        """---
name: payment
description: Updated payment rules
domain: payment
version: 2.0
status: active
---

# Payment

Use this skill for payment checks.
""",
        encoding="utf-8",
    )
    refund_dir.joinpath("skill.md").write_text(
        """---
name: refund
description: Refund rules
domain: refund
version: 1.0
status: active
---

# Refund

Use this skill for refund checks.
""",
        encoding="utf-8",
    )

    asyncio.run(service.bootstrap_skill_library())

    skills_by_name = {skill.name: skill for skill in repository.items.values()}
    assert set(skills_by_name) == {"payment", "refund"}
    assert skills_by_name["payment"].description == "Updated payment rules"
    assert skills_by_name["payment"].domain == "payment"
    assert skills_by_name["payment"].version == "2.0"
    assert "payment checks" in skills_by_name["payment"].skill_md
    assert skills_by_name["refund"].description == "Refund rules"


def test_skill_service_bootstrap_rejects_duplicate_skill_names(tmp_path: Path):
    skill_root = tmp_path / "skills"
    payment_dir = skill_root / "payment"
    payment_variant_dir = skill_root / "payment-"
    payment_dir.mkdir(parents=True, exist_ok=True)
    payment_variant_dir.mkdir(parents=True, exist_ok=True)
    payment_dir.joinpath("skill.md").write_text(
        """---
name: payment
description: Payment skill
domain: payment
version: 1.0
status: active
---

# Payment
        """,
        encoding="utf-8",
    )
    payment_variant_dir.joinpath("skill.md").write_text(
        """---
name: payment
description: Duplicate payment skill
domain: refund
version: 1.0
status: active
---

# Refund
""",
        encoding="utf-8",
    )

    service = build_service(tmp_path)

    with pytest.raises(SkillMarkdownError, match="duplicate skill name"):
        asyncio.run(service.bootstrap_skill_library())


def test_skill_service_bootstrap_rejects_normalized_name_collisions(tmp_path: Path):
    skill_root = tmp_path / "skills"
    payment_dir = skill_root / "payment-rules"
    payment_variant_dir = skill_root / "payment-rules-"
    payment_dir.mkdir(parents=True, exist_ok=True)
    payment_variant_dir.mkdir(parents=True, exist_ok=True)
    payment_dir.joinpath("skill.md").write_text(
        """---
name: Payment Rules
description: Payment skill
domain: payment
version: 1.0
status: active
---

# Payment
""",
        encoding="utf-8",
    )
    payment_variant_dir.joinpath("skill.md").write_text(
        """---
name: payment rules
description: Duplicate payment skill
domain: payment
version: 1.0
status: active
---

# Payment Duplicate
""",
        encoding="utf-8",
    )

    service = build_service(tmp_path)

    with pytest.raises(SkillMarkdownError, match="duplicate skill name"):
        asyncio.run(service.bootstrap_skill_library())


def test_skill_service_bootstrap_rejects_folder_name_mismatch(tmp_path: Path):
    skill_root = tmp_path / "skills"
    mismatch_dir = skill_root / "qa-rules"
    mismatch_dir.mkdir(parents=True, exist_ok=True)
    mismatch_dir.joinpath("skill.md").write_text(
        """---
name: payment
description: Payment skill
domain: payment
version: 1.0
status: active
---

# Payment
""",
        encoding="utf-8",
    )

    service = build_service(tmp_path)

    with pytest.raises(SkillMarkdownError, match="folder name must match"):
        asyncio.run(service.bootstrap_skill_library())
