"""Shared field helpers for export APIs and CSV."""

from __future__ import annotations

from typing import Optional


def export_pdf_link(link: Optional[str]) -> str:
    return (link or "").strip()


def export_detail_description(
    description: Optional[str],
    filing_content: Optional[str] = None,
) -> str:
    """Prefer extracted filing text; fall back to RSS/description. Empty if neither."""
    content = (filing_content or "").strip()
    if content:
        return content
    return (description or "").strip()


def attach_export_link_fields(
    item: dict,
    *,
    link: Optional[str],
    description: Optional[str] = None,
    filing_content: Optional[str] = None,
) -> dict:
    """Set pdf_link and description (only when detail text exists)."""
    item["pdf_link"] = export_pdf_link(link)
    detail = export_detail_description(description, filing_content)
    if detail:
        item["description"] = detail
    else:
        item.pop("description", None)
    return item
