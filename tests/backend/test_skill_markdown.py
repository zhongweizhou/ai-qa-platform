import pytest

from backend.app.services.skill_markdown import (
    SkillMarkdownDocument,
    SkillMarkdownError,
    normalize_skill_name,
    parse_skill_markdown,
    render_skill_markdown,
)


def _skill_document(**overrides):
    values = {
        "name": "payment",
        "description": "Payment QA rules",
        "domain": "payment",
        "version": "1.0",
        "status": "active",
        "body": "# Payment",
    }
    values.update(overrides)
    return SkillMarkdownDocument(**values)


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


def test_parse_rejects_closing_front_matter_marker_with_suffix():
    with pytest.raises(SkillMarkdownError, match="front matter"):
        parse_skill_markdown("""---\nname: payment\n---not-a-delimiter\n\n# Payment\n""")


@pytest.mark.parametrize(
    ("document", "message"),
    [
        (_skill_document(name=""), "name"),
        (_skill_document(body=" \n "), "body"),
    ],
)
def test_render_rejects_direct_document_missing_required_fields(document, message):
    with pytest.raises(SkillMarkdownError, match=message):
        render_skill_markdown(document)


def test_render_rejects_direct_document_with_unsupported_status():
    with pytest.raises(SkillMarkdownError, match="status"):
        render_skill_markdown(_skill_document(status="draft"))


@pytest.mark.parametrize(
    "field",
    ["name", "description", "domain", "version", "status"],
)
def test_render_rejects_direct_document_with_multiline_metadata(field):
    document = _skill_document(**{field: "first line\nsecond line"})

    with pytest.raises(SkillMarkdownError, match="single-line"):
        render_skill_markdown(document)


def test_normalize_skill_name():
    assert normalize_skill_name("Payment Retry Rules") == "payment-retry-rules"
