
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
import sys
import threading
import time
from typing import List, Dict

# IST = UTC+5:30
IST_TZ = timezone(timedelta(hours=5, minutes=30))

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
from database.models import DatabaseConnection
from config import DATABASE_CONFIG, SCORING_WEIGHTS
app = Flask(__name__, static_folder=str(BASE_DIR / 'dashboard/static'), template_folder=str(BASE_DIR / 'dashboard/templates'))
app.json_provider_class = ISTJSONProvider
app.json = ISTJSONProvider(app)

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
        conn.close()
        return {
            'total_entries': total_snapshots,
            'total_companies': total_companies,
            'total_files': total_files,
            'entries_with_symbols': unique_symbols,
            'total_signals': total_signals,
        }
    except Exception as e:
        logger.error(f"Error getting system stats: {e}")
        return {
            'total_entries': 0,
            'total_companies': 0,
            'total_files': 0,
            'entries_with_symbols': 0,
            'total_signals': 0,
        }

def get_top_stocks(page: int = 1, per_page: int = 50, search: str = '') -> Dict:
    """Get paginated top stocks by rating score (value-based, not just count)"""
    try:
        page = max(1, int(page))
        per_page = min(max(1, int(per_page)), 500)
        offset = (page - 1) * per_page
        search = (search or '').strip().lower()
        
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Get all entries grouped by symbol
        cursor.execute("""
            SELECT s.symbol, s.title, s.description, s.link,
                   s.filing_category, s.filing_score, s.fetch_timestamp,
                   s.filing_content, s.data_source, s.source_file
            FROM raw_5min_snapshots s
            ORDER BY s.symbol
        """)
        
        stock_entries = {}
        stock_sources = {}  # symbol -> set of sources
        for row in _rows_to_dicts(cursor):
            sym = row['symbol']
            if sym not in stock_entries:
                stock_entries[sym] = []
                stock_sources[sym] = set()
            stock_entries[sym].append({
                'title': row['title'] or '',
                'description': row['description'] or '',
                'link': row['link'] or '',
                'fetch_timestamp': row['fetch_timestamp'],  # keep raw datetime for time decay calculation
                'filing_content': row['filing_content'] or '',
            })
            src = (row['data_source'] or '').upper()
            if src:
                stock_sources[sym].add(src)
        
        # Get company names and dates
        cursor.execute("""
            SELECT s.symbol, cm.company_name,
                   COUNT(*) as entry_count,
                   MIN(COALESCE(s.pub_date, s.created_at)) as first_seen,
                   MAX(COALESCE(s.pub_date, s.created_at)) as last_seen
            FROM raw_5min_snapshots s
            LEFT JOIN company_master cm ON s.symbol = cm.symbol
            GROUP BY s.symbol, cm.company_name
        """)
        
        stocks = []
        for row in _rows_to_dicts(cursor):
            sym = row['symbol']
            rating = calculate_stock_rating(stock_entries.get(sym, []))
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
                'top_scores': rating['top_scores'],
            })
        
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
    return jsonify(get_top_stocks(page=page, per_page=per_page, search=search))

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
            SELECT TOP 50 s.id, s.symbol, s.title, s.link, s.description,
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
    Returns ranked list with per-component breakdown + error tracking."""
    try:
        page = int(request.args.get('page', 1))
        per_page = int(request.args.get('per_page', 50))
        page = max(1, page)
        per_page = min(max(1, per_page), 500)
        offset = (page - 1) * per_page
        
        conn = get_db_connection()
        cursor = conn.cursor()
        # Get all symbols that have recent data
        cursor.execute("""
            SELECT DISTINCT s.symbol, cm.company_name
            FROM raw_5min_snapshots s
            LEFT JOIN company_master cm ON s.symbol = cm.symbol
            WHERE s.fetch_timestamp >= DATEADD(day, -7, GETDATE())
        """)
        symbols = [(row[0], row[1] or '') for row in cursor.fetchall()]
        conn.close()

        if not symbols:
            return jsonify({'data': [], 'total': 0, 'page': page, 'per_page': per_page, 'total_pages': 0})

        db = DatabaseConnection()
        db.connect()
        scorer = SignalScorer(db)
        classifier = SignalClassifier()

        results = []
        for symbol, name in symbols:
            try:
                score, breakdown = scorer.calculate_total_score(symbol)
                signal_type, signal_desc = classifier.classify_signal(
                    score, {"strong_signal": 85, "buy_signal": 75, "hold_signal": 50, "watch_signal": 30},
                    breakdown
                )
                historical = breakdown.get("historical", {})
                reasons = scorer.generate_reasons(symbol, breakdown)
                results.append({
                    "symbol": symbol,
                    "name": name,
                    "total_score": breakdown.get("total", 0),
                    "signal_type": signal_type,
                    "signal_desc": signal_desc,
                    "insider": breakdown.get("insider", 0),
                    "financial": breakdown.get("financial", 0),
                    "fii": breakdown.get("fii", 0),
                    "governance": breakdown.get("governance", 0),
                    "filing": breakdown.get("filing", 0),
                    "historical_adj": historical.get("net_adjustment", 0),
                    "archive_days": historical.get("archive_days_available", 0),
                    "snapshot_count": breakdown.get("snapshot_count", 0),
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
                    "governance": 0, "filing": 0,
                    "historical_adj": 0, "archive_days": 0,
                    "snapshot_count": 0,
                    "errors": [{"component": "all", "severity": "error", "reason": str(e)}],
                    "weights": dict(SCORING_WEIGHTS),
                    "reasons": {},
                })
        db.close()

        results.sort(key=lambda x: -x["total_score"])
        
        # Apply search filter
        search = (request.args.get('search', '') or '').strip().lower()
        if search:
            results = [r for r in results if search in r['symbol'].lower() or search in r['name'].lower()]
        
        # Get total count before pagination
        total = len(results)
        
        # Paginate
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
# ERROR HANDLERS
# ============================================================================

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
