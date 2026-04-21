"""
retry_file_issues.py — Background processor for file_issues table.

Steps:
  1. Deduplicate file_issues (keep latest row per URL, delete older duplicates)
  2. Purge permanently non-retryable URLs (BSE nav pages)
  3. Retry IFIndAs HTML URLs: download → parse → upsert financial_results → delete from file_issues

Run standalone:  python retry_file_issues.py
"""
import sys
import time
import logging
import re

sys.path.insert(0, '.')

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)s %(message)s',
)
logger = logging.getLogger(__name__)


# ── Non-retryable URL fragments (delete immediately) ───────────────────────
NON_RETRYABLE_PATTERNS = [
    'corporates_act.html',
    'corporate-filings-actions',
]

# ── IFIndAs URL pattern ─────────────────────────────────────────────────────
IFINDAS_PATTERN = '%IFIndAs.html%'

# Seconds between HTTP requests to avoid overloading BSE
REQUEST_DELAY = 1.5


def _get_db():
    from database.models_sqlserver import SQLServerConnection
    db = SQLServerConnection()
    try:
        db.connect()
    except Exception as e:
        logger.error("Cannot connect to database: %s", e)
        raise SystemExit(1)
    return db


def deduplicate(db) -> int:
    """Delete duplicate file_issues rows, keeping only the most recent per URL."""
    from database.models_sqlserver import FileIssueModel
    fim = FileIssueModel(db)
    deleted = fim.delete_duplicates()
    logger.info("Deduplication: removed %d duplicate rows", deleted)
    return deleted


def purge_non_retryable(db) -> int:
    """Delete BSE nav-page URLs that will never yield useful content."""
    from database.models_sqlserver import FileIssueModel
    fim = FileIssueModel(db)
    total = 0
    for fragment in NON_RETRYABLE_PATTERNS:
        n = fim.delete_by_pattern(f'%{fragment}%')
        if n:
            logger.info("Purged %d rows matching '%s'", n, fragment)
        total += n
    return total


def _symbol_for_bse_code(db, bse_code: int):
    """Return the symbol string for a BSE code, or None if not found."""
    row = db.fetch_one(
        "SELECT symbol FROM company_master WHERE bse_code = ?", (bse_code,)
    )
    return row['symbol'] if row else None


def retry_ifindas(db, dry_run: bool = False) -> dict:
    """
    Retry all IFIndAs HTML URLs still in file_issues.

    For each unique URL:
      - Extract BSE code from the URL
      - Resolve to a symbol via company_master
      - Download & parse the HTML with parse_ifindas_structured()
      - Upsert the result into financial_results
      - On success, delete the URL from file_issues

    Returns a summary dict.
    """
    from database.models_sqlserver import FileIssueModel, FinancialResultsModel
    from filing_downloader import parse_ifindas_structured
    from parsers.financial_results_parser import _bse_code_from_url

    fim = FileIssueModel(db)
    frm = FinancialResultsModel(db)

    urls = fim.get_distinct_urls(IFINDAS_PATTERN)
    logger.info("Found %d distinct IFIndAs URLs to retry", len(urls))

    stats = {
        'total': len(urls),
        'success': 0,
        'no_symbol': 0,
        'parse_failed': 0,
        'upsert_failed': 0,
        'skipped_dry_run': 0,
    }

    for row in urls:
        url = row['url']
        bse_code = _bse_code_from_url(url)

        if not bse_code:
            logger.warning("Cannot extract BSE code from URL: %s", url)
            stats['parse_failed'] += 1
            continue

        symbol = _symbol_for_bse_code(db, bse_code)
        if not symbol:
            logger.warning("No symbol found for BSE code %s (url=%s)", bse_code, url[:80])
            stats['no_symbol'] += 1
            continue

        logger.info("Processing %s (%s) …", symbol, url[-60:])

        parsed = parse_ifindas_structured(url)
        if not parsed or not parsed.get('period_end'):
            logger.warning("Parse failed or missing period_end for %s", url[-60:])
            stats['parse_failed'] += 1
            time.sleep(REQUEST_DELAY)
            continue

        if dry_run:
            logger.info("[DRY RUN] Would upsert %s period_end=%s", symbol, parsed.get('period_end'))
            stats['skipped_dry_run'] += 1
            time.sleep(REQUEST_DELAY)
            continue

        ok = frm.upsert(symbol, parsed)
        if ok:
            deleted = fim.delete_by_url(url)
            logger.info("  ✓ Upserted %s %s — removed %d file_issues row(s)",
                        symbol, parsed.get('period_end'), deleted)
            stats['success'] += 1
        else:
            logger.error("  ✗ Upsert failed for %s %s", symbol, parsed.get('period_end'))
            stats['upsert_failed'] += 1

        time.sleep(REQUEST_DELAY)

    return stats


def main():
    import argparse
    parser = argparse.ArgumentParser(description='Retry processable URLs from file_issues table')
    parser.add_argument('--dry-run', action='store_true',
                        help='Parse and log but do not write to DB or delete rows')
    parser.add_argument('--no-dedup', action='store_true',
                        help='Skip deduplication step')
    parser.add_argument('--no-purge', action='store_true',
                        help='Skip purge of non-retryable URLs')
    args = parser.parse_args()

    db = _get_db()

    print("\n=== file_issues Retry Processor ===\n")

    # Step 1: Deduplicate
    if not args.no_dedup:
        dedup_count = deduplicate(db)
        print(f"  Dedup removed : {dedup_count} duplicate rows")
    else:
        print("  Dedup         : skipped")

    # Step 2: Purge non-retryable
    if not args.no_purge:
        purge_count = purge_non_retryable(db)
        print(f"  Purged        : {purge_count} non-retryable rows")
    else:
        print("  Purge         : skipped")

    # Step 3: Retry IFIndAs HTML
    stats = retry_ifindas(db, dry_run=args.dry_run)

    print(f"\n  IFIndAs retry results:")
    print(f"    Total URLs    : {stats['total']}")
    print(f"    Success       : {stats['success']}")
    print(f"    No symbol     : {stats['no_symbol']}")
    print(f"    Parse failed  : {stats['parse_failed']}")
    print(f"    Upsert failed : {stats['upsert_failed']}")
    if args.dry_run:
        print(f"    Dry-run skip  : {stats['skipped_dry_run']}")

    # Final row count
    from database.models_sqlserver import FileIssueModel
    remaining = FileIssueModel(db).count()
    print(f"\n  Remaining file_issues rows: {remaining}")
    print("\nDone.\n")


if __name__ == '__main__':
    main()
