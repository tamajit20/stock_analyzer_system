"""
Backfill script: fix promoter_holding_percent = 0.00 caused by XBRL parser bug.

Finds all raw_5min_snapshots rows where:
  - promoter_holding_percent = 0  AND
  - link is an NSE SHP XBRL URL (contains /xbrl/shp_)

Re-parses each URL using the now-fixed parse_shareholding_xbrl() and updates
the DB with the correct value.

Safe to re-run: skips rows where re-parsing returns None or promoter is still 0.
"""

import sys
import logging

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)s %(message)s',
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)

import pyodbc
from filing_downloader import parse_shareholding_xbrl

CONN_STR = (
    'DRIVER={ODBC Driver 17 for SQL Server};'
    'SERVER=TAMAJITLAPTOP\\SQLEXPRESS;'
    'DATABASE=StockAnalyzerDBProd;'
    'Trusted_Connection=yes;'
    'TrustServerCertificate=yes'
)


def main():
    conn = pyodbc.connect(CONN_STR)
    cursor = conn.cursor()

    # Fetch all affected rows
    cursor.execute("""
        SELECT id, symbol, link
        FROM raw_5min_snapshots
        WHERE promoter_holding_percent = 0
          AND link LIKE N'%/xbrl/shp_%'
        ORDER BY symbol, id
    """)
    rows = cursor.fetchall()
    logger.info(f"Found {len(rows)} rows with promoter=0 and SHP XBRL link")

    updated = 0
    skipped_no_result = 0
    skipped_still_zero = 0
    errors = 0

    for row_id, symbol, link in rows:
        try:
            result = parse_shareholding_xbrl(link)
            if result is None:
                logger.warning(f"[{symbol}] No result from parser for {link}")
                skipped_no_result += 1
                continue

            promo = result.get('promoter_holding_percent')
            if promo is None:
                logger.warning(f"[{symbol}] Parser returned no promoter_holding_percent for {link}")
                skipped_no_result += 1
                continue

            if promo == 0:
                # Re-parsed still 0 — could be legitimate (e.g. no promoter group)
                logger.info(f"[{symbol}] promoter is legitimately 0 after re-parse — skipping update")
                skipped_still_zero += 1
                continue

            # Update DB with corrected values
            fii = result.get('fii_holding_percent')
            dii = result.get('dii_holding_percent')

            cursor.execute("""
                UPDATE raw_5min_snapshots
                SET promoter_holding_percent = ?
                  , fii_holding_percent      = COALESCE(?, fii_holding_percent)
                  , dii_holding_percent      = COALESCE(?, dii_holding_percent)
                WHERE id = ?
            """, (promo, fii, dii, row_id))
            conn.commit()

            logger.info(f"[{symbol}] Updated id={row_id}: promoter={promo}%"
                        + (f", fii={fii}%" if fii is not None else "")
                        + (f", dii={dii}%" if dii is not None else ""))
            updated += 1

        except Exception as e:
            logger.error(f"[{symbol}] Error processing id={row_id} / {link}: {e}")
            errors += 1
            try:
                conn.rollback()
            except Exception:
                pass

    conn.close()
    logger.info(
        f"\nDone. Updated={updated}, Skipped(no-result)={skipped_no_result}, "
        f"Skipped(still-zero)={skipped_still_zero}, Errors={errors}"
    )


if __name__ == '__main__':
    main()
