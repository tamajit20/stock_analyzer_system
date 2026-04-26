"""
Corporate Action Parser
Parses NSE Corporate_action.xml and BSE CorpActionFeed.xml RSS feeds.
Extracts splits, bonuses, dividends, buybacks, rights issues etc.
Stores results into the corporate_actions table via CorporateActionsModel.
"""

import xml.etree.ElementTree as ET
import re
import logging
from pathlib import Path
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

_IST = timezone(timedelta(hours=5, minutes=30))
logger = logging.getLogger(__name__)

# ── date parsing ──────────────────────────────────────────────────────────────

_NSE_DATE_FMTS = [
    '%d-%b-%Y',   # 17-Apr-2026
    '%d-%B-%Y',   # 17-April-2026
    '%d/%m/%Y',
]
_BSE_DATE_FMTS = [
    '%d %b, %Y',  # 17 Apr, 2026
    '%d %B, %Y',  # 17 April, 2026
    '%d-%b-%Y',
    '%d/%m/%Y',
]

def _parse_date(date_str: str, fmts: list) -> Optional[datetime]:
    if not date_str:
        return None
    s = date_str.strip()
    for fmt in fmts:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    logger.debug("Could not parse date: %r", date_str)
    return None


# ── purpose → action_type classification ─────────────────────────────────────

def classify_purpose(purpose: str) -> str:
    """Return canonical action type from raw PURPOSE text."""
    p = purpose.upper()
    if any(kw in p for kw in ('SPLIT', 'SUB-DIVISION', 'SUBDIVISION', 'FACE VALUE')):
        return 'SPLIT'
    if 'BONUS' in p:
        return 'BONUS'
    if 'DIVIDEND' in p or 'INTEREST' in p:
        return 'DIVIDEND'
    if 'BUY BACK' in p or 'BUYBACK' in p:
        return 'BUYBACK'
    if 'RIGHT' in p:
        return 'RIGHTS'
    return 'OTHER'


# ── ratio extraction helpers ──────────────────────────────────────────────────

# NSE:  "FROM RS 10/- PER SHARE TO RE 1/- PER SHARE"
# NSE:  "FROM RS 10/- PER SHARE TO RS 2/- PER SHARE"
_NSE_SPLIT_RE = re.compile(
    r'FROM\s+RS\.?\s*([\d.]+)[-/].*?TO\s+RE?S?\.?\s*([\d.]+)[-/]',
    re.IGNORECASE,
)
# BSE:  "Stock Split From Rs.10/- to Rs.1/-"
# BSE:  "Face Value Split From Rs 10/- to Rs 1/-"
_BSE_SPLIT_RE = re.compile(
    r'FROM\s+RS\.?\s*([\d.]+)[-/].*?TO\s+RS?\.?\s*([\d.]+)[-/]',
    re.IGNORECASE,
)

# Bonus:  "1:1"  or  "3 : 2"
_BONUS_RATIO_RE = re.compile(r'(\d+)\s*:\s*(\d+)')

# Dividend: "RS 48 PER SHARE" or "Rs. 30.0000" or "Rs. - 30.0000" (BSE oddity)
_DIV_RE = re.compile(r'RS\.?\s*[-–]?\s*([\d.]+)', re.IGNORECASE)


def _extract_split_fields(purpose: str, exchange: str) -> Dict:
    """Extract from_face_value, to_face_value, split_ratio from PURPOSE text."""
    pattern = _NSE_SPLIT_RE if exchange == 'NSE' else _BSE_SPLIT_RE
    m = pattern.search(purpose)
    if not m:
        # Try the other pattern as fallback
        alt = _BSE_SPLIT_RE if exchange == 'NSE' else _NSE_SPLIT_RE
        m = alt.search(purpose)
    if m:
        try:
            from_fv = float(m.group(1))
            to_fv   = float(m.group(2))
            ratio   = round(from_fv / to_fv, 4) if to_fv else None
            return {'from_face_value': from_fv, 'to_face_value': to_fv, 'split_ratio': ratio}
        except (ValueError, ZeroDivisionError):
            pass
    return {}


def _extract_bonus_fields(purpose: str) -> Dict:
    m = _BONUS_RATIO_RE.search(purpose)
    if m:
        return {'bonus_ratio': f"{m.group(1)}:{m.group(2)}"}
    return {}


def _extract_dividend_fields(purpose: str) -> Dict:
    m = _DIV_RE.search(purpose)
    if m:
        try:
            return {'dividend_amount': float(m.group(1))}
        except ValueError:
            pass
    return {}


# ── NSE parser ────────────────────────────────────────────────────────────────

def _parse_nse_title_exdate(title: str) -> Optional[str]:
    """Extract ex-date string from NSE title like 'Company - Ex-Date: 17-Apr-2026'."""
    m = re.search(r'Ex-Date\s*:\s*(\d{1,2}-[A-Za-z]+-\d{4})', title, re.IGNORECASE)
    return m.group(1) if m else None


def _parse_nse_description(desc: str) -> Dict:
    """Parse pipe-delimited NSE description string."""
    result = {}
    for part in desc.split('|'):
        part = part.strip()
        if part.startswith('PURPOSE:'):
            result['purpose'] = part[len('PURPOSE:'):].strip()
        elif part.startswith('RECORD DATE:'):
            result['record_date_str'] = part[len('RECORD DATE:'):].strip()
        elif part.startswith('FACE VALUE:'):
            try:
                result['face_value'] = float(part[len('FACE VALUE:'):].strip())
            except ValueError:
                pass
    return result


def parse_nse_feed(file_path: Path, lookup=None) -> List[Dict]:
    """Parse a NSE Corporate_action_*.xml file. Returns list of action dicts."""
    actions = []
    try:
        tree = ET.parse(file_path)
        root = tree.getroot()
    except Exception as e:
        logger.error("Failed to parse NSE CA file %s: %s", file_path, e)
        return []

    for item in root.findall('.//item'):
        title = (item.findtext('title') or '').strip()
        desc  = (item.findtext('description') or '').strip()
        if not title or not desc:
            continue

        ex_date_str = _parse_nse_title_exdate(title)
        if not ex_date_str:
            continue
        ex_date = _parse_date(ex_date_str, _NSE_DATE_FMTS)
        if not ex_date:
            continue

        parsed = _parse_nse_description(desc)
        purpose_raw = parsed.get('purpose', '')
        if not purpose_raw:
            continue

        record_date = _parse_date(parsed.get('record_date_str', ''), _NSE_DATE_FMTS)
        action_type = classify_purpose(purpose_raw)

        # Symbol lookup: title format = "Company Name - Ex-Date: ..."
        company_name = re.sub(r'\s*-?\s*Ex-Date.*', '', title, flags=re.IGNORECASE).strip()
        symbol = None
        if lookup:
            symbol = lookup.lookup(company_name)
        if not symbol:
            symbol = company_name  # fallback — will be unresolvable

        extra: Dict = {}
        if action_type == 'SPLIT':
            extra = _extract_split_fields(purpose_raw, 'NSE')
        elif action_type == 'BONUS':
            extra = _extract_bonus_fields(purpose_raw)
        elif action_type == 'DIVIDEND':
            extra = _extract_dividend_fields(purpose_raw)

        actions.append({
            'symbol':      symbol,
            'exchange':    'NSE',
            'ex_date':     ex_date,
            'record_date': record_date,
            'action_type': action_type,
            'purpose_raw': purpose_raw[:500],
            'source_file': str(file_path),
            **extra,
        })

    return actions


# ── BSE parser ────────────────────────────────────────────────────────────────

_BSE_TITLE_RE = re.compile(
    r'^(.+?)\s*\((\d{5,9})\)\s*-\s*EX Date\s*:\s*(.+)$',
    re.IGNORECASE,
)

def _parse_bse_description(desc: str) -> Dict:
    """Parse pipe-delimited BSE description:
    'SEGMENT : EQUITY | PURPOSE : Stock Split From Rs.10/- to Rs.1/- | RD Date : 17 Apr, 2026 | ...'
    """
    result = {}
    for part in desc.split('|'):
        part = part.strip()
        kv = part.split(':', 1)
        if len(kv) != 2:
            continue
        key   = kv[0].strip().upper()
        value = kv[1].strip()
        if key == 'PURPOSE':
            result['purpose'] = value
        elif key == 'RD DATE':
            result['record_date_str'] = value
    return result


def parse_bse_feed(file_path: Path, lookup=None) -> List[Dict]:
    """Parse a BSE CorpActionFeed_*.xml file. Returns list of action dicts."""
    actions = []
    try:
        tree = ET.parse(file_path)
        root = tree.getroot()
    except Exception as e:
        logger.error("Failed to parse BSE CA file %s: %s", file_path, e)
        return []

    for item in root.findall('.//item'):
        title = (item.findtext('title') or '').strip()
        desc  = (item.findtext('description') or '').strip()
        if not title or not desc:
            continue

        m = _BSE_TITLE_RE.match(title)
        if not m:
            continue

        company_name = m.group(1).strip()
        scripcode    = m.group(2).strip()
        ex_date_str  = m.group(3).strip()

        ex_date = _parse_date(ex_date_str, _BSE_DATE_FMTS)
        if not ex_date:
            continue

        parsed = _parse_bse_description(desc)
        purpose_raw = parsed.get('purpose', '')
        if not purpose_raw:
            continue

        # Skip Debt/NCD rows — only process EQUITY
        if 'SEGMENT' in desc.upper():
            seg_m = re.search(r'SEGMENT\s*:\s*([^|]+)', desc, re.IGNORECASE)
            if seg_m and 'EQUITY' not in seg_m.group(1).upper():
                continue

        record_date = _parse_date(parsed.get('record_date_str', ''), _BSE_DATE_FMTS)
        action_type = classify_purpose(purpose_raw)

        symbol = None
        if lookup:
            symbol = lookup.lookup_by_scripcode(scripcode)
        if not symbol and lookup:
            symbol = lookup.lookup(company_name)
        if not symbol:
            symbol = company_name  # fallback

        extra: Dict = {}
        if action_type == 'SPLIT':
            extra = _extract_split_fields(purpose_raw, 'BSE')
        elif action_type == 'BONUS':
            extra = _extract_bonus_fields(purpose_raw)
        elif action_type == 'DIVIDEND':
            extra = _extract_dividend_fields(purpose_raw)

        actions.append({
            'symbol':      symbol,
            'exchange':    'BSE',
            'ex_date':     ex_date,
            'record_date': record_date,
            'action_type': action_type,
            'purpose_raw': purpose_raw[:500],
            'source_file': str(file_path),
            **extra,
        })

    return actions


# ── Entry point ───────────────────────────────────────────────────────────────

def parse_corporate_action_file(file_path: Path, lookup=None) -> List[Dict]:
    """Auto-detect NSE vs BSE from filename and parse."""
    name = file_path.name.lower()
    if name.startswith('corporate_action'):
        return parse_nse_feed(file_path, lookup=lookup)
    elif name.startswith('corpactionfeed'):
        return parse_bse_feed(file_path, lookup=lookup)
    logger.debug("Unrecognised corporate action filename: %s", file_path.name)
    return []


def process_corporate_action_files(archive_root: Path, db, days_back: int = 1) -> int:
    """Scan the archive tree for corporate action XML files downloaded in the last
    `days_back` days and store parsed actions in the corporate_actions table.

    Returns total actions stored.
    """
    from database.models_sqlserver import CorporateActionsModel
    from symbol_lookup import get_symbol_lookup

    corp_model = CorporateActionsModel(db)

    try:
        lookup = get_symbol_lookup()
    except Exception:
        lookup = None
        logger.warning("Symbol lookup unavailable — symbols will fall back to company names")

    total = 0
    cutoff = datetime.now(_IST).date() - timedelta(days=days_back)

    # Walk archive/by_date/YYYY/MM/DD/
    for xml_file in sorted(archive_root.glob('by_date/*/*/*/*')):
        if not xml_file.suffix.lower() == '.xml':
            continue
        name_lower = xml_file.name.lower()
        if not (name_lower.startswith('corporate_action') or name_lower.startswith('corpactionfeed')):
            continue

        # Date from path: by_date/YYYY/MM/DD/
        try:
            parts = xml_file.parts
            # Find 'by_date' position
            bd_idx = next(i for i, p in enumerate(parts) if p == 'by_date')
            year, month, day = int(parts[bd_idx + 1]), int(parts[bd_idx + 2]), int(parts[bd_idx + 3])
            from datetime import date as _date
            file_date = _date(year, month, day)
        except (StopIteration, ValueError, IndexError):
            file_date = None

        if file_date and file_date < cutoff:
            continue

        actions = parse_corporate_action_file(xml_file, lookup=lookup)
        if actions:
            stored = corp_model.upsert(actions)
            total += stored
            logger.info("CA %s: parsed %d, stored %d", xml_file.name, len(actions), stored)

    logger.info("Corporate action processing complete: %d total actions stored", total)
    return total
