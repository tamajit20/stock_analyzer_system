"""
NSE EOD (End-of-Day) Price Downloader
Downloads daily Bhavcopy + delivery data from NSE public archives and stores
it in the eod_prices table.

Source:
  NSE sec_bhavdata_full_{DDMMYYYY}.csv
    — plain CSV, includes OHLCV, delivery qty, delivery %, trades.
  Fallback:
    BhavCopy_NSE_CM_0_0_0_{YYYYMMDD}_F_0000.csv.zip — OHLCV only.

Usage:
  python download_eod.py                     # download today
  python download_eod.py --date 2026-04-25   # specific date
  python download_eod.py --backfill 30       # last 30 trading days
"""

import sys
import csv
import io
import zipfile
import logging
import argparse
from datetime import datetime, timedelta, timezone, date
from pathlib import Path
from typing import Dict, List, Optional

import requests

# ── Path setup ───────────────────────────────────────────────────────────────
sys.path.insert(0, str(Path(__file__).parent))

from database.models_sqlserver import SQLServerConnection, EodPricesModel

# ── IST helpers ───────────────────────────────────────────────────────────────
_IST = timezone(timedelta(hours=5, minutes=30))


def _now_ist() -> datetime:
    return datetime.now(_IST).replace(tzinfo=None)


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# ── NSE URL patterns ──────────────────────────────────────────────────────────
# Primary: full bhavcopy with delivery data (plain CSV, no zip)
_URL_FULL_BHAV = (
    "https://nsearchives.nseindia.com/products/content/"
    "sec_bhavdata_full_{ddmmyyyy}.csv"
)
# Fallback: new-format zip (OHLCV only, no delivery)
_URL_BHAV_ZIP = (
    "https://nsearchives.nseindia.com/content/cm/"
    "BhavCopy_NSE_CM_0_0_0_{yyyymmdd}_F_0000.csv.zip"
)

_REQ_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com",
}


# ── HTTP session ──────────────────────────────────────────────────────────────

def _make_session() -> requests.Session:
    """Create a requests session pre-seeded with NSE cookies."""
    sess = requests.Session()
    sess.headers.update(_REQ_HEADERS)
    try:
        # Warm-up: get cookies NSE sets on the main page
        sess.get("https://www.nseindia.com", timeout=15)
    except Exception as e:
        logger.debug("NSE warm-up request failed (non-fatal): %s", e)
    return sess


# ── Download ──────────────────────────────────────────────────────────────────

def _fetch_bhav_csv(trade_date: date, session: requests.Session) -> Optional[str]:
    """
    Try to download the Bhavcopy CSV text for trade_date.
    Returns the raw CSV string on success, None if not available
    (e.g. market holiday, future date, or NSE server error).
    """
    dd = trade_date.strftime("%d%m%Y")         # e.g. "25042026"
    yyyymmdd = trade_date.strftime("%Y%m%d")   # e.g. "20260425"

    # Primary URL — full bhavcopy including delivery
    url1 = _URL_FULL_BHAV.format(ddmmyyyy=dd)
    try:
        resp = session.get(url1, timeout=30)
        if resp.status_code == 200 and len(resp.content) > 500:
            logger.info(
                "Downloaded sec_bhavdata_full for %s from NSE (%d bytes)",
                trade_date, len(resp.content),
            )
            return resp.text
        logger.debug("Primary URL returned %s for %s", resp.status_code, trade_date)
    except Exception as e:
        logger.debug("Primary bhav URL error for %s: %s", trade_date, e)

    # Fallback URL — new-format zip (OHLCV, no delivery data)
    url2 = _URL_BHAV_ZIP.format(yyyymmdd=yyyymmdd)
    try:
        resp = session.get(url2, timeout=30)
        if resp.status_code == 200 and len(resp.content) > 500:
            with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
                name = zf.namelist()[0]
                logger.info(
                    "Downloaded BhavCopy zip for %s, extracted %s (%d bytes)",
                    trade_date, name, len(resp.content),
                )
                return zf.read(name).decode("utf-8")
        logger.debug("Fallback zip URL returned %s for %s", resp.status_code, trade_date)
    except Exception as e:
        logger.debug("Fallback bhav URL error for %s: %s", trade_date, e)

    return None


# ── Parse ─────────────────────────────────────────────────────────────────────

def _parse_bhav_csv(csv_text: str, trade_date: date) -> List[Dict]:
    """
    Parse Bhavcopy CSV text and return a list of row dicts ready for upsert.
    Only EQ / BE / SM series are retained.

    Handles both sec_bhavdata_full columns
      (SYMBOL, SERIES, DATE1, PREV_CLOSE, OPEN_PRICE, HIGH_PRICE, LOW_PRICE,
       LAST_PRICE, CLOSE_PRICE, AVG_PRICE, TTL_TRD_QNTY, TURNOVER_LACS,
       NO_OF_TRADES, DELIV_QTY, DELIV_PER)
    and new BhavCopy zip columns
      (SYMBOL, SERIES, OPEN, HIGH, LOW, CLOSE, LAST, PREVCLOSE,
       TOTTRDQTY, TOTTRDVAL, TIMESTAMP, TOTALTRADES, ISIN).
    """
    rows: List[Dict] = []
    reader = csv.DictReader(io.StringIO(csv_text))
    if not reader.fieldnames:
        logger.warning("Bhavcopy CSV has no header for %s", trade_date)
        return rows

    # Normalise column names to upper-case stripped
    headers = {h.strip().upper() for h in reader.fieldnames}

    def _flt(row: dict, *keys) -> Optional[float]:
        for k in keys:
            v = row.get(k, "").strip()
            if v:
                try:
                    return float(v.replace(",", ""))
                except ValueError:
                    pass
        return None

    def _int(row: dict, *keys) -> Optional[int]:
        v = _flt(row, *keys)
        return int(v) if v is not None else None

    for raw in reader:
        row = {k.strip().upper(): v.strip() for k, v in raw.items() if k}
        series = row.get("SERIES", "").upper()
        if series not in ("EQ", "BE", "SM"):
            continue

        symbol = row.get("SYMBOL", "").strip()
        if not symbol:
            continue

        close  = _flt(row, "CLOSE_PRICE", "CLOSE")
        prev_c = _flt(row, "PREV_CLOSE",  "PREVCLOSE")

        pct_change: Optional[float] = None
        if close and prev_c:
            pct_change = round((close - prev_c) / prev_c * 100, 4)

        # TURNOVER_LACS (sec_bhavdata_full) is in ₹ lakhs → convert to crores
        turnover_raw = _flt(row, "TOTTRDVAL")
        turnover_lacs = _flt(row, "TURNOVER_LACS")
        if turnover_lacs is not None:
            turnover_cr = round(turnover_lacs / 100.0, 4)
        elif turnover_raw is not None:
            # TOTTRDVAL in zip is already in ₹ — assume crores if very large
            turnover_cr = round(turnover_raw / 1e7, 4) if turnover_raw > 1e6 else turnover_raw
        else:
            turnover_cr = None

        rows.append({
            "symbol":          symbol,
            "trade_date":      trade_date,
            "open_price":      _flt(row, "OPEN_PRICE", "OPEN"),
            "high_price":      _flt(row, "HIGH_PRICE", "HIGH"),
            "low_price":       _flt(row, "LOW_PRICE",  "LOW"),
            "close_price":     close,
            "prev_close":      prev_c,
            "pct_change":      pct_change,
            "volume":          _int(row, "TTL_TRD_QNTY", "TOTTRDQTY"),
            "trades":          _int(row, "NO_OF_TRADES", "TOTALTRADES"),
            "turnover_crores": turnover_cr,
            "deliverable_qty": _int(row, "DELIV_QTY"),
            "delivery_pct":    _flt(row, "DELIV_PER"),
            "week52_high":     None,   # not in Bhavcopy; computed separately if needed
            "week52_low":      None,
        })

    return rows


# ── Public API ────────────────────────────────────────────────────────────────

def download_for_date(trade_date: date, db: SQLServerConnection) -> Dict:
    """
    Download + store EOD prices for one trading date.
    Returns a stats dict: {"date", "status", "rows", "message"}.
    """
    logger.info("EOD download starting for %s", trade_date)
    session = _make_session()
    csv_text = _fetch_bhav_csv(trade_date, session)

    if not csv_text:
        msg = (
            f"No Bhavcopy data available for {trade_date} "
            "(market holiday, future date, or NSE server unavailable)"
        )
        logger.warning(msg)
        return {"date": str(trade_date), "status": "no_data", "rows": 0, "message": msg}

    rows = _parse_bhav_csv(csv_text, trade_date)
    if not rows:
        return {"date": str(trade_date), "status": "empty", "rows": 0,
                "message": "CSV parsed but no EQ rows found"}

    model = EodPricesModel(db)
    inserted = model.upsert(rows)
    logger.info(
        "EOD %s: %d rows parsed, %d upserted into eod_prices",
        trade_date, len(rows), inserted,
    )
    return {"date": str(trade_date), "status": "ok", "rows": inserted,
            "parsed": len(rows)}


def download_today(db: SQLServerConnection = None) -> Dict:
    """
    Download EOD data for today (IST).
    Creates and closes its own DB connection if none is provided.
    Safe to call from the scheduler.
    """
    own_db = db is None
    if own_db:
        db = SQLServerConnection()
        db.connect()
    try:
        today = datetime.now(_IST).date()
        return download_for_date(today, db)
    finally:
        if own_db:
            db.close()


def backfill(days: int, db: SQLServerConnection = None) -> List[Dict]:
    """
    Download EOD data for the last `days` trading days (best-effort).
    Skips weekends and dates where NSE returns no data (holidays).

    Returns a list of stats dicts, one per date attempted.
    """
    own_db = db is None
    if own_db:
        db = SQLServerConnection()
        db.connect()

    results: List[Dict] = []
    try:
        today = datetime.now(_IST).date()
        session = _make_session()
        model = EodPricesModel(db)
        days_loaded = 0
        offset = 1      # start from yesterday
        checked = 0
        max_checks = days * 3   # guard against long holiday runs

        while days_loaded < days and checked < max_checks:
            d = today - timedelta(days=offset)
            offset += 1
            checked += 1

            if d.weekday() >= 5:   # skip Sat (5) / Sun (6)
                continue

            csv_text = _fetch_bhav_csv(d, session)
            if csv_text:
                rows = _parse_bhav_csv(csv_text, d)
                inserted = model.upsert(rows)
                results.append({"date": str(d), "status": "ok",
                                 "rows": inserted, "parsed": len(rows)})
                days_loaded += 1
            else:
                results.append({"date": str(d), "status": "no_data", "rows": 0})
    finally:
        if own_db:
            db.close()

    return results


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Download NSE EOD prices into eod_prices table",
    )
    parser.add_argument(
        "--backfill", type=int, default=0, metavar="DAYS",
        help="Download last N trading days (skips weekends/holidays). Default: today only.",
    )
    parser.add_argument(
        "--date", type=str, default=None,
        help="Download specific date (YYYY-MM-DD). Ignored if --backfill is set.",
    )
    args = parser.parse_args()

    db = SQLServerConnection()
    db.connect()
    try:
        if args.backfill > 0:
            results = backfill(args.backfill, db)
            ok_count = sum(1 for r in results if r["status"] == "ok")
            print(f"\nBackfill complete: {ok_count}/{len(results)} trading days loaded\n")
            for r in results:
                status_tag = "OK  " if r["status"] == "ok" else "SKIP"
                rows_info  = f"{r['rows']} rows" if r["status"] == "ok" else r.get("message", "no data")
                print(f"  [{status_tag}] {r['date']}  {rows_info}")
        elif args.date:
            d = date.fromisoformat(args.date)
            result = download_for_date(d, db)
            print(result)
        else:
            result = download_today(db)
            print(result)
    finally:
        db.close()
