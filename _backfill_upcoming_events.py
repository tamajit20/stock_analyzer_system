"""
Backfill upcoming_events from raw_5min_snapshots.

Copies all event-category rows from raw_5min_snapshots that are not already
in upcoming_events (dedup by symbol+link). Skips rows whose event_date is
already more than 10 days in the past (they'll be cleaned up anyway).
"""
import sys
import logging
from datetime import datetime, date, timedelta

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
logger = logging.getLogger(__name__)

EVENT_CATEGORIES = (
    'Board Meeting', 'Board Meeting - Key Agenda',
    'Financial Results', 'Financial Results - Profit/Growth', 'Financial Results - Loss/Decline',
    'Dividend', 'Dividend - Final', 'Dividend - Interim',
    'Analyst/Investor Meet', 'Stock Split', 'Stock Split/Bonus', 'Buyback',
    'General Meeting',
)

CUTOFF = date.today() - timedelta(days=10)  # don't backfill events already past retention window


def backfill():
    from database.models_sqlserver import SQLServerConnection, UpcomingEventsModel

    db = SQLServerConnection()
    db.connect()
    evt_model = UpcomingEventsModel(db)

    placeholders = ','.join(['?'] * len(EVENT_CATEGORIES))
    sql = f"""
        SELECT id, symbol, title, description, filing_category,
               pub_date, event_date, event_time, event_end_time,
               dividend_ex_date, link, corporate_action, source_file, filing_content
        FROM raw_5min_snapshots
        WHERE filing_category IN ({placeholders})
        ORDER BY pub_date DESC
    """
    rows = db.fetch_all(sql, tuple(EVENT_CATEGORIES))
    logger.info("Found %d event rows in raw_5min_snapshots", len(rows))

    inserted = 0
    skipped_dup = 0
    skipped_old = 0

    for row in rows:
        event_date = row.get('event_date')
        div_ex_date = row.get('dividend_ex_date')
        pub_date = row.get('pub_date')

        # Resolve date for cutoff check
        check_date = None
        if event_date:
            check_date = event_date.date() if isinstance(event_date, datetime) else event_date
        elif div_ex_date:
            check_date = div_ex_date.date() if isinstance(div_ex_date, datetime) else div_ex_date

        # Skip if event date is clearly before retention window (10 days ago)
        if check_date and check_date < CUTOFF:
            skipped_old += 1
            continue

        symbol = row.get('symbol', '')
        result = evt_model.add_event(
            symbol=symbol,
            raw_snapshot_id=row.get('id'),
            title=row.get('title'),
            description=row.get('description'),
            filing_category=row.get('filing_category'),
            pub_date=pub_date,
            event_date=event_date,
            event_time=row.get('event_time'),
            event_end_time=row.get('event_end_time'),
            dividend_ex_date=div_ex_date,
            link=row.get('link'),
            corporate_action=row.get('corporate_action'),
            source_file=row.get('source_file'),
            filing_content=row.get('filing_content'),
        )
        if result == -1:
            skipped_dup += 1
        else:
            inserted += 1
            logger.debug("Inserted: %s | %s | event_date=%s", symbol, row.get('filing_category'), event_date)

    db.close()
    logger.info("Backfill complete: inserted=%d  skipped_dup=%d  skipped_old=%d",
                inserted, skipped_dup, skipped_old)
    return inserted


if __name__ == '__main__':
    n = backfill()
    print(f"\nDone — {n} new events added to upcoming_events.")
