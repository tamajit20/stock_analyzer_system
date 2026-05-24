"""Date-filtered feed digest export (~50 high-signal items with filing text)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from config import EXPORT_CONFIG
from exports.export_fields import attach_export_link_fields

IST_TZ = timezone(timedelta(hours=5, minutes=30))


def _parse_date_param(value: str) -> Optional[date]:
    if not value:
        return None
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(value.strip(), fmt).date()
        except ValueError:
            continue
    return None


def _parse_time_param(value: str) -> Optional[str]:
    """Return HH:MM:SS for SQL time filter, or None."""
    if not value:
        return None
    value = value.strip()
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            return datetime.strptime(value, fmt).strftime("%H:%M:%S")
        except ValueError:
            continue
    return None


def get_feed_digest(
    conn,
    from_date: Optional[date] = None,
    to_date: Optional[date] = None,
    from_time: Optional[str] = None,
    to_time: Optional[str] = None,
    limit: Optional[int] = None,
    categories: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Query raw_5min_snapshots for curated feed export."""
    cfg = EXPORT_CONFIG
    max_items = min(limit or cfg.get("feed_digest_max_items", 50), 200)
    min_score = cfg.get("feed_digest_min_score", 1)
    cat_list = categories or cfg.get("feed_digest_categories", [])
    include_content = cfg.get("include_filing_content", True)
    content_max = cfg.get("filing_content_max_chars", 10000)

    today = datetime.now(IST_TZ).date()
    from_date = from_date or today
    to_date = to_date or today
    if from_date > to_date:
        from_date, to_date = to_date, from_date

    filters = [
        "COALESCE(s.pub_date, s.fetch_timestamp) >= ?",
        "COALESCE(s.pub_date, s.fetch_timestamp) < ?",
        "s.filing_category IS NOT NULL",
        "s.filing_score >= ?",
    ]
    start_dt = datetime.combine(from_date, datetime.min.time())
    if from_time:
        try:
            t = datetime.strptime(from_time, "%H:%M:%S").time()
            start_dt = datetime.combine(from_date, t)
        except ValueError:
            pass

    if to_time:
        try:
            t = datetime.strptime(to_time, "%H:%M:%S").time()
            end_dt = datetime.combine(to_date, t)
        except ValueError:
            end_dt = datetime.combine(to_date + timedelta(days=1), datetime.min.time())
    else:
        end_dt = datetime.combine(to_date + timedelta(days=1), datetime.min.time())

    args: List[Any] = [start_dt, end_dt, min_score]

    if cat_list:
        cat_clauses = []
        for cat in cat_list:
            base = cat.split(" - ")[0].strip()
            cat_clauses.append("s.filing_category LIKE ?")
            args.append(f"{base}%")
        filters.append("(" + " OR ".join(cat_clauses) + ")")

    where = " AND ".join(filters)
    sql = f"""
        SELECT s.id, s.symbol, cm.company_name, s.title, s.description,
               s.filing_category, s.filing_score, s.link, s.source_file,
               s.data_source, s.pub_date, s.fetch_timestamp, s.filing_content
        FROM raw_5min_snapshots s
        LEFT JOIN company_master cm ON s.symbol = cm.symbol
        WHERE {where}
        ORDER BY s.filing_score DESC, COALESCE(s.pub_date, s.fetch_timestamp) DESC
    """
    cursor = conn.cursor()
    cursor.execute(sql, args)
    cols = [c[0] for c in cursor.description]
    raw_rows = [dict(zip(cols, row)) for row in cursor.fetchall()]
    cursor.close()

    seen = {}
    items: List[dict] = []
    for row in raw_rows:
        key = (row.get("symbol"), row.get("link"))
        score = row.get("filing_score") or 0
        if key in seen:
            if score <= seen[key]:
                continue
            items = [i for i in items if (i.get("symbol"), i.get("link")) != key]
        seen[key] = score

        pub = row.get("pub_date") or row.get("fetch_timestamp")
        if isinstance(pub, datetime):
            pub_str = pub.strftime("%d-%b-%Y %H:%M IST")
        else:
            pub_str = str(pub or "")

        content = row.get("filing_content") or ""
        if content_max and len(content) > content_max:
            content = content[:content_max]

        item = {
            "id": row.get("id"),
            "symbol": row.get("symbol") or "",
            "company_name": row.get("company_name") or row.get("symbol") or "",
            "title": row.get("title") or "",
            "filing_category": row.get("filing_category") or "",
            "filing_score": score,
            "link": row.get("link") or "",
            "source_file": row.get("source_file") or "",
            "data_source": row.get("data_source") or "",
            "pub_date": pub_str,
        }
        attach_export_link_fields(
            item,
            link=row.get("link"),
            description=row.get("description"),
            filing_content=content if include_content else None,
        )
        if include_content and content:
            item["filing_content"] = content
        items.append(item)
        if len(items) >= max_items:
            break

    return {
        "generated_at": datetime.now(IST_TZ).strftime("%d-%b-%Y %H:%M IST"),
        "from_date": str(from_date),
        "to_date": str(to_date),
        "from_time": from_time or "",
        "to_time": to_time or "",
        "limit": max_items,
        "total": len(items),
        "categories": cat_list,
        "items": items,
    }


def parse_feed_digest_params(request_args) -> Dict[str, Any]:
    """Parse query params from Flask request.args."""
    from_date = _parse_date_param(request_args.get("from", "") or request_args.get("from_date", ""))
    to_date = _parse_date_param(request_args.get("to", "") or request_args.get("to_date", ""))
    from_time = _parse_time_param(request_args.get("from_time", ""))
    to_time = _parse_time_param(request_args.get("to_time", ""))
    try:
        limit = int(request_args.get("limit", EXPORT_CONFIG.get("feed_digest_max_items", 50)))
    except (TypeError, ValueError):
        limit = EXPORT_CONFIG.get("feed_digest_max_items", 50)
    cats_param = (request_args.get("categories", "") or "").strip()
    categories = [c.strip() for c in cats_param.split(",") if c.strip()] if cats_param else None
    return {
        "from_date": from_date,
        "to_date": to_date,
        "from_time": from_time,
        "to_time": to_time,
        "limit": limit,
        "categories": categories,
    }
