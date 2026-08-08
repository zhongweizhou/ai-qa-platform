from __future__ import annotations

from dataclasses import dataclass
import re

_ALLOWED_STATUSES = {"active", "inactive", "archived"}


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


def _validate_single_line_metadata(field: str, value: str | None) -> None:
    if value is None:
        return
    if "\n" in value or "\r" in value:
        raise SkillMarkdownError(f"skill metadata field {field} must be single-line")


def _is_blank(value: str | None) -> bool:
    return value is None or not value.strip()


def _validate_skill_document(document: SkillMarkdownDocument) -> None:
    status = document.status or "active"
    version = document.version or "1.0"

    metadata = {
        "name": document.name,
        "description": document.description,
        "domain": document.domain,
        "version": version,
        "status": status,
    }
    for field, value in metadata.items():
        _validate_single_line_metadata(field, value)

    if _is_blank(document.name):
        raise SkillMarkdownError("skill name is required")
    if _is_blank(document.body):
        raise SkillMarkdownError("skill body is required")
    if status not in _ALLOWED_STATUSES:
        raise SkillMarkdownError("skill status must be active, inactive, or archived")


def parse_skill_markdown(text: str) -> SkillMarkdownDocument:
    normalized = text.replace("\r\n", "\n")
    if not normalized.startswith("---\n"):
        raise SkillMarkdownError("skill.md must start with front matter")

    closing_marker = re.search(r"\n---[ \t]*(?:\n|$)", normalized[4:])
    if closing_marker is None:
        raise SkillMarkdownError("skill.md front matter is not closed")

    front_matter_text = normalized[4 : 4 + closing_marker.start()]
    body = normalized[4 + closing_marker.end() :]

    metadata: dict[str, str] = {}
    for line in front_matter_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if ":" not in stripped:
            raise SkillMarkdownError(f"invalid front matter line: {line}")
        key, value = stripped.split(":", 1)
        metadata[key.strip()] = value.strip().strip('"').strip("'")

    markdown_body = body.lstrip("\n").rstrip()
    name = metadata.get("name", "").strip()
    status = metadata.get("status", "active") or "active"
    document = SkillMarkdownDocument(
        name=name,
        description=metadata.get("description") or None,
        domain=metadata.get("domain") or None,
        version=metadata.get("version") or "1.0",
        status=status,
        body=markdown_body,
    )
    _validate_skill_document(document)
    return document


def render_skill_markdown(document: SkillMarkdownDocument) -> str:
    _validate_skill_document(document)
    metadata = [
        ("name", document.name),
        ("description", document.description),
        ("domain", document.domain),
        ("version", document.version or "1.0"),
        ("status", document.status or "active"),
    ]
    front_matter = "\n".join(f"{key}: {value}" for key, value in metadata if value)
    return f"---\n{front_matter}\n---\n\n{document.body.rstrip()}\n"
