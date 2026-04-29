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
        """Rollback the current transaction. Silently ignores errors (e.g. dead connection)."""
        if self.connection:
            try:
                self.connection.rollback()
            except Exception as e:
                logger.warning("Rollback failed (connection may be dead): %s", e)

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
        try:
            row = cursor.fetchone()
            if row:
                columns = [desc[0] for desc in cursor.description]
                return dict(zip(columns, row))
            return None
        finally:
            cursor.close()

    def fetch_all(self, sql: str, params=None):
        """Fetch all rows as list of dictionaries."""
        cursor = self.execute(sql, params)
        try:
            rows = cursor.fetchall()
            if rows and cursor.description:
                columns = [desc[0] for desc in cursor.description]
                return [dict(zip(columns, row)) for row in rows]
            return []
        finally:
            cursor.close()

    def scalar(self, query, params=None):
        """Fetch single scalar value from a query."""
        cursor = self.connection.cursor()
        try:
            cursor.execute(query, params or [])
            row = cursor.fetchone()
            return row[0] if row else None
        finally:
            cursor.close()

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
                f"MARS_Connection=Yes;"
            )
        else:
            # Windows authentication (used on local Windows machine)
            self.connection_string = (
                f"DRIVER={{{driver}}};"
                f"SERVER={self.server};"
                f"DATABASE={self.database};"
                f"Trusted_Connection=yes;"
                f"TrustServerCertificate=yes;"
                f"MARS_Connection=Yes;"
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

    def get_distinct_urls(self, url_pattern: str = None) -> List[Dict]:
        """Return distinct URLs (and their most recent issue_type) from file_issues.
        Optionally filter by SQL LIKE pattern on url (e.g. '%IFIndAs.html%')."""
        if url_pattern:
            sql = (
                "SELECT url, MAX(id) as latest_id, MAX(issue_type) as issue_type "
                "FROM file_issues WHERE url LIKE ? "
                "GROUP BY url ORDER BY latest_id DESC"
            )
            return self.db.fetch_all(sql, (url_pattern,)) or []
        else:
            sql = (
                "SELECT url, MAX(id) as latest_id, MAX(issue_type) as issue_type "
                "FROM file_issues GROUP BY url ORDER BY latest_id DESC"
            )
            return self.db.fetch_all(sql) or []

    def delete_by_url(self, url: str) -> int:
        """Delete all file_issues rows for a given URL. Returns rows deleted."""
        try:
            cursor = self.db.execute("DELETE FROM file_issues WHERE url=?", (url,))
            self.db.commit()
            return cursor.rowcount if cursor else 0
        except Exception as e:
            logger.error(f"Failed to delete file_issues for url {url}: {e}")
            self.db.rollback()
            return 0

    def delete_by_pattern(self, url_pattern: str) -> int:
        """Delete all file_issues rows where url LIKE pattern. Returns rows deleted."""
        try:
            cursor = self.db.execute("DELETE FROM file_issues WHERE url LIKE ?", (url_pattern,))
            self.db.commit()
            return cursor.rowcount if cursor else 0
        except Exception as e:
            logger.error(f"Failed to delete file_issues for pattern {url_pattern}: {e}")
            self.db.rollback()
            return 0

    def delete_duplicates(self) -> int:
        """Keep only the most recent row (MAX id) per URL, delete all older duplicates.
        Returns total rows deleted."""
        sql = (
            "DELETE FROM file_issues WHERE id NOT IN ("
            "  SELECT MAX(id) FROM file_issues GROUP BY url"
            ")"
        )
        try:
            cursor = self.db.execute(sql)
            self.db.commit()
            return cursor.rowcount if cursor else 0
        except Exception as e:
            logger.error(f"Failed to deduplicate file_issues: {e}")
            self.db.rollback()
            return 0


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
        'pub_date', 'event_date', 'event_time', 'event_end_time',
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
        """Get recent snapshots for a symbol.
        Filters on pub_date (the actual event/publish date) rather than
        fetch_timestamp (a system artifact) so filings remain relevant for
        their full significance window regardless of when they were downloaded.
        Falls back to fetch_timestamp for rows with no pub_date."""
        sql = """
        SELECT * FROM raw_5min_snapshots
        WHERE symbol = ?
          AND ISNULL(pub_date, fetch_timestamp) >= DATEADD(HOUR, ?, SYSDATETIME())
        ORDER BY pub_date DESC, fetch_timestamp DESC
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

    def upsert_daily_score(self, symbol: str, score: float, signal_type: str,
                           breakdown: Dict, prediction: str = None, timeline: str = None) -> bool:
        """Insert or update today's composite signal score for a symbol.
        Ensures one row per symbol per calendar day (IST). Updates in place if already exists."""
        try:
            today = _now_ist().date()
            triggers_json = json.dumps(breakdown) if isinstance(breakdown, dict) else (breakdown or '{}')
            existing = self.db.fetch_one(
                "SELECT id FROM signal_history WHERE symbol = ? AND CAST(signal_time AS DATE) = ?",
                (symbol, today)
            )
            if existing:
                self.db.execute(
                    """UPDATE signal_history
                       SET signal_score = ?, signal_type = ?, triggers = ?,
                           prediction = ?, timeline = ?
                       WHERE id = ?""",
                    (score, signal_type, triggers_json, prediction, timeline, existing['id'])
                )
            else:
                self.db.execute(
                    """INSERT INTO signal_history
                       (symbol, signal_time, signal_score, signal_type, triggers,
                        prediction, timeline, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, SYSDATETIME())""",
                    (symbol, _now_ist(), score, signal_type, triggers_json, prediction, timeline)
                )
            self.db.commit()
            return True
        except Exception as e:
            logger.error(f"Error upserting signal score for {symbol}: {e}")
            self.db.rollback()
            return False

    def get_scores_for_symbol(self, symbol: str, days: int = 30) -> List[Dict]:
        """Get daily score history for a symbol (for trend / exit signal detection)."""
        sql = """
        SELECT signal_time, signal_score, signal_type, triggers, prediction, timeline
        FROM signal_history
        WHERE symbol = ?
          AND signal_time >= DATEADD(DAY, ?, SYSDATETIME())
          AND signal_score IS NOT NULL
        ORDER BY signal_time DESC
        """
        return self.db.fetch_all(sql, (symbol, -days))

    def get_peak_score(self, symbol: str, days: int = 30) -> Optional[float]:
        """Return the highest signal_score seen for a symbol in the last N days."""
        row = self.db.fetch_one(
            """SELECT MAX(signal_score) AS peak
               FROM signal_history
               WHERE symbol = ?
                 AND signal_time >= DATEADD(DAY, ?, SYSDATETIME())""",
            (symbol, -days)
        )
        return float(row['peak']) if row and row.get('peak') is not None else None

    def get_buy_candidates(self, min_score: float = 75, days: int = 1) -> List[Dict]:
        """Return symbols where the latest signal_score >= min_score.
        Used by the Active Signals dashboard tab."""
        sql = """
        SELECT sh.symbol, sh.signal_score, sh.signal_type, sh.triggers,
               sh.signal_time, sh.prediction, sh.timeline
        FROM signal_history sh
        INNER JOIN (
            SELECT symbol, MAX(signal_time) AS latest_time
            FROM signal_history
            WHERE signal_time >= DATEADD(DAY, ?, SYSDATETIME())
              AND signal_score IS NOT NULL
            GROUP BY symbol
        ) latest ON sh.symbol = latest.symbol AND sh.signal_time = latest.latest_time
        WHERE sh.signal_score >= ?
        ORDER BY sh.signal_score DESC
        """
        return self.db.fetch_all(sql, (-days, min_score))

    def get_exit_candidates(self, score_drop_threshold: float = 15.0, days: int = 30) -> List[Dict]:
        """Return symbols where the current score has dropped >= threshold from their peak.
        These are profit-booking / exit candidates."""
        sql = """
        WITH ranked AS (
            SELECT symbol, signal_score, signal_type, signal_time,
                   ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY signal_time DESC) AS rn,
                   MAX(signal_score) OVER (
                       PARTITION BY symbol
                       ORDER BY signal_time
                       ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
                   ) AS peak_score
            FROM signal_history
            WHERE signal_time >= DATEADD(DAY, ?, SYSDATETIME())
              AND signal_score IS NOT NULL
        )
        SELECT symbol, signal_score AS current_score, peak_score,
               peak_score - signal_score AS score_drop, signal_type, signal_time
        FROM ranked
        WHERE rn = 1
          AND peak_score >= 15
          AND (peak_score - signal_score) >= ?
        ORDER BY score_drop DESC
        """
        return self.db.fetch_all(sql, (-days, score_drop_threshold))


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


class FinancialResultsModel:
    """Model for financial_results table — structured quarterly/annual P&L, balance sheet, cash flow."""

    # SQL Server DDL for the table (created lazily on first upsert if missing)
    _CREATE_SQL = """
    IF NOT EXISTS (
        SELECT 1 FROM INFORMATION_SCHEMA.TABLES
        WHERE TABLE_TYPE='BASE TABLE' AND TABLE_NAME='financial_results'
    )
    BEGIN
        CREATE TABLE financial_results (
            id                       INT PRIMARY KEY IDENTITY(1,1),
            symbol                   NVARCHAR(20) NOT NULL,
            bse_code                 INT,
            nse_symbol               NVARCHAR(20),
            msei_symbol              NVARCHAR(20),
            isin                     NVARCHAR(20),
            -- Classification
            type_of_company          NVARCHAR(50),        -- Main Board / SME Emerge / SME ITP
            class_of_security        NVARCHAR(50),        -- Equity / Preference
            presentation_currency    NVARCHAR(10),        -- INR / USD / etc.
            -- Period
            period_end               DATE NOT NULL,
            period_start             DATE,
            fiscal_year              INT,
            quarter                  NVARCHAR(10),        -- Q1 / Q2 / Q3 / Q4
            reporting_type           NVARCHAR(50),        -- Quarterly / Half Yearly / Annual
            reporting_quarter        NVARCHAR(50),        -- Fourth quarter / etc.
            reporting_unit           NVARCHAR(30),        -- crores / lakhs / etc. (from filing)
            -- Audit & governance
            audit_opinion            NVARCHAR(200),       -- full declaration text from filing
            -- Segment info
            segment_reporting        NVARCHAR(50),        -- Single segment / Multiple segment
            segment_description      NVARCHAR(200),       -- e.g. COMMERCIAL VEHICLE
            -- Cash flow
            cash_flow_type           NVARCHAR(50),        -- cash flow indirect / direct
            is_audited               BIT DEFAULT 0,
            is_standalone            BIT DEFAULT 1,
            board_meeting_date       DATE,
            -- P&L (quarterly / 3-month period)
            revenue_operations       DECIMAL(15,2),
            other_income             DECIMAL(15,2),
            total_income             DECIMAL(15,2),
            materials_cost           DECIMAL(15,2),
            purchases_stock          DECIMAL(15,2),
            inventory_change         DECIMAL(15,2),
            employee_cost            DECIMAL(15,2),
            finance_costs            DECIMAL(15,2),
            depreciation             DECIMAL(15,2),
            other_expenses           DECIMAL(15,2),
            total_expenses           DECIMAL(15,2),
            profit_before_exceptional DECIMAL(15,2),
            exceptional_items        DECIMAL(15,2),
            profit_before_tax        DECIMAL(15,2),
            current_tax              DECIMAL(15,2),
            deferred_tax             DECIMAL(15,2),
            total_tax                DECIMAL(15,2),
            net_profit               DECIMAL(15,2),
            other_comprehensive_income DECIMAL(15,2),
            total_comprehensive_income DECIMAL(15,2),
            -- EPS
            eps_basic                DECIMAL(10,2),
            eps_diluted              DECIMAL(10,2),
            eps_basic_annual         DECIMAL(10,2),
            -- Equity
            equity_share_capital     DECIMAL(15,2),
            face_value               DECIMAL(10,2),
            reserves                 DECIMAL(15,2),
            -- YTD / Annual P&L
            revenue_ytd              DECIMAL(15,2),
            net_profit_ytd           DECIMAL(15,2),
            profit_before_tax_ytd    DECIMAL(15,2),
            total_income_ytd         DECIMAL(15,2),
            other_income_ytd         DECIMAL(15,2),
            materials_cost_ytd       DECIMAL(15,2),
            employee_cost_ytd        DECIMAL(15,2),
            finance_costs_ytd        DECIMAL(15,2),
            depreciation_ytd         DECIMAL(15,2),
            total_expenses_ytd       DECIMAL(15,2),
            -- Balance Sheet
            ppe                      DECIMAL(15,2),
            non_current_assets       DECIMAL(15,2),
            inventories              DECIMAL(15,2),
            trade_receivables        DECIMAL(15,2),
            cash_equivalents         DECIMAL(15,2),
            current_assets           DECIMAL(15,2),
            total_assets             DECIMAL(15,2),
            other_equity             DECIMAL(15,2),
            total_equity             DECIMAL(15,2),
            borrowings_non_current   DECIMAL(15,2),
            non_current_liabilities  DECIMAL(15,2),
            borrowings_current       DECIMAL(15,2),
            current_liabilities      DECIMAL(15,2),
            total_liabilities        DECIMAL(15,2),
            total_borrowings         DECIMAL(15,2),
            -- Balance Sheet (additional line items)
            goodwill_intangibles     DECIMAL(15,2),       -- goodwill + intangibles
            cwip                     DECIMAL(15,2),       -- capital work in progress
            investments_nc           DECIMAL(15,2),       -- non-current investments
            loans_nc                 DECIMAL(15,2),       -- non-current loans
            deferred_tax_assets      DECIMAL(15,2),
            other_nc_assets          DECIMAL(15,2),
            investments_current      DECIMAL(15,2),
            loans_current            DECIMAL(15,2),
            other_current_assets     DECIMAL(15,2),
            minority_interest        DECIMAL(15,2),       -- non-controlling interest
            trade_payables           DECIMAL(15,2),
            other_current_liab       DECIMAL(15,2),
            provisions_current       DECIMAL(15,2),
            provisions_nc            DECIMAL(15,2),
            lease_liabilities        DECIMAL(15,2),
            -- Cash Flow
            operating_cashflow       DECIMAL(15,2),
            investing_cashflow       DECIMAL(15,2),
            financing_cashflow       DECIMAL(15,2),
            net_cash_change          DECIMAL(15,2),
            opening_cash             DECIMAL(15,2),
            closing_cash             DECIMAL(15,2),
            capex                    DECIMAL(15,2),
            -- Period metadata (for annualisation)
            period_months            INT,                  -- duration of reporting period in months
            annualization_factor     DECIMAL(6,4),         -- 12 / period_months
            -- Derived ratios
            operating_margin         DECIMAL(7,2),
            net_margin               DECIMAL(7,2),
            debt_to_equity           DECIMAL(10,3),
            ebitda                   DECIMAL(15,2),
            ebitda_margin            DECIMAL(7,2),
            current_ratio            DECIMAL(8,3),
            quick_ratio              DECIMAL(8,3),
            interest_coverage        DECIMAL(10,2),
            working_capital          DECIMAL(15,2),
            asset_turnover           DECIMAL(8,3),
            free_cash_flow           DECIMAL(15,2),
            roe                      DECIMAL(7,2),
            -- Source
            source_url               NVARCHAR(500),
            -- Metadata
            fetch_timestamp          DATETIME2 DEFAULT SYSDATETIME(),
            created_at               DATETIME2 DEFAULT SYSDATETIME(),
            updated_at               DATETIME2 DEFAULT SYSDATETIME(),
            CONSTRAINT uq_fin_results UNIQUE (symbol, period_end, is_standalone),
            CONSTRAINT fk_fin_results_symbol FOREIGN KEY (symbol) REFERENCES company_master(symbol)
        );
        CREATE INDEX idx_fin_results_symbol ON financial_results(symbol);
        CREATE INDEX idx_fin_results_period  ON financial_results(symbol, period_end DESC);
    END
    """

    # Columns we persist (all optional; only non-None values are written)
    _COLUMNS = [
        'bse_code', 'nse_symbol', 'msei_symbol', 'isin',
        'type_of_company', 'class_of_security', 'presentation_currency',
        'period_start', 'fiscal_year', 'quarter',
        'reporting_type', 'reporting_quarter', 'reporting_unit',
        'audit_opinion', 'segment_reporting', 'segment_description', 'cash_flow_type',
        'is_audited', 'is_standalone', 'board_meeting_date',
        'revenue_operations', 'other_income', 'total_income',
        'materials_cost', 'purchases_stock', 'inventory_change',
        'employee_cost', 'finance_costs', 'depreciation', 'other_expenses',
        'total_expenses', 'profit_before_exceptional', 'exceptional_items',
        'profit_before_tax', 'current_tax', 'deferred_tax', 'total_tax',
        'net_profit', 'other_comprehensive_income', 'total_comprehensive_income',
        'eps_basic', 'eps_diluted', 'eps_basic_annual',
        'equity_share_capital', 'face_value', 'reserves',
        'revenue_ytd', 'net_profit_ytd', 'profit_before_tax_ytd',
        'ppe', 'non_current_assets', 'inventories', 'trade_receivables',
        'cash_equivalents', 'current_assets', 'total_assets',
        'other_equity', 'total_equity',
        'borrowings_non_current', 'non_current_liabilities',
        'borrowings_current', 'current_liabilities', 'total_liabilities',
        'total_borrowings',
        'operating_cashflow', 'investing_cashflow', 'financing_cashflow',
        'net_cash_change', 'opening_cash', 'closing_cash', 'capex',
        'operating_margin', 'net_margin', 'debt_to_equity',
        'ebitda', 'ebitda_margin', 'current_ratio', 'quick_ratio',
        'interest_coverage', 'working_capital', 'asset_turnover',
        'free_cash_flow', 'roe',
        'period_months', 'annualization_factor',
        'total_income_ytd', 'other_income_ytd', 'materials_cost_ytd',
        'employee_cost_ytd', 'finance_costs_ytd', 'depreciation_ytd',
        'total_expenses_ytd',
        'goodwill_intangibles', 'cwip', 'investments_nc', 'loans_nc',
        'deferred_tax_assets', 'other_nc_assets', 'investments_current',
        'loans_current', 'other_current_assets', 'minority_interest',
        'trade_payables', 'other_current_liab', 'provisions_current',
        'provisions_nc', 'lease_liabilities',
        'source_url',
    ]

    def __init__(self, db: SQLServerConnection):
        self.db = db
        self._table_ensured = False

    # Columns added after initial schema creation — each entry is (name, DDL_fragment).
    # _ensure_table() will add them via ALTER TABLE if they don't yet exist.
    _MIGRATION_COLUMNS = [
        ('msei_symbol',           'NVARCHAR(20)'),
        ('isin',                  'NVARCHAR(20)'),
        ('type_of_company',       'NVARCHAR(50)'),
        ('class_of_security',     'NVARCHAR(50)'),
        ('presentation_currency', 'NVARCHAR(10)'),
        ('reporting_unit',        'NVARCHAR(30)'),
        ('audit_opinion',         'NVARCHAR(200)'),
        ('segment_reporting',     'NVARCHAR(50)'),
        ('segment_description',   'NVARCHAR(200)'),
        ('cash_flow_type',        'NVARCHAR(50)'),
        # YTD extras
        ('total_income_ytd',      'DECIMAL(15,2)'),
        ('other_income_ytd',      'DECIMAL(15,2)'),
        ('materials_cost_ytd',    'DECIMAL(15,2)'),
        ('employee_cost_ytd',     'DECIMAL(15,2)'),
        ('finance_costs_ytd',     'DECIMAL(15,2)'),
        ('depreciation_ytd',      'DECIMAL(15,2)'),
        ('total_expenses_ytd',    'DECIMAL(15,2)'),
        # Balance sheet extras
        ('goodwill_intangibles',  'DECIMAL(15,2)'),
        ('cwip',                  'DECIMAL(15,2)'),
        ('investments_nc',        'DECIMAL(15,2)'),
        ('loans_nc',              'DECIMAL(15,2)'),
        ('deferred_tax_assets',   'DECIMAL(15,2)'),
        ('other_nc_assets',       'DECIMAL(15,2)'),
        ('investments_current',   'DECIMAL(15,2)'),
        ('loans_current',         'DECIMAL(15,2)'),
        ('other_current_assets',  'DECIMAL(15,2)'),
        ('minority_interest',     'DECIMAL(15,2)'),
        ('trade_payables',        'DECIMAL(15,2)'),
        ('other_current_liab',    'DECIMAL(15,2)'),
        ('provisions_current',    'DECIMAL(15,2)'),
        ('provisions_nc',         'DECIMAL(15,2)'),
        ('lease_liabilities',     'DECIMAL(15,2)'),
        # Cash flow extras
        ('opening_cash',          'DECIMAL(15,2)'),
        ('closing_cash',          'DECIMAL(15,2)'),
        ('capex',                 'DECIMAL(15,2)'),
        # Period metadata
        ('period_months',         'INT'),
        ('annualization_factor',  'DECIMAL(6,4)'),
        # Extended derived ratios
        ('ebitda',                'DECIMAL(15,2)'),
        ('ebitda_margin',         'DECIMAL(7,2)'),
        ('current_ratio',         'DECIMAL(8,3)'),
        ('quick_ratio',           'DECIMAL(8,3)'),
        ('interest_coverage',     'DECIMAL(10,2)'),
        ('working_capital',       'DECIMAL(15,2)'),
        ('asset_turnover',        'DECIMAL(8,3)'),
        ('free_cash_flow',        'DECIMAL(15,2)'),
        ('roe',                   'DECIMAL(7,2)'),
    ]

    def _ensure_table(self):
        if self._table_ensured:
            return
        try:
            self.db.execute(self._CREATE_SQL)
            self.db.commit()
        except Exception as e:
            logger.error("Failed to ensure financial_results table: %s", e)
            self.db.rollback()
        # Add any new columns that didn't exist when the table was first created
        for col_name, col_ddl in self._MIGRATION_COLUMNS:
            try:
                exists = self.db.fetch_one(
                    "SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS "
                    "WHERE TABLE_NAME='financial_results' AND COLUMN_NAME=?",
                    (col_name,),
                )
                if not exists:
                    self.db.execute(
                        f"ALTER TABLE financial_results ADD {col_name} {col_ddl}"
                    )
                    self.db.commit()
                    logger.info("Migrated financial_results: added column %s %s", col_name, col_ddl)
            except Exception as e:
                logger.error("Migration failed for column %s: %s", col_name, e)
                self.db.rollback()
        self._table_ensured = True

    def upsert(self, symbol: str, data: Dict) -> bool:
        """
        Insert or update a quarterly financial result row.
        Uses (symbol, period_end, is_standalone) as the natural key.
        Always upgrades unaudited → audited when new data has is_audited=1.

        Returns True on success.
        """
        period_end = data.get('period_end')
        if not period_end or not symbol:
            logger.warning("FinancialResultsModel.upsert: missing symbol or period_end")
            return False

        self._ensure_table()
        is_standalone = data.get('is_standalone', 1)

        try:
            # Check for existing row
            existing = self.db.fetch_one(
                "SELECT id, is_audited FROM financial_results "
                "WHERE symbol=? AND period_end=? AND is_standalone=?",
                (symbol, period_end, is_standalone),
            )

            if existing:
                # Skip if we already have audited and incoming is unaudited
                if existing.get('is_audited') and not data.get('is_audited'):
                    logger.debug("FinancialResultsModel: skipping unaudited update for %s %s", symbol, period_end)
                    return True

                # Build UPDATE — skip natural key columns (handled in WHERE clause)
                _key_cols = {'symbol', 'period_end', 'is_standalone'}
                update_parts = []
                update_vals = []
                for col in self._COLUMNS:
                    if col in _key_cols:
                        continue
                    if col in data and data[col] is not None:
                        update_parts.append(f"{col}=?")
                        update_vals.append(data[col])
                update_parts.append("updated_at=SYSDATETIME()")
                update_vals += [symbol, period_end, is_standalone]
                sql = (f"UPDATE financial_results SET {', '.join(update_parts)} "
                       f"WHERE symbol=? AND period_end=? AND is_standalone=?")
                self.db.execute(sql, tuple(update_vals))
            else:
                # Build INSERT — skip natural key columns already added above
                _key_cols = {'symbol', 'period_end', 'is_standalone'}
                cols = ['symbol', 'period_end', 'is_standalone']
                vals = [symbol, period_end, is_standalone]
                for col in self._COLUMNS:
                    if col in _key_cols:
                        continue
                    if col in data and data[col] is not None:
                        cols.append(col)
                        vals.append(data[col])
                ph = ','.join(['?'] * len(cols))
                sql = f"INSERT INTO financial_results ({','.join(cols)}) VALUES ({ph})"
                self.db.execute(sql, tuple(vals))

            self.db.commit()
            logger.info("FinancialResultsModel: upserted %s %s (audited=%s)",
                        symbol, period_end, data.get('is_audited', 0))
            return True
        except Exception as e:
            logger.error("FinancialResultsModel.upsert failed for %s: %s", symbol, e)
            self.db.rollback()
            return False

    def get_latest(self, symbol: str, standalone_only: bool = True) -> Optional[Dict]:
        """Return most-recent financial result row for a symbol."""
        self._ensure_table()
        sa_filter = "AND is_standalone=1" if standalone_only else ""
        sql = f"""
        SELECT TOP 1 * FROM financial_results
        WHERE symbol=? {sa_filter}
        ORDER BY period_end DESC
        """
        try:
            return self.db.fetch_one(sql, (symbol,))
        except Exception as e:
            logger.debug("FinancialResultsModel.get_latest failed: %s", e)
            return None

    def get_last_n(self, symbol: str, n: int = 4, standalone_only: bool = True) -> List[Dict]:
        """Return last N quarterly results (for trend analysis)."""
        self._ensure_table()
        sa_filter = "AND is_standalone=1" if standalone_only else ""
        sql = f"""
        SELECT TOP {n} * FROM financial_results
        WHERE symbol=? {sa_filter}
        ORDER BY period_end DESC
        """
        try:
            return self.db.fetch_all(sql, (symbol,))
        except Exception as e:
            logger.debug("FinancialResultsModel.get_last_n failed: %s", e)
            return []


class ShareholdingHistoryModel:
    """
    Permanent shareholding pattern history — never archived/deleted.
    One row per (symbol, period_date). Sources: SHP_XBRL, IFIndAs, NSE_API, etc.
    New data for an existing period overwrites the old values (upsert).
    """

    _CREATE_SQL = """
    IF NOT EXISTS (
        SELECT 1 FROM INFORMATION_SCHEMA.TABLES
        WHERE TABLE_TYPE='BASE TABLE' AND TABLE_NAME='shareholding_history'
    )
    BEGIN
        CREATE TABLE shareholding_history (
            id           INT PRIMARY KEY IDENTITY(1,1),
            symbol       NVARCHAR(20)  NOT NULL,
            period_date  DATE          NOT NULL,
            promoter_pct DECIMAL(5,2),
            fii_pct      DECIMAL(5,2),
            dii_pct      DECIMAL(5,2),
            public_pct   DECIMAL(5,2),
            data_source  NVARCHAR(30)  NOT NULL DEFAULT 'UNKNOWN',
            source_url   NVARCHAR(500),
            created_at   DATETIME2     DEFAULT SYSDATETIME(),
            updated_at   DATETIME2     DEFAULT SYSDATETIME(),
            CONSTRAINT uq_shp_symbol_period UNIQUE (symbol, period_date)
        );
        CREATE INDEX idx_shp_symbol ON shareholding_history (symbol);
        CREATE INDEX idx_shp_symbol_date ON shareholding_history (symbol, period_date DESC);
    END
    """

    def __init__(self, db: SQLServerConnection):
        self.db = db
        self._table_ensured = False

    def _ensure_table(self):
        if self._table_ensured:
            return
        try:
            self.db.execute(self._CREATE_SQL)
            self.db.commit()
        except Exception as e:
            logger.warning("ShareholdingHistoryModel._ensure_table: %s", e)
            self.db.rollback()
        self._table_ensured = True

    def upsert(self, symbol: str, period_date, promoter_pct=None,
               fii_pct=None, dii_pct=None, data_source: str = 'UNKNOWN',
               source_url: str = None) -> bool:
        """
        Insert or update shareholding data for (symbol, period_date).
        Derives public_pct = 100 - promoter - fii - dii when all three are present.
        Returns True on success.
        """
        if not symbol or not period_date:
            return False
        # Skip if all values are None or zero
        if promoter_pct is None and fii_pct is None and dii_pct is None:
            return False

        self._ensure_table()

        # Derive public_pct
        public_pct = None
        if promoter_pct is not None and fii_pct is not None and dii_pct is not None:
            val = 100.0 - float(promoter_pct) - float(fii_pct) - float(dii_pct)
            public_pct = round(max(0.0, val), 2)

        try:
            existing = self.db.fetch_one(
                "SELECT id FROM shareholding_history WHERE symbol=? AND period_date=?",
                (symbol, period_date),
            )
            if existing:
                parts, vals = [], []
                for col, val in [('promoter_pct', promoter_pct), ('fii_pct', fii_pct),
                                  ('dii_pct', dii_pct), ('public_pct', public_pct),
                                  ('data_source', data_source), ('source_url', source_url)]:
                    if val is not None:
                        parts.append(f"{col}=?")
                        vals.append(val)
                parts.append("updated_at=SYSDATETIME()")
                vals += [symbol, period_date]
                self.db.execute(
                    f"UPDATE shareholding_history SET {', '.join(parts)} "
                    f"WHERE symbol=? AND period_date=?",
                    tuple(vals),
                )
            else:
                cols = ['symbol', 'period_date', 'data_source']
                vals = [symbol, period_date, data_source]
                for col, val in [('promoter_pct', promoter_pct), ('fii_pct', fii_pct),
                                  ('dii_pct', dii_pct), ('public_pct', public_pct),
                                  ('source_url', source_url)]:
                    if val is not None:
                        cols.append(col)
                        vals.append(val)
                ph = ','.join(['?'] * len(cols))
                self.db.execute(
                    f"INSERT INTO shareholding_history ({','.join(cols)}) VALUES ({ph})",
                    tuple(vals),
                )
            self.db.commit()
            logger.debug("ShareholdingHistoryModel: upserted %s %s src=%s", symbol, period_date, data_source)
            return True
        except Exception as e:
            logger.error("ShareholdingHistoryModel.upsert failed for %s %s: %s", symbol, period_date, e)
            self.db.rollback()
            return False

    def get_latest_n(self, symbol: str, n: int = 2) -> List[Dict]:
        """Return the N most-recent distinct quarter rows for a symbol."""
        self._ensure_table()
        try:
            return self.db.fetch_all(
                f"SELECT TOP {n} * FROM shareholding_history "
                f"WHERE symbol=? ORDER BY period_date DESC",
                (symbol,),
            )
        except Exception as e:
            logger.debug("ShareholdingHistoryModel.get_latest_n failed: %s", e)
            return []

    def get_all(self, symbol: str) -> List[Dict]:
        """Return all rows for a symbol ordered chronologically."""
        self._ensure_table()
        try:
            return self.db.fetch_all(
                "SELECT * FROM shareholding_history WHERE symbol=? ORDER BY period_date ASC",
                (symbol,),
            )
        except Exception as e:
            logger.debug("ShareholdingHistoryModel.get_all failed: %s", e)
            return []


class UpcomingEventsModel:
    """Persistent store for corporate event announcements (board meetings, dividends, etc.).
    Separate from raw_5min_snapshots so the 7-day retention doesn't delete future events.
    Records are cleaned up once the event date has passed (via daily cleanup job)."""

    # Columns accepted by add_event()
    VALID_COLUMNS = {
        'raw_snapshot_id', 'title', 'description', 'filing_category',
        'pub_date', 'event_date', 'event_time', 'event_end_time', 'dividend_ex_date',
        'link', 'corporate_action', 'source_file', 'filing_content',
    }

    # Filing categories that belong in this table
    EVENT_CATEGORIES = (
        'Board Meeting', 'Board Meeting - Key Agenda',
        'Financial Results', 'Financial Results - Profit/Growth', 'Financial Results - Loss/Decline',
        'Dividend', 'Dividend - Final', 'Dividend - Interim',
        'Analyst/Investor Meet', 'Stock Split', 'Stock Split/Bonus', 'Buyback',
        'General Meeting',
    )

    def __init__(self, db: SQLServerConnection):
        self.db = db
        self._ensure_table()

    def _ensure_table(self):
        """Create the table if it doesn't exist yet (idempotent)."""
        try:
            self.db.execute("""
                IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME='upcoming_events')
                CREATE TABLE upcoming_events (
                    id INT PRIMARY KEY IDENTITY(1,1),
                    raw_snapshot_id INT,
                    symbol NVARCHAR(20) NOT NULL,
                    title NVARCHAR(MAX),
                    description NVARCHAR(MAX),
                    filing_category NVARCHAR(100),
                    pub_date DATETIME2,
                    event_date DATE,
                    event_time NVARCHAR(20),
                    event_end_time NVARCHAR(20),
                    dividend_ex_date DATE,
                    link NVARCHAR(500),
                    corporate_action NVARCHAR(MAX),
                    source_file NVARCHAR(200),
                    filing_content NVARCHAR(MAX),
                    created_at DATETIME2 DEFAULT SYSDATETIME()
                )
            """)
            self.db.execute("""
                IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_upcoming_symbol')
                CREATE INDEX idx_upcoming_symbol ON upcoming_events(symbol)
            """)
            self.db.execute("""
                IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_upcoming_event_date')
                CREATE INDEX idx_upcoming_event_date ON upcoming_events(event_date)
            """)
            self.db.execute("""
                IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_upcoming_pub_date')
                CREATE INDEX idx_upcoming_pub_date ON upcoming_events(pub_date)
            """)
            self.db.commit()
        except Exception as e:
            logger.warning("UpcomingEventsModel._ensure_table: %s", e)

    def add_event(self, symbol: str, **fields) -> int:
        """Insert an event record. Skips duplicates by (symbol, link). Returns -1 if duplicate."""
        link = fields.get('link', '')
        if link:
            dup = self.db.execute(
                "SELECT TOP 1 1 FROM upcoming_events WHERE symbol=? AND link=?",
                (symbol, link),
            )
            if dup.fetchone():
                return -1

        columns = ['symbol']
        values = [symbol]
        for k, v in fields.items():
            if k in self.VALID_COLUMNS:
                columns.append(k)
                values.append(v)

        placeholders = ','.join(['?'] * len(columns))
        sql = f"INSERT INTO upcoming_events ({','.join(columns)}) VALUES ({placeholders})"
        cur = self.db.execute(sql, tuple(values))
        self.db.commit()
        logger.debug("UpcomingEventsModel: inserted event for %s (%s)", symbol, fields.get('filing_category'))
        return cur.rowcount

    def cleanup_past_events(self) -> int:
        """Delete events that occurred more than 10 days ago.
        Records with no date are kept for 6 months from pub_date as a fallback."""
        try:
            cur = self.db.execute(
                """DELETE FROM upcoming_events
                   WHERE
                     -- Event date passed more than 10 days ago
                     (event_date IS NOT NULL AND event_date < DATEADD(day, -10, CAST(SYSDATETIME() AS DATE)))
                     -- No event_date, but dividend ex-date passed more than 10 days ago
                     OR (event_date IS NULL AND dividend_ex_date IS NOT NULL
                         AND dividend_ex_date < DATEADD(day, -10, CAST(SYSDATETIME() AS DATE)))
                     -- Neither date extracted — keep 6 months from pub_date
                     OR (event_date IS NULL AND dividend_ex_date IS NULL
                         AND pub_date IS NOT NULL AND pub_date < DATEADD(month, -6, SYSDATETIME()))"""
            )
            self.db.commit()
            return cur.rowcount
        except Exception as e:
            logger.error("UpcomingEventsModel.cleanup_past_events failed: %s", e)
            self.db.rollback()
            return 0


class EodPricesModel:
    """End-of-day OHLCV + delivery data downloaded from NSE Bhavcopy.
    One row per (symbol, trade_date).  90-day rolling window retained."""

    def __init__(self, db: SQLServerConnection):
        self.db = db
        self._ensure_table()

    def _ensure_table(self):
        try:
            self.db.execute("""
                IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME='eod_prices')
                CREATE TABLE eod_prices (
                    id               INT IDENTITY(1,1) PRIMARY KEY,
                    symbol           NVARCHAR(20)   NOT NULL,
                    trade_date       DATE           NOT NULL,
                    open_price       DECIMAL(15,2),
                    high_price       DECIMAL(15,2),
                    low_price        DECIMAL(15,2),
                    close_price      DECIMAL(15,2),
                    prev_close       DECIMAL(15,2),
                    pct_change       DECIMAL(8,4),
                    volume           BIGINT,
                    trades           INT,
                    turnover_crores  DECIMAL(15,4),
                    deliverable_qty  BIGINT,
                    delivery_pct     DECIMAL(8,4),
                    week52_high      DECIMAL(15,2),
                    week52_low       DECIMAL(15,2),
                    created_at       DATETIME2 DEFAULT SYSDATETIME(),
                    CONSTRAINT uq_eod_symbol_date UNIQUE (symbol, trade_date)
                )
            """)
            self.db.execute("""
                IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_eod_symbol')
                CREATE INDEX idx_eod_symbol ON eod_prices(symbol)
            """)
            self.db.execute("""
                IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_eod_trade_date')
                CREATE INDEX idx_eod_trade_date ON eod_prices(trade_date)
            """)
            self.db.commit()
        except Exception as e:
            logger.warning("EodPricesModel._ensure_table: %s", e)

    def upsert(self, rows: list) -> int:
        """Bulk upsert a list of row dicts.  Returns number of rows processed."""
        _BATCH = 200  # commit every N rows to limit data loss if a rollback is needed
        inserted = 0
        pending = 0
        for r in rows:
            try:
                self.db.execute("""
                    MERGE eod_prices AS t
                    USING (VALUES (?, ?)) AS s (symbol, trade_date)
                      ON t.symbol = s.symbol AND t.trade_date = s.trade_date
                    WHEN MATCHED THEN UPDATE SET
                        open_price      = ?, high_price      = ?, low_price       = ?,
                        close_price     = ?, prev_close      = ?, pct_change      = ?,
                        volume          = ?, trades          = ?, turnover_crores = ?,
                        deliverable_qty = ?, delivery_pct    = ?,
                        week52_high     = ?, week52_low      = ?
                    WHEN NOT MATCHED THEN INSERT
                        (symbol, trade_date, open_price, high_price, low_price,
                         close_price, prev_close, pct_change, volume, trades,
                         turnover_crores, deliverable_qty, delivery_pct,
                         week52_high, week52_low)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """, (
                    r['symbol'], r['trade_date'],
                    r.get('open_price'),  r.get('high_price'),  r.get('low_price'),
                    r.get('close_price'), r.get('prev_close'),  r.get('pct_change'),
                    r.get('volume'),      r.get('trades'),       r.get('turnover_crores'),
                    r.get('deliverable_qty'), r.get('delivery_pct'),
                    r.get('week52_high'), r.get('week52_low'),
                    # INSERT values
                    r['symbol'], r['trade_date'],
                    r.get('open_price'),  r.get('high_price'),  r.get('low_price'),
                    r.get('close_price'), r.get('prev_close'),  r.get('pct_change'),
                    r.get('volume'),      r.get('trades'),       r.get('turnover_crores'),
                    r.get('deliverable_qty'), r.get('delivery_pct'),
                    r.get('week52_high'), r.get('week52_low'),
                ))
                inserted += 1
                pending += 1
                if pending >= _BATCH:
                    self.db.commit()
                    pending = 0
            except Exception as e:
                logger.debug("EodPricesModel.upsert row failed (%s %s): %s",
                             r.get('symbol'), r.get('trade_date'), e)
                # Rollback to clear any doomed transaction state (e.g. error 3971)
                # so subsequent rows can proceed in a fresh transaction.
                try:
                    self.db.rollback()
                except Exception:
                    pass
                pending = 0
        if pending > 0:
            self.db.commit()
        return inserted

    def get_recent(self, symbol: str, days: int = 60) -> List[Dict]:
        """Return up to `days` trading days of EOD data for `symbol`, newest first."""
        try:
            return self.db.fetch_all("""
                SELECT TOP (?) symbol, trade_date, open_price, high_price, low_price,
                       close_price, prev_close, pct_change, volume, trades,
                       turnover_crores, deliverable_qty, delivery_pct,
                       week52_high, week52_low
                FROM eod_prices
                WHERE symbol = ?
                ORDER BY trade_date DESC
            """, (days, symbol)) or []
        except Exception as e:
            logger.warning("EodPricesModel.get_recent failed for %s: %s", symbol, e)
            return []

    def latest_date(self) -> Optional[str]:
        """Return the most recent trade_date as a string (YYYY-MM-DD), or None."""
        try:
            row = self.db.fetch_one("SELECT MAX(trade_date) AS d FROM eod_prices")
            return str(row['d']) if row and row.get('d') else None
        except Exception:
            return None

    def cleanup_old(self, days: int = 90) -> int:
        """Delete rows older than `days` trading days. Returns rows deleted."""
        try:
            cur = self.db.execute(
                "DELETE FROM eod_prices WHERE trade_date < DATEADD(DAY, ?, CAST(SYSDATETIME() AS DATE))",
                (-days,)
            )
            self.db.commit()
            return cur.rowcount if cur else 0
        except Exception as e:
            logger.error("EodPricesModel.cleanup_old failed: %s", e)
            self.db.rollback()
            return 0


class EodPricesHistoryModel:
    """Historical EOD prices — same schema as eod_prices but for data older than 5 years.
    Rows are moved here by the nightly archival job."""

    def __init__(self, db: SQLServerConnection):
        self.db = db
        self._ensure_table()

    def _ensure_table(self):
        try:
            self.db.execute("""
                IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME='eod_prices_history')
                CREATE TABLE eod_prices_history (
                    id               INT IDENTITY(1,1) PRIMARY KEY,
                    symbol           NVARCHAR(20)   NOT NULL,
                    trade_date       DATE           NOT NULL,
                    open_price       DECIMAL(15,2),
                    high_price       DECIMAL(15,2),
                    low_price        DECIMAL(15,2),
                    close_price      DECIMAL(15,2),
                    prev_close       DECIMAL(15,2),
                    pct_change       DECIMAL(8,4),
                    volume           BIGINT,
                    trades           INT,
                    turnover_crores  DECIMAL(15,4),
                    deliverable_qty  BIGINT,
                    delivery_pct     DECIMAL(8,4),
                    week52_high      DECIMAL(15,2),
                    week52_low       DECIMAL(15,2),
                    created_at       DATETIME2 DEFAULT SYSDATETIME(),
                    archived_at      DATETIME2 DEFAULT SYSDATETIME(),
                    CONSTRAINT uq_eod_hist_symbol_date UNIQUE (symbol, trade_date)
                )
            """)
            self.db.execute("""
                IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_eod_hist_symbol')
                CREATE INDEX idx_eod_hist_symbol ON eod_prices_history(symbol)
            """)
            self.db.execute("""
                IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_eod_hist_trade_date')
                CREATE INDEX idx_eod_hist_trade_date ON eod_prices_history(trade_date)
            """)
            self.db.commit()
        except Exception as e:
            logger.warning("EodPricesHistoryModel._ensure_table: %s", e)

    def archive_old_records(self, years: int = 5) -> int:
        """Move records older than `years` years from eod_prices into eod_prices_history.
        Uses a MERGE so duplicates are silently skipped. Returns rows archived."""
        cutoff_sql = "DATEADD(YEAR, ?, CAST(SYSDATETIME() AS DATE))"
        try:
            # 1. INSERT into history (skip if already exists)
            merge_sql = f"""
                MERGE eod_prices_history AS t
                USING (
                    SELECT symbol, trade_date, open_price, high_price, low_price,
                           close_price, prev_close, pct_change, volume, trades,
                           turnover_crores, deliverable_qty, delivery_pct,
                           week52_high, week52_low, created_at
                    FROM eod_prices
                    WHERE trade_date < {cutoff_sql}
                ) AS s ON t.symbol = s.symbol AND t.trade_date = s.trade_date
                WHEN NOT MATCHED THEN INSERT
                    (symbol, trade_date, open_price, high_price, low_price,
                     close_price, prev_close, pct_change, volume, trades,
                     turnover_crores, deliverable_qty, delivery_pct,
                     week52_high, week52_low, created_at, archived_at)
                VALUES (s.symbol, s.trade_date, s.open_price, s.high_price, s.low_price,
                        s.close_price, s.prev_close, s.pct_change, s.volume, s.trades,
                        s.turnover_crores, s.deliverable_qty, s.delivery_pct,
                        s.week52_high, s.week52_low, s.created_at, SYSDATETIME());
            """
            self.db.execute(merge_sql, (-years,))
            self.db.commit()

            # 2. DELETE from eod_prices
            del_cur = self.db.execute(
                f"DELETE FROM eod_prices WHERE trade_date < {cutoff_sql}",
                (-years,)
            )
            self.db.commit()
            archived = del_cur.rowcount if del_cur else 0
            if archived:
                logger.info("Archived %d EOD rows older than %d years to eod_prices_history", archived, years)
            return archived
        except Exception as e:
            logger.error("EodPricesHistoryModel.archive_old_records failed: %s", e)
            self.db.rollback()
            return 0

    def get_recent(self, symbol: str, days: int = 252) -> List[Dict]:
        """Return historical EOD rows for a symbol (newest first)."""
        try:
            return self.db.fetch_all("""
                SELECT TOP (?) symbol, trade_date, open_price, high_price, low_price,
                       close_price, prev_close, pct_change, volume, trades,
                       turnover_crores, deliverable_qty, delivery_pct,
                       week52_high, week52_low
                FROM eod_prices_history
                WHERE symbol = ?
                ORDER BY trade_date DESC
            """, (days, symbol)) or []
        except Exception as e:
            logger.warning("EodPricesHistoryModel.get_recent failed for %s: %s", symbol, e)
            return []


class CorporateActionsModel:
    """Corporate actions parsed from NSE/BSE RSS feeds.
    Tracks splits, bonuses, dividends, buybacks, rights issues, etc.
    One row per (symbol, ex_date, action_type, exchange) — idempotent upsert."""

    # Canonical action type constants
    SPLIT   = 'SPLIT'
    BONUS   = 'BONUS'
    DIVIDEND = 'DIVIDEND'
    BUYBACK  = 'BUYBACK'
    RIGHTS   = 'RIGHTS'
    OTHER    = 'OTHER'

    def __init__(self, db: SQLServerConnection):
        self.db = db
        self._ensure_table()

    def _ensure_table(self):
        try:
            self.db.execute("""
                IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME='corporate_actions')
                CREATE TABLE corporate_actions (
                    id               INT IDENTITY(1,1) PRIMARY KEY,
                    symbol           NVARCHAR(20)  NOT NULL,
                    exchange         NVARCHAR(5)   NOT NULL,
                    ex_date          DATE          NOT NULL,
                    record_date      DATE,
                    action_type      NVARCHAR(30)  NOT NULL,
                    purpose_raw      NVARCHAR(500),
                    -- Split specific
                    from_face_value  DECIMAL(10,2),
                    to_face_value    DECIMAL(10,2),
                    split_ratio      DECIMAL(10,4),
                    -- Bonus specific
                    bonus_ratio      NVARCHAR(20),
                    -- Dividend specific
                    dividend_amount  DECIMAL(10,2),
                    -- Source tracking
                    source_file      NVARCHAR(500),
                    parsed_at        DATETIME2 DEFAULT SYSDATETIME(),
                    created_at       DATETIME2 DEFAULT SYSDATETIME(),
                    CONSTRAINT uq_corp_action UNIQUE (symbol, ex_date, action_type, exchange)
                )
            """)
            self.db.execute("""
                IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_corp_action_symbol')
                CREATE INDEX idx_corp_action_symbol ON corporate_actions(symbol)
            """)
            self.db.execute("""
                IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_corp_action_ex_date')
                CREATE INDEX idx_corp_action_ex_date ON corporate_actions(ex_date)
            """)
            self.db.execute("""
                IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_corp_action_type')
                CREATE INDEX idx_corp_action_type ON corporate_actions(action_type)
            """)
            self.db.commit()
        except Exception as e:
            logger.warning("CorporateActionsModel._ensure_table: %s", e)

    def upsert(self, rows: list) -> int:
        """Bulk upsert corporate action rows. Returns number of rows processed."""
        inserted = 0
        for r in rows:
            try:
                self.db.execute("""
                    MERGE corporate_actions AS t
                    USING (VALUES (?, ?, ?, ?)) AS s (symbol, ex_date, action_type, exchange)
                      ON t.symbol = s.symbol AND t.ex_date = s.ex_date
                         AND t.action_type = s.action_type AND t.exchange = s.exchange
                    WHEN MATCHED THEN UPDATE SET
                        record_date     = ?,
                        purpose_raw     = ?,
                        from_face_value = ?,
                        to_face_value   = ?,
                        split_ratio     = ?,
                        bonus_ratio     = ?,
                        dividend_amount = ?,
                        source_file     = ?,
                        parsed_at       = SYSDATETIME()
                    WHEN NOT MATCHED THEN INSERT
                        (symbol, exchange, ex_date, record_date, action_type, purpose_raw,
                         from_face_value, to_face_value, split_ratio,
                         bonus_ratio, dividend_amount, source_file)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """, (
                    r['symbol'], r['ex_date'], r['action_type'], r['exchange'],
                    # UPDATE values
                    r.get('record_date'), r.get('purpose_raw'),
                    r.get('from_face_value'), r.get('to_face_value'), r.get('split_ratio'),
                    r.get('bonus_ratio'), r.get('dividend_amount'), r.get('source_file'),
                    # INSERT values
                    r['symbol'], r['exchange'], r['ex_date'], r.get('record_date'),
                    r['action_type'], r.get('purpose_raw'),
                    r.get('from_face_value'), r.get('to_face_value'), r.get('split_ratio'),
                    r.get('bonus_ratio'), r.get('dividend_amount'), r.get('source_file'),
                ))
                inserted += 1
            except Exception as e:
                logger.debug("CorporateActionsModel.upsert row failed (%s %s %s): %s",
                             r.get('symbol'), r.get('ex_date'), r.get('action_type'), e)
        if inserted:
            self.db.commit()
        return inserted

    def get_splits_for_symbol(self, symbol: str) -> List[Dict]:
        """Return all split events for a symbol ordered by ex_date desc."""
        try:
            return self.db.fetch_all("""
                SELECT symbol, exchange, ex_date, record_date, action_type,
                       from_face_value, to_face_value, split_ratio, purpose_raw
                FROM corporate_actions
                WHERE symbol = ? AND action_type = 'SPLIT'
                ORDER BY ex_date DESC
            """, (symbol,)) or []
        except Exception as e:
            logger.warning("CorporateActionsModel.get_splits_for_symbol failed: %s", e)
            return []

    def get_recent(self, days: int = 30, action_type: str = None) -> List[Dict]:
        """Get corporate actions from last N days, optionally filtered by type."""
        try:
            if action_type:
                return self.db.fetch_all("""
                    SELECT * FROM corporate_actions
                    WHERE ex_date >= DATEADD(DAY, ?, CAST(SYSDATETIME() AS DATE))
                      AND action_type = ?
                    ORDER BY ex_date DESC
                """, (-days, action_type)) or []
            return self.db.fetch_all("""
                SELECT * FROM corporate_actions
                WHERE ex_date >= DATEADD(DAY, ?, CAST(SYSDATETIME() AS DATE))
                ORDER BY ex_date DESC
            """, (-days,)) or []
        except Exception as e:
            logger.warning("CorporateActionsModel.get_recent failed: %s", e)
            return []


class DatabaseInitializer:
    """Database initialization and setup"""

    def __init__(self, db: SQLServerConnection):
        self.db = db

    def initialize(self):
        """Initialize database (creates tables if needed).
        Also ensures optional extension tables (e.g. financial_results) exist."""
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

            # Ensure extension tables exist (idempotent)
            fin_model = FinancialResultsModel(self.db)
            fin_model._ensure_table()
            shp_model = ShareholdingHistoryModel(self.db)
            shp_model._ensure_table()
            evt_model = UpcomingEventsModel(self.db)
            evt_model._ensure_table()
            eod_model = EodPricesModel(self.db)
            eod_model._ensure_table()
            eod_hist_model = EodPricesHistoryModel(self.db)
            eod_hist_model._ensure_table()
            corp_model = CorporateActionsModel(self.db)
            corp_model._ensure_table()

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