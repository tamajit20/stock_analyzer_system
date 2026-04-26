"""
Backfill script: re-processes URLs logged in file_issues using the new parsers
added during the parsing improvement session.

Actions:
  OUTCOME_        → parse_outcome_xbrl  → insert snapshot row with corporate_action / dividend_announced
  ANN_AGREEMENT_  → parse_ann_agreement_xbrl → insert snapshot row with corporate_action
  CIMG/CIM        → parse_change_in_management_xbrl → insert snapshot row with governance_score
  BSE_INSIDER_PAGE / TRADING_WINDOW / IFNBFC / IFLI → delete from file_issues (noise, no data)

Run:
  .\venv\Scripts\python.exe _backfill_file_issues.py
"""

import re
import sys
import logging
from datetime import datetime, timezone

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
logger = logging.getLogger('backfill_file_issues')

from database.models_sqlserver import SQLServerConnection
from filing_downloader import (
    parse_outcome_xbrl,
    parse_ann_agreement_xbrl,
    parse_change_in_management_xbrl,
    _download_and_parse_xbrl,
    _get_xbrl_tag_values,
)

# ── connection ────────────────────────────────────────────────────────────────
db = SQLServerConnection()
db.connect()

# ── helpers ───────────────────────────────────────────────────────────────────

def _extract_symbol_from_xbrl(url: str) -> tuple:
    """
    Download the XBRL and extract NSESymbol + BSE identifier.
    Returns (nse_symbol, bse_code) — either may be None.
    """
    root = _download_and_parse_xbrl(url)
    if root is None:
        return None, None
    fields = _get_xbrl_tag_values(root)
    nse_sym = fields.get('NSESymbol') or fields.get('ScripCode')
    bse_code = fields.get('identifier') or fields.get('BSEScripCode')
    return nse_sym, bse_code


def _resolve_symbol(nse_sym, bse_code) -> str | None:
    """
    Resolve NSE symbol / BSE code to the canonical symbol used in raw_5min_snapshots.
    Tries NSE symbol first (already canonical for NSE filings), then BSE lookup.
    """
    if nse_sym:
        row = db.fetch_one(
            'SELECT symbol FROM raw_5min_snapshots WHERE symbol = ? '
            'OR symbol LIKE ? ORDER BY id DESC',
            (nse_sym, f'%{nse_sym}%'),
        )
        if row:
            return row['symbol']
        # Symbol might be in nse_equity_list
        return nse_sym  # Trust NSE symbol directly

    if bse_code:
        # Try to find the NSE equivalent via nse/bse symbol lookup table
        row = db.fetch_one(
            "SELECT symbol FROM raw_5min_snapshots WHERE symbol LIKE ? ORDER BY id DESC",
            (f'%{bse_code}%',),
        )
        if row:
            return row['symbol']

    return None


def _insert_snapshot(symbol: str, data: dict, source_url: str, pub_date: datetime = None):
    """
    Insert a minimal snapshot row with structured data fields.
    Uses a very small footprint — only columns that have actual values.
    """
    now = datetime.now(timezone.utc)
    cols = ['symbol', 'fetch_timestamp', 'data_source', 'source_file']
    vals = [symbol, now, 'BACKFILL', source_url[:500] if source_url else '']

    allowed = {
        'corporate_action', 'dividend_announced', 'governance_score',
        'brsr_score', 'related_party_transactions', 'regulatory_violations',
        'promoter_holding_percent', 'fii_holding_percent', 'dii_holding_percent',
        'insider_buys', 'insider_sells', 'insider_sentiment',
    }
    for col, val in data.items():
        if col in allowed and val is not None:
            cols.append(col)
            vals.append(val)

    if pub_date:
        cols.append('pub_date')
        vals.append(pub_date)  # already a datetime object

    placeholders = ', '.join(['?'] * len(vals))
    col_list = ', '.join(cols)
    sql = f'INSERT INTO raw_5min_snapshots ({col_list}) VALUES ({placeholders})'
    db.execute(sql, vals)
    db.commit()


def _delete_issue(row_id: int):
    db.execute('DELETE FROM file_issues WHERE id = ?', (row_id,))
    db.commit()


# ── URL type classifier ───────────────────────────────────────────────────────

def _classify_url(url: str) -> str:
    lower = url.lower()
    if '/xbrl/outcome_' in lower:            return 'OUTCOME'
    if '/xbrl/ann_agreement_' in lower:      return 'ANN_AGREEMENT'
    if '/xbrl/cim_' in lower or '/xbrl/cimg_' in lower: return 'CIMG'
    if 'insider_trading_new.aspx' in lower:  return 'NOISE'
    if 'xml_closure_trading_window' in lower: return 'NOISE'
    if '/xbrlfiles/ifnbfc' in lower:         return 'NOISE'
    if '/xbrlfiles/ifli' in lower:           return 'NOISE'
    return 'UNKNOWN'


# ── main ──────────────────────────────────────────────────────────────────────

def run():
    rows = db.fetch_all(
        'SELECT id, url, issue_type FROM file_issues ORDER BY id',
        (),
    )
    logger.info(f'Total file_issues rows: {len(rows)}')

    stats = {
        'OUTCOME': {'parsed': 0, 'no_symbol': 0, 'no_data': 0, 'inserted': 0},
        'ANN_AGREEMENT': {'parsed': 0, 'no_symbol': 0, 'no_data': 0, 'inserted': 0},
        'CIMG': {'parsed': 0, 'no_symbol': 0, 'no_data': 0, 'inserted': 0},
        'NOISE': {'deleted': 0},
        'UNKNOWN': {'skipped': 0},
    }

    # De-duplicate URLs so we don't re-download the same XBRL multiple times
    seen_urls: dict[str, dict | None] = {}  # url → parsed result (or None if failed)

    for row in rows:
        row_id = row['id']
        url = row['url'] or ''
        url_type = _classify_url(url)

        if url_type == 'NOISE':
            _delete_issue(row_id)
            stats['NOISE']['deleted'] += 1
            continue

        if url_type == 'UNKNOWN':
            stats['UNKNOWN']['skipped'] += 1
            continue

        # ── Actionable XBRL types ─────────────────────────────────────────
        if url_type == 'OUTCOME':
            parser = parse_outcome_xbrl
        elif url_type == 'ANN_AGREEMENT':
            parser = parse_ann_agreement_xbrl
        elif url_type == 'CIMG':
            parser = parse_change_in_management_xbrl
        else:
            stats['UNKNOWN']['skipped'] += 1
            continue

        # Run parser (cache result for duplicate URLs)
        if url in seen_urls:
            parsed = seen_urls[url]
        else:
            try:
                parsed = parser(url)
            except Exception as e:
                logger.warning(f'Parser error {url_type} {url}: {e}')
                parsed = None
            seen_urls[url] = parsed

        s = stats[url_type]
        s['parsed'] = s.get('parsed', 0) + 1

        if not parsed:
            s['no_data'] = s.get('no_data', 0) + 1
            continue

        # Extract symbol from XBRL to know which company this belongs to
        nse_sym, bse_code = _extract_symbol_from_xbrl(url)
        symbol = _resolve_symbol(nse_sym, bse_code)

        if not symbol:
            logger.debug(f'No symbol found for {url_type} {url} (nse={nse_sym} bse={bse_code})')
            s['no_symbol'] = s.get('no_symbol', 0) + 1
            # Still delete from file_issues — parser now handles this URL correctly
            _delete_issue(row_id)
            continue

        # Extract pub_date from URL filename if possible (e.g. 22042026 → 2026-04-22)
        pub_date = None
        m = re.search(r'(\d{2})(\d{2})(\d{4})', url)
        if m:
            try:
                pub_date = datetime(
                    int(m.group(3)), int(m.group(2)), int(m.group(1)),
                    tzinfo=timezone.utc,
                )
            except ValueError:
                pass  # invalid date — skip

        try:
            _insert_snapshot(symbol, parsed, url, pub_date)
            s['inserted'] = s.get('inserted', 0) + 1
            _delete_issue(row_id)
        except Exception as e:
            logger.warning(f'Insert failed for {symbol} {url}: {e}')

    # ── Summary ──────────────────────────────────────────────────────────
    print()
    print('=== Backfill complete ===')
    for url_type, s in stats.items():
        print(f'  {url_type}: {s}')


if __name__ == '__main__':
    try:
        run()
    finally:
        db.close()
