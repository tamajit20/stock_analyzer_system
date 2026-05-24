"""Upcoming events export — shared parsing for dashboard and export APIs."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from exports.export_fields import attach_export_link_fields

IST_TZ = timezone(timedelta(hours=5, minutes=30))

CATEGORY_GROUP = {
    "Board Meeting": "Board Meeting",
    "Board Meeting - Key Agenda": "Board Meeting",
    "Financial Results": "Financial Results",
    "Financial Results - Profit/Growth": "Financial Results",
    "Financial Results - Loss/Decline": "Financial Results",
    "Dividend": "Dividend",
    "Dividend - Final": "Dividend",
    "Dividend - Interim": "Dividend",
    "Analyst/Investor Meet": "Investor Meet",
    "Stock Split": "Corporate Action",
    "Stock Split/Bonus": "Corporate Action",
    "Buyback": "Corporate Action",
    "General Meeting": "General Meeting",
}

CATEGORY_ICON = {
    "Board Meeting": "🏛",
    "Financial Results": "📊",
    "Dividend": "💰",
    "Investor Meet": "👥",
    "Corporate Action": "⚡",
    "General Meeting": "🏢",
}

DATE_PATTERN = re.compile(
    r"[Mm]eeting\s*[Dd]ate\s*[:\-]?\s*(\d{1,2}[-/ ][A-Za-z]{3}[-/ ]\d{4})",
    re.IGNORECASE,
)
DATE_FORMATS = ["%d-%b-%Y", "%d/%b/%Y", "%d %b %Y"]

US_DATE_PATTERN = re.compile(
    r"\b((?:January|February|March|April|May|June|July|August|September|October|November|December)"
    r"\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})\b",
    re.IGNORECASE,
)

TIME_PATTERNS = [
    re.compile(
        r"[Tt]ime\s*[:\-]\s*(\d{1,2}:\d{2}(?::\d{2})?\s*(?:[AP]\.?M\.?)?(?:\s*(?:IST|\(IST\)))?)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bat\s+(\d{1,2}:\d{2}(?::\d{2})?\s*(?:[AP]\.?M\.?)?(?:\s*(?:IST|\(IST\)))?)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(\d{1,2}:\d{2}(?::\d{2})?\s*(?:AM|PM|A\.M\.|P\.M\.))",
        re.IGNORECASE,
    ),
]

END_TIME_PATTERNS = [
    re.compile(
        r"[Ee]nd\s*[Tt]ime\s*[:\-]\s*(\d{1,2}:\d{2}(?::\d{2})?\s*(?:[AP]\.?M\.?)?(?:\s*IST)?)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\d{1,2}:\d{2}(?::\d{2})?\s*(?:[AP]\.?M\.?)?\s*(?:to|till|until|upto|\u2013|\u2014|-)\s*"
        r"(\d{1,2}:\d{2}(?::\d{2})?\s*(?:[AP]\.?M\.?)?(?:\s*IST)?)",
        re.IGNORECASE,
    ),
]

DAY_NAMES = {
    0: "Monday",
    1: "Tuesday",
    2: "Wednesday",
    3: "Thursday",
    4: "Friday",
    5: "Saturday",
    6: "Sunday",
}

def _parse_date(s: str) -> Optional[date]:
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s.strip(), fmt).date()
        except Exception:
            pass
    return None


def _parse_us_date(s: str) -> Optional[date]:
    norm = re.sub(r"(\d+)(?:st|nd|rd|th)\b", r"\1", s.strip(), re.IGNORECASE)
    norm = norm.replace(",", "").strip()
    try:
        return datetime.strptime(norm, "%B %d %Y").date()
    except Exception:
        return None


def _resolve_time(texts: Tuple[str, ...], patterns: List[re.Pattern]) -> str:
    for text in texts:
        if not text:
            continue
        for pat in patterns:
            m = pat.search(text)
            if m:
                return m.group(1).strip()
    return ""


def _agenda_from_description(description: str, type_group: str) -> str:
    agenda_raw = description.split("|")[0].strip() if "|" in description else description[:120].strip()
    agenda_raw = re.sub(r"\s*[Mm]eeting\s*[Dd]ate.*$", "", agenda_raw).strip()
    return agenda_raw or type_group


def _fmt_announced(pub_date) -> str:
    if isinstance(pub_date, datetime):
        return pub_date.strftime("%d-%b-%Y")
    return str(pub_date or "")


def build_upcoming_events(
    rows: List[dict],
    days: int = 30,
    today: Optional[date] = None,
    include_filing_content: bool = False,
) -> Dict[str, Any]:
    """Parse upcoming_events rows into flat events and date groups."""
    today = today or datetime.now(IST_TZ).date()
    end_date = today + timedelta(days=days)

    seen = set()
    events: List[dict] = []

    for row in rows:
        symbol = row.get("symbol") or ""
        description = row.get("description") or ""
        filing_category = row.get("filing_category") or ""
        company = row.get("title") or symbol
        link = row.get("link") or ""
        pub_date = row.get("pub_date")
        row_id = row.get("id")
        source_file = row.get("source_file") or ""
        filing_content = row.get("filing_content") or ""
        type_group = CATEGORY_GROUP.get(filing_category, filing_category)
        icon = CATEGORY_ICON.get(type_group, "📋")

        stored_event_date = row.get("event_date")
        stored_event_time = row.get("event_time") or ""
        stored_event_end_time = row.get("event_end_time") or ""

        if stored_event_date:
            event_date = (
                stored_event_date.date()
                if isinstance(stored_event_date, datetime)
                else stored_event_date
            )
        else:
            event_date = None
            for search_text in (description, filing_content):
                if not search_text:
                    continue
                m = DATE_PATTERN.search(search_text)
                if m:
                    event_date = _parse_date(m.group(1))
                    if event_date:
                        break
                um = US_DATE_PATTERN.search(search_text)
                if um:
                    event_date = _parse_us_date(um.group(1))
                    if event_date:
                        break

        resolved_event_time = stored_event_time or _resolve_time(
            (description, filing_content), TIME_PATTERNS
        )
        resolved_event_end_time = stored_event_end_time
        if not resolved_event_end_time:
            for search_text in (description, filing_content):
                if not search_text:
                    continue
                for ep in END_TIME_PATTERNS:
                    em = ep.search(search_text)
                    if em:
                        et = em.group(1).strip()
                        if et != resolved_event_time:
                            resolved_event_end_time = et
                        break
                if resolved_event_end_time:
                    break

        if event_date and today <= event_date <= end_date:
            key = (symbol, str(event_date), type_group)
            if key not in seen:
                seen.add(key)
                ev = {
                    "id": row_id,
                    "symbol": symbol,
                    "company": company,
                    "event_date": str(event_date),
                    "event_time": resolved_event_time,
                    "event_end_time": resolved_event_end_time,
                    "event_type": type_group,
                    "filing_category": filing_category,
                    "agenda": _agenda_from_description(description, type_group),
                    "icon": icon,
                    "link": link,
                    "source_file": source_file,
                    "announced_date": _fmt_announced(pub_date),
                    "is_today": event_date == today,
                    "days_away": (event_date - today).days,
                }
                attach_export_link_fields(
                    ev,
                    link=link,
                    description=description,
                    filing_content=filing_content if include_filing_content else None,
                )
                if include_filing_content and filing_content:
                    ev["filing_content"] = filing_content
                events.append(ev)

        ex_date_raw = row.get("dividend_ex_date")
        if ex_date_raw:
            ex_dt = ex_date_raw.date() if isinstance(ex_date_raw, datetime) else ex_date_raw
            try:
                if isinstance(ex_dt, date) and today <= ex_dt <= end_date:
                    key = (symbol, str(ex_dt), "Dividend Ex-Date")
                    if key not in seen:
                        seen.add(key)
                        div_info = (row.get("corporate_action") or "").strip() or "Dividend ex-date"
                        ev = {
                            "id": row_id,
                            "symbol": symbol,
                            "company": company,
                            "event_date": str(ex_dt),
                            "event_time": "",
                            "event_end_time": "",
                            "event_type": "Dividend Ex-Date",
                            "filing_category": filing_category,
                            "agenda": div_info,
                            "icon": "💰",
                            "link": link,
                            "source_file": source_file,
                            "announced_date": _fmt_announced(pub_date),
                            "is_today": ex_dt == today,
                            "days_away": (ex_dt - today).days,
                        }
                        attach_export_link_fields(
                            ev,
                            link=link,
                            description=description,
                            filing_content=filing_content if include_filing_content else None,
                        )
                        if include_filing_content and filing_content:
                            ev["filing_content"] = filing_content
                        events.append(ev)
            except Exception:
                pass

    events.sort(key=lambda e: (e["event_date"], e["symbol"]))

    grouped: Dict[str, List[dict]] = {}
    for ev in events:
        grouped.setdefault(ev["event_date"], []).append(ev)

    result_groups = []
    for d_str in sorted(grouped):
        try:
            d = date.fromisoformat(d_str)
        except Exception:
            continue
        days_away = (d - today).days
        if days_away == 0:
            label = "🔴 Today — " + d.strftime("%d %b %Y")
        elif days_away == 1:
            label = "🟠 Tomorrow — " + d.strftime("%d %b %Y")
        else:
            label = f"🟡 {DAY_NAMES.get(d.weekday(), '')} {d.strftime('%d %b %Y')}"
        result_groups.append(
            {
                "date": d_str,
                "label": label,
                "days_away": days_away,
                "events": grouped[d_str],
            }
        )

    return {
        "days": days,
        "total_events": len(events),
        "today": str(today),
        "events": events,
        "groups": result_groups,
    }


def fetch_upcoming_event_rows(cursor) -> List[dict]:
    """Load candidate rows from upcoming_events."""
    cursor.execute(
        """SELECT id, symbol, title, description, filing_category, pub_date,
                  dividend_ex_date, link, corporate_action,
                  event_date, event_time, event_end_time, source_file,
                  filing_content
           FROM upcoming_events
           WHERE (
               (event_date IS NOT NULL AND event_date >= DATEADD(day, -1, CAST(GETDATE() AS DATE)))
               OR (dividend_ex_date IS NOT NULL AND dividend_ex_date >= DATEADD(day, -1, CAST(GETDATE() AS DATE)))
               OR (event_date IS NULL AND dividend_ex_date IS NULL AND pub_date >= DATEADD(month, -6, GETDATE()))
           )
           ORDER BY pub_date DESC"""
    )
    cols = [c[0] for c in cursor.description]
    return [dict(zip(cols, row)) for row in cursor.fetchall()]


def get_today_tomorrow_events(conn, include_filing_content: bool = True) -> Dict[str, Any]:
    """Events occurring today or tomorrow (IST), with optional filing text."""
    cursor = conn.cursor()
    rows = fetch_upcoming_event_rows(cursor)
    cursor.close()

    result = build_upcoming_events(
        rows,
        days=1,
        include_filing_content=include_filing_content,
    )
    filtered = [e for e in result["events"] if e.get("days_away") in (0, 1)]
    result["events"] = filtered
    result["total_events"] = len(filtered)

    grouped: Dict[str, List[dict]] = {}
    for ev in filtered:
        grouped.setdefault(ev["event_date"], []).append(ev)

    today = datetime.now(IST_TZ).date()
    result_groups = []
    for d_str in sorted(grouped):
        try:
            d = date.fromisoformat(d_str)
        except Exception:
            continue
        days_away = (d - today).days
        if days_away == 0:
            label = "🔴 Today — " + d.strftime("%d %b %Y")
        elif days_away == 1:
            label = "🟠 Tomorrow — " + d.strftime("%d %b %Y")
        else:
            label = f"🟡 {DAY_NAMES.get(d.weekday(), '')} {d.strftime('%d %b %Y')}"
        result_groups.append(
            {
                "date": d_str,
                "label": label,
                "days_away": days_away,
                "events": grouped[d_str],
            }
        )
    result["groups"] = result_groups
    result["generated_at"] = datetime.now(IST_TZ).strftime("%d-%b-%Y %H:%M IST")
    return result
