"""
SQL Server Database Models and Operations
Handles all database interactions for Stock Analyzer System (SQL Server version)
"""

import pyodbc
from pathlib import Path
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Optional, Tuple
import json

# IST = UTC+5:30
_IST = timezone(timedelta(hours=5, minutes=30))
def _now_ist(): return datetime.now(_IST).replace(tzinfo=None)
import logging
from config import DATABASE_CONFIG

logger = logging.getLogger(__name__)


class SQLServerConnection:
    def close(self):
        """Close database connection."""
        if self.connection:
            self.connection.close()

    def __init__(self, server: str = None, database: str = None):
        """
        Initialize SQL Server connection
        Args:
            server: SQL Server instance (e.g., 'TAMAJITLAPTOP\\SQLEXPRESS')
            database: Database name (e.g., 'StockAnalyzerDB')
        """
        self.server = server or DATABASE_CONFIG.get("server", "TAMAJITLAPTOP\\SQLEXPRESS")
        self.database = database or DATABASE_CONFIG.get("database", "StockAnalyzerDB")
        self.username = DATABASE_CONFIG.get("username", "")
        self.password = DATABASE_CONFIG.get("password", "")
        self.connection = None
        self.connection_string = None

    def commit(self):
        """Commit the current transaction."""
        if self.connection:
            self.connection.commit()

    def rollback(self):
        """Rollback the current transaction."""
        if self.connection:
            self.connection.rollback()

    def execute(self, sql: str, params=None):
        """Execute SQL query and return cursor."""
        cursor = self.connection.cursor()
        if params:
            cursor.execute(sql, params)
        else:
            cursor.execute(sql)
        return cursor

    def fetch_one(self, sql: str, params=None):
        """Fetch single row as dictionary."""
        cursor = self.execute(sql, params)
        row = cursor.fetchone()
        if row:
            columns = [desc[0] for desc in cursor.description]
            return dict(zip(columns, row))
        return None

    def fetch_all(self, sql: str, params=None):
        """Fetch all rows as list of dictionaries."""
        cursor = self.execute(sql, params)
        rows = cursor.fetchall()
        if rows and cursor.description:
            columns = [desc[0] for desc in cursor.description]
            return [dict(zip(columns, row)) for row in rows]
        return []

    def scalar(self, query, params=None):
        """Fetch single scalar value from a query."""
        cursor = self.connection.cursor()
        cursor.execute(query, params or [])
        row = cursor.fetchone()
        return row[0] if row else None

    def build_connection_string(self):
        """Build ODBC connection string"""
        # Try using ODBC driver (SQL Server Native Client or ODBC Driver)
        drivers = [
            "ODBC Driver 17 for SQL Server",
            "ODBC Driver 18 for SQL Server",
            "SQL Server Native Client 11.0",
            "SQL Server"
        ]
        driver = None
        for d in drivers:
            try:
                # Test if driver is available
                pyodbc.drivers()
                if d in pyodbc.drivers():
                    driver = d
                    break
            except:
                pass
        if not driver:
            driver = "ODBC Driver 18 for SQL Server"  # Default fallback
        if self.username and self.password:
            # SQL Server authentication (used in Docker / cross-platform)
            self.connection_string = (
                f"DRIVER={{{driver}}};"
                f"SERVER={self.server};"
                f"DATABASE={self.database};"
                f"UID={self.username};"
                f"PWD={self.password};"
                f"TrustServerCertificate=yes;"
            )
        else:
            # Windows authentication (used on local Windows machine)
            self.connection_string = (
                f"DRIVER={{{driver}}};"
                f"SERVER={self.server};"
                f"DATABASE={self.database};"
                f"Trusted_Connection=yes;"
                f"TrustServerCertificate=yes;"
            )
        logger.info(f"Connection string: DRIVER={driver};SERVER={self.server};DATABASE={self.database};Auth={'SQL' if self.username else 'Windows'}")
        return self.connection_string

    def connect(self):
        """Establish SQL Server connection"""
        try:
            self.build_connection_string()
            self.connection = pyodbc.connect(self.connection_string, timeout=DATABASE_CONFIG.get("connection_timeout", 30))
            logger.info(f"SQL Server connection established: {self.server}\\{self.database}")
            return self.connection
        except Exception as e:
            logger.error(f"SQL Server connection failed: {e}")
            raise

# ---------------------------------------------------------------------------
# File Issues Model
# ---------------------------------------------------------------------------
class FileIssueModel:
    """Model for file_issues table (log of failed/unknown files)"""
    def __init__(self, db: SQLServerConnection):
        self.db = db

    def log_issue(self, url: str, file_type: str, issue_type: str, message: str, sample: str):
        from datetime import datetime
        sql = (
            "INSERT INTO file_issues (timestamp, url, file_type, issue_type, message, sample) "
            "VALUES (?, ?, ?, ?, ?, ?)"
        )
        try:
            self.db.execute(sql, (_now_ist(), url, file_type, issue_type, message[:255], sample[:500]))
            self.db.commit()
        except Exception as e:
            logger.error(f"Failed to log file issue to DB: {e}")

    def count(self):
        """Get total count of file issues"""
        sql = "SELECT COUNT(*) as total FROM file_issues"
        try:
            result = self.db.fetch_one(sql)
            return result['total'] if result else 0
        except Exception as e:
            logger.error(f"Failed to count file issues: {e}")
            return 0

    def get_recent(self, limit=200, offset=0):
        """Get paginated recent file issues"""
        sql = (
            "SELECT timestamp, url, file_type, issue_type, message, sample "
            "FROM file_issues ORDER BY timestamp DESC "
            "OFFSET ? ROWS FETCH NEXT ? ROWS ONLY"
        )
        try:
            return self.db.fetch_all(sql, (offset, limit))
        except Exception as e:
            logger.error(f"Failed to fetch file issues from DB: {e}")
            return []


class FileManifestModel:
    """Model for file_manifest table"""

    def __init__(self, db: SQLServerConnection):
        self.db = db

    def add_or_update(self, file_path: str, file_name: str, file_size: int, md5_hash: str, 
                     processing_status: str = "NEW", record_count: int = 0, status: str = None) -> int:
        """Add or update file manifest record"""
        # Support 'status' alias used by file_sync.py
        if status and not processing_status:
            processing_status = status
        elif status:
            processing_status = status
        try:
            sql = """
            MERGE INTO file_manifest AS target
            USING (SELECT ? AS file_path) AS source
            ON target.file_path = source.file_path
            WHEN MATCHED THEN
                UPDATE SET 
                    file_size = ?,
                    md5_hash = ?,
                    processing_status = ?,
                    record_count = ?,
                    last_sync_time = SYSDATETIME(),
                    updated_at = SYSDATETIME()
            WHEN NOT MATCHED THEN
                INSERT (file_path, file_name, file_size, md5_hash, processing_status, record_count, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, SYSDATETIME(), SYSDATETIME());
            """
            self.db.execute(sql, (file_path, file_size, md5_hash, processing_status, record_count, 
                                 file_path, file_name, file_size, md5_hash, processing_status, record_count))
            self.db.commit()
            logger.info(f"File manifest updated: {file_path}")
        except Exception as e:
            logger.error(f"Error updating file manifest: {e}")
            self.db.rollback()

    def get_by_path(self, file_path: str) -> Optional[Dict]:
        """Get file manifest by path"""
        sql = "SELECT * FROM file_manifest WHERE file_path = ?"
        return self.db.fetch_one(sql, (file_path,))

    def get_all_processed(self) -> List[Dict]:
        """Get all processed files"""
        sql = "SELECT * FROM file_manifest WHERE processing_status = 'PROCESSED' ORDER BY last_sync_time DESC"
        return self.db.fetch_all(sql)

    def get_all(self) -> List[Dict]:
        """Get all manifest entries"""
        sql = "SELECT * FROM file_manifest ORDER BY last_sync_time DESC"
        return self.db.fetch_all(sql)

    def update_position(self, file_path: str, last_position: int):
        """Update position for incremental files"""
        sql = "UPDATE file_manifest SET last_position = ?, last_processed_time = SYSDATETIME() WHERE file_path = ?"
        self.db.execute(sql, (last_position, file_path))
        self.db.commit()

    def get_by_status(self, status: str) -> List[Dict]:
        """Get files by processing status"""
        sql = "SELECT * FROM file_manifest WHERE processing_status = ? ORDER BY created_at DESC"
        return self.db.fetch_all(sql, (status,))


class CompanyModel:
    """Model for company_master table"""

    def __init__(self, db: SQLServerConnection):
        self.db = db

    def add_or_update(self, symbol: str, company_name: str, sector: str = None,
                      industry: str = None, market_cap_crores: float = None,
                      exchange: str = None, isin: str = None,
                      bse_code: int = None, nse_code: int = None,
                      face_value: float = None,
                      company_name_fallback: str = None, **kwargs) -> int:
        """Create or update company record.
        
        company_name: official CSV name — if provided, always overwrites stored value.
                      if None, COALESCE keeps the existing stored name.
        company_name_fallback: used only for new inserts when company_name is also None.
        """
        insert_name = company_name or company_name_fallback or 'Unknown'
        try:
            sql = """
            MERGE INTO company_master AS target
            USING (SELECT ? AS symbol) AS source
            ON target.symbol = source.symbol
            WHEN MATCHED THEN
                UPDATE SET 
                    company_name = COALESCE(?, company_name),
                    sector = COALESCE(?, sector),
                    industry = COALESCE(?, industry),
                    market_cap_crores = COALESCE(?, market_cap_crores),
                    exchange = COALESCE(?, exchange),
                    isin = COALESCE(?, isin),
                    bse_code = COALESCE(?, bse_code),
                    nse_code = COALESCE(?, nse_code),
                    face_value = COALESCE(?, face_value),
                    updated_at = SYSDATETIME()
            WHEN NOT MATCHED THEN
                INSERT (symbol, company_name, sector, industry, market_cap_crores, exchange, isin, bse_code, nse_code, face_value, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, SYSDATETIME(), SYSDATETIME());
            """
            self.db.execute(sql, (symbol, company_name, sector, industry, market_cap_crores, exchange, isin, bse_code, nse_code, face_value,
                                  symbol, insert_name, sector, industry, market_cap_crores, exchange, isin, bse_code, nse_code, face_value))
            self.db.commit()
            logger.debug(f"Company record created/updated: {symbol}")
        except Exception as e:
            logger.error(f"Error creating/updating company: {e}")
            self.db.rollback()

    def get_by_symbol(self, symbol: str) -> Optional[Dict]:
        """Get company by symbol"""
        sql = "SELECT * FROM company_master WHERE symbol = ?"
        return self.db.fetch_one(sql, (symbol,))

    def get_all_active(self) -> List[str]:
        """Get all active company symbols"""
        sql = "SELECT symbol FROM company_master WHERE is_active = 1 ORDER BY symbol"
        rows = self.db.fetch_all(sql)
        return [r['symbol'] for r in rows]

    def count_total(self) -> int:
        """Get total company count"""
        sql = "SELECT COUNT(*) FROM company_master"
        return self.db.scalar(sql)


class SnapshotModel:
    """Model for raw_5min_snapshots table"""

    # Valid columns in the table (used to filter **metrics)
    VALID_COLUMNS = {
        'revenue_crores', 'profit_crores', 'eps', 'operating_margin', 'net_margin',
        'debt_to_equity', 'roe', 'fii_holding_percent', 'dii_holding_percent',
        'promoter_holding_percent', 'insider_buys', 'insider_sells',
        'insider_buy_quantity', 'insider_sell_quantity',
        'insider_buy_value', 'insider_sell_value', 'insider_sentiment',
        'dividend_announced', 'dividend_ex_date', 'corporate_action',
        'governance_score', 'brsr_score', 'related_party_transactions',
        'regulatory_violations', 'data_source', 'source_file',
        'title', 'link', 'description', 'filing_category', 'filing_score', 'filing_content',
        'pub_date',
    }

    def __init__(self, db: SQLServerConnection):
        self.db = db

    def add_snapshot(self, symbol: str, fetch_timestamp: datetime, **metrics) -> int:
        """Add snapshot (skips duplicates by symbol+link). Returns -1 if duplicate."""
        link = metrics.get('link', '')
        if link:
            dup_sql = "SELECT TOP 1 1 FROM raw_5min_snapshots WHERE symbol=? AND link=?"
            cursor = self.db.execute(dup_sql, (symbol, link))
            if cursor.fetchone():
                return -1  # duplicate

        # Build dynamic column list from valid metrics
        columns = ['symbol', 'fetch_timestamp']
        values = [symbol, fetch_timestamp]
        for key, val in metrics.items():
            if key in self.VALID_COLUMNS:
                columns.append(key)
                values.append(val)

        placeholders = ','.join(['?'] * len(columns))
        sql = f"INSERT INTO raw_5min_snapshots ({','.join(columns)}) VALUES ({placeholders})"
        cursor = self.db.execute(sql, tuple(values))
        self.db.commit()
        logger.debug(f"Snapshot inserted for {symbol}")
        return cursor.rowcount

    def get_latest_snapshot(self, symbol: str) -> Optional[Dict]:
        """Get latest snapshot for symbol"""
        sql = """
        SELECT TOP 1 * FROM raw_5min_snapshots 
        WHERE symbol = ? 
        ORDER BY fetch_timestamp DESC
        """
        return self.db.fetch_one(sql, (symbol,))

    def get_recent(self, symbol: str, hours: int = 24) -> List[Dict]:
        """Get recent snapshots for a symbol"""
        sql = """
        SELECT * FROM raw_5min_snapshots 
        WHERE symbol = ? AND fetch_timestamp >= DATEADD(HOUR, ?, SYSDATETIME())
        ORDER BY fetch_timestamp DESC
        """
        return self.db.fetch_all(sql, (symbol, -hours))

    def update_latest_snapshot(self, symbol: str, score: float, signal_type: str = None, metrics: Dict = None):
        """Update latest snapshot cache"""
        sql = """
        MERGE INTO latest_snapshot AS target
        USING (SELECT ? AS symbol) AS source
        ON target.symbol = source.symbol
        WHEN MATCHED THEN
            UPDATE SET last_update=?, latest_signal_score=?, latest_signal_time=?, updated_at=SYSDATETIME()
        WHEN NOT MATCHED THEN
            INSERT (symbol, last_fetch, last_update, latest_signal_score, latest_signal_time, updated_at)
            VALUES (?, ?, ?, ?, ?, SYSDATETIME());
        """
        now = _now_ist()
        self.db.execute(sql, (symbol, now, score, now, symbol, now, now, score, now))
        self.db.commit()

    def cleanup_old_snapshots(self, days: int = 7) -> int:
        """Delete snapshots older than N days"""
        try:
            sql = "DELETE FROM raw_5min_snapshots WHERE fetch_timestamp < DATEADD(DAY, ?, SYSDATETIME())"
            cursor = self.db.execute(sql, (-days,))
            self.db.commit()
            logger.info(f"Deleted snapshots older than {days} days")
            return cursor.rowcount
        except Exception as e:
            logger.error(f"Error cleaning up snapshots: {e}")
            self.db.rollback()
            return 0


class SignalModel:
    """Model for signal_history table"""

    def __init__(self, db: SQLServerConnection):
        self.db = db

    def add_signal(self, symbol: str, score: float, signal_type: str,
                   triggers: Dict, prediction: str = None, timeline: str = None) -> int:
        """Add new signal (matches SQLite API)"""
        try:
            sql = """
            INSERT INTO signal_history 
            (symbol, signal_time, signal_score, score, signal_type, triggers, prediction, timeline, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, SYSDATETIME())
            """
            triggers_json = json.dumps(triggers) if isinstance(triggers, dict) else triggers
            now = _now_ist()
            cursor = self.db.execute(sql, (symbol, now, score, score, signal_type, triggers_json, prediction, timeline))
            self.db.commit()
            logger.info(f"Signal created: {symbol} - Score: {score}")
            return cursor.rowcount
        except Exception as e:
            logger.error(f"Error creating signal: {e}")
            self.db.rollback()
            return 0

    def create_signal(self, symbol: str, signal_time: datetime, signal_score: float, 
                     signal_type: str, triggers: str = None, **kwargs) -> int:
        """Create signal record"""
        try:
            sql = """
            INSERT INTO signal_history (
                symbol, signal_time, signal_score, signal_type, triggers, prediction, timeline, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, SYSDATETIME())
            """
            values = (
                symbol, signal_time, signal_score, signal_type, 
                triggers, kwargs.get('prediction'), kwargs.get('timeline')
            )
            cursor = self.db.execute(sql, values)
            self.db.commit()
            logger.info(f"Signal created: {symbol} - Score: {signal_score}")
            return cursor.rowcount
        except Exception as e:
            logger.error(f"Error creating signal: {e}")
            self.db.rollback()
            return 0

    def get_signals_by_symbol(self, symbol: str, limit: int = 100) -> List[Dict]:
        """Get signals for symbol"""
        sql = f"""
        SELECT TOP {limit} * FROM signal_history 
        WHERE symbol = ? 
        ORDER BY signal_time DESC
        """
        return self.db.fetch_all(sql, (symbol,))

    def get_recent_signals(self, hours: int = 24, min_score: float = 0) -> List[Dict]:
        """Get recent signals"""
        sql = """
        SELECT * FROM signal_history 
        WHERE signal_time >= DATEADD(HOUR, ?, SYSDATETIME()) AND signal_score >= ?
        ORDER BY signal_time DESC
        """
        return self.db.fetch_all(sql, (-hours, min_score))


class AlertModel:
    """Model for alert_log table"""

    def __init__(self, db: SQLServerConnection):
        self.db = db

    def create_alert(self, symbol: str, alert_type: str, score: float, 
                    channel: str, recipient: str = None, **kwargs) -> int:
        """Create alert record"""
        try:
            sql = """
            INSERT INTO alert_log (
                symbol, alert_type, score, channel, recipient, status, sent_time, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, SYSDATETIME(), SYSDATETIME())
            """
            values = (
                symbol, alert_type, score, channel, 
                recipient or 'N/A', kwargs.get('status', 'SENT')
            )
            cursor = self.db.execute(sql, values)
            self.db.commit()
            logger.info(f"Alert logged: {symbol} - {alert_type} via {channel}")
            return cursor.rowcount
        except Exception as e:
            logger.error(f"Error creating alert: {e}")
            self.db.rollback()
            return 0

    def get_alerts_by_symbol(self, symbol: str, limit: int = 50) -> List[Dict]:
        """Get alerts for symbol"""
        sql = f"""
        SELECT TOP {limit} * FROM alert_log 
        WHERE symbol = ? 
        ORDER BY sent_time DESC
        """
        return self.db.fetch_all(sql, (symbol,))

    def get_failed_alerts(self) -> List[Dict]:
        """Get failed/pending alerts"""
        sql = "SELECT * FROM alert_log WHERE status IN ('FAILED', 'PENDING') ORDER BY sent_time DESC"
        return self.db.fetch_all(sql)


class ArchiveModel:
    """Model for querying archive tables (daily, weekly) for historical context."""

    def __init__(self, db: SQLServerConnection):
        self.db = db

    def get_daily_history(self, symbol: str, days: int = 60) -> List[Dict]:
        """Get daily archive records for a symbol over the last N days."""
        sql = """
        SELECT * FROM archive_daily
        WHERE symbol = ? AND date >= DATEADD(DAY, ?, CAST(SYSDATETIME() AS DATE))
        ORDER BY date DESC
        """
        return self.db.fetch_all(sql, (symbol, -days))

    def get_weekly_history(self, symbol: str, weeks: int = 12) -> List[Dict]:
        """Get weekly archive records for a symbol over the last N weeks."""
        sql = """
        SELECT * FROM archive_weekly
        WHERE symbol = ? AND week_end >= DATEADD(WEEK, ?, CAST(SYSDATETIME() AS DATE))
        ORDER BY week_end DESC
        """
        return self.db.fetch_all(sql, (symbol, -weeks))

    def get_fii_trend(self, symbol: str, days: int = 60) -> List[Dict]:
        """Get FII holdings trend from daily archives."""
        sql = """
        SELECT date, fii_holdings, fii_change_daily
        FROM archive_daily
        WHERE symbol = ? AND date >= DATEADD(DAY, ?, CAST(SYSDATETIME() AS DATE))
              AND fii_holdings IS NOT NULL
        ORDER BY date ASC
        """
        return self.db.fetch_all(sql, (symbol, -days))

    def get_insider_trend(self, symbol: str, days: int = 60) -> List[Dict]:
        """Get insider trading trend from daily archives."""
        sql = """
        SELECT date, insider_buy_count, insider_sell_count, insider_activity
        FROM archive_daily
        WHERE symbol = ? AND date >= DATEADD(DAY, ?, CAST(SYSDATETIME() AS DATE))
        ORDER BY date ASC
        """
        return self.db.fetch_all(sql, (symbol, -days))

    def get_filing_trend(self, symbol: str, days: int = 60) -> List[Dict]:
        """Get filing score trend from daily archives."""
        sql = """
        SELECT date, filing_count, max_filing_score, avg_filing_score, top_filing_category
        FROM archive_daily
        WHERE symbol = ? AND date >= DATEADD(DAY, ?, CAST(SYSDATETIME() AS DATE))
              AND filing_count > 0
        ORDER BY date DESC
        """
        return self.db.fetch_all(sql, (symbol, -days))

    def get_financial_trend(self, symbol: str, days: int = 60) -> List[Dict]:
        """Get financial metrics trend from daily archives."""
        sql = """
        SELECT date, avg_revenue, avg_profit, avg_eps
        FROM archive_daily
        WHERE symbol = ? AND date >= DATEADD(DAY, ?, CAST(SYSDATETIME() AS DATE))
              AND (avg_revenue IS NOT NULL OR avg_profit IS NOT NULL)
        ORDER BY date ASC
        """
        return self.db.fetch_all(sql, (symbol, -days))


class DatabaseInitializer:
    """Database initialization and setup"""

    def __init__(self, db: SQLServerConnection):
        self.db = db

    def initialize(self):
        """Initialize database (creates tables if needed)"""
        try:
            logger.info("Initializing SQL Server database...")
            
            # Check if database exists and has tables
            sql = """
            SELECT COUNT(*) as TableCount 
            FROM INFORMATION_SCHEMA.TABLES 
            WHERE TABLE_TYPE = 'BASE TABLE'
            """
            
            table_count = self.db.scalar(sql)
            
            if table_count == 0:
                logger.warning("No tables found. Please run setup_sqlserver.ps1 first to create database and tables.")
                raise RuntimeError("Database tables not found. Run setup_sqlserver.ps1 to initialize.")
            
            logger.info(f"Database initialized successfully with {table_count} tables")
            return True
            
        except Exception as e:
            logger.error(f"Database initialization error: {e}")
            raise

    def verify_tables(self) -> bool:
        """Verify all required tables exist"""
        required_tables = [
            "file_manifest", "company_master", "raw_5min_snapshots",
            "raw_rss_entries", "archive_daily", "archive_weekly",
            "archive_quarterly", "archive_annual", "latest_snapshot",
            "signal_history", "alert_log", "system_log",
        ]
        sql = "SELECT 1 FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_TYPE='BASE TABLE' AND TABLE_NAME=?"
        for table in required_tables:
            row = self.db.fetch_one(sql, (table,))
            if not row:
                logger.error(f"Table not found: {table}")
                return False
        logger.info("All required tables exist")
        return True

    def get_database_info(self) -> Dict:
        """Get database information"""
        try:
            sql = """
            SELECT 
                DB_NAME() as DatabaseName,
                (SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_TYPE='BASE TABLE') as TableCount,
                (SELECT COUNT(*) FROM company_master) as CompanyCount,
                (SELECT COUNT(*) FROM raw_5min_snapshots) as SnapshotCount,
                (SELECT COUNT(*) FROM signal_history) as SignalCount,
                (SELECT COUNT(*) FROM alert_log) as AlertCount
            """
            
            result = self.db.fetch_one(sql, ())
            return result if result else {}
        except Exception as e:
            logger.error(f"Error getting database info: {e}")
            return {}

class UnmatchedRecordModel:
    """Model for unmatched_records table - stores RSS entries without matched symbols"""

    def __init__(self, db: SQLServerConnection):
        self.db = db

    def add_unmatched(self, title: str, link: str = None, description: str = None, 
                     pub_date: datetime = None, source_file: str = None, 
                     data_source: str = None, filing_category: str = None,
                     filing_score: float = None) -> int:
        """Add record that couldn't be matched to a symbol"""
        try:
            sql = """
            INSERT INTO unmatched_records 
            (title, link, description, pub_date, source_file, data_source, 
             filing_category, filing_score, review_status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'NEW', SYSDATETIME())
            """
            cursor = self.db.execute(sql, (
                title, link, description, pub_date or _now_ist(),
                source_file, data_source, filing_category, filing_score
            ))
            self.db.commit()
            logger.debug(f"Unmatched record stored: {title[:50]}...")
            return cursor.rowcount
        except Exception as e:
            logger.error(f"Error adding unmatched record: {e}")
            self.db.rollback()
            return 0

    def get_unmatched(self, limit: int = 100, review_status: str = "NEW") -> List[Dict]:
        """Get unmatched records for review"""
        sql = f"""
        SELECT TOP {limit} * FROM unmatched_records 
        WHERE review_status = ? 
        ORDER BY created_at DESC
        """
        return self.db.fetch_all(sql, (review_status,))

    def get_count_by_status(self) -> Dict[str, int]:
        """Get count of unmatched records by review status"""
        sql = """
        SELECT review_status, COUNT(*) as count 
        FROM unmatched_records 
        GROUP BY review_status
        """
        rows = self.db.fetch_all(sql)
        return {row['review_status']: row['count'] for row in rows} if rows else {}

    def assign_symbol(self, record_id: int, symbol: str, reviewer_notes: str = None) -> int:
        """Assign a symbol to an unmatched record (for manual correction)"""
        try:
            sql = """
            UPDATE unmatched_records 
            SET suggested_symbol = ?, review_status = 'ASSIGNED', 
                reviewer_notes = ?, reviewed_at = SYSDATETIME()
            WHERE id = ?
            """
            cursor = self.db.execute(sql, (symbol, reviewer_notes, record_id))
            self.db.commit()
            logger.info(f"Unmatched record {record_id} assigned to {symbol}")
            return cursor.rowcount
        except Exception as e:
            logger.error(f"Error assigning symbol to unmatched record: {e}")
            self.db.rollback()
            return 0