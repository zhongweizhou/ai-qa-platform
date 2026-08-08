from __future__ import annotations

import os
from pathlib import Path
from uuid import UUID, uuid4
from tempfile import NamedTemporaryFile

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

    @staticmethod
    def _write_staged_skill_file(final_path: Path, content: str) -> Path:
        final_path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=final_path.parent,
            prefix=f".{final_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
            return Path(handle.name)

    @staticmethod
    def _install_staged_skill_file(staged_path: Path, final_path: Path) -> None:
        os.replace(staged_path, final_path)

    @staticmethod
    def _remove_skill_file(skill_path: Path) -> None:
        if not skill_path.exists():
            return
        tombstone = skill_path.with_name(f".{skill_path.name}.{uuid4().hex}.deleted")
        try:
            os.replace(skill_path, tombstone)
        except FileNotFoundError:
            return
        tombstone.unlink(missing_ok=True)

    @staticmethod
    async def _rollback_session(session) -> None:
        rollback = getattr(session, "rollback", None)
        if rollback is None:
            return
        try:
            await rollback()
        except Exception:
            pass

    async def _find_by_name(self, name: str) -> Skill | None:
        skills = await self.skills.list(select(Skill).where(Skill.name == name))
        return next((skill for skill in skills if skill.name == name), None)

    @staticmethod
    def _document_from_create(payload: SkillCreate) -> SkillMarkdownDocument:
        parsed = parse_skill_markdown(payload.skill_md)
        if parsed.name != payload.name:
            raise SkillMarkdownError("skill markdown name must match payload name")
        return parsed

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
        staged_path = self._write_staged_skill_file(skill_path, skill_md)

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
            self._install_staged_skill_file(staged_path, skill_path)
        except Exception:
            await self._rollback_session(self.skills.session)
            staged_path.unlink(missing_ok=True)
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
        staged_path = self._write_staged_skill_file(skill_path, skill_md)

        skill.description = document.description
        skill.domain = document.domain
        skill.skill_md = skill_md
        skill.version = document.version
        skill.status = document.status

        try:
            await self.skills.session.commit()
            await self.skills.session.refresh(skill)
            self._install_staged_skill_file(staged_path, skill_path)
        except Exception:
            await self._rollback_session(self.skills.session)
            skill.description = previous_description
            skill.domain = previous_domain
            skill.skill_md = previous_skill_md
            skill.version = previous_version
            skill.status = previous_status
            staged_path.unlink(missing_ok=True)
            raise

        return self._build_read(skill)

    async def delete_skill(self, skill_id: UUID) -> None:
        skill = await self.skills.get(skill_id)
        if skill is None:
            raise SkillNotFoundError(skill_id)

        skill_path = self._skill_path(skill.name)
        try:
            await self.skills.session.delete(skill)
            await self.skills.session.commit()
        except Exception:
            await self._rollback_session(self.skills.session)
            raise
        self._remove_skill_file(skill_path)

    async def bootstrap_skill_library(self) -> None:
        if not self.skill_root.exists():
            return

        existing_skills = await self.skills.list(select(Skill))
        existing_by_name = {skill.name: skill for skill in existing_skills}
        parsed_documents: dict[str, tuple[SkillMarkdownDocument, Path, str]] = {}
        seen_slugs: set[str] = set()

        for skill_path in sorted(self.skill_root.glob("*/skill.md")):
            document = parse_skill_markdown(skill_path.read_text(encoding="utf-8"))
            folder_name = skill_path.parent.name
            folder_slug = normalize_skill_name(folder_name)
            document_slug = normalize_skill_name(document.name)
            if folder_slug != document_slug:
                raise SkillMarkdownError("skill folder name must match skill name")
            if document_slug in seen_slugs:
                raise SkillMarkdownError(f"duplicate skill name in library: {document.name}")
            skill_md = render_skill_markdown(document)
            parsed_documents[document.name] = (document, skill_path, skill_md)
            seen_slugs.add(document_slug)

        dirty_skills: list[Skill] = []
        seen_names: set[str] = set()

        for name, (document, _skill_path, skill_md) in parsed_documents.items():
            skill = existing_by_name.get(name)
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
            dirty_skills.append(skill)
            seen_names.add(name)

        stale_skills = [skill for name, skill in existing_by_name.items() if name not in seen_names]
        for stale_skill in stale_skills:
            await self.skills.session.delete(stale_skill)

        if dirty_skills or stale_skills:
            await self.skills.session.commit()
            for skill in dirty_skills:
                await self.skills.session.refresh(skill)


__all__ = [
    "SkillAlreadyExistsError",
    "SkillMarkdownError",
    "SkillNotFoundError",
    "SkillService",
]
