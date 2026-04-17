"""
Stock Analyzer - Web Dashboard
Real-time visualization of alerts, signals, and system status
"""

from flask import Flask, render_template, jsonify, request
from pathlib import Path
from datetime import datetime, timedelta
import json
import pyodbc
import sys
import threading
import time
from typing import List, Dict

BASE_DIR = Path(__file__).parent.resolve()
sys.path.insert(0, str(BASE_DIR))
from filing_scorer import classify_filing, calculate_stock_rating
from config import DATABASE_CONFIG
app = Flask(__name__, static_folder=str(BASE_DIR / 'dashboard/static'), template_folder=str(BASE_DIR / 'dashboard/templates'))

# Configuration
ALERTS_FILE = BASE_DIR / "logs" / "alerts_dashboard.txt"
LOG_DIR = BASE_DIR / "logs"

# ============================================================================
# UTILITY FUNCTIONS
# ============================================================================

def get_db_connection():
    """Get SQL Server database connection"""
    server = DATABASE_CONFIG.get("server", r"TAMAJITLAPTOP\SQLEXPRESS")
    database = DATABASE_CONFIG.get("database", "StockAnalyzerDB")
    drivers = [d for d in pyodbc.drivers() if 'SQL Server' in d]
    driver = next((d for d in drivers if 'ODBC Driver 17' in d or 'ODBC Driver 18' in d), drivers[0] if drivers else 'ODBC Driver 17 for SQL Server')
    conn_str = f"DRIVER={{{driver}}};SERVER={server};DATABASE={database};Trusted_Connection=yes;"
    conn = pyodbc.connect(conn_str, timeout=DATABASE_CONFIG.get("connection_timeout", 30))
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
                    'timestamp': str(row['created_at'] or ''),
                    'status': 'BULLISH' if (row['score'] or 0) > 75 else 'NEUTRAL'
                })
            conn.close()
            return signals
        
        # Fall back to raw_5min_snapshots
        cursor.execute(f"""
            SELECT TOP {int(limit)} s.symbol, s.data_source, s.source_file, s.fetch_timestamp, s.created_at,
                   cm.company_name
            FROM raw_5min_snapshots s
            LEFT JOIN company_master cm ON s.symbol = cm.symbol
            ORDER BY s.created_at DESC
        """)
        
        signals = []
        for row in _rows_to_dicts(cursor):
            signals.append({
                'symbol': row['symbol'] or 'N/A',
                'type': row['data_source'] or 'RSS',
                'source_file': row['source_file'] or '',
                'score': 0,
                'explanation': row['company_name'] or '',
                'timestamp': str(row['created_at'] or row['fetch_timestamp'] or ''),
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
        return {
            'total_entries': 0,
            'total_companies': 0,
            'total_files': 0,
            'entries_with_symbols': 0,
            'total_signals': 0,
        }

def get_top_stocks() -> List[Dict]:
    """Get top stocks by rating score (value-based, not just count)"""
    try:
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
                'fetch_timestamp': str(row['fetch_timestamp'] or ''),
                'filing_content': row['filing_content'] or '',
            })
            src = (row['data_source'] or '').upper()
            if src:
                stock_sources[sym].add(src)
        
        # Get company names and dates
        cursor.execute("""
            SELECT s.symbol, cm.company_name,
                   COUNT(*) as entry_count,
                   MIN(s.created_at) as first_seen,
                   MAX(s.created_at) as last_seen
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
                'first_seen': str(row['first_seen'] or ''),
                'last_seen': str(row['last_seen'] or ''),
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
        
        conn.close()
        return stocks[:30]
    except Exception as e:
        return []

def get_rss_entries(limit: int = 100) -> List[Dict]:
    """Get latest snapshot entries"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        cursor.execute(f"""
            SELECT TOP {int(limit)} s.id, s.symbol, s.data_source, s.source_file, s.fetch_timestamp, s.created_at,
                   cm.company_name,
                   s.insider_buys, s.insider_sells, s.corporate_action,
                   s.title, s.link, s.description,
                   s.filing_category, s.filing_score
            FROM raw_5min_snapshots s
            LEFT JOIN company_master cm ON s.symbol = cm.symbol
            ORDER BY s.created_at DESC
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
                'fetch_time': str(row['fetch_timestamp'] or ''),
                'created_at': str(row['created_at'] or ''),
                'title': row['title'] or '',
                'link': row['link'] or '',
                'description': row['description'] or '',
                'filing_category': row['filing_category'] or '',
                'filing_score': row['filing_score'] or 0,
            })
        
        conn.close()
        return entries
    except Exception as e:
        return []

def get_companies() -> List[Dict]:
    """Get all tracked companies"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        cursor.execute("""
            SELECT cm.symbol, cm.company_name, cm.sector, cm.exchange, cm.isin, cm.bse_code, cm.created_at,
                   (SELECT COUNT(*) FROM raw_5min_snapshots s WHERE s.symbol = cm.symbol) as entry_count
            FROM company_master cm
            ORDER BY entry_count DESC
        """)
        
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
                'created_at': str(row['created_at'] or '')
            })
        
        conn.close()
        return companies
    except Exception as e:
        return []

def get_file_stats() -> List[Dict]:
    """Get file processing stats"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        cursor.execute("""
            SELECT TOP 50 file_path, file_hash, processing_status, last_modified, created_at
            FROM file_manifest
            ORDER BY last_modified DESC
        """)
        
        files = []
        for row in _rows_to_dicts(cursor):
            path = row['file_path'] or ''
            files.append({
                'file': path.split('/')[-1] if '/' in path else path.split('\\')[-1] if '\\' in path else path,
                'status': row['processing_status'] or '',
                'last_modified': str(row['last_modified'] or ''),
                'created_at': str(row['created_at'] or '')
            })
        
        conn.close()
        return files
    except Exception as e:
        return []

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
    """API endpoint for top stocks"""
    return jsonify(get_top_stocks())

@app.route('/api/entries')
def api_entries():
    """API endpoint for RSS entries"""
    limit = min(int(request.args.get('limit', 100)), 500)
    return jsonify(get_rss_entries(limit=limit))

@app.route('/api/entries/<symbol>')
def api_entries_by_symbol(symbol):
    """API endpoint for RSS entries filtered by symbol"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT TOP 50 s.id, s.symbol, s.title, s.link, s.description,
                   s.data_source, s.source_file, s.fetch_timestamp, s.created_at,
                   s.corporate_action, s.filing_category, s.filing_score
            FROM raw_5min_snapshots s
            WHERE s.symbol = ?
            ORDER BY s.created_at DESC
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
                'fetch_time': str(row['fetch_timestamp'] or ''),
                'created_at': str(row['created_at'] or ''),
                'filing_category': row['filing_category'] or '',
                'filing_score': row['filing_score'] or 0,
            })
        conn.close()
        return jsonify(entries)
    except Exception as e:
        return jsonify([])

@app.route('/api/companies')
def api_companies():
    """API endpoint for tracked companies"""
    return jsonify(get_companies())

@app.route('/api/files')
def api_files():
    """API endpoint for file processing stats"""
    return jsonify(get_file_stats())

@app.route('/api/alerts')
def api_alerts():
    """API endpoint for recent alerts"""
    alerts = get_alerts_history()
    return jsonify({'alerts': alerts})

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
            'earliest': str(row[0]) if row[0] else None,
            'latest': str(row[1]) if row[1] else None,
        }

    conn.close()
    return jsonify(stats)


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
        'timestamp': datetime.now().isoformat(),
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
    print("\n" + "="*60)
    print("Stock Analyzer - Web Dashboard")
    print("="*60)
    print("\nDashboard URL: http://localhost:5000")
    print("\nAPI Endpoints:")
    print("  GET /api/signals           - Latest signals")
    print("  GET /api/stats             - System statistics")
    print("  GET /api/top-stocks        - Top performing stocks")
    print("  GET /api/alerts            - Recent alerts")
    print("  GET /api/timeline/<symbol> - Full stock timeline (all tiers)")
    print("  GET /api/archive-stats     - Archive table statistics")
    print("  GET /api/health            - Health check")
    print("\nPress Ctrl+C to stop")
    print("="*60 + "\n")
    
    app.run(
        host='0.0.0.0',
        port=5000,
        debug=True,
        use_reloader=True
    )
