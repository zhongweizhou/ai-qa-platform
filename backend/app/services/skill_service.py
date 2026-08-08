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
    def __init__(self, skills: SkillRepository, skill_root: str | Path) -> None:
        self.skills = skills
        self.skill_root = Path(skill_root)

    @staticmethod
    def _build_read(skill: Skill) -> SkillRead:
        return SkillRead.model_validate(skill)

    def _skill_path(self, name: str) -> Path:
        return self.skill_root / normalize_skill_name(name) / "skill.md"

    async def _find_by_name(self, name: str) -> Skill | None:
        skills = await self.skills.list(select(Skill).where(Skill.name == name))
        return next((skill for skill in skills if skill.name == name), None)

    @staticmethod
    def _document_from_create(payload: SkillCreate) -> SkillMarkdownDocument:
        parsed = parse_skill_markdown(payload.skill_md)
        if parsed.name != payload.name:
            raise SkillMarkdownError("skill markdown name must match payload name")
        return SkillMarkdownDocument(
            name=payload.name,
            description=payload.description if payload.description is not None else parsed.description,
            domain=payload.domain if payload.domain is not None else parsed.domain,
            version=payload.version if payload.version is not None else parsed.version,
            status=parsed.status,
            body=parsed.body,
        )

    @staticmethod
    def _document_from_update(skill: Skill, payload: SkillUpdate) -> SkillMarkdownDocument:
        if payload.skill_md is not None:
            parsed = parse_skill_markdown(payload.skill_md)
            if parsed.name != skill.name:
                raise SkillMarkdownError("skill markdown name must match existing skill")
            return parsed

        base = parse_skill_markdown(skill.skill_md)
        return SkillMarkdownDocument(
            name=skill.name,
            description=payload.description if payload.description is not None else base.description,
            domain=payload.domain if payload.domain is not None else base.domain,
            version=payload.version if payload.version is not None else base.version,
            status=payload.status if payload.status is not None else base.status,
            body=base.body,
        )

    async def list_skills(self) -> list[SkillRead]:
        skills = await self.skills.list(select(Skill).order_by(Skill.created_at.desc()))
        return [self._build_read(skill) for skill in skills]

    async def get_skill(self, skill_id: UUID) -> SkillRead:
        skill = await self.skills.get(skill_id)
        if skill is None:
            raise SkillNotFoundError(skill_id)
        return self._build_read(skill)

    async def create_skill(self, payload: SkillCreate) -> SkillRead:
        document = self._document_from_create(payload)
        skill_path = self._skill_path(document.name)

        if await self._find_by_name(document.name) is not None or skill_path.exists():
            raise SkillAlreadyExistsError(document.name)

        skill_md = render_skill_markdown(document)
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
            if skill_path.exists():
                skill_path.unlink()
            raise

        return self._build_read(skill)

    async def update_skill(self, skill_id: UUID, payload: SkillUpdate) -> SkillRead:
        skill = await self.skills.get(skill_id)
        if skill is None:
            raise SkillNotFoundError(skill_id)

        previous_skill_md = skill.skill_md
        previous_description = skill.description
        previous_domain = skill.domain
        previous_version = skill.version
        previous_status = skill.status

        document = self._document_from_update(skill, payload)
        skill_md = render_skill_markdown(document)
        skill_path = self._skill_path(skill.name)
        skill_path.parent.mkdir(parents=True, exist_ok=True)
        skill_path.write_text(skill_md, encoding="utf-8")

        skill.description = document.description
        skill.domain = document.domain
        skill.skill_md = skill_md
        skill.version = document.version
        skill.status = document.status

        try:
            await self.skills.session.commit()
            await self.skills.session.refresh(skill)
        except Exception:
            skill.description = previous_description
            skill.domain = previous_domain
            skill.skill_md = previous_skill_md
            skill.version = previous_version
            skill.status = previous_status
            skill_path.write_text(previous_skill_md, encoding="utf-8")
            raise

        return self._build_read(skill)

    async def delete_skill(self, skill_id: UUID) -> None:
        skill = await self.skills.get(skill_id)
        if skill is None:
            raise SkillNotFoundError(skill_id)

        skill_path = self._skill_path(skill.name)
        await self.skills.session.delete(skill)
        await self.skills.session.commit()

        try:
            skill_path.unlink()
        except FileNotFoundError:
            pass

    async def bootstrap_skill_library(self) -> None:
        if not self.skill_root.exists():
            return

        existing_skills = await self.skills.list(select(Skill))
        existing_by_name = {skill.name: skill for skill in existing_skills}
        changed_skills: list[Skill] = []

        for skill_path in sorted(self.skill_root.glob("*/skill.md")):
            document = parse_skill_markdown(skill_path.read_text(encoding="utf-8"))
            skill_md = render_skill_markdown(document)
            skill = existing_by_name.get(document.name)
            if skill is None:
                skill = Skill(
                    name=document.name,
                    description=document.description,
                    domain=document.domain,
                    skill_md=skill_md,
                    version=document.version,
                    status=document.status,
                )
                await self.skills.add(skill)
                existing_by_name[skill.name] = skill
            else:
                skill.description = document.description
                skill.domain = document.domain
                skill.skill_md = skill_md
                skill.version = document.version
                skill.status = document.status
            changed_skills.append(skill)

        if changed_skills:
            await self.skills.session.commit()
            for skill in changed_skills:
                await self.skills.session.refresh(skill)


__all__ = [
    "SkillAlreadyExistsError",
    "SkillMarkdownError",
    "SkillNotFoundError",
    "SkillService",
]
