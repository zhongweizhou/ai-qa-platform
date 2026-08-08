from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import fcntl
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import ClassVar
from uuid import UUID, uuid4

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
    _operation_locks: ClassVar[dict[tuple[int, str], asyncio.Lock]] = {}

    def __init__(self, skills: SkillRepository, skill_root: str | Path) -> None:
        self.skills = skills
        self.skill_root = Path(skill_root)

    @staticmethod
    def _build_read(skill: Skill) -> SkillRead:
        return SkillRead.model_validate(skill)

    @staticmethod
    def _copy_skill(skill: Skill) -> Skill:
        return Skill(
            id=skill.id,
            name=skill.name,
            description=skill.description,
            domain=skill.domain,
            skill_md=skill.skill_md,
            version=skill.version,
            status=skill.status,
            created_at=skill.created_at,
            updated_at=skill.updated_at,
        )

    def _skill_path(self, name: str) -> Path:
        return self.skill_root / normalize_skill_name(name) / "skill.md"

    @classmethod
    def _lock_for_name(cls, name: str) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        slug = normalize_skill_name(name)
        lock_key = (id(loop), slug)
        lock = cls._operation_locks.get(lock_key)
        if lock is None:
            lock = asyncio.Lock()
            cls._operation_locks[lock_key] = lock
        return lock

    @asynccontextmanager
    async def _locked_skill_name(self, name: str) -> AsyncIterator[None]:
        slug = normalize_skill_name(name)
        lock_file = self.skill_root / ".locks" / f"{slug}.lock"
        lock_file.parent.mkdir(parents=True, exist_ok=True)
        handle = lock_file.open("a+")
        try:
            await asyncio.to_thread(fcntl.flock, handle.fileno(), fcntl.LOCK_EX)
            async with self._lock_for_name(name):
                yield
        finally:
            try:
                await asyncio.to_thread(fcntl.flock, handle.fileno(), fcntl.LOCK_UN)
            finally:
                handle.close()

    @staticmethod
    def _capture_skill_state(skill: Skill) -> dict[str, str | None]:
        return {
            "description": skill.description,
            "domain": skill.domain,
            "skill_md": skill.skill_md,
            "version": skill.version,
            "status": skill.status,
        }

    @staticmethod
    def _restore_skill_state(skill: Skill, state: dict[str, str | None]) -> None:
        skill.description = state["description"]
        skill.domain = state["domain"]
        skill.skill_md = state["skill_md"]  # type: ignore[assignment]
        skill.version = state["version"]  # type: ignore[assignment]
        skill.status = state["status"]  # type: ignore[assignment]

    @staticmethod
    async def _rollback_session(session) -> None:
        rollback = getattr(session, "rollback", None)
        if rollback is None:
            return
        try:
            await rollback()
        except Exception:
            pass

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

    def _replace_skill_file_content(self, skill_path: Path, content: str) -> None:
        staged_path = self._write_staged_skill_file(skill_path, content)
        try:
            self._install_staged_skill_file(staged_path, skill_path)
        finally:
            staged_path.unlink(missing_ok=True)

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
    def _remove_empty_skill_dir(skill_path: Path) -> None:
        try:
            skill_path.parent.rmdir()
        except OSError:
            pass

    async def _find_by_name(self, name: str) -> Skill | None:
        skills = await self.skills.list(select(Skill).where(Skill.name == name))
        return next((skill for skill in skills if skill.name == name), None)

    async def _refresh_or_get_committed(self, skill: Skill) -> Skill:
        try:
            await self.skills.session.refresh(skill)
            return skill
        except Exception:
            pass
        try:
            refreshed = await self.skills.get(skill.id)
        except Exception:
            return skill
        return refreshed or skill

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

        async with self._locked_skill_name(document.name):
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
                self._install_staged_skill_file(staged_path, skill_path)
                try:
                    await self.skills.add(skill)
                    await self.skills.session.commit()
                except Exception:
                    await self._rollback_session(self.skills.session)
                    try:
                        skill_path.unlink(missing_ok=True)
                        self._remove_empty_skill_dir(skill_path)
                    except Exception as cleanup_error:
                        raise RuntimeError("failed to roll back created skill file") from cleanup_error
                    raise
                return self._build_read(await self._refresh_or_get_committed(skill))
            finally:
                staged_path.unlink(missing_ok=True)

    async def update_skill(self, skill_id: UUID, payload: SkillUpdate) -> SkillRead:
        skill = await self.skills.get(skill_id)
        if skill is None:
            raise SkillNotFoundError(skill_id)

        async with self._locked_skill_name(skill.name):
            skill = await self.skills.get(skill_id)
            if skill is None:
                raise SkillNotFoundError(skill_id)

            previous_state = self._capture_skill_state(skill)

            document = self._document_from_update(skill, payload)
            skill_md = render_skill_markdown(document)
            skill_path = self._skill_path(skill.name)
            staged_path = self._write_staged_skill_file(skill_path, skill_md)
            previous_text = skill_path.read_text(encoding="utf-8") if skill_path.exists() else None

            try:
                self._install_staged_skill_file(staged_path, skill_path)

                skill.description = document.description
                skill.domain = document.domain
                skill.skill_md = skill_md
                skill.version = document.version
                skill.status = document.status

                try:
                    await self.skills.session.commit()
                except Exception:
                    await self._rollback_session(self.skills.session)
                    self._restore_skill_state(skill, previous_state)
                    try:
                        if previous_text is None:
                            skill_path.unlink(missing_ok=True)
                        else:
                            self._replace_skill_file_content(skill_path, previous_text)
                    except Exception as cleanup_error:
                        raise RuntimeError("failed to roll back updated skill file") from cleanup_error
                    raise

                return self._build_read(await self._refresh_or_get_committed(skill))
            finally:
                staged_path.unlink(missing_ok=True)

    async def delete_skill(self, skill_id: UUID) -> None:
        skill = await self.skills.get(skill_id)
        if skill is None:
            raise SkillNotFoundError(skill_id)

        async with self._locked_skill_name(skill.name):
            skill = await self.skills.get(skill_id)
            if skill is None:
                raise SkillNotFoundError(skill_id)

            skill_path = self._skill_path(skill.name)
            skill_copy = self._copy_skill(skill)
            try:
                await self.skills.session.delete(skill)
                await self.skills.session.commit()
            except Exception:
                await self._rollback_session(self.skills.session)
                raise

            try:
                self._remove_skill_file(skill_path)
            except Exception as cleanup_error:
                if skill_path.exists():
                    try:
                        await self.skills.add(skill_copy)
                        await self.skills.session.commit()
                    except Exception as restore_error:
                        raise RuntimeError("failed to restore deleted skill row") from restore_error
                raise cleanup_error

    async def bootstrap_skill_library(self) -> None:
        parsed_documents: list[tuple[Path, SkillMarkdownDocument, str]] = []
        if self.skill_root.exists():
            for skill_path in sorted(self.skill_root.glob("*/skill.md")):
                document = parse_skill_markdown(skill_path.read_text(encoding="utf-8"))
                skill_md = render_skill_markdown(document)
                parsed_documents.append((skill_path, document, skill_md))

        seen_names: set[str] = set()
        seen_slugs: set[str] = set()
        for _, document, _ in parsed_documents:
            document_slug = normalize_skill_name(document.name)
            if document_slug in seen_slugs:
                raise SkillMarkdownError(f"duplicate skill name in library: {document.name}")
            seen_slugs.add(document_slug)
            seen_names.add(document.name)

        for skill_path, document, _ in parsed_documents:
            if normalize_skill_name(document.name) != skill_path.parent.name:
                raise SkillMarkdownError("skill folder name must match normalized skill name")

        existing_skills = await self.skills.list(select(Skill))
        existing_by_name = {skill.name: skill for skill in existing_skills}

        for _, document, skill_md in parsed_documents:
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

        for skill in existing_skills:
            if skill.name not in seen_names:
                await self.skills.session.delete(skill)

        await self.skills.session.commit()


__all__ = [
    "SkillAlreadyExistsError",
    "SkillMarkdownError",
    "SkillNotFoundError",
    "SkillService",
]
