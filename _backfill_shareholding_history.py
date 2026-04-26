"""
Backfill shareholding_history from existing raw_5min_snapshots rows.

For each (symbol, pub_date) combination that has shareholding data in
raw_5min_snapshots, picks the most-recent row (by fetch_timestamp) and
upserts it into shareholding_history.  This is a one-time operation —
safe to run multiple times (upsert is idempotent).
"""

import sys
import logging
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent))

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)

from database.models_sqlserver import SQLServerConnection, ShareholdingHistoryModel


def run_backfill():
    db = SQLServerConnection()
    db.connect()
    shp_model = ShareholdingHistoryModel(db)
    shp_model._ensure_table()

    # Fetch deduped rows: best row per (symbol, pub_date) by latest fetch_timestamp
    sql = """
    SELECT symbol,
           CAST(pub_date AS DATE) AS period_date,
           promoter_holding_percent,
           fii_holding_percent,
           dii_holding_percent,
           link
    FROM (
        SELECT symbol,
               pub_date,
               promoter_holding_percent,
               fii_holding_percent,
               dii_holding_percent,
               link,
               ROW_NUMBER() OVER (
                   PARTITION BY symbol, CAST(pub_date AS DATE)
                   ORDER BY fetch_timestamp DESC
               ) AS rn
        FROM raw_5min_snapshots
        WHERE pub_date IS NOT NULL
          AND (
              promoter_holding_percent IS NOT NULL
              OR fii_holding_percent   IS NOT NULL
              OR dii_holding_percent   IS NOT NULL
          )
    ) AS deduped
    WHERE rn = 1
    ORDER BY symbol, period_date
    """

    rows = db.fetch_all(sql)
    logger.info("Found %d deduped rows to backfill.", len(rows))

    ok = skipped = failed = 0
    for row in rows:
        symbol      = row.get('symbol')
        period_date = row.get('period_date')
        promoter    = row.get('promoter_holding_percent')
        fii         = row.get('fii_holding_percent')
        dii         = row.get('dii_holding_percent')
        link        = row.get('link') or ''

        if not symbol or not period_date:
            skipped += 1
            continue

        src = 'SHP_XBRL' if 'SHP_' in link.upper() else 'raw_5min_backfill'
        result = shp_model.upsert(
            symbol=symbol,
            period_date=period_date,
            promoter_pct=promoter,
            fii_pct=fii,
            dii_pct=dii,
            data_source=src,
            source_url=link,
        )
        if result:
            ok += 1
        else:
            failed += 1

    logger.info("Backfill complete: %d upserted, %d skipped, %d failed.", ok, skipped, failed)
    db.close()


if __name__ == '__main__':
    run_backfill()
