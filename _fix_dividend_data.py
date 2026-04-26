"""
Fix bad dividend_announced values in raw_5min_snapshots.

Root cause: the old regex `rs\.?\s*([\d.]+)` captured the FIRST "Rs. X" in
the description, which could be the face value instead of the actual
per-share dividend amount.

Strategy:
  1. Fetch all rows where dividend_announced IS NOT NULL and corporate_action
     contains 'DIVIDEND' (i.e. set by the RSS parser path).
  2. Re-apply the new context-aware patterns against the stored description.
  3. If the re-parsed amount differs from the stored amount → UPDATE.
     If no amount can be reliably extracted → NULL-out the field (dividend
     type / corporate_action are kept; only the numeric amount is cleared).
  4. Print a summary.

Run with --dry-run to preview without committing.
"""

import re
import sys
import logging
from typing import Optional

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)


# ── New context-aware patterns (mirrors rss_parser.py fix) ──────────────────
_DIV_PATTERNS = [
    r'dividend\s+(?:of\s+|@\s*|at\s+)?(?:rs\.?|₹)\s*([\d,.]+)\s*(?:per|/)',
    r'(?:rs\.?|₹)\s*([\d,.]+)\s+per\s+(?:equity\s+)?share',
    r'(?:rs\.?|₹)\s*([\d,.]+)\s+(?:per\s+equity|each)',
    r'(?:rs\.?|₹)\s*([\d,.]+)\s*/-\s*per',
]


def _reparse_dividend(description: str) -> Optional[float]:
    """Return the re-parsed dividend per-share amount, or None if not found."""
    if not description:
        return None
    desc_lower = description.lower()
    for pat in _DIV_PATTERNS:
        m = re.search(pat, desc_lower)
        if m:
            try:
                return float(m.group(1).replace(',', ''))
            except ValueError:
                pass
    return None


def run(dry_run: bool = True):
    from database.models_sqlserver import SQLServerConnection
    from config import DATABASE_CONFIG

    db = SQLServerConnection(
        server=DATABASE_CONFIG["server"],
        database=DATABASE_CONFIG["database"],
    )
    db.connect()

    # ── 1. Fetch candidate rows ──────────────────────────────────────────────
    sql_fetch = """
        SELECT id, symbol, fetch_timestamp, title, description,
               dividend_announced, corporate_action
        FROM   raw_5min_snapshots
        WHERE  dividend_announced IS NOT NULL
          AND  corporate_action LIKE '%DIVIDEND%'
        ORDER  BY fetch_timestamp DESC
    """
    rows = db.fetch_all(sql_fetch)
    logger.info(f"Candidate rows fetched: {len(rows)}")

    to_update  = []   # (id, new_value, old_value, symbol, title)
    to_nullify = []   # (id, old_value, symbol, title)
    unchanged  = []   # rows whose stored value already matches re-parse

    for r in rows:
        stored = float(r["dividend_announced"])
        # Skip boolean-flag rows (value exactly 1 — set by PIBM/AGM XBRL)
        if stored == 1.0:
            continue

        new_val = _reparse_dividend(r.get("description") or "")

        if new_val is None:
            # Cannot determine correct amount from stored description
            to_nullify.append((r["id"], stored, r["symbol"],
                               (r.get("title") or "")[:80]))
        elif abs(new_val - stored) < 0.001:
            unchanged.append(r["id"])
        else:
            to_update.append((r["id"], new_val, stored, r["symbol"],
                              (r.get("title") or "")[:80]))

    # ── 2. Report ────────────────────────────────────────────────────────────
    print(f"\n{'='*70}")
    print(f"  Dividend data audit — {'DRY RUN' if dry_run else 'LIVE'}")
    print(f"{'='*70}")
    print(f"  Total dividend rows examined : {len(rows)}")
    print(f"  Already correct              : {len(unchanged)}")
    print(f"  To UPDATE (wrong value)      : {len(to_update)}")
    print(f"  To NULL  (no reliable value) : {len(to_nullify)}")
    print()

    if to_update:
        print("  ── UPDATES ──────────────────────────────────────────────────")
        for row_id, new_val, old_val, sym, title in to_update:
            print(f"  id={row_id:>8}  {sym:<15}  "
                  f"was={old_val:.2f}  →  now={new_val:.2f}  | {title}")
        print()

    if to_nullify:
        print("  ── NULLIFY (amount removed — corporate_action kept) ─────────")
        for row_id, old_val, sym, title in to_nullify:
            print(f"  id={row_id:>8}  {sym:<15}  "
                  f"was={old_val:.2f}  →  NULL              | {title}")
        print()

    if dry_run:
        print("  [DRY RUN] No changes committed. Re-run without --dry-run to apply.")
        return

    # ── 3. Apply changes ─────────────────────────────────────────────────────
    updated = 0
    nullified = 0

    if to_update:
        sql_upd = "UPDATE raw_5min_snapshots SET dividend_announced = ? WHERE id = ?"
        for row_id, new_val, *_ in to_update:
            try:
                db.execute(sql_upd, (new_val, row_id))
                updated += 1
            except Exception as e:
                logger.error(f"Failed to update id={row_id}: {e}")
        db.commit()

    if to_nullify:
        sql_null = "UPDATE raw_5min_snapshots SET dividend_announced = NULL WHERE id = ?"
        for row_id, *_ in to_nullify:
            try:
                db.execute(sql_null, (row_id,))
                nullified += 1
            except Exception as e:
                logger.error(f"Failed to nullify id={row_id}: {e}")
        db.commit()

    print(f"  ✓ Updated  : {updated} rows")
    print(f"  ✓ Nullified: {nullified} rows")
    print()


if __name__ == "__main__":
    dry = "--dry-run" not in sys.argv
    # Default to dry-run unless --apply is passed
    dry = "--apply" not in sys.argv
    run(dry_run=dry)
