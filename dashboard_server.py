
"""
Stock Analyzer - Web Dashboard
Real-time visualization of alerts, signals, and system status
"""

from flask import Flask, render_template, jsonify, request
from flask.json.provider import DefaultJSONProvider
from pathlib import Path
from datetime import datetime, timedelta, timezone
import json
import logging
import pyodbc
import re
import sys
import threading
import time
from typing import List, Dict

# IST = UTC+5:30
IST_TZ = timezone(timedelta(hours=5, minutes=30))

def _fmt_money_val(val_rupees) -> str:
    """Format a rupee amount: >=1 Cr as '₹X.XX Cr', smaller as '₹X,XXX'."""
    v = float(val_rupees or 0)
    if v <= 0:
        return ''
    if v >= 1e7:
        return f"\u20b9{v/1e7:.2f} Cr"
    return f"\u20b9{v:,.0f}"


def _fmt_ist(dt) -> str:
    """Format a datetime (naive or aware) as a human-readable IST string."""
    if not dt:
        return ''
    if isinstance(dt, datetime):
        if dt.tzinfo is None:
            # Naive datetimes from DB are stored as IST
            dt = dt.replace(tzinfo=IST_TZ)
        else:
            dt = dt.astimezone(IST_TZ)
        return dt.strftime('%d-%b-%Y %H:%M:%S IST')
    return str(dt)


def _normalize_dividend_title(title: str) -> str:
    """Collapse a dividend/corporate-action title into a comparable key."""
    txt = (title or '').lower()
    # Strip BSE/NSE numeric codes in parentheses e.g. "Lodha Ltd (543287)"
    txt = re.sub(r'\([\d]+\)', ' ', txt)
    txt = re.sub(r'[^a-z0-9]+', ' ', txt)
    # Normalize common company suffix variants so "ltd" == "limited"
    txt = re.sub(r'\blimited\b', 'ltd', txt)
    txt = re.sub(r'\bltd\.?\b', 'ltd', txt)
    tokens = [
        token for token in txt.split()
        if token not in {
            'board', 'meeting', 'outcome', 'outcomes', 'announcement', 'announces',
            'declares', 'declared', 'intimation', 'regulation', 'under', 'record',
            'date', 'ex', 'dividend', 'interim', 'final', 'special', 'for', 'the',
            'of', 'and', 'to', 'on'
        }
    ]
    return ' '.join(tokens[:8])


def _build_dividend_events(rows: List[dict]) -> List[dict]:
    """Merge dividend announcement rows with later ex-date-only rows for the same event."""
    if not rows:
        return []

    def _amount_key(value):
        if value is None:
            return None
        try:
            return round(float(value), 4)
        except Exception:
            return None

    ordered_rows = sorted(
        rows,
        key=lambda item: item.get('fetch_timestamp') or datetime.min,
        reverse=True,
    )

    events = []
    for row in ordered_rows:
        fetch_ts = row.get('fetch_timestamp')
        title = row.get('title') or ''
        corporate_action = row.get('corporate_action') or ''
        amount = row.get('amount')
        ex_date = row.get('ex_date')
        title_key = _normalize_dividend_title(title)
        action_key = _normalize_dividend_title(corporate_action)
        amount_key = _amount_key(amount)

        best_event = None
        best_score = -1
        for event in events:
            score = -1
            event_amount_key = _amount_key(event.get('amount'))
            same_amount = amount_key is not None and event_amount_key is not None and amount_key == event_amount_key
            same_title = title_key and title_key == event.get('title_key')
            same_action = action_key and action_key == event.get('action_key')

            event_ts = event.get('fetch_timestamp')
            age_days = None
            if isinstance(fetch_ts, datetime) and isinstance(event_ts, datetime):
                age_days = abs((fetch_ts - event_ts).total_seconds()) / 86400

            if same_amount and (same_title or same_action):
                score = 5
            elif same_amount and (age_days is None or age_days <= 45):
                score = 4
            elif same_title and same_action:
                score = 3
            elif (same_title or same_action) and (age_days is None or age_days <= 21):
                score = 2
            elif ex_date and event.get('amount') is not None and (same_title or same_action):
                score = 1

            if score > best_score:
                best_score = score
                best_event = event

        if best_event and best_score > 0:
            if amount is not None:
                existing_amt = best_event.get('amount')
                # Override the existing amount if it was a flag (1.0) and we now have
                # a real rate, or if the existing amount is None.
                if existing_amt is None or (existing_amt == -1.0 and float(amount) != -1.0):
                    best_event['amount'] = float(amount)
            if amount is not None and isinstance(fetch_ts, datetime):
                best_event['amount_ts'] = fetch_ts
                best_event['has_amount_row'] = True
            if not best_event.get('ex_date') and ex_date:
                best_event['ex_date'] = str(ex_date)
            if ex_date and isinstance(fetch_ts, datetime):
                best_event['ex_date_ts'] = fetch_ts
                best_event['has_ex_date_row'] = True
            if title and len(title) > len(best_event.get('title') or ''):
                best_event['title'] = title
                best_event['title_key'] = title_key
            if corporate_action and len(corporate_action) > len(best_event.get('corporate_action') or ''):
                best_event['corporate_action'] = corporate_action
                best_event['action_key'] = action_key
            if isinstance(fetch_ts, datetime):
                current_ts = best_event.get('fetch_timestamp')
                if not isinstance(current_ts, datetime) or fetch_ts > current_ts:
                    best_event['fetch_timestamp'] = fetch_ts
            best_event['source_count'] = int(best_event.get('source_count') or 1) + 1
            continue

        if amount is None and not ex_date:
            continue

        # If the corporate_action label encodes the real rate (e.g. "Final Dividend @Rs4.25")
        # but the stored amount is the presence-flag 1, extract the real rate from the label.
        stored_amount = float(amount) if amount is not None else None
        is_sentinel = stored_amount == -1.0  # PIBM flag: dividend mentioned, amount unknown
        if is_sentinel:
            stored_amount = None
        # Skip rows with no useful dividend data at all (not sentinel, no amount, no ex_date)
        if stored_amount is None and not is_sentinel and not ex_date:
            continue
        if stored_amount is None and corporate_action:
            _ca_m = re.search(r'@Rs\s*([\d.]+)', corporate_action)
            if _ca_m:
                try:
                    stored_amount = float(_ca_m.group(1))
                except ValueError:
                    pass

        events.append({
            'date': _fmt_ist(fetch_ts),
            'fetch_timestamp': fetch_ts,
            'title': title,
            'title_key': title_key,
            'corporate_action': corporate_action,
            'action_key': action_key,
            'amount': stored_amount,
            'ex_date': str(ex_date) if ex_date else '',
            'amount_ts': fetch_ts if amount is not None and isinstance(fetch_ts, datetime) else None,
            'ex_date_ts': fetch_ts if ex_date and isinstance(fetch_ts, datetime) else None,
            'has_amount_row': amount is not None,
            'has_ex_date_row': bool(ex_date),
            'source_count': 1,
        })

    cleaned = []
    for event in events:
        amount_ts = event.get('amount_ts')
        ex_date_ts = event.get('ex_date_ts')
        ex_date_added_later = bool(
            event.get('source_count', 1) > 1
            and event.get('ex_date')
            and isinstance(amount_ts, datetime)
            and isinstance(ex_date_ts, datetime)
            and ex_date_ts > amount_ts
        )
        cleaned.append({
            'date': event.get('date') or _fmt_ist(event.get('fetch_timestamp')),
            'title': event.get('title') or '',
            'amount': event.get('amount'),
            'ex_date': event.get('ex_date') or '',
            'corporate_action': event.get('corporate_action') or '',
            'source_count': event.get('source_count', 1),
            'ex_date_added_later': ex_date_added_later,
        })
    return cleaned

class ISTJSONProvider(DefaultJSONProvider):
    def default(self, obj):
        if isinstance(obj, datetime):
            return _fmt_ist(obj)
        return super().default(obj)

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger('dashboard')
# Suppress noisy pdfminer/fonttools warnings from PDF extraction
logging.getLogger('pdfminer').setLevel(logging.ERROR)
logging.getLogger('pdfplumber').setLevel(logging.ERROR)

BASE_DIR = Path(__file__).parent.resolve()
sys.path.insert(0, str(BASE_DIR))
from filing_scorer import classify_filing, calculate_stock_rating
from analysis.signal_scorer import SignalScorer, SignalClassifier
from database.models import DatabaseConnection, FinancialResultsModel
from config import DATABASE_CONFIG, SCORING_WEIGHTS, SIGNAL_THRESHOLDS, DATA_RETENTION_POLICY

# Snapshot retention window driven by config — used in SQL window filters
_SNAP_DAYS = DATA_RETENTION_POLICY["raw_5min_days"]
from symbol_lookup import SymbolLookup

# Lazy-loaded SymbolLookup instance for face value lookups
_symbol_lookup: SymbolLookup = None

# ── Signal scores in-memory cache ────────────────────────────────────────────
# Stores pre-computed scored results (before search/filter) for 5 minutes.
# Avoids re-scoring 760+ symbols on every page load / 15s refresh.
_signal_scores_cache: Dict = {'data': None, 'ts': 0.0}
SIGNAL_SCORES_CACHE_TTL = 300  # seconds

def _invalidate_signal_cache():
    _signal_scores_cache['data'] = None
    _signal_scores_cache['ts'] = 0.0

def _get_symbol_lookup() -> SymbolLookup:
    global _symbol_lookup
    if _symbol_lookup is None:
        try:
            _symbol_lookup = SymbolLookup()
        except Exception as e:
            logger.warning(f"SymbolLookup init failed: {e}")
    return _symbol_lookup
app = Flask(__name__, static_folder=str(BASE_DIR / 'dashboard/static'), template_folder=str(BASE_DIR / 'dashboard/templates'))
app.json_provider_class = ISTJSONProvider
app.json = ISTJSONProvider(app)

@app.route('/favicon.ico')
def favicon():
    # Tiny 1×1 transparent ICO served inline — suppresses browser 404
    from flask import Response
    import base64
    _ico = base64.b64decode(
        'AAABAAEAAQEAAAEAGAAoAAAAFgAAACgAAAABAAAAAgAAAAEAGAAAAAAA'
        'BAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=='
    )
    return Response(_ico, mimetype='image/x-icon')

# ============================================================================
# FILE ISSUES API
# ============================================================================
@app.route('/api/file-issues')
def api_file_issues():
    """Return paginated file issues from the database for dashboard display."""
    try:
        from database.models_sqlserver import SQLServerConnection, FileIssueModel
        page = int(request.args.get('page', 1))
        per_page = int(request.args.get('per_page', 50))
        search = (request.args.get('search', '') or '').strip()
        
        db = SQLServerConnection()
        db.connect()
        file_issues = FileIssueModel(db)
        
        # Get total count
        total = file_issues.count()
        
        # Get paginated issues
        offset = (page - 1) * per_page
        issues = file_issues.get_recent(limit=per_page, offset=offset)
        
        db.close()
        
        # Apply search filter client-side on the fetched batch
        if search:
            sl = search.lower()
            issues = [i for i in issues if sl in str(i.get('url','')).lower()
                      or sl in str(i.get('issue_type','')).lower()
                      or sl in str(i.get('file_type','')).lower()
                      or sl in str(i.get('message','')).lower()]
        
        total_pages = (total + per_page - 1) // per_page if per_page > 0 else 0
        return jsonify({
            'data': issues,
            'total': total,
            'page': page,
            'per_page': per_page,
            'total_pages': total_pages
        })
    except Exception as e:
        return jsonify({'error': str(e), 'data': [], 'total': 0, 'page': 1, 'per_page': 50, 'total_pages': 0}), 500

# Configuration
ALERTS_FILE = BASE_DIR / "logs" / "alerts_dashboard.txt"
LOG_DIR = BASE_DIR / "logs"

# ============================================================================
# UTILITY FUNCTIONS
# ============================================================================

def ensure_notifications_table():
    """Create notification_history table if it doesn't exist"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
            IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'notification_history')
            CREATE TABLE notification_history (
                id INT PRIMARY KEY IDENTITY(1,1),
                title NVARCHAR(255) NOT NULL,
                message NVARCHAR(1000) NOT NULL,
                notif_type NVARCHAR(50) DEFAULT 'info',
                created_at DATETIME2 DEFAULT SYSDATETIME()
            )
        """)
        conn.commit()
        conn.close()
        logger.info("notification_history table ensured")
    except Exception as e:
        logger.error(f"Error ensuring notification_history table: {e}")

def ensure_job_tables():
    """Create/migrate single job tracking table."""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
            IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'job_last_execution')
            CREATE TABLE job_last_execution (
                job_id           NVARCHAR(50)  NOT NULL PRIMARY KEY,
                last_status      NVARCHAR(20),
                result_message   NVARCHAR(500),
                started_at       DATETIME2,
                completed_at     DATETIME2,
                duration_seconds FLOAT,
                trigger_pending  BIT NOT NULL DEFAULT 0
            )
        """)
        # Add trigger_pending to existing table if missing (migration)
        cursor.execute("""
            IF NOT EXISTS (SELECT * FROM sys.columns
                           WHERE object_id = OBJECT_ID('job_last_execution') AND name = 'trigger_pending')
                ALTER TABLE job_last_execution ADD trigger_pending BIT NOT NULL DEFAULT 0
        """)
        # Drop legacy trigger queue table
        cursor.execute("""
            IF EXISTS (SELECT * FROM sys.tables WHERE name = 'job_trigger_requests')
            DROP TABLE job_trigger_requests
        """)
        conn.commit()
        conn.close()
        logger.info("job_last_execution table ensured")
    except Exception as e:
        logger.error(f"Error ensuring job tables: {e}")

# ---------------------------------------------------------------------------
# Job metadata — descriptions, schedule labels, health thresholds
# ---------------------------------------------------------------------------
_JOB_META = {
    'sync_cycle': {
        'name': 'Sync Cycle',
        'icon': '🔄',
        'schedule': 'Every 5 minutes',
        'description': 'Downloads RSS feeds from NSE/BSE, parses filing documents, deduplicates records, stores snapshots to the database, and scores buy/sell signals for all active stocks.',
        'healthy_min': 10, 'warning_min': 20,
    },
    'signal_scoring': {
        'name': 'Signal Scoring',
        'icon': '📊',
        'schedule': 'Every 15 minutes',
        'description': 'Scores all active symbols using insider trading activity, FII holdings, financial metrics, and governance quality. Writes results to signal_history.',
        'healthy_min': 20, 'warning_min': 45,
    },
    'daily_pipeline': {
        'name': 'Daily Pipeline',
        'icon': '📅',
        'schedule': 'Daily at 1:00 AM',
        'description': "Rolls up yesterday's raw 5-min snapshots into one aggregated row per stock per day in archive_daily. Enforces 7-day retention on raw snapshot data.",
        'healthy_min': 1440, 'warning_min': 2880,
    },
    'weekly_pipeline': {
        'name': 'Weekly Pipeline',
        'icon': '📆',
        'schedule': 'Sunday at 2:00 AM',
        'description': 'Aggregates daily data into weekly summaries. Computes trend direction (UP/DOWN/FLAT), insider momentum, and FII direction for each stock.',
        'healthy_min': 11520, 'warning_min': 20160,
    },
    'quarterly_pipeline': {
        'name': 'Quarterly Pipeline',
        'icon': '🗓',
        'schedule': '1st Jan/Apr/Jul/Oct at 3:00 AM',
        'description': 'Rolls up weekly data into quarterly records using the Indian fiscal year (Q1=Apr-Jun, Q2=Jul-Sep, Q3=Oct-Dec, Q4=Jan-Mar). Calculates QoQ and YoY growth.',
        'healthy_min': 136800, 'warning_min': 999999,
    },
    'annual_pipeline': {
        'name': 'Annual Pipeline',
        'icon': '📈',
        'schedule': 'April 1st at 4:00 AM',
        'description': 'Aggregates all 4 quarters into one annual record per stock. Calculates 3-year CAGR for revenue and profit. Runs once per year after Indian FY ends (March 31).',
        'healthy_min': 532800, 'warning_min': 999999,
    },
    'weekly_cleanup': {
        'name': 'Weekly Cleanup',
        'icon': '🧹',
        'schedule': 'Sunday at 5:00 AM',
        'description': 'Deletes stale data beyond retention limits: raw snapshots older than 7 days, daily archives older than 90 days, and weekly archives older than 180 days.',
        'healthy_min': 11520, 'warning_min': 20160,
    },
    'hourly_healthcheck': {
        'name': 'Hourly Health Check',
        'icon': '❤',
        'schedule': 'Every 1 hour',
        'description': 'Verifies database connectivity, checks for stuck or overdue jobs, and logs system resource usage. Runs continuously in the background.',
        'healthy_min': 75, 'warning_min': 150,
    },
    'sector_refresh': {
        'name': 'Sector Data Refresh',
        'icon': '🏭',
        'schedule': 'Daily at 6:00 AM',
        'description': 'Downloads the latest NIFTY 500 equity list CSV from NSE and refreshes sector, industry, and face-value data across all symbols in company_master.',
        'healthy_min': 1500, 'warning_min': 2880,
    },
    'upcoming_events_alert': {
        'name': 'Upcoming Events Alert',
        'icon': '📅',
        'schedule': 'Daily 9 AM (digest) + 12 PM / 6 PM (reminders on event day)',
        'description': 'Sends a morning digest of all upcoming corporate events (Board Meetings, Financial Results, Dividends, Analyst Meets) in the next 5 days. On the event day itself, sends a reminder every 3 hours.',
        'healthy_min': 960, 'warning_min': 1440,
    },
    'eod_download': {
        'name': 'EOD Price Download',
        'icon': '📉',
        'schedule': 'Daily at 6:30 PM',
        'description': 'Downloads the NSE Bhavcopy (end-of-day OHLCV + delivery data) for the current trading day. Upserts ~3,000 rows into eod_prices table. Skips weekends and market holidays automatically.',
        'healthy_min': 1440, 'warning_min': 2880,
    },
    'eod_archival': {
        'name': 'EOD Price Archival',
        'icon': '🗄',
        'schedule': 'Daily at 12:05 AM',
        'description': 'Moves EOD price rows older than 5 years from eod_prices to eod_prices_history for long-term storage. Keeps the active table lean for fast queries.',
        'healthy_min': 1440, 'warning_min': 2880,
    },
}

def _query_job_last_run(conn, job_id):
    """Return (last_run_datetime, metric_str) for a job derived from data tables."""
    cursor = conn.cursor()
    try:
        if job_id == 'sync_cycle':
            cursor.execute("SELECT MAX(fetch_timestamp) AS ts, COUNT(*) AS cnt FROM raw_5min_snapshots")
            row = cursor.fetchone()
            return (row[0], f"{row[1]:,} total snapshots") if row and row[0] else (None, "No data yet")
        elif job_id == 'signal_scoring':
            cursor.execute("SELECT MAX(signal_time) AS ts, COUNT(DISTINCT symbol) AS cnt FROM signal_history")
            row = cursor.fetchone()
            return (row[0], f"{row[1]:,} symbols scored") if row and row[0] else (None, "No data yet")
        elif job_id == 'daily_pipeline':
            cursor.execute("SELECT MAX(date) AS ts, COUNT(DISTINCT symbol) AS cnt FROM archive_daily")
            row = cursor.fetchone()
            if row and row[0]:
                dt = datetime.combine(row[0], datetime.min.time()) if hasattr(row[0], 'year') and not isinstance(row[0], datetime) else row[0]
                return (dt, f"{row[1]:,} symbols")
            return (None, "No data yet")
        elif job_id == 'weekly_pipeline':
            cursor.execute("SELECT MAX(week_end) AS ts, COUNT(DISTINCT symbol) AS cnt FROM archive_weekly")
            row = cursor.fetchone()
            if row and row[0]:
                dt = datetime.combine(row[0], datetime.min.time()) if hasattr(row[0], 'year') and not isinstance(row[0], datetime) else row[0]
                return (dt, f"{row[1]:,} symbols")
            return (None, "No data yet")
        elif job_id == 'quarterly_pipeline':
            cursor.execute("SELECT MAX(quarter_end) AS ts, COUNT(DISTINCT symbol) AS cnt FROM archive_quarterly")
            row = cursor.fetchone()
            if row and row[0]:
                dt = datetime.combine(row[0], datetime.min.time()) if hasattr(row[0], 'year') and not isinstance(row[0], datetime) else row[0]
                return (dt, f"{row[1]:,} symbols")
            return (None, "Never run yet")
        elif job_id == 'annual_pipeline':
            cursor.execute("SELECT MAX(archived_date) AS ts, COUNT(DISTINCT symbol) AS cnt FROM archive_annual")
            row = cursor.fetchone()
            return (row[0], f"{row[1]:,} symbols") if row and row[0] else (None, "Never run yet")
        elif job_id == 'weekly_cleanup':
            # Cleanup ran if the oldest daily data is within retention window
            cursor.execute("SELECT MIN(date) AS oldest, COUNT(DISTINCT symbol) AS cnt FROM archive_daily")
            row = cursor.fetchone()
            if row and row[0]:
                dt = datetime.combine(row[0], datetime.min.time()) if hasattr(row[0], 'year') and not isinstance(row[0], datetime) else row[0]
                return (dt, f"Oldest daily: {row[0]}")
            return (None, "No data yet")
        elif job_id == 'hourly_healthcheck':
            # Derive from signal_history recent activity as a proxy
            cursor.execute("SELECT SYSDATETIME() AS ts")
            row = cursor.fetchone()
            return (row[0], "DB responsive") if row else (None, "DB check failed")
        elif job_id == 'sector_refresh':
            cursor.execute("SELECT MAX(updated_at) AS ts, COUNT(*) AS cnt FROM company_master")
            row = cursor.fetchone()
            return (row[0], f"{row[1]:,} companies") if row and row[0] else (None, "No data yet")
    except Exception as e:
        logger.debug(f"_query_job_last_run({job_id}): {e}")
    return (None, "Query failed")

def _calc_job_status(last_run_dt, healthy_min, warning_min, trigger_status):
    """Return status string: RUNNING, QUEUED, HEALTHY, WARNING, ERROR, or NEVER."""
    if trigger_status in ('RUNNING',):
        return 'RUNNING'
    if trigger_status in ('PENDING',):
        return 'QUEUED'
    if last_run_dt is None:
        return 'NEVER'
    now = datetime.now(IST_TZ).replace(tzinfo=None)
    if isinstance(last_run_dt, datetime) and last_run_dt.tzinfo is not None:
        last_run_dt = last_run_dt.astimezone(IST_TZ).replace(tzinfo=None)
    age_minutes = (now - last_run_dt).total_seconds() / 60
    if age_minutes <= healthy_min:
        return 'HEALTHY'
    if age_minutes <= warning_min:
        return 'WARNING'
    return 'ERROR'

def get_db_connection():
    """Get SQL Server database connection"""
    server = DATABASE_CONFIG.get("server", r"TAMAJITLAPTOP\SQLEXPRESS")
    database = DATABASE_CONFIG.get("database", "StockAnalyzerDB")
    username = DATABASE_CONFIG.get("username", "")
    password = DATABASE_CONFIG.get("password", "")
    drivers = [d for d in pyodbc.drivers() if 'SQL Server' in d]
    driver = next((d for d in drivers if 'ODBC Driver 18' in d or 'ODBC Driver 17' in d), drivers[0] if drivers else 'ODBC Driver 18 for SQL Server')
    if username and password:
        conn_str = f"DRIVER={{{driver}}};SERVER={server};DATABASE={database};UID={username};PWD={password};TrustServerCertificate=yes;"
    else:
        conn_str = f"DRIVER={{{driver}}};SERVER={server};DATABASE={database};Trusted_Connection=yes;"
    conn = pyodbc.connect(conn_str, timeout=10)
    return conn


def _rows_to_dicts(cursor):
    """Convert pyodbc cursor rows to list of dicts"""
    columns = [desc[0] for desc in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]

def get_latest_signals(limit: int = 50) -> List[Dict]:
    """Get latest snapshots from database"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Try signal_history first
        cursor.execute("SELECT COUNT(*) FROM signal_history")
        signal_count = cursor.fetchone()[0]
        
        if signal_count > 0:
            cursor.execute(f"""
                SELECT TOP {int(limit)} symbol, signal_type, score, explanation, created_at
                FROM signal_history ORDER BY created_at DESC
            """)
            signals = []
            for row in _rows_to_dicts(cursor):
                signals.append({
                    'symbol': row['symbol'],
                    'type': row['signal_type'],
                    'score': row['score'] or 0,
                    'explanation': row['explanation'] or '',
                    'timestamp': _fmt_ist(row['created_at']),
                    'status': 'BULLISH' if (row['score'] or 0) > 75 else 'NEUTRAL'
                })
            conn.close()
            return signals
        
        # Fall back to raw_5min_snapshots
        cursor.execute(f"""
            SELECT TOP {int(limit)} s.symbol, s.data_source, s.source_file, s.fetch_timestamp, s.created_at,
                   s.pub_date, cm.company_name
            FROM raw_5min_snapshots s
            LEFT JOIN company_master cm ON s.symbol = cm.symbol
            ORDER BY s.pub_date DESC
        """)
        
        signals = []
        for row in _rows_to_dicts(cursor):
            signals.append({
                'symbol': row['symbol'] or 'N/A',
                'type': row['data_source'] or 'RSS',
                'source_file': row['source_file'] or '',
                'score': 0,
                'explanation': row['company_name'] or '',
                'timestamp': _fmt_ist(row['pub_date'] or row['created_at'] or row['fetch_timestamp']),
                'status': 'INFO'
            })
        
        conn.close()
        return signals
    except Exception as e:
        return []

def get_system_stats() -> Dict:
    """Get system statistics from database"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM raw_5min_snapshots")
        total_snapshots = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(*) FROM company_master")
        total_companies = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(*) FROM file_manifest")
        total_files = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(DISTINCT symbol) FROM raw_5min_snapshots")
        unique_symbols = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(*) FROM signal_history")
        total_signals = cursor.fetchone()[0]

        # Signal type breakdown for last 30 days (Phase 6)
        signal_type_breakdown = {}
        signal_avg_score = {}
        try:
            cursor.execute("""
                SELECT signal_type, COUNT(*) AS cnt, AVG(CAST(signal_score AS FLOAT)) AS avg_sc
                FROM signal_history
                WHERE signal_time >= DATEADD(DAY, -30, GETDATE())
                GROUP BY signal_type
                ORDER BY cnt DESC
            """)
            for row in cursor.fetchall():
                signal_type_breakdown[row[0]] = row[1]
                signal_avg_score[row[0]] = round(row[2], 1) if row[2] else 0
        except Exception:
            pass

        conn.close()
        return {
            'total_entries': total_snapshots,
            'total_companies': total_companies,
            'total_files': total_files,
            'entries_with_symbols': unique_symbols,
            'total_signals': total_signals,
            'signal_type_breakdown': signal_type_breakdown,
            'signal_avg_score': signal_avg_score,
        }
    except Exception as e:
        logger.error(f"Error getting system stats: {e}")
        return {
            'total_entries': 0,
            'total_companies': 0,
            'total_files': 0,
            'entries_with_symbols': 0,
            'total_signals': 0,
            'signal_type_breakdown': {},
            'signal_avg_score': {},
        }

def get_top_stocks(page: int = 1, per_page: int = 50, search: str = '', days: int = None) -> Dict:
    """Get paginated top stocks by rating score (value-based, not just count)"""
    try:
        page = max(1, int(page))
        per_page = min(max(1, int(per_page)), 500)
        offset = (page - 1) * per_page
        search = (search or '').strip().lower()
        days = max(1, int(days)) if days is not None else None
        
        conn = get_db_connection()
        cursor = conn.cursor()

        # Build optional time-window filter
        days_filter = f"WHERE COALESCE(s.pub_date, s.fetch_timestamp) >= DATEADD(DAY, -{days}, GETDATE())" if days else ""

        # Get all entries grouped by symbol
        cursor.execute(f"""
            SELECT s.symbol, s.title, s.description, s.link,
                   s.filing_category, s.filing_score, s.fetch_timestamp,
                   s.filing_content, s.data_source, s.source_file, s.pub_date
            FROM raw_5min_snapshots s
            {days_filter}
            ORDER BY s.symbol
        """)
        
        stock_entries = {}
        stock_sources = {}  # symbol -> set of sources
        stock_boosters = {}  # symbol -> list of {type, label} for booster display
        for row in _rows_to_dicts(cursor):
            sym = row['symbol']
            if sym not in stock_entries:
                stock_entries[sym] = []
                stock_sources[sym] = set()
            stock_entries[sym].append({
                'title': row['title'] or '',
                'description': row['description'] or '',
                'link': row['link'] or '',
                'pub_date': row.get('pub_date'),
                'fetch_timestamp': row['fetch_timestamp'],
                'filing_content': row['filing_content'] or '',
            })
            src = (row['data_source'] or '').upper()
            if src:
                stock_sources[sym].add(src)
            # Collect high-impact filing categories for booster badges
            cat = (row.get('filing_category') or '').strip()
            sc = float(row.get('filing_score') or 0)
            if cat and (sc >= 65 or 'acquisition' in cat.lower() or 'm&a' in cat.lower()
                        or 'order win' in cat.lower() or 'amalgamation' in cat.lower()):
                cat_lower = cat.lower()
                if 'acquisition' in cat_lower or 'm&a' in cat_lower or 'amalgamation' in cat_lower:
                    btype = 'MA'
                elif 'order' in cat_lower:
                    btype = 'order'
                else:
                    btype = 'catalyst'
                # Store best (score, type, label) per category, deduplicated
                entry = {'type': btype, 'label': cat[:50], 'score': int(sc)}
                existing = stock_boosters.setdefault(sym, {})
                if cat not in existing or existing[cat]['score'] < int(sc):
                    existing[cat] = entry
        
        # Get company names and dates (collect into list immediately)
        cursor.execute(f"""
            SELECT s.symbol, cm.company_name,
                   COUNT(*) as entry_count,
                   MIN(COALESCE(s.pub_date, s.created_at)) as first_seen,
                   MAX(COALESCE(s.pub_date, s.created_at)) as last_seen
            FROM raw_5min_snapshots s
            LEFT JOIN company_master cm ON s.symbol = cm.symbol
            {days_filter}
            GROUP BY s.symbol, cm.company_name
        """)
        company_rows = list(_rows_to_dicts(cursor))

        # Batch-load financial results (last 2 standalone quarters per symbol)
        # so calculate_stock_rating can apply a financial health bonus.
        # standalone_only=True matches the same filter used in FinancialResultsModel.get_latest().
        fin_latest: Dict[str, dict] = {}      # symbol -> latest result
        fin_history: Dict[str, list] = {}     # symbol -> [q0, q1] newest first
        try:
            cursor.execute("""
                SELECT *
                FROM (
                    SELECT *,
                           ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY period_end DESC) AS _rn
                    FROM financial_results
                    WHERE is_standalone = 1
                ) t
                WHERE _rn <= 2
            """)
            for row in _rows_to_dicts(cursor):
                sym = row.get('symbol', '')
                if not sym:
                    continue
                if sym not in fin_history:
                    fin_history[sym] = []
                fin_history[sym].append(row)
            for sym, rows in fin_history.items():
                fin_latest[sym] = rows[0]
        except Exception as _fe:
            logger.debug("financial_results not available yet: %s", _fe)

        # Batch-load recent EOD volume (last 30 days) for all symbols in view.
        # Used in calculate_stock_rating() for the EOD volume trend bonus.
        eod_vol_data: Dict[str, list] = {}   # symbol -> [{'volume': N}, ...] newest first
        try:
            cursor.execute("""
                SELECT e.symbol, e.trade_date, e.volume
                FROM eod_prices e
                INNER JOIN (SELECT DISTINCT symbol FROM raw_5min_snapshots) s
                    ON e.symbol = s.symbol
                WHERE e.trade_date >= DATEADD(DAY, -35, CAST(GETDATE() AS DATE))
                ORDER BY e.symbol, e.trade_date DESC
            """)
            for row in cursor.fetchall():
                sym = str(row[0]) if row[0] else ''
                if not sym:
                    continue
                if sym not in eod_vol_data:
                    eod_vol_data[sym] = []
                eod_vol_data[sym].append({'volume': int(row[2]) if row[2] else 0})
        except Exception as _ve:
            logger.debug("eod_prices volume batch-load failed: %s", _ve)

        stocks = []
        lu = _get_symbol_lookup()
        for row in company_rows:
            sym = row['symbol']
            fv = lu.get_face_value(sym) if lu else None
            rating = calculate_stock_rating(
                stock_entries.get(sym, []),
                face_value=fv,
                financial_data=fin_latest.get(sym),
                financial_history=fin_history.get(sym),
                eod_volume_data=eod_vol_data.get(sym),
            )
            stocks.append({
                'symbol': sym,
                'name': row['company_name'] or '',
                'count': row['entry_count'],
                'source': ','.join(sorted(stock_sources.get(sym, set()))) or 'RSS',
                'first_seen': _fmt_ist(row['first_seen']),
                'last_seen': _fmt_ist(row['last_seen']),
                'rating_score': rating['rating_score'],
                'rating_label': rating['rating_label'],
                'high_value_count': rating['high_value_count'],
                'top_category': rating['top_category'],
                'activity_level': rating['activity_level'],
                'category_breakdown': rating['category_breakdown'],
                'weighted_avg': rating['weighted_avg'],
                'diversity_bonus': rating['diversity_bonus'],
                'volume_bonus': rating['volume_bonus'],
                'financial_health_bonus': rating['financial_health_bonus'],
                'eod_vol_trend_bonus': rating['eod_vol_trend_bonus'],
                'top_scores': rating['top_scores'],
                'boosters': sorted(stock_boosters.get(sym, {}).values(),
                                   key=lambda b: -b.get('score', 0))[:3],
            })
        
        # Filing freshness gate: only include stocks with a qualifying filing
        # (filing_score > 0) within the last 2 days — same gate used in Signals tab.
        cursor.execute("""
            SELECT DISTINCT symbol
            FROM raw_5min_snapshots
            WHERE ISNULL(pub_date, fetch_timestamp) >= DATEADD(DAY, -2, GETDATE())
              AND filing_score > 0
        """)
        fresh_filing_symbols = {row[0] for row in cursor.fetchall()}
        stocks = [s for s in stocks if s['symbol'] in fresh_filing_symbols]

        # Sort by rating score descending
        stocks.sort(key=lambda x: -x['rating_score'])
        
        # Apply search filter
        if search:
            stocks = [s for s in stocks if search in s['symbol'].lower() or search in s['name'].lower()]
        
        # Get total count before pagination
        total = len(stocks)
        
        # Paginate
        paginated_stocks = stocks[offset:offset+per_page]
        
        conn.close()
        return {
            'data': paginated_stocks,
            'total': total,
            'page': page,
            'per_page': per_page,
            'total_pages': (total + per_page - 1) // per_page
        }
    except Exception as e:
        logger.error(f"Error in get_top_stocks: {e}")
        return {'data': [], 'total': 0, 'page': 1, 'per_page': per_page, 'total_pages': 0}

def get_rss_entries(page: int = 1, per_page: int = 50, search: str = '') -> Dict:
    """Get paginated snapshot entries"""
    try:
        page = max(1, int(page))
        per_page = min(max(1, int(per_page)), 500)
        offset = (page - 1) * per_page
        search = (search or '').strip()
        
        conn = get_db_connection()
        cursor = conn.cursor()
        
        if search:
            like = f'%{search}%'
            cursor.execute("SELECT COUNT(*) FROM raw_5min_snapshots s LEFT JOIN company_master cm ON s.symbol = cm.symbol WHERE s.symbol LIKE ? OR cm.company_name LIKE ? OR s.title LIKE ? OR s.filing_category LIKE ?", (like, like, like, like))
        else:
            cursor.execute("SELECT COUNT(*) as total FROM raw_5min_snapshots")
        total = cursor.fetchone()[0]
        
        if search:
            like = f'%{search}%'
            cursor.execute(f"""
                SELECT s.id, s.symbol, s.data_source, s.source_file, s.fetch_timestamp, s.created_at,
                       s.pub_date, cm.company_name,
                       s.insider_buys, s.insider_sells, s.corporate_action,
                       s.title, s.link, s.description,
                       s.filing_category, s.filing_score
                FROM raw_5min_snapshots s
                LEFT JOIN company_master cm ON s.symbol = cm.symbol
                WHERE s.symbol LIKE ? OR cm.company_name LIKE ? OR s.title LIKE ? OR s.filing_category LIKE ?
                ORDER BY s.created_at DESC
                OFFSET {offset} ROWS FETCH NEXT {per_page} ROWS ONLY
            """, (like, like, like, like))
        else:
            cursor.execute(f"""
                SELECT s.id, s.symbol, s.data_source, s.source_file, s.fetch_timestamp, s.created_at,
                       s.pub_date, cm.company_name,
                       s.insider_buys, s.insider_sells, s.corporate_action,
                       s.title, s.link, s.description,
                       s.filing_category, s.filing_score
                FROM raw_5min_snapshots s
                LEFT JOIN company_master cm ON s.symbol = cm.symbol
                ORDER BY s.created_at DESC
                OFFSET {offset} ROWS FETCH NEXT {per_page} ROWS ONLY
            """)
        
        entries = []
        for row in _rows_to_dicts(cursor):
            entries.append({
                'id': row['id'],
                'symbol': row['symbol'] or 'N/A',
                'company': row['company_name'] or '',
                'source': row['data_source'] or 'RSS',
                'source_file': row['source_file'] or '',
                'corporate_action': row['corporate_action'] or '',
                'insider_buys': row['insider_buys'] or 0,
                'insider_sells': row['insider_sells'] or 0,
                'fetch_time': _fmt_ist(row['fetch_timestamp']),
                'pub_date': _fmt_ist(row['pub_date']),
                'created_at': _fmt_ist(row['created_at']),
                'title': row['title'] or '',
                'link': row['link'] or '',
                'description': row['description'] or '',
                'filing_category': row['filing_category'] or '',
                'filing_score': row['filing_score'] or 0,
            })
        
        conn.close()
        return {
            'data': entries,
            'total': total,
            'page': page,
            'per_page': per_page,
            'total_pages': (total + per_page - 1) // per_page
        }
    except Exception as e:
        logger.error(f"get_rss_entries error: {e}", exc_info=True)
        return {'data': [], 'total': 0, 'page': 1, 'per_page': per_page, 'total_pages': 0}

def get_companies(page: int = 1, per_page: int = 50, search: str = '') -> Dict:
    """Get paginated tracked companies"""
    try:
        page = max(1, int(page))
        per_page = min(max(1, int(per_page)), 500)
        offset = (page - 1) * per_page
        search = (search or '').strip()
        
        conn = get_db_connection()
        cursor = conn.cursor()
        
        if search:
            like = f'%{search}%'
            cursor.execute("SELECT COUNT(*) FROM company_master WHERE symbol LIKE ? OR company_name LIKE ? OR sector LIKE ? OR exchange LIKE ?", (like, like, like, like))
        else:
            cursor.execute("SELECT COUNT(*) as total FROM company_master")
        total = cursor.fetchone()[0]
        
        if search:
            like = f'%{search}%'
            cursor.execute("""
                SELECT cm.symbol, cm.company_name, cm.sector, cm.exchange, cm.isin, cm.bse_code, cm.created_at,
                       (SELECT COUNT(*) FROM raw_5min_snapshots s WHERE s.symbol = cm.symbol) as entry_count
                FROM company_master cm
                WHERE cm.symbol LIKE ? OR cm.company_name LIKE ? OR cm.sector LIKE ? OR cm.exchange LIKE ?
                ORDER BY entry_count DESC
                OFFSET ? ROWS FETCH NEXT ? ROWS ONLY
            """, (like, like, like, like, offset, per_page))
        else:
            cursor.execute("""
                SELECT cm.symbol, cm.company_name, cm.sector, cm.exchange, cm.isin, cm.bse_code, cm.created_at,
                       (SELECT COUNT(*) FROM raw_5min_snapshots s WHERE s.symbol = cm.symbol) as entry_count
                FROM company_master cm
                ORDER BY entry_count DESC
                OFFSET ? ROWS FETCH NEXT ? ROWS ONLY
            """, (offset, per_page))
        
        companies = []
        for row in _rows_to_dicts(cursor):
            companies.append({
                'symbol': row['symbol'],
                'name': row['company_name'] or '',
                'sector': row['sector'] or '',
                'exchange': row['exchange'] or '',
                'isin': row['isin'] or '',
                'bse_code': row['bse_code'] or '',
                'entry_count': row['entry_count'],
                'created_at': _fmt_ist(row['created_at'])
            })
        
        conn.close()
        return {
            'data': companies,
            'total': total,
            'page': page,
            'per_page': per_page,
            'total_pages': (total + per_page - 1) // per_page
        }
    except Exception as e:
        return {'data': [], 'total': 0, 'page': 1, 'per_page': per_page, 'total_pages': 0}

def get_file_stats(page: int = 1, per_page: int = 50, search: str = '') -> Dict:
    """Get paginated file processing stats"""
    try:
        page = max(1, int(page))
        per_page = min(max(1, int(per_page)), 500)
        offset = (page - 1) * per_page
        search = (search or '').strip()
        
        conn = get_db_connection()
        cursor = conn.cursor()
        
        if search:
            like = f'%{search}%'
            cursor.execute("SELECT COUNT(*) FROM file_manifest WHERE file_path LIKE ? OR processing_status LIKE ?", (like, like))
        else:
            cursor.execute("SELECT COUNT(*) as total FROM file_manifest")
        total = cursor.fetchone()[0]
        
        if search:
            like = f'%{search}%'
            cursor.execute("""
                SELECT file_path, processing_status, last_sync_time, last_processed_time, created_at
                FROM file_manifest
                WHERE file_path LIKE ? OR processing_status LIKE ?
                ORDER BY COALESCE(last_sync_time, created_at) DESC
                OFFSET ? ROWS FETCH NEXT ? ROWS ONLY
            """, (like, like, offset, per_page))
        else:
            cursor.execute("""
                SELECT file_path, processing_status, last_sync_time, last_processed_time, created_at
                FROM file_manifest
                ORDER BY COALESCE(last_sync_time, created_at) DESC
                OFFSET ? ROWS FETCH NEXT ? ROWS ONLY
            """, (offset, per_page))
        
        files = []
        for row in _rows_to_dicts(cursor):
            path = row['file_path'] or ''
            files.append({
                'file': path.split('/')[-1] if '/' in path else path.split('\\')[-1] if '\\' in path else path,
                'status': row['processing_status'] or '',
                'last_modified': _fmt_ist(row['last_sync_time'] or row['last_processed_time']),
                'created_at': _fmt_ist(row['created_at'])
            })
        
        conn.close()
        return {
            'data': files,
            'total': total,
            'page': page,
            'per_page': per_page,
            'total_pages': (total + per_page - 1) // per_page
        }
    except Exception as e:
        return {'data': [], 'total': 0, 'page': 1, 'per_page': per_page, 'total_pages': 0}

def get_alerts_history() -> List[str]:
    """Get recent alerts from file"""
    try:
        if ALERTS_FILE.exists():
            with open(ALERTS_FILE, 'r') as f:
                content = f.read()
                alerts = content.split('='*60)
                alerts = [a.strip() for a in alerts if a.strip()]
                return alerts[-10:]
        return []
    except Exception as e:
        return []

# ============================================================================
# ROUTES
# ============================================================================

@app.route('/')
def dashboard():
    """Main dashboard page"""
    stats = get_system_stats()
    return render_template('dashboard.html', stats=stats)

@app.route('/api/signals')
def api_signals():
    """API endpoint for signals / RSS entries"""
    signals = get_latest_signals(limit=100)
    return jsonify({
        'signals': signals,
        'count': len(signals)
    })

@app.route('/api/stats')
def api_stats():
    """API endpoint for system stats"""
    return jsonify(get_system_stats())

@app.route('/api/top-stocks')
def api_top_stocks():
    """API endpoint for paginated top stocks"""
    page = int(request.args.get('page', 1))
    per_page = int(request.args.get('per_page', 50))
    search = request.args.get('search', '')
    days = request.args.get('days', None, type=int)
    return jsonify(get_top_stocks(page=page, per_page=per_page, search=search, days=days))

@app.route('/api/entries')
def api_entries():
    """API endpoint for paginated RSS entries"""
    page = int(request.args.get('page', 1))
    per_page = int(request.args.get('per_page', 50))
    search = request.args.get('search', '')
    return jsonify(get_rss_entries(page=page, per_page=per_page, search=search))

@app.route('/api/entries/<symbol>')
def api_entries_by_symbol(symbol):
    """API endpoint for RSS entries filtered by symbol"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT TOP 100 s.id, s.symbol, s.title, s.link, s.description,
                   s.data_source, s.source_file, s.fetch_timestamp, s.created_at,
                   s.pub_date, s.corporate_action, s.filing_category, s.filing_score
            FROM raw_5min_snapshots s
            WHERE s.symbol = ?
            ORDER BY COALESCE(s.pub_date, s.created_at) DESC
        """, (symbol,))
        entries = []
        for row in _rows_to_dicts(cursor):
            entries.append({
                'id': row['id'],
                'symbol': row['symbol'],
                'title': row['title'] or '',
                'link': row['link'] or '',
                'description': row['description'] or '',
                'source': row['data_source'] or 'RSS',
                'source_file': row['source_file'] or '',
                'corporate_action': row['corporate_action'] or '',
                'pub_date': _fmt_ist(row['pub_date']),
                'fetch_time': _fmt_ist(row['fetch_timestamp']),
                'created_at': _fmt_ist(row['created_at']),
                'filing_category': row['filing_category'] or '',
                'filing_score': row['filing_score'] or 0,
            })
        conn.close()
        return jsonify(entries)
    except Exception as e:
        return jsonify([])

@app.route('/api/companies')
def api_companies():
    """API endpoint for paginated tracked companies"""
    page = int(request.args.get('page', 1))
    per_page = int(request.args.get('per_page', 50))
    search = request.args.get('search', '')
    return jsonify(get_companies(page=page, per_page=per_page, search=search))

@app.route('/api/files')
def api_files():
    """API endpoint for paginated file processing stats"""
    page = int(request.args.get('page', 1))
    per_page = int(request.args.get('per_page', 50))
    search = request.args.get('search', '')
    return jsonify(get_file_stats(page=page, per_page=per_page, search=search))

@app.route('/api/alerts')
def api_alerts():
    """API endpoint for recent alerts"""
    alerts = get_alerts_history()
    return jsonify({'alerts': alerts})

@app.route('/api/notifications', methods=['GET'])
def api_notifications_get():
    """Get notification history from DB"""
    try:
        limit = min(int(request.args.get('limit', 100)), 500)
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT TOP (?) id, title, message, notif_type, created_at
            FROM notification_history
            ORDER BY created_at DESC
        """, (limit,))
        notifications = []
        for row in _rows_to_dicts(cursor):
            notifications.append({
                'id': row['id'],
                'title': row['title'],
                'message': row['message'],
                'type': row['notif_type'],
                'time': _fmt_ist(row['created_at']),
                'timestamp': row['created_at'].isoformat() if row['created_at'] else ''
            })
        conn.close()
        return jsonify({'notifications': notifications, 'total': len(notifications)})
    except Exception as e:
        logger.error(f"Error fetching notifications: {e}")
        return jsonify({'notifications': [], 'total': 0})

@app.route('/api/notifications', methods=['POST'])
def api_notifications_post():
    """Save a notification to DB (skips if identical title+message exists within last hour)"""
    try:
        data = request.get_json()
        if not data or not data.get('title') or not data.get('message'):
            return jsonify({'error': 'title and message required'}), 400
        title = str(data['title'])[:255]
        message = str(data['message'])[:1000]
        notif_type = str(data.get('type', 'info'))[:50]
        conn = get_db_connection()
        cursor = conn.cursor()
        # Deduplicate: skip if same title+message exists within last 6 hours
        cursor.execute("""
            SELECT COUNT(*) FROM notification_history
            WHERE title = ? AND message = ? AND created_at >= DATEADD(hour, -6, SYSDATETIME())
        """, (title, message))
        if cursor.fetchone()[0] > 0:
            conn.close()
            return jsonify({'status': 'duplicate_skipped'})
        cursor.execute("""
            INSERT INTO notification_history (title, message, notif_type)
            VALUES (?, ?, ?)
        """, (title, message, notif_type))
        conn.commit()
        conn.close()
        return jsonify({'status': 'ok'})
    except Exception as e:
        logger.error(f"Error saving notification: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/notifications', methods=['DELETE'])
def api_notifications_delete():
    """Clear all notifications"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM notification_history")
        conn.commit()
        conn.close()
        return jsonify({'status': 'ok'})
    except Exception as e:
        logger.error(f"Error clearing notifications: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/timeline/<symbol>')
def api_timeline(symbol):
    """Full correlated timeline for a stock across all archive tiers."""
    conn = get_db_connection()
    cursor = conn.cursor()
    result = {'symbol': symbol}

    # Daily trend (last 90 days)
    cursor.execute("""
        SELECT date, avg_revenue, avg_profit, avg_eps,
               insider_buy_count, insider_sell_count,
               fii_holdings, fii_change_daily,
               filing_count, max_filing_score, top_filing_category
        FROM archive_daily WHERE symbol = ?
        ORDER BY date DESC
    """, (symbol,))
    result['daily'] = _rows_to_dicts(cursor)

    # Weekly trend (last 6 months)
    cursor.execute("""
        SELECT week_start, week_end,
               revenue_avg, revenue_trend, profit_avg, profit_trend,
               insider_buys_week, insider_sells_week, insider_momentum,
               fii_change_percent, fii_trend,
               filing_count_week, max_filing_score_week
        FROM archive_weekly WHERE symbol = ?
        ORDER BY week_end DESC
    """, (symbol,))
    result['weekly'] = _rows_to_dicts(cursor)

    # Quarterly history
    cursor.execute("""
        SELECT fiscal_year, quarter, quarter_start, quarter_end,
               revenue, revenue_growth_qoq, revenue_growth_yoy,
               profit, profit_growth_qoq, profit_growth_yoy,
               insider_sentiment, fii_entry_exit,
               filing_count_qtr, max_filing_score_qtr
        FROM archive_quarterly WHERE symbol = ?
        ORDER BY fiscal_year DESC, quarter DESC
    """, (symbol,))
    result['quarterly'] = _rows_to_dicts(cursor)

    # Annual history
    cursor.execute("""
        SELECT fiscal_year, revenue, revenue_cagr_3yr,
               profit, profit_cagr_3yr, eps,
               sector, industry, market_cap_crores
        FROM archive_annual WHERE symbol = ?
        ORDER BY fiscal_year DESC
    """, (symbol,))
    result['annual'] = _rows_to_dicts(cursor)

    conn.close()
    return jsonify(result)


@app.route('/api/archive-stats')
def api_archive_stats():
    """Summary stats for all archive tables."""
    conn = get_db_connection()
    cursor = conn.cursor()

    tables = {
        'raw_5min_snapshots': 'fetch_timestamp',
        'archive_daily': 'date',
        'archive_weekly': 'week_end',
        'archive_quarterly': 'archived_date',
        'archive_annual': 'archived_date',
    }
    stats = {}
    for table, date_col in tables.items():
        cursor.execute(f"SELECT COUNT(*) FROM [{table}]")
        count = cursor.fetchone()[0]
        cursor.execute(f"SELECT MIN([{date_col}]), MAX([{date_col}]) FROM [{table}]")
        row = cursor.fetchone()
        stats[table] = {
            'count': count,
            'earliest': _fmt_ist(row[0]) if row[0] else None,
            'latest': _fmt_ist(row[1]) if row[1] else None,
        }

    conn.close()
    return jsonify(stats)


@app.route('/api/signal-scores')
def api_signal_scores():
    """Compute composite signal scores for all tracked symbols with pagination.
    Results are cached for SIGNAL_SCORES_CACHE_TTL seconds to avoid re-scoring
    760+ symbols on every refresh. Cache is bypassed when search is active."""
    try:
        page = int(request.args.get('page', 1))
        per_page = int(request.args.get('per_page', 50))
        page = max(1, page)
        per_page = min(max(1, per_page), 500)
        offset = (page - 1) * per_page
        filter_param = (request.args.get('filter', '') or '').strip()
        active_filters = [f.strip() for f in filter_param.split(',') if f.strip()] if filter_param else []
        search = (request.args.get('search', '') or '').strip().lower()

        # ── Cache check ───────────────────────────────────────────────────────
        # Always cache the full scored results (pre-search/filter).
        # Search and flag filters are applied in-memory on the cached list —
        # this avoids re-running the 760-symbol scorer loop on every keystroke.
        now_ts = time.time()
        cached_results = _signal_scores_cache.get('data')
        if cached_results is not None and (now_ts - _signal_scores_cache['ts']) < SIGNAL_SCORES_CACHE_TTL:
            results = cached_results
        else:
            conn = get_db_connection()
            cursor = conn.cursor()
            # Get all symbols that have recent data
            cursor.execute(f"""
                SELECT DISTINCT s.symbol, cm.company_name
                FROM raw_5min_snapshots s
                LEFT JOIN company_master cm ON s.symbol = cm.symbol
                WHERE ISNULL(s.pub_date, s.fetch_timestamp) >= DATEADD(DAY, -{_SNAP_DAYS}, GETDATE())
            """)
            symbols = [(row[0], row[1] or '') for row in cursor.fetchall()]

            # Filing freshness gate: only score symbols with a qualifying filing
            # (filing_score > 0) within the last 2 days — same gate used in Signals tab.
            cursor.execute("""
                SELECT DISTINCT symbol
                FROM raw_5min_snapshots
                WHERE ISNULL(pub_date, fetch_timestamp) >= DATEADD(DAY, -2, GETDATE())
                  AND filing_score > 0
            """)
            fresh_filing_symbols = {row[0] for row in cursor.fetchall()}
            symbols = [(sym, name) for sym, name in symbols if sym in fresh_filing_symbols]

            if not symbols:
                conn.close()
                return jsonify({'data': [], 'total': 0, 'page': page, 'per_page': per_page, 'total_pages': 0})

            # Batch-load 7-day historical average scores for delta calculation
            sym_list = [s[0] for s in symbols]
            hist_avg = {}
            if sym_list:
                placeholders = ','.join(['?'] * len(sym_list))
                try:
                    cursor.execute(f"""
                        SELECT symbol, AVG(CAST(signal_score AS FLOAT))
                        FROM signal_history
                        WHERE signal_time >= DATEADD(DAY, -7, GETDATE())
                          AND symbol IN ({placeholders})
                        GROUP BY symbol
                    """, sym_list)
                    for row in cursor.fetchall():
                        hist_avg[row[0]] = row[1]
                except Exception:
                    pass  # signal_history may be empty

            # Batch convergence_count: single query for ALL symbols instead of per-symbol connections
            convergence_by_symbol: Dict = {}
            try:
                cursor.execute("""
                    SELECT symbol, COUNT(DISTINCT filing_category)
                    FROM raw_5min_snapshots
                    WHERE ISNULL(pub_date, fetch_timestamp) >= DATEADD(DAY, -7, GETDATE())
                      AND filing_score >= 60
                    GROUP BY symbol
                """)
                for row in cursor.fetchall():
                    convergence_by_symbol[row[0]] = row[1] or 0
            except Exception:
                pass

            # Batch-load recent snapshots (14-day pub_date window) for ALL symbols in ONE query.
            # Uses pub_date (actual event date) not fetch_timestamp (system artifact) —
            # consistent with SnapshotModel.get_recent.
            raw_by_symbol: Dict = {}
            cursor.execute("""
                SELECT symbol, fetch_timestamp, revenue_crores, profit_crores, eps,
                       operating_margin, net_margin, debt_to_equity, roe,
                       fii_holding_percent, dii_holding_percent, promoter_holding_percent,
                       insider_buys, insider_sells, insider_buy_quantity, insider_sell_quantity,
                       insider_buy_value, insider_sell_value, insider_sentiment,
                       dividend_announced, dividend_ex_date, corporate_action,
                       governance_score, brsr_score, related_party_transactions,
                       regulatory_violations, filing_category, filing_score,
                       pub_date, title, description, link
                FROM raw_5min_snapshots
                WHERE ISNULL(pub_date, fetch_timestamp) >= DATEADD(DAY, -14, GETDATE())
                ORDER BY symbol, pub_date DESC, fetch_timestamp DESC
            """)
            for r in _rows_to_dicts(cursor):
                raw_by_symbol.setdefault(r['symbol'], []).append(r)

            # Batch-load archive_daily for ALL symbols in ONE query
            daily_by_symbol: Dict = {}
            cursor.execute("""
                SELECT * FROM archive_daily
                WHERE date >= DATEADD(DAY, -90, GETDATE())
                ORDER BY symbol, date DESC
            """)
            for r in _rows_to_dicts(cursor):
                daily_by_symbol.setdefault(r['symbol'], []).append(r)

            # Batch-load financial_results (up to 5 most-recent standalone quarters per symbol)
            # ONE query instead of 2×N per-symbol queries during scoring.
            fin_by_symbol: Dict = {}
            try:
                cursor.execute("""
                    SELECT * FROM (
                        SELECT *, ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY period_end DESC) AS _rn
                        FROM financial_results
                        WHERE is_standalone = 1
                    ) t WHERE _rn <= 5
                """)
                for r in _rows_to_dicts(cursor):
                    r.pop('_rn', None)
                    fin_by_symbol.setdefault(r['symbol'], []).append(r)
            except Exception:
                pass  # financial_results may be empty

            # Batch-load EOD prices (last 30 days) for ALL symbols in ONE query
            eod_by_symbol: Dict = {}
            try:
                cursor.execute("""
                    SELECT * FROM (
                        SELECT *, ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY trade_date DESC) AS _rn
                        FROM eod_prices
                        WHERE trade_date >= DATEADD(DAY, -30, GETDATE())
                    ) t WHERE _rn <= 30
                """)
                for r in _rows_to_dicts(cursor):
                    r.pop('_rn', None)
                    eod_by_symbol.setdefault(r['symbol'], []).append(r)
            except Exception:
                pass  # eod_prices may not yet have data

            conn.close()

            db = DatabaseConnection()
            db.connect()
            scorer = SignalScorer(db)
            # Patch scorer model methods to use pre-loaded in-memory data —
            # eliminates 760+ individual DB queries per page load.
            scorer.snapshot_model.get_recent = lambda sym, hours=24: raw_by_symbol.get(sym, [])
            scorer.archive_model.get_daily_history = lambda sym, days=90: daily_by_symbol.get(sym, [])
            scorer.archive_model.get_weekly_history = lambda sym, weeks=26: []
            # Patch financial_results model to use pre-loaded data (prevents double DB access)
            scorer.fin_results_model.get_latest = lambda sym, standalone_only=True: next(iter(fin_by_symbol.get(sym, [])), None)
            scorer.fin_results_model.get_last_n = lambda sym, n=5, standalone_only=True: list(fin_by_symbol.get(sym, []))[:n]
            # Patch EOD model to use pre-loaded data
            scorer.eod_model.get_recent = lambda sym, days=60: eod_by_symbol.get(sym, [])
            classifier = SignalClassifier()

            results = []
            for symbol, name in symbols:
                try:
                    score, breakdown = scorer.calculate_total_score(symbol)
                    signal_type, signal_desc = classifier.classify_signal(
                        score, SIGNAL_THRESHOLDS,
                        breakdown
                    )
                    historical = breakdown.get("historical", {})
                    reasons = scorer.generate_reasons(symbol, breakdown)

                    # --- Score delta vs 7-day avg ---
                    avg7 = hist_avg.get(symbol)
                    score_delta = round(breakdown.get("total", 0) - avg7, 1) if avg7 is not None else None

                    # --- Convergence from pre-loaded batch (no extra DB connection) ---
                    convergence_count = convergence_by_symbol.get(symbol, 0)

                    snap_count = breakdown.get("snapshot_count", 0)
                    unusual_activity = snap_count >= 5

                    # --- Flags for filter chips ---
                    ins_text = (reasons.get("insider") or "").lower()
                    gov_text = (reasons.get("governance") or "").lower()
                    fil_text = (reasons.get("filing") or "").lower()
                    fii_text = (reasons.get("fii") or "").lower()
                    flags = {
                        "has_insider_buy":    "insider buy" in ins_text and "no insider" not in ins_text,
                        "has_insider_sell":   "insider sell" in ins_text,
                        "has_dividend":       "dividend" in gov_text,
                        "has_buyback":        "buyback" in fil_text,
                        "has_order_win":      "order win" in fil_text or "order" in fil_text,
                        "has_acquisition":    "acquisition" in fil_text or "m&a" in fil_text,
                        "has_catalyst":       convergence_by_symbol.get(symbol, 0) > 0,
                        "has_split_bonus":    "split" in fil_text or "bonus" in fil_text,
                        "has_pledge_release": "pledge" in fil_text and "release" in fil_text,
                        "has_pledge":         "pledge" in fil_text and "release" not in fil_text,
                        "fii_increasing":     "increased" in fii_text,
                        "fii_decreasing":     "decreased" in fii_text,
                        "unusual_activity":   unusual_activity,
                    }

                    results.append({
                        "symbol": symbol,
                        "name": name,
                        "total_score": breakdown.get("total", 0),
                        "signal_type": signal_type,
                        "signal_desc": signal_desc,
                        "insider": breakdown.get("insider", 0),
                        "financial": breakdown.get("financial", 0),
                        "fii": breakdown.get("fii", 0),
                        "shareholding": breakdown.get("shareholding", 0),
                        "governance": breakdown.get("governance", 0),
                        "filing": breakdown.get("filing", 0),
                        "price_momentum": breakdown.get("price_momentum", 0),
                        "historical_adj": historical.get("net_adjustment", 0),
                        "archive_days": historical.get("archive_days_available", 0),
                        "snapshot_count": snap_count,
                        "score_delta": score_delta,
                        "convergence_count": convergence_count,
                        "unusual_activity": unusual_activity,
                        "flags": flags,
                        "boosters": breakdown.get("boosters", []),
                        "errors": breakdown.get("errors", []),
                        "weights": dict(SCORING_WEIGHTS),
                        "reasons": reasons,
                    })
                except Exception as e:
                    results.append({
                        "symbol": symbol,
                        "name": name,
                        "total_score": 0,
                        "signal_type": "ERROR",
                        "signal_desc": "Scoring failed",
                        "insider": 0, "financial": 0, "fii": 0,
                        "shareholding": 0, "governance": 0, "filing": 0, "price_momentum": 0,
                        "historical_adj": 0, "archive_days": 0,
                        "snapshot_count": 0,
                        "score_delta": None, "convergence_count": 0,
                        "unusual_activity": False, "flags": {},
                        "errors": [{"component": "all", "severity": "error", "reason": str(e)}],
                        "weights": dict(SCORING_WEIGHTS),
                        "reasons": {},
                    })
            db.close()

            results.sort(key=lambda x: -x["total_score"])
            # Store in cache — always, so searches also benefit from it
            _signal_scores_cache['data'] = results
            _signal_scores_cache['ts'] = time.time()

        # Apply search filter (runs on cached or freshly computed results)

        if search:
            results = [r for r in results
                       if search in r['symbol'].lower()
                       or search in (r.get('name') or '').lower()]

        if active_filters:
            def _matches(r):
                flags = r.get("flags", {})
                for f in active_filters:
                    if not flags.get(f):
                        return False
                return True
            results = [r for r in results if _matches(r)]

        # Watchlist pinning: pin symbols in ?watchlist= (comma-sep) to top
        watchlist_param = (request.args.get('watchlist', '') or '').strip()
        if watchlist_param:
            wl_syms = {s.strip().upper() for s in watchlist_param.split(',') if s.strip()}
            pinned = [r for r in results if r['symbol'].upper() in wl_syms]
            rest   = [r for r in results if r['symbol'].upper() not in wl_syms]
            results = pinned + rest

        total = len(results)
        paginated_results = results[offset:offset+per_page]
        total_pages = (total + per_page - 1) // per_page if per_page > 0 else 0

        return jsonify({
            'data': paginated_results,
            'total': total,
            'page': page,
            'per_page': per_page,
            'total_pages': total_pages
        })
    except Exception as e:
        return jsonify({"error": str(e), 'data': [], 'total': 0, 'page': 1, 'per_page': 50, 'total_pages': 0}), 500


@app.route('/api/action-feed')
def api_action_feed():
    """Unified action feed from all archive tiers.
    Params: symbol, categories (comma-sep), days (7/30/90/180/365), page, per_page, search.
    Tier routing: 0-7d → raw_5min_snapshots, 7-90d → archive_daily, 90-180d → archive_weekly,
    180-365d → archive_quarterly."""
    try:
        symbol = (request.args.get('symbol', '') or '').strip().upper()
        categories_param = (request.args.get('categories', '') or '').strip()
        days = int(request.args.get('days', 30))
        days = min(max(days, 1), 365)
        page = max(1, int(request.args.get('page', 1)))
        per_page = min(max(1, int(request.args.get('per_page', 50))), 200)
        search = (request.args.get('search', '') or '').strip().lower()
        active_cats = [c.strip() for c in categories_param.split(',') if c.strip()] if categories_param else []

        conn = get_db_connection()
        cursor = conn.cursor()
        rows = []

        # ── Tier 1: raw_5min_snapshots (last 7 days) ──────────────────────────
        # NOTE: Apply category + search filters in SQL so TOP limit doesn't cut
        # out minority categories (e.g. "Insider Trading" = 13 rows vs "Promoter
        # Pledge" = 3261 rows — a Python-side TOP 500 would drop Insider Trading).
        t1_days = min(days, 7)
        t1_filters = [
            f"COALESCE(s.pub_date, s.fetch_timestamp) >= DATEADD(DAY, -{t1_days}, GETDATE())",
            "s.filing_category IS NOT NULL",
            "s.filing_score > 0",
        ]
        t1_args = []

        if symbol:
            t1_filters.append("s.symbol = ?")
            t1_args.append(symbol)

        # Push category filter into SQL using base-prefix LIKE matching
        if active_cats:
            cat_clauses = []
            for cat in active_cats:
                # Use everything before " - " as the LIKE prefix so both
                # directions work: "Insider Trading - Buy" → LIKE 'Insider Trading%'
                # matches DB "Insider Trading"; "Dividend" → LIKE 'Dividend%'
                # matches DB "Dividend - Interim (₹2.0/sh)"
                base = cat.split(' - ')[0].strip()
                cat_clauses.append("s.filing_category LIKE ?")
                t1_args.append(f"{base}%")
            t1_filters.append("(" + " OR ".join(cat_clauses) + ")")

        # Push symbol/company search into SQL to avoid TOP cut-off
        if search:
            t1_filters.append(
                "(s.symbol LIKE ? OR COALESCE(cm.company_name,'') LIKE ?)"
            )
            t1_args.extend([f"%{search}%", f"%{search}%"])

        t1_where = " AND ".join(t1_filters)
        # Use a high TOP only when no category filter (broad browsing); when
        # a category is selected, omit TOP so all matching rows are returned.
        t1_top = "" if active_cats else "TOP 2000"
        cursor.execute(f"""
            SELECT {t1_top}
                s.symbol, cm.company_name,
                COALESCE(s.pub_date, s.fetch_timestamp) AS action_date,
                s.filing_category, s.filing_score,
                s.title, s.link, s.description,
                s.corporate_action, s.dividend_announced, s.dividend_ex_date,
                s.insider_buys, s.insider_sells,
                s.insider_buy_value, s.insider_sell_value,
                s.insider_buy_quantity, s.insider_sell_quantity,
                s.insider_sentiment,
                s.fii_holding_percent, s.dii_holding_percent, s.promoter_holding_percent,
                'raw' AS source_tier
            FROM raw_5min_snapshots s
            LEFT JOIN company_master cm ON s.symbol = cm.symbol
            WHERE {t1_where}
            ORDER BY action_date DESC
        """, t1_args)
        for r in _rows_to_dicts(cursor):
            cat = r.get('filing_category') or ''
            cat_lower = cat.lower()
            score = r.get('filing_score') or 0
            # Build smart detail and value_label based on category
            if 'insider' in cat_lower:
                buys = r.get('insider_buys') or 0
                sells = r.get('insider_sells') or 0
                buy_val = float(r.get('insider_buy_value') or 0)
                sell_val = float(r.get('insider_sell_value') or 0)
                buy_qty = int(r.get('insider_buy_quantity') or 0)
                sell_qty = int(r.get('insider_sell_quantity') or 0)
                sentiment = r.get('insider_sentiment') or ''
                base_row = {
                    'date': _fmt_ist(r['action_date']),
                    'symbol': r['symbol'],
                    'company_name': r['company_name'] or r['symbol'],
                    'source_tier': 'raw',
                    'link': r.get('link') or '',
                    'corporate_action': r.get('corporate_action') or '',
                    'dividend': r.get('dividend_announced') if r.get('dividend_announced') and float(r.get('dividend_announced') or 0) != -1.0 else '',
                    'dividend_ex_date': _fmt_ist(r.get('dividend_ex_date')) if r.get('dividend_ex_date') else '',
                    'value': score,
                }
                if buys > 0:
                    vstr = _fmt_money_val(buy_val)
                    qty_str = f"{buy_qty:,} sh" if buy_qty > 0 else ''
                    inner = ', '.join(filter(None, [qty_str, vstr]))
                    detail = f"{buys} buy{'s' if buys > 1 else ''}" + (f" ({inner})" if inner else '')
                    if sentiment:
                        detail += f' [{sentiment}]'
                    rows.append({**base_row, 'action_type': 'Insider Trading - Buy',
                                 'detail': detail, 'value': buy_val or score,
                                 'value_label': _fmt_money_val(buy_val) or f"Score {score}"})
                if sells > 0:
                    vstr = _fmt_money_val(sell_val)
                    qty_str = f"{sell_qty:,} sh" if sell_qty > 0 else ''
                    inner = ', '.join(filter(None, [qty_str, vstr]))
                    detail = f"{sells} sell{'s' if sells > 1 else ''}" + (f" ({inner})" if inner else '')
                    rows.append({**base_row, 'action_type': 'Insider Trading - Sell',
                                 'detail': detail, 'value': sell_val or score,
                                 'value_label': _fmt_money_val(sell_val) or f"Score {score}"})
                if buys == 0 and sells == 0:
                    detail = r.get('title') or r.get('description') or ''
                    rows.append({**base_row, 'action_type': cat,
                                 'detail': detail, 'value_label': f"Score {score}"})
                continue
            elif 'dividend' in cat_lower:
                div_amt = r.get('dividend_announced')
                ex_date = r.get('dividend_ex_date')
                ex_str = _fmt_ist(ex_date) if ex_date else ''
                # dividend_announced=-1 is a boolean flag ("dividend mentioned, amount unknown")
                real_amt = div_amt if div_amt is not None and float(div_amt) != -1.0 else None
                if real_amt is not None:
                    amt_f = float(real_amt)
                    detail = f"\u20b9{amt_f:.2f}/share declared"
                    if ex_str:
                        detail += f" | Ex-date: {ex_str}"
                    value_label = f"\u20b9{amt_f:.2f}/sh"
                else:
                    detail = r.get('title') or r.get('description') or ''
                    if ex_str:
                        detail += f" | Ex-date: {ex_str}"
                    value_label = f"Score {score}"
            else:
                detail = r.get('title') or r.get('description') or ''
                value_label = f"Score {score}"
            rows.append({
                'date': _fmt_ist(r['action_date']),
                'symbol': r['symbol'],
                'company_name': r['company_name'] or r['symbol'],
                'action_type': cat,
                'detail': detail,
                'value': score,
                'value_label': value_label,
                'source_tier': 'raw',
                'link': r.get('link') or '',
                'corporate_action': r.get('corporate_action') or '',
                'dividend': r.get('dividend_announced') if r.get('dividend_announced') and float(r.get('dividend_announced') or 0) != -1.0 else '',
                'dividend_ex_date': _fmt_ist(r.get('dividend_ex_date')) if r.get('dividend_ex_date') else '',
            })

        # ── Tier 2: archive_daily (8-90 days) ─────────────────────────────────
        if days > 7:
            t2_days = min(days, 90)
            sym_args2 = [symbol] if symbol else []
            cursor.execute(f"""
                SELECT TOP 500
                    d.symbol, cm.company_name, d.date,
                    d.insider_buy_count, d.insider_sell_count,
                    d.insider_buy_value_total, d.insider_sell_value_total,
                    d.filing_count, d.max_filing_score, d.top_filing_category,
                    d.dividend_ex_date, d.corporate_action,
                    d.fii_holdings, d.fii_change_daily
                FROM archive_daily d
                LEFT JOIN company_master cm ON d.symbol = cm.symbol
                WHERE d.date >= DATEADD(DAY, -{t2_days}, GETDATE())
                  AND d.date < DATEADD(DAY, -7, GETDATE())
                  {'AND d.symbol = ?' if symbol else ''}
                ORDER BY d.date DESC
            """, sym_args2)
            for r in _rows_to_dicts(cursor):
                sym = r['symbol']
                cname = r['company_name'] or sym
                date_str = _fmt_ist(r['date'])
                if (r.get('insider_buy_count') or 0) > 0:
                    rows.append({'date': date_str, 'symbol': sym, 'company_name': cname,
                        'action_type': 'Insider Trading - Buy',
                        'detail': f"{r['insider_buy_count']} buys, ₹{(r['insider_buy_value_total'] or 0):.2f} Cr",
                        'value': r.get('insider_buy_value_total') or 0,
                        'value_label': f"₹{(r['insider_buy_value_total'] or 0):.2f} Cr",
                        'source_tier': 'daily', 'link': '', 'corporate_action': '', 'dividend': '', 'dividend_ex_date': ''})
                if (r.get('insider_sell_count') or 0) > 0:
                    rows.append({'date': date_str, 'symbol': sym, 'company_name': cname,
                        'action_type': 'Insider Trading - Sell',
                        'detail': f"{r['insider_sell_count']} sells, ₹{(r['insider_sell_value_total'] or 0):.2f} Cr",
                        'value': r.get('insider_sell_value_total') or 0,
                        'value_label': f"₹{(r['insider_sell_value_total'] or 0):.2f} Cr",
                        'source_tier': 'daily', 'link': '', 'corporate_action': '', 'dividend': '', 'dividend_ex_date': ''})
                if r.get('top_filing_category') and (r.get('max_filing_score') or 0) > 0:
                    rows.append({'date': date_str, 'symbol': sym, 'company_name': cname,
                        'action_type': r['top_filing_category'],
                        'detail': f"Best score {r['max_filing_score']}, {r.get('filing_count',0)} filings",
                        'value': r.get('max_filing_score') or 0,
                        'value_label': f"Score {r['max_filing_score']}",
                        'source_tier': 'daily', 'link': '', 'corporate_action': r.get('corporate_action') or '',
                        'dividend': '', 'dividend_ex_date': _fmt_ist(r.get('dividend_ex_date')) if r.get('dividend_ex_date') else ''})

        # ── Tier 3: archive_weekly (91-180 days) ──────────────────────────────
        if days > 90:
            t3_days = min(days, 180)
            sym_args3 = [symbol] if symbol else []
            cursor.execute(f"""
                SELECT TOP 200
                    w.symbol, cm.company_name, w.week_end,
                    w.insider_buys_week, w.insider_sells_week, w.insider_momentum,
                    w.fii_change_percent, w.fii_trend,
                    w.filing_count_week, w.max_filing_score_week
                FROM archive_weekly w
                LEFT JOIN company_master cm ON w.symbol = cm.symbol
                WHERE w.week_end >= DATEADD(DAY, -{t3_days}, GETDATE())
                  AND w.week_end < DATEADD(DAY, -90, GETDATE())
                  {'AND w.symbol = ?' if symbol else ''}
                ORDER BY w.week_end DESC
            """, sym_args3)
            for r in _rows_to_dicts(cursor):
                sym = r['symbol']
                cname = r['company_name'] or sym
                date_str = _fmt_ist(r['week_end'])
                momentum = r.get('insider_momentum') or ''
                if (r.get('insider_buys_week') or 0) > 0 or (r.get('insider_sells_week') or 0) > 0:
                    rows.append({'date': date_str, 'symbol': sym, 'company_name': cname,
                        'action_type': 'Insider Activity (Weekly)',
                        'detail': f"Buys: {r.get('insider_buys_week',0)}, Sells: {r.get('insider_sells_week',0)} | {momentum}",
                        'value': 0, 'value_label': momentum or 'weekly',
                        'source_tier': 'weekly', 'link': '', 'corporate_action': '', 'dividend': '', 'dividend_ex_date': ''})
                fii_chg = r.get('fii_change_percent') or 0
                if abs(fii_chg) >= 0.5:
                    dir_lbl = f"▲{fii_chg:.2f}%" if fii_chg > 0 else f"▼{abs(fii_chg):.2f}%"
                    rows.append({'date': date_str, 'symbol': sym, 'company_name': cname,
                        'action_type': 'FII Change (Weekly)',
                        'detail': f"FII {dir_lbl} | {r.get('fii_trend','')}",
                        'value': fii_chg, 'value_label': dir_lbl,
                        'source_tier': 'weekly', 'link': '', 'corporate_action': '', 'dividend': '', 'dividend_ex_date': ''})

        # ── Tier 4: archive_quarterly (181-365 days) ──────────────────────────
        if days > 180:
            sym_args4 = [symbol] if symbol else []
            cursor.execute(f"""
                SELECT TOP 100
                    q.symbol, cm.company_name, q.quarter_end,
                    q.fiscal_year, q.quarter,
                    q.revenue, q.revenue_growth_qoq, q.revenue_growth_yoy,
                    q.profit, q.profit_growth_qoq, q.profit_growth_yoy,
                    q.insider_sentiment, q.fii_entry_exit
                FROM archive_quarterly q
                LEFT JOIN company_master cm ON q.symbol = cm.symbol
                WHERE q.quarter_end >= DATEADD(DAY, -365, GETDATE())
                  AND q.quarter_end < DATEADD(DAY, -180, GETDATE())
                  {'AND q.symbol = ?' if symbol else ''}
                ORDER BY q.quarter_end DESC
            """, sym_args4)
            for r in _rows_to_dicts(cursor):
                sym = r['symbol']
                cname = r['company_name'] or sym
                date_str = _fmt_ist(r['quarter_end'])
                qtr_label = f"Q{r.get('quarter','')} {r.get('fiscal_year','')}"
                rev = r.get('revenue') or 0
                pft = r.get('profit') or 0
                rows.append({'date': date_str, 'symbol': sym, 'company_name': cname,
                    'action_type': 'Financial Results (Quarterly)',
                    'detail': f"{qtr_label}: Rev ₹{rev:.0f}Cr, Profit ₹{pft:.0f}Cr | {r.get('insider_sentiment','')}",
                    'value': pft, 'value_label': f"₹{pft:.0f}Cr profit",
                    'source_tier': 'quarterly', 'link': '', 'corporate_action': '', 'dividend': '', 'dividend_ex_date': ''})

        # ── FII Holdings — deduplicated per-symbol latest data ───────────────
        # Emit rows only when a FII filter chip is selected.  These come from
        # Annual Report snapshots that carry FII/DII/Promoter holding %.
        if active_cats and any(c.lower().startswith('fii') for c in active_cats):
            fii_q_args = []
            fii_q_filters = [
                f"s.fetch_timestamp >= DATEADD(DAY, -{days}, GETDATE())",
                "s.fii_holding_percent > 0",
            ]
            if symbol:
                fii_q_filters.append("s.symbol = ?")
                fii_q_args.append(symbol)
            if search:
                fii_q_filters.append("(s.symbol LIKE ? OR COALESCE(cm.company_name,'') LIKE ?)")
                fii_q_args.extend([f"%{search}%", f"%{search}%"])
            fii_q_where = " AND ".join(fii_q_filters)
            cursor.execute(f"""
                SELECT TOP 500
                    s.symbol, cm.company_name,
                    COALESCE(s.pub_date, s.fetch_timestamp) AS action_date,
                    s.fii_holding_percent, s.dii_holding_percent, s.promoter_holding_percent
                FROM raw_5min_snapshots s
                LEFT JOIN company_master cm ON s.symbol = cm.symbol
                WHERE {fii_q_where}
                ORDER BY s.fii_holding_percent DESC
            """, fii_q_args)
            seen_fii: set = set()
            for r in _rows_to_dicts(cursor):
                sym = r['symbol']
                if sym in seen_fii:
                    continue
                seen_fii.add(sym)
                fii = float(r.get('fii_holding_percent') or 0)
                dii = r.get('dii_holding_percent')
                prom = r.get('promoter_holding_percent')
                parts = [f"FII: {fii:.2f}%"]
                if dii is not None:
                    parts.append(f"DII: {float(dii):.2f}%")
                if prom is not None:
                    parts.append(f"Promoter: {float(prom):.2f}%")
                rows.append({
                    'date': _fmt_ist(r['action_date']),
                    'symbol': sym,
                    'company_name': r['company_name'] or sym,
                    'action_type': 'FII Holdings',
                    'detail': ' | '.join(parts),
                    'value': fii,
                    'value_label': f"FII {fii:.2f}%",
                    'source_tier': 'raw',
                    'link': '', 'corporate_action': '', 'dividend': '', 'dividend_ex_date': '',
                })

        conn.close()

        # Apply category filter — forward-only prefix match so:
        #   chip "Dividend" matches "Dividend - Interim (₹2.0/sh)" (specific DB value)
        #   chip "Buyback" matches "Buyback - Active" (specific DB value)
        #   chip "Insider Trading - Buy" only matches exact "Insider Trading - Buy"
        #     (NOT the generic raw "Insider Trading" rows, which have no Buy/Sell info)
        if active_cats:
            def _cat_match(action_type, filters):
                at = action_type.lower()
                for f in filters:
                    fl = f.lower()
                    if at == fl or at.startswith(fl):
                        return True
                return False
            rows = [r for r in rows if _cat_match(r['action_type'], active_cats)]

        # Apply search
        if search:
            rows = [r for r in rows if search in r['symbol'].lower()
                    or search in r['company_name'].lower()
                    or search in r['action_type'].lower()
                    or search in r['detail'].lower()]

        # Sort newest first
        rows.sort(key=lambda x: x['date'], reverse=True)

        total = len(rows)
        paginated = rows[(page - 1) * per_page: page * per_page]
        total_pages = (total + per_page - 1) // per_page if per_page > 0 else 0

        return jsonify({'data': paginated, 'total': total, 'page': page,
                        'per_page': per_page, 'total_pages': total_pages})
    except Exception as e:
        logger.error(f"action-feed error: {e}")
        return jsonify({'error': str(e), 'data': [], 'total': 0, 'page': 1,
                        'per_page': 50, 'total_pages': 0}), 500


@app.route('/api/dividend-calendar')
def api_dividend_calendar():
    """Upcoming and recent ex-dividend dates (next 90 days + past 30 days)."""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        events = []

        # From raw snapshots (most current)
        cursor.execute("""
            SELECT DISTINCT s.symbol, cm.company_name,
                   s.dividend_announced, s.dividend_ex_date,
                   s.title, s.link
            FROM raw_5min_snapshots s
            LEFT JOIN company_master cm ON s.symbol = cm.symbol
            WHERE s.dividend_ex_date IS NOT NULL
              AND s.dividend_ex_date >= DATEADD(DAY, -30, GETDATE())
              AND s.dividend_ex_date <= DATEADD(DAY, 90, GETDATE())
            ORDER BY s.dividend_ex_date
        """)
        seen = set()
        for r in _rows_to_dicts(cursor):
            key = (r['symbol'], str(r.get('dividend_ex_date', '')))
            if key in seen:
                continue
            seen.add(key)
            ex_date = r.get('dividend_ex_date')
            days_to = (ex_date.date() - datetime.now(IST_TZ).date()).days if ex_date else None
            events.append({
                'symbol': r['symbol'],
                'company_name': r['company_name'] or r['symbol'],
                'amount': r.get('dividend_announced') if r.get('dividend_announced') and float(r.get('dividend_announced') or 0) != -1.0 else '',
                'ex_date': _fmt_ist(ex_date),
                'ex_date_raw': ex_date.isoformat() if ex_date else '',
                'days_to': days_to,
                'title': r.get('title') or '',
                'link': r.get('link') or '',
            })

        # From archive_daily (historical)
        cursor.execute("""
            SELECT DISTINCT d.symbol, cm.company_name, d.dividend_ex_date
            FROM archive_daily d
            LEFT JOIN company_master cm ON d.symbol = cm.symbol
            WHERE d.dividend_ex_date IS NOT NULL
              AND d.dividend_ex_date >= DATEADD(DAY, -30, GETDATE())
              AND d.dividend_ex_date <= DATEADD(DAY, 90, GETDATE())
            ORDER BY d.dividend_ex_date
        """)
        for r in _rows_to_dicts(cursor):
            key = (r['symbol'], str(r.get('dividend_ex_date', '')))
            if key in seen:
                continue
            seen.add(key)
            ex_date = r.get('dividend_ex_date')
            days_to = (ex_date.date() - datetime.now(IST_TZ).date()).days if ex_date else None
            events.append({
                'symbol': r['symbol'],
                'company_name': r['company_name'] or r['symbol'],
                'amount': '',
                'ex_date': _fmt_ist(ex_date),
                'ex_date_raw': ex_date.isoformat() if ex_date else '',
                'days_to': days_to,
                'title': '', 'link': '',
            })

        conn.close()
        events.sort(key=lambda x: x.get('ex_date_raw') or '')
        return jsonify({'events': events, 'total': len(events)})
    except Exception as e:
        logger.error(f"dividend-calendar error: {e}")
        return jsonify({'events': [], 'total': 0, 'error': str(e)})


@app.route('/api/sector-summary')
def api_sector_summary():
    """Sector-level aggregation from company_master + recent snapshots."""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(f"""
            SELECT cm.sector,
                   COUNT(DISTINCT cm.symbol) AS company_count,
                   COUNT(DISTINCT s.symbol) AS active_count,
                   AVG(CAST(s.filing_score AS FLOAT)) AS avg_filing_score,
                   SUM(CASE WHEN s.filing_category LIKE '%Insider Trading - Buy%' THEN 1 ELSE 0 END) AS insider_buys,
                   SUM(CASE WHEN s.filing_category LIKE '%Dividend%' THEN 1 ELSE 0 END) AS dividends,
                   SUM(CASE WHEN s.filing_category LIKE '%Buyback%' THEN 1 ELSE 0 END) AS buybacks
            FROM company_master cm
            LEFT JOIN raw_5min_snapshots s
                   ON s.symbol = cm.symbol
                  AND ISNULL(s.pub_date, s.fetch_timestamp) >= DATEADD(DAY, -{_SNAP_DAYS}, GETDATE())
            WHERE cm.sector IS NOT NULL AND cm.sector != ''
            GROUP BY cm.sector
            ORDER BY active_count DESC, avg_filing_score DESC
        """)
        sectors = []
        for r in _rows_to_dicts(cursor):
            sectors.append({
                'sector': r['sector'],
                'company_count': r['company_count'] or 0,
                'active_count': r['active_count'] or 0,
                'avg_filing_score': round(r['avg_filing_score'] or 0, 1),
                'insider_buys': r['insider_buys'] or 0,
                'dividends': r['dividends'] or 0,
                'buybacks': r['buybacks'] or 0,
            })
        conn.close()
        return jsonify({'sectors': sectors, 'total': len(sectors)})
    except Exception as e:
        logger.error(f"sector-summary error: {e}")
        return jsonify({'sectors': [], 'total': 0, 'error': str(e)})


@app.route('/api/health')
def api_health():
    """Health check endpoint"""
    db_ok = False
    try:
        conn = get_db_connection()
        conn.cursor().execute("SELECT 1")
        conn.close()
        db_ok = True
    except Exception:
        pass
    return jsonify({
        'status': 'healthy' if db_ok else 'degraded',
        'timestamp': _fmt_ist(datetime.now(IST_TZ)),
        'database': db_ok
    })

# ============================================================================
# ACTIVE SIGNALS API  (reads from pre-computed signal_history table)
# ============================================================================

@app.route('/api/active-signals')
def api_active_signals():
    """Return today's BUY/STRONG_BUY signals and EXIT candidates from signal_history."""
    try:
        import json as _json
        conn = get_db_connection()
        cursor = conn.cursor()

        # All of today's latest scores per symbol (uses same DB as rest of dashboard)
        cursor.execute("""
            SELECT sh.symbol, sh.signal_score, sh.signal_type, sh.triggers,
                   sh.signal_time, sh.prediction, sh.timeline
            FROM signal_history sh
            INNER JOIN (
                SELECT symbol, MAX(signal_time) AS latest_time
                FROM signal_history
                WHERE signal_time >= DATEADD(DAY, -1, SYSDATETIME())
                  AND signal_score IS NOT NULL
                GROUP BY symbol
            ) latest ON sh.symbol = latest.symbol
                     AND sh.signal_time = latest.latest_time
            ORDER BY sh.signal_score DESC
        """)
        buy_rows = _rows_to_dicts(cursor)

        # Determine which symbols were already in BUY/STRONG_BUY in the 24h–6day window
        # (if a symbol was BUY before the last 24 hours, it is NOT a new entrant)
        cursor.execute("""
            SELECT DISTINCT symbol
            FROM signal_history
            WHERE signal_time < DATEADD(HOUR, -24, SYSDATETIME())
              AND signal_time >= DATEADD(DAY, -6, SYSDATETIME())
              AND signal_type IN ('BUY', 'STRONG_BUY')
        """)
        prev_buy_symbols = {row[0] for row in cursor.fetchall()}

        # Filing freshness gate: only BUY/STRONG_BUY symbols with a qualifying
        # filing in raw_5min_snapshots within the last 2 days are shown
        cursor.execute("""
            SELECT DISTINCT symbol
            FROM raw_5min_snapshots
            WHERE ISNULL(pub_date, fetch_timestamp) >= DATEADD(DAY, -2, SYSDATETIME())
              AND filing_score > 0
        """)
        fresh_filing_symbols = {row[0] for row in cursor.fetchall()}

        signals = []
        for r in buy_rows:
            if r.get('signal_type') in ('BUY', 'STRONG_BUY') and r['symbol'] not in fresh_filing_symbols:
                continue
            try:
                bd = _json.loads(r.get('triggers') or '{}')
            except Exception:
                bd = {}
            signals.append({
                'symbol':         r['symbol'],
                'score':          float(r.get('signal_score') or 0),
                'signal_type':    r.get('signal_type') or 'NEUTRAL',
                'prediction':     r.get('prediction') or '',
                'timeline':       r.get('timeline') or '',
                'signal_time':    _fmt_ist(r.get('signal_time')),
                'insider':        round(float(bd.get('insider') or 0), 1),
                'financial':      round(float(bd.get('financial') or 0), 1),
                'fii':            round(float(bd.get('fii') or 0), 1),
                'shareholding':   round(float(bd.get('shareholding') or 0), 1),
                'governance':     round(float(bd.get('governance') or 0), 1),
                'filing':         round(float(bd.get('filing') or 0), 1),
                'price_momentum': round(float(bd.get('price_momentum') or 0), 1),
                'snapshot_count': int(bd.get('snapshot_count') or 0),
                'boosters':       bd.get('boosters', []),
                'is_new_entrant': r.get('signal_type') in ('BUY', 'STRONG_BUY') and r['symbol'] not in prev_buy_symbols,
            })

        # EXIT candidates: score dropped >= 15 pts from 30-day peak
        cursor.execute("""
            WITH ranked AS (
                SELECT symbol, signal_score, signal_type, signal_time,
                       ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY signal_time DESC) AS rn,
                       MAX(signal_score) OVER (
                           PARTITION BY symbol
                           ORDER BY signal_time
                           ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
                       ) AS peak_score
                FROM signal_history
                WHERE signal_time >= DATEADD(DAY, -30, SYSDATETIME())
                  AND signal_score IS NOT NULL
            )
            SELECT symbol, signal_score AS current_score, peak_score,
                   peak_score - signal_score AS score_drop, signal_type, signal_time
            FROM ranked
            WHERE rn = 1
              AND peak_score >= 15
              AND (peak_score - signal_score) >= 8
            ORDER BY score_drop DESC
        """)
        exit_rows = _rows_to_dicts(cursor)
        conn.close()

        exits = [{
            'symbol':      r['symbol'],
            'score':       float(r.get('current_score') or 0),
            'peak_score':  float(r.get('peak_score') or 0),
            'drop':        round(float(r.get('score_drop') or 0), 1),
            'signal_time': _fmt_ist(r.get('signal_time')),
        } for r in exit_rows]

        # Sort: new entrants first (score desc), then rest (score desc)
        signals.sort(key=lambda s: (0 if s['is_new_entrant'] else 1, -s['score']))

        type_counts = {}
        for s in signals:
            type_counts[s['signal_type']] = type_counts.get(s['signal_type'], 0) + 1

        return jsonify({
            'signals':     signals,
            'exits':       exits,
            'type_counts': type_counts,
            'total':       len(signals),
        })
    except Exception as e:
        logger.error(f"api_active_signals error: {e}")
        return jsonify({'error': str(e), 'signals': [], 'exits': [], 'type_counts': {}, 'total': 0}), 500


# ============================================================================
# JOB STATUS  &  MANUAL TRIGGER  API
# ============================================================================

@app.route('/api/job-status')
def api_job_status():
    """Return live status for all 9 scheduler jobs — entirely DB-driven."""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        # Single source of truth: job_last_execution
        cursor.execute("""
            SELECT job_id, last_status, result_message,
                   started_at, completed_at, duration_seconds, trigger_pending
            FROM job_last_execution
        """)
        exec_rows = {}
        for r in cursor.fetchall():
            exec_rows[r[0]] = {
                'last_status':      r[1],
                'result_message':   r[2],
                'started_at':       r[3],
                'completed_at':     r[4],
                'duration_seconds': r[5],
                'trigger_pending':  r[6],
            }
        conn.close()

        now_ist = datetime.now(IST_TZ).replace(tzinfo=None)
        jobs = []
        for job_id, meta in _JOB_META.items():
            ex = exec_rows.get(job_id, {})
            db_status   = ex.get('last_status') or ''
            pending     = bool(ex.get('trigger_pending'))
            completed_at = ex.get('completed_at')
            started_at   = ex.get('started_at')
            duration_sec = ex.get('duration_seconds')
            result_msg   = ex.get('result_message') or ''

            # Derive display status from DB
            if pending:
                status = 'QUEUED'
            elif db_status == 'RUNNING':
                status = 'RUNNING'
            elif not completed_at:
                status = 'NEVER'
            else:
                # Normalise timezone
                lrd = completed_at
                if isinstance(lrd, datetime) and lrd.tzinfo is not None:
                    lrd = lrd.astimezone(IST_TZ).replace(tzinfo=None)
                age_min = (now_ist - lrd).total_seconds() / 60
                if age_min <= meta['healthy_min']:
                    status = 'HEALTHY'
                elif age_min <= meta['warning_min']:
                    status = 'WARNING'
                else:
                    status = 'ERROR'

            # Warning/error reason — fully DB-driven
            warning_reason = ''
            if status in ('WARNING', 'ERROR') and completed_at:
                lrd = completed_at
                if isinstance(lrd, datetime) and lrd.tzinfo is not None:
                    lrd = lrd.astimezone(IST_TZ).replace(tzinfo=None)
                age_min = (now_ist - lrd).total_seconds() / 60
                if age_min < 60:
                    age_str = f"{int(age_min)}m ago"
                elif age_min < 1440:
                    age_str = f"{age_min/60:.1f}h ago"
                else:
                    age_str = f"{age_min/1440:.1f}d ago"
                warning_reason = f"Last completed {age_str} (expected every {meta['healthy_min']}m)"
                if db_status == 'ERROR' and result_msg:
                    warning_reason += f" — {result_msg[:80]}"

            # Duration display
            if duration_sec is not None:
                if duration_sec < 60:
                    dur_str = f"{duration_sec:.1f}s"
                else:
                    dur_str = f"{duration_sec/60:.1f}m"
            else:
                dur_str = ''

            # Next expected run
            next_run = None
            if completed_at and status not in ('RUNNING', 'QUEUED', 'NEVER'):
                lrd = completed_at
                if isinstance(lrd, datetime) and lrd.tzinfo is not None:
                    lrd = lrd.astimezone(IST_TZ).replace(tzinfo=None)
                delta_map = {
                    'sync_cycle': 5, 'signal_scoring': 15, 'hourly_healthcheck': 60,
                    'daily_pipeline': 1440, 'weekly_pipeline': 10080, 'weekly_cleanup': 10080,
                    'sector_refresh': 1440, 'quarterly_pipeline': None, 'annual_pipeline': None,
                    'eod_download': 1440, 'eod_archival': 1440,
                }
                delta_min = delta_map.get(job_id)
                if delta_min:
                    next_run = _fmt_ist(lrd + timedelta(minutes=delta_min))

            jobs.append({
                'job_id':             job_id,
                'name':               meta['name'],
                'icon':               meta['icon'],
                'schedule':           meta['schedule'],
                'description':        meta['description'],
                'status':             status,
                'warning_reason':     warning_reason,
                'last_run':           _fmt_ist(completed_at),
                'next_run':           next_run or '—',
                'metric':             result_msg,
                'last_exec_status':   db_status,
                'last_exec_result':   result_msg,
                'last_exec_started':  _fmt_ist(started_at),
                'last_exec_ended':    _fmt_ist(completed_at),
                'last_exec_duration': dur_str,
            })
        return jsonify({'jobs': jobs, 'generated_at': _fmt_ist(now_ist)})
    except Exception as e:
        logger.error(f"api_job_status error: {e}")
        return jsonify({'error': str(e), 'jobs': []}), 500


@app.route('/api/trigger/<job_id>', methods=['POST'])
def api_trigger_job(job_id):
    """Queue a manual trigger for a job. 409 if already pending/running."""
    valid_jobs = set(_JOB_META.keys())
    if job_id not in valid_jobs:
        return jsonify({'error': f'Unknown job: {job_id}'}), 400
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT trigger_pending, last_status FROM job_last_execution WHERE job_id = ?",
            (job_id,)
        )
        row = cursor.fetchone()
        if row and (row[0] == 1 or row[1] == 'RUNNING'):
            conn.close()
            return jsonify({'error': 'Job already queued or running'}), 409
        # Upsert trigger_pending=1 (creates row if job has never run)
        cursor.execute("""
            MERGE job_last_execution AS t
            USING (VALUES (?)) AS s (job_id)
            ON t.job_id = s.job_id
            WHEN MATCHED THEN UPDATE SET trigger_pending = 1
            WHEN NOT MATCHED THEN INSERT (job_id, trigger_pending) VALUES (s.job_id, 1);
        """, (job_id,))
        conn.commit()
        conn.close()
        logger.info(f"Manual trigger queued: {job_id}")
        return jsonify({'status': 'queued', 'job_id': job_id})
    except Exception as e:
        logger.error(f"api_trigger_job error: {e}")
        return jsonify({'error': str(e)}), 500


# ============================================================================
# COMPANY DETAIL  API
# ============================================================================

@app.route('/api/company-detail/<symbol>')
def api_company_detail(symbol):
    """Rich company detail for the deep-dive modal: profile, signals, financials, holdings, insider, dividends, governance."""
    import json as _json
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        result = {'symbol': symbol}

        # --- Profile ---
        cursor.execute("""
            SELECT company_name, sector, industry, market_cap_crores,
                   isin, bse_code, nse_code, exchange, face_value
            FROM company_master WHERE symbol = ?
        """, (symbol,))
        row = cursor.fetchone()
        if row:
            result['profile'] = {
                'company_name': row[0] or symbol,
                'sector': row[1] or '',
                'industry': row[2] or '',
                'market_cap_crores': float(row[3]) if row[3] else None,
                'isin': row[4] or '',
                'bse_code': row[5],
                'nse_code': row[6] or '',
                'exchange': row[7] or '',
                'face_value': float(row[8]) if row[8] else None,
            }
        else:
            result['profile'] = {'company_name': symbol}

        # --- Latest signal ---
        cursor.execute("""
            SELECT TOP 1 signal_time, signal_score, signal_type, triggers,
                         prediction, timeline
            FROM signal_history WHERE symbol = ? ORDER BY signal_time DESC
        """, (symbol,))
        row = cursor.fetchone()
        if row:
            try:
                bd = _json.loads(row[3] or '{}')
            except Exception:
                bd = {}
            result['latest_signal'] = {
                'signal_time': _fmt_ist(row[0]),
                'score': float(row[1]) if row[1] else 0,
                'signal_type': row[2] or '',
                'prediction': row[4] or '',
                'timeline': row[5] or '',
                'insider':    round(float(bd.get('insider') or 0), 1),
                'financial':  round(float(bd.get('financial') or 0), 1),
                'fii':        round(float(bd.get('fii') or 0), 1),
                'shareholding': round(float(bd.get('shareholding') or 0), 1),
                'governance': round(float(bd.get('governance') or 0), 1),
                'filing':     round(float(bd.get('filing') or 0), 1),
                'price_momentum': round(float(bd.get('price_momentum') or 0), 1),
                'boosters':   bd.get('boosters', []),
                'triggers_detail': bd,
            }
        else:
            result['latest_signal'] = None

        # --- Signal trend (last 30 signals for score chart) ---
        cursor.execute("""
            SELECT TOP 30 signal_time, signal_score, signal_type
            FROM signal_history WHERE symbol = ? ORDER BY signal_time DESC
        """, (symbol,))
        result['signal_trend'] = [
            {'signal_time': _fmt_ist(r[0]), 'score': float(r[1]) if r[1] else 0, 'signal_type': r[2] or ''}
            for r in cursor.fetchall()
        ]

        # --- Financials (last 8 standalone quarters from financial_results) ---
        cursor.execute("""
            SELECT TOP 24 period_end, quarter, reporting_type, fiscal_year,
                         revenue_operations, net_profit, eps_basic,
                         operating_margin, net_margin, ebitda, ebitda_margin,
                         total_assets, total_equity, total_borrowings,
                         operating_cashflow, free_cash_flow, roe, debt_to_equity, current_ratio
            FROM financial_results WHERE symbol = ? AND is_standalone = 1
            ORDER BY period_end DESC
        """, (symbol,))
        fin_rows = []
        for r in cursor.fetchall():
            fin_rows.append({
                'period_end': str(r[0]) if r[0] else '',
                'quarter': r[1] or '',
                'reporting_type': r[2] or '',
                'fiscal_year': r[3],
                'revenue': float(r[4]) if r[4] is not None else None,
                'net_profit': float(r[5]) if r[5] is not None else None,
                'eps': float(r[6]) if r[6] is not None else None,
                'operating_margin': float(r[7]) if r[7] is not None else None,
                'net_margin': float(r[8]) if r[8] is not None else None,
                'ebitda': float(r[9]) if r[9] is not None else None,
                'ebitda_margin': float(r[10]) if r[10] is not None else None,
                'total_assets': float(r[11]) if r[11] is not None else None,
                'total_equity': float(r[12]) if r[12] is not None else None,
                'total_borrowings': float(r[13]) if r[13] is not None else None,
                'operating_cashflow': float(r[14]) if r[14] is not None else None,
                'free_cash_flow': float(r[15]) if r[15] is not None else None,
                'roe': float(r[16]) if r[16] is not None else None,
                'debt_to_equity': float(r[17]) if r[17] is not None else None,
                'current_ratio': float(r[18]) if r[18] is not None else None,
            })
        result['financials'] = fin_rows

        # --- Quarterly archive ---
        try:
            cursor.execute("""
                SELECT TOP 8 fiscal_year, quarter, quarter_start, quarter_end,
                             revenue, revenue_growth_qoq, revenue_growth_yoy,
                             profit, profit_growth_qoq, profit_growth_yoy,
                             insider_sentiment, fii_entry_exit
                FROM archive_quarterly WHERE symbol = ?
                ORDER BY fiscal_year DESC, quarter DESC
            """, (symbol,))
            result['quarterly'] = _rows_to_dicts(cursor)
        except Exception:
            result['quarterly'] = []

        # --- Annual archive ---
        try:
            cursor.execute("""
                SELECT fiscal_year, revenue, revenue_cagr_3yr,
                       profit, profit_cagr_3yr, eps,
                       sector, industry, market_cap_crores, dividend_per_share
                FROM archive_annual WHERE symbol = ?
                ORDER BY fiscal_year DESC
            """, (symbol,))
            result['annual'] = _rows_to_dicts(cursor)
        except Exception:
            result['annual'] = []

        # --- Holdings snapshot: pick LATEST non-null value for each field
        # independently so that a newer FII-only row doesn't blank out an
        # older promoter or DII value stored in a previous row.
        cursor.execute("""
            SELECT
                (SELECT TOP 1 fii_holding_percent
                 FROM raw_5min_snapshots
                 WHERE symbol = ? AND fii_holding_percent IS NOT NULL
                 ORDER BY fetch_timestamp DESC)                          AS fii,
                (SELECT TOP 1 dii_holding_percent
                 FROM raw_5min_snapshots
                 WHERE symbol = ? AND dii_holding_percent IS NOT NULL
                 ORDER BY fetch_timestamp DESC)                          AS dii,
                (SELECT TOP 1 promoter_holding_percent
                 FROM raw_5min_snapshots
                 WHERE symbol = ? AND promoter_holding_percent IS NOT NULL
                 ORDER BY fetch_timestamp DESC)                          AS promoter,
                (SELECT TOP 1 fetch_timestamp
                 FROM raw_5min_snapshots
                 WHERE symbol = ?
                   AND (fii_holding_percent IS NOT NULL
                        OR dii_holding_percent IS NOT NULL
                        OR promoter_holding_percent IS NOT NULL)
                 ORDER BY fetch_timestamp DESC)                          AS as_of
        """, (symbol, symbol, symbol, symbol))
        row = cursor.fetchone()
        if row and any(v is not None for v in row[:3]):
            result['holdings_snapshot'] = {
                'fii':      float(row[0]) if row[0] is not None else None,
                'dii':      float(row[1]) if row[1] is not None else None,
                'promoter': float(row[2]) if row[2] is not None else None,
                'as_of':    _fmt_ist(row[3]),
            }
        else:
            result['holdings_snapshot'] = None

        # --- Holdings history: permanent shareholding_history table (quarter-resolution)
        try:
            cursor.execute("""
                SELECT period_date, promoter_pct, fii_pct, dii_pct, public_pct
                FROM shareholding_history
                WHERE symbol = ?
                ORDER BY period_date ASC
            """, (symbol,))
            hist_rows = []
            for _r in cursor.fetchall():
                _promo  = float(_r[1]) if _r[1] is not None else None
                _fii    = float(_r[2]) if _r[2] is not None else None
                _dii    = float(_r[3]) if _r[3] is not None else None
                _pub    = float(_r[4]) if _r[4] is not None else None
                hist_rows.append({
                    'date':     str(_r[0])[:10] if _r[0] else None,
                    'promoter': _promo,
                    'fii':      _fii,
                    'dii':      _dii,
                    'public':   _pub,
                })
            result['holdings_history'] = hist_rows
        except Exception:
            result['holdings_history'] = []

        # --- Insider recent (last 20 rows with activity) ---
        cursor.execute("""
            SELECT TOP 20 fetch_timestamp, title,
                          insider_buys, insider_sells,
                          insider_buy_value, insider_sell_value,
                          insider_buy_quantity, insider_sell_quantity
            FROM raw_5min_snapshots
            WHERE symbol = ? AND (insider_buys > 0 OR insider_sells > 0)
            ORDER BY fetch_timestamp DESC
        """, (symbol,))
        insider_rows = []
        for r in cursor.fetchall():
            insider_rows.append({
                'date': _fmt_ist(r[0]),
                'title': r[1] or '',
                'buys': int(r[2] or 0),
                'sells': int(r[3] or 0),
                'buy_value': float(r[4]) if r[4] is not None else None,
                'sell_value': float(r[5]) if r[5] is not None else None,
                'buy_qty': float(r[6]) if r[6] is not None else None,
                'sell_qty': float(r[7]) if r[7] is not None else None,
            })
        result['insider_recent'] = insider_rows

        # --- Dividends (from snapshots) ---
        cursor.execute("""
            SELECT TOP 60 fetch_timestamp, title, dividend_announced, dividend_ex_date, corporate_action
            FROM raw_5min_snapshots
            WHERE symbol = ?
              AND (dividend_announced IS NOT NULL OR dividend_ex_date IS NOT NULL)
            ORDER BY fetch_timestamp DESC
        """, (symbol,))
        dividend_rows = [
            {
                'fetch_timestamp': r[0],
                'title': r[1] or '',
                'amount': float(r[2]) if r[2] is not None else None,
                'ex_date': r[3],
                'corporate_action': r[4] or '',
            }
            for r in cursor.fetchall()
        ]
        result['dividends'] = _build_dividend_events(dividend_rows)

        # Annual dividend per share from archive_annual
        try:
            cursor.execute("""
                SELECT fiscal_year, dividend_per_share FROM archive_annual
                WHERE symbol = ? AND dividend_per_share IS NOT NULL
                ORDER BY fiscal_year DESC
            """, (symbol,))
            result['dividends_annual'] = [
                {'fiscal_year': r[0], 'dps': float(r[1])} for r in cursor.fetchall()
            ]
        except Exception:
            result['dividends_annual'] = []

        # --- Governance (latest snapshot) ---
        cursor.execute("""
            SELECT TOP 1 governance_score, brsr_score, fetch_timestamp
            FROM raw_5min_snapshots
            WHERE symbol = ?
              AND (governance_score IS NOT NULL OR brsr_score IS NOT NULL)
            ORDER BY fetch_timestamp DESC
        """, (symbol,))
        row = cursor.fetchone()
        result['governance'] = {
            'governance_score': float(row[0]) if row[0] is not None else None,
            'brsr_score': float(row[1]) if row[1] is not None else None,
            'as_of': _fmt_ist(row[2]),
        } if row else None

        conn.close()
        return jsonify(result)

    except Exception as e:
        logger.error(f"api_company_detail error for {symbol}: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500

# ============================================================================

# ============================================================================
# PRICE HISTORY API
# ============================================================================

@app.route('/api/price-history/<symbol>')
def api_price_history(symbol):
    """Return up to 252 trading days of EOD price data for a symbol, oldest-first."""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT TOP 252
                trade_date, open_price, high_price, low_price, close_price,
                prev_close, pct_change, volume, turnover_crores,
                deliverable_qty, delivery_pct
            FROM eod_prices
            WHERE symbol = ?
            ORDER BY trade_date DESC
        """, (symbol,))
        rows = []
        for r in cursor.fetchall():
            rows.append({
                'date':             str(r[0])[:10] if r[0] else '',
                'open':             float(r[1]) if r[1] is not None else None,
                'high':             float(r[2]) if r[2] is not None else None,
                'low':              float(r[3]) if r[3] is not None else None,
                'close':            float(r[4]) if r[4] is not None else None,
                'prev_close':       float(r[5]) if r[5] is not None else None,
                'pct_change':       float(r[6]) if r[6] is not None else None,
                'volume':           int(r[7]) if r[7] is not None else None,
                'turnover_crores':  float(r[8]) if r[8] is not None else None,
                'deliverable_qty':  int(r[9]) if r[9] is not None else None,
                'delivery_pct':     float(r[10]) if r[10] is not None else None,
            })
        conn.close()
        rows.reverse()  # oldest first for chart display
        return jsonify({'symbol': symbol, 'rows': rows})
    except Exception as e:
        logger.error(f"api_price_history error for {symbol}: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500

# ============================================================================

# ============================================================================
# UPCOMING EVENTS API
# ============================================================================

@app.route('/api/upcoming-events')
def api_upcoming_events():
    """Return upcoming corporate events extracted from raw_5min_snapshots.
    Parses 'Meeting Date: DD-Mon-YYYY' from description and dividend_ex_date.
    Returns events grouped by date for next <days> calendar days."""
    import re as _re
    from datetime import date as _date, timedelta as _td
    from itertools import groupby as _groupby

    try:
        days = int(request.args.get('days', 30))
        days = min(max(days, 1), 60)
    except (ValueError, TypeError):
        days = 30

    # Event filing categories to include
    EVENT_CATEGORIES = [
        'Board Meeting', 'Board Meeting - Key Agenda',
        'Financial Results', 'Financial Results - Profit/Growth', 'Financial Results - Loss/Decline',
        'Dividend', 'Dividend - Final', 'Dividend - Interim',
        'Analyst/Investor Meet', 'Stock Split', 'Stock Split/Bonus', 'Buyback',
        'General Meeting',
    ]

    # Category → display group
    CATEGORY_GROUP = {
        'Board Meeting': 'Board Meeting',
        'Board Meeting - Key Agenda': 'Board Meeting',
        'Financial Results': 'Financial Results',
        'Financial Results - Profit/Growth': 'Financial Results',
        'Financial Results - Loss/Decline': 'Financial Results',
        'Dividend': 'Dividend',
        'Dividend - Final': 'Dividend',
        'Dividend - Interim': 'Dividend',
        'Analyst/Investor Meet': 'Investor Meet',
        'Stock Split': 'Corporate Action',
        'Stock Split/Bonus': 'Corporate Action',
        'Buyback': 'Corporate Action',
        'General Meeting': 'General Meeting',
    }

    CATEGORY_ICON = {
        'Board Meeting': '🏛',
        'Financial Results': '📊',
        'Dividend': '💰',
        'Investor Meet': '👥',
        'Corporate Action': '⚡',
        'General Meeting': '🏢',
    }

    DATE_PATTERN = _re.compile(
        r'[Mm]eeting\s*[Dd]ate\s*[:\-]?\s*(\d{1,2}[-/ ][A-Za-z]{3}[-/ ]\d{4})',
        _re.IGNORECASE
    )
    DATE_FORMATS = ['%d-%b-%Y', '%d/%b/%Y', '%d %b %Y']

    def _parse_date(s):
        for fmt in DATE_FORMATS:
            try:
                return datetime.strptime(s.strip(), fmt).date()
            except Exception:
                pass
        return None

    # "April 29, 2026" / "April 29th, 2026" — US/month-first format used in conference call notices
    US_DATE_PATTERN = _re.compile(
        r'\b((?:January|February|March|April|May|June|July|August|September|October|November|December)'
        r'\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})\b',
        _re.IGNORECASE
    )
    def _parse_us_date(s):
        norm = _re.sub(r'(\d+)(?:st|nd|rd|th)\b', r'\1', s.strip(), _re.IGNORECASE)
        norm = norm.replace(',', '').strip()
        try:
            return datetime.strptime(norm, '%B %d %Y').date()
        except Exception:
            return None

    TIME_PATTERNS = [
        # "Time: 10:30 AM" / "Time - 10:30 AM IST"
        _re.compile(r'[Tt]ime\s*[:\-]\s*(\d{1,2}:\d{2}(?::\d{2})?\s*(?:[AP]\.?M\.?)?(?:\s*(?:IST|\(IST\)))?)', _re.IGNORECASE),
        # "at 01:00 PM (IST)" — typical conference call phrasing
        _re.compile(r'\bat\s+(\d{1,2}:\d{2}(?::\d{2})?\s*(?:[AP]\.?M\.?)?(?:\s*(?:IST|\(IST\)))?)', _re.IGNORECASE),
        # plain "10:30 AM" with mandatory AM/PM
        _re.compile(r'\b(\d{1,2}:\d{2}(?::\d{2})?\s*(?:AM|PM|A\.M\.|P\.M\.))', _re.IGNORECASE),
    ]
    END_TIME_PATTERNS = [
        _re.compile(r'[Ee]nd\s*[Tt]ime\s*[:\-]\s*(\d{1,2}:\d{2}(?::\d{2})?\s*(?:[AP]\.?M\.?)?(?:\s*IST)?)', _re.IGNORECASE),
        _re.compile(r'\d{1,2}:\d{2}(?::\d{2})?\s*(?:[AP]\.?M\.?)?\s*(?:to|till|until|upto|\u2013|\u2014|-)\s*(\d{1,2}:\d{2}(?::\d{2})?\s*(?:[AP]\.?M\.?)?(?:\s*IST)?)', _re.IGNORECASE),
    ]

    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            """SELECT id, symbol, title, description, filing_category, pub_date,
                       dividend_ex_date, link, corporate_action,
                       event_date, event_time, event_end_time, source_file,
                       filing_content
                FROM upcoming_events
                WHERE (
                    -- Records with a stored event_date: fetch all upcoming ones
                    (event_date IS NOT NULL AND event_date >= DATEADD(day, -1, CAST(GETDATE() AS DATE)))
                    -- Records with a dividend ex-date: same
                    OR (dividend_ex_date IS NOT NULL AND dividend_ex_date >= DATEADD(day, -1, CAST(GETDATE() AS DATE)))
                    -- Records without stored dates: use 6-month pub_date window for regex fallback
                    OR (event_date IS NULL AND dividend_ex_date IS NULL AND pub_date >= DATEADD(month, -6, GETDATE()))
                )
                ORDER BY pub_date DESC"""
        )
        rows = _rows_to_dicts(cursor)
        conn.close()

        today = datetime.now(IST_TZ).date()
        end_date = today + _td(days=days)

        seen = set()   # (symbol, event_date_str, type_group) — dedup key
        events = []

        for row in rows:
            symbol = row.get('symbol') or ''
            description = row.get('description') or ''
            filing_category = row.get('filing_category') or ''
            company = row.get('title') or symbol
            link = row.get('link') or ''
            pub_date = row.get('pub_date')
            row_id = row.get('id')
            source_file = row.get('source_file') or ''
            filing_content = row.get('filing_content') or ''
            type_group = CATEGORY_GROUP.get(filing_category, filing_category)
            icon = CATEGORY_ICON.get(type_group, '📋')

            # --- Resolve event_date: stored value → "Meeting Date:" regex → US date format ---
            stored_event_date = row.get('event_date')
            stored_event_time = row.get('event_time') or ''
            stored_event_end_time = row.get('event_end_time') or ''
            if stored_event_date:
                event_date = stored_event_date.date() if isinstance(stored_event_date, datetime) else stored_event_date
            else:
                event_date = None
                for _search_text in (description, filing_content):
                    if not _search_text:
                        continue
                    m = DATE_PATTERN.search(_search_text)
                    if m:
                        event_date = _parse_date(m.group(1))
                        if event_date:
                            break
                    um = US_DATE_PATTERN.search(_search_text)
                    if um:
                        event_date = _parse_us_date(um.group(1))
                        if event_date:
                            break

            # --- Resolve event_time: stored → fallback regex on description then filing_content ---
            resolved_event_time = stored_event_time
            if not resolved_event_time:
                for _search_text in (description, filing_content):
                    if not _search_text:
                        continue
                    for _tp in TIME_PATTERNS:
                        _tm = _tp.search(_search_text)
                        if _tm:
                            resolved_event_time = _tm.group(1).strip()
                            break
                    if resolved_event_time:
                        break

            # --- Resolve event_end_time: stored → fallback regex on description then filing_content ---
            resolved_event_end_time = stored_event_end_time
            if not resolved_event_end_time:
                for _search_text in (description, filing_content):
                    if not _search_text:
                        continue
                    for _ep in END_TIME_PATTERNS:
                        _em = _ep.search(_search_text)
                        if _em:
                            _et = _em.group(1).strip()
                            if _et != resolved_event_time:
                                resolved_event_end_time = _et
                            break
                    if resolved_event_end_time:
                        break

            if event_date and today <= event_date <= end_date:
                key = (symbol, str(event_date), type_group)
                if key not in seen:
                    seen.add(key)
                    # Agenda = text before the first "|" separator
                    agenda_raw = description.split('|')[0].strip() if '|' in description else description[:120].strip()
                    agenda_raw = _re.sub(r'\s*[Mm]eeting\s*[Dd]ate.*$', '', agenda_raw).strip()
                    events.append({
                        'id': row_id,
                        'symbol': symbol,
                        'company': company,
                        'event_date': str(event_date),
                        'event_time': resolved_event_time,
                        'event_end_time': resolved_event_end_time,
                        'event_type': type_group,
                        'filing_category': filing_category,
                        'agenda': agenda_raw or type_group,
                        'icon': icon,
                        'link': link,
                        'source_file': source_file,
                        'announced_date': pub_date.strftime('%d-%b-%Y') if isinstance(pub_date, datetime) else str(pub_date or ''),
                        'is_today': event_date == today,
                        'days_away': (event_date - today).days,
                    })

            # --- Secondary: dividend ex-date field ---
            ex_date_raw = row.get('dividend_ex_date')
            if ex_date_raw:
                ex_dt = ex_date_raw.date() if isinstance(ex_date_raw, datetime) else ex_date_raw
                try:
                    if isinstance(ex_dt, type(today)) and today <= ex_dt <= end_date:
                        key = (symbol, str(ex_dt), 'Dividend Ex-Date')
                        if key not in seen:
                            seen.add(key)
                            div_info = (row.get('corporate_action') or '').strip() or 'Dividend ex-date'
                            events.append({
                                'id': row_id,
                                'symbol': symbol,
                                'company': company,
                                'event_date': str(ex_dt),
                                'event_time': '',
                                'event_end_time': '',
                                'event_type': 'Dividend Ex-Date',
                                'filing_category': filing_category,
                                'agenda': div_info,
                                'icon': '💰',
                                'link': link,
                                'source_file': source_file,
                                'announced_date': pub_date.strftime('%d-%b-%Y') if isinstance(pub_date, datetime) else str(pub_date or ''),
                                'is_today': ex_dt == today,
                                'days_away': (ex_dt - today).days,
                            })
                except Exception:
                    pass

        events.sort(key=lambda e: (e['event_date'], e['symbol']))

        # Group by date
        grouped = {}
        for ev in events:
            grouped.setdefault(ev['event_date'], []).append(ev)

        _DAY_NAMES = {0: 'Monday', 1: 'Tuesday', 2: 'Wednesday', 3: 'Thursday',
                      4: 'Friday', 5: 'Saturday', 6: 'Sunday'}
        result_groups = []
        for d_str in sorted(grouped):
            try:
                from datetime import date as _d2
                d = _d2.fromisoformat(d_str)
            except Exception:
                continue
            days_away = (d - today).days
            if days_away == 0:
                label = '🔴 Today — ' + d.strftime('%d %b %Y')
            elif days_away == 1:
                label = '🟠 Tomorrow — ' + d.strftime('%d %b %Y')
            else:
                label = f'🟡 {_DAY_NAMES.get(d.weekday(), "")} {d.strftime("%d %b %Y")}'
            result_groups.append({
                'date': d_str,
                'label': label,
                'days_away': days_away,
                'events': grouped[d_str],
            })

        return jsonify({
            'days': days,
            'total_events': len(events),
            'today': str(today),
            'groups': result_groups,
        })
    except Exception as e:
        logger.error(f"api_upcoming_events error: {e}", exc_info=True)
        return jsonify({'error': str(e), 'days': days, 'total_events': 0, 'groups': []}), 500


@app.route('/api/view-source-file')
def api_view_source_file():
    """Serve a raw archive XML file for a given snapshot id."""
    import glob as _glob
    from config import ARCHIVE_DIR
    from pathlib import Path as _Path

    try:
        snapshot_id = request.args.get('id', '').strip()
        if not snapshot_id or not snapshot_id.isdigit():
            return 'Invalid id', 400

        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT pub_date, source_file FROM raw_5min_snapshots WHERE id = ?",
            [int(snapshot_id)]
        )
        row = cursor.fetchone()
        conn.close()

        if not row:
            return 'Not found', 404

        pub_date_val, source_file_name = row[0], row[1]
        if not source_file_name:
            return 'No source file recorded for this snapshot', 404

        # Derive the date directory from pub_date
        if isinstance(pub_date_val, datetime):
            pub_d = pub_date_val.date()
        else:
            pub_d = pub_date_val

        archive_root = _Path(ARCHIVE_DIR).resolve()
        date_dir = archive_root / 'by_date' / str(pub_d.year) / f'{pub_d.month:02d}' / f'{pub_d.day:02d}'

        # Files in archive are timestamped: "Board_Meetings.xml" → "Board_Meetings_HHMMSS.xml"
        stem = _Path(source_file_name).stem
        ext  = _Path(source_file_name).suffix or '.xml'

        candidates = sorted(date_dir.glob(f'{stem}_*{ext}'))
        # Also check exact match (non-timestamped)
        exact = date_dir / source_file_name
        if exact.is_file():
            candidates = [exact] + candidates

        if not candidates:
            return f'Source file not found in archive for {pub_d}', 404

        file_path = candidates[0]
        # Security: must remain inside archive_root
        if not str(file_path.resolve()).startswith(str(archive_root)):
            return 'Forbidden', 403

        with open(file_path, 'r', encoding='utf-8', errors='replace') as fh:
            content = fh.read()
        return Response(
            content,
            mimetype='text/xml',
            headers={'Content-Disposition': f'inline; filename="{file_path.name}"'}
        )
    except Exception as e:
        logger.error(f"api_view_source_file error: {e}", exc_info=True)
        return str(e), 500


@app.errorhandler(404)
def not_found(error):
    """404 handler"""
    return {'error': 'Not found'}, 404

@app.errorhandler(500)
def server_error(error):
    """500 handler"""
    return {'error': 'Server error'}, 500

# ============================================================================
# MAIN
# ============================================================================

if __name__ == '__main__':
    ensure_notifications_table()
    ensure_job_tables()
    print("\n" + "="*60)
    print("Stock Analyzer - Web Dashboard")
    print("="*60)
    print("\nDashboard URL: http://localhost:5050")
    print("\nAPI Endpoints:")
    print("  GET /api/signals           - Latest signals")
    print("  GET /api/stats             - System statistics")
    print("  GET /api/top-stocks        - Top performing stocks (filing-based)")
    print("  GET /api/signal-scores     - Signal scores (composite 5-component)")
    print("  GET /api/alerts            - Recent alerts")
    print("  GET /api/timeline/<symbol> - Full stock timeline (all tiers)")
    print("  GET /api/archive-stats     - Archive table statistics")
    print("  GET /api/health            - Health check")
    print("\nPress Ctrl+C to stop")
    print("="*60 + "\n")
    
    app.run(
        host='0.0.0.0',
        port=5050,
        debug=False,
        use_reloader=False
    )
