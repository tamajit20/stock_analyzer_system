"""
Database Models and Operations
Handles all database interactions for Stock Analyzer System
"""

import sqlite3
from pathlib import Path
from datetime import datetime, timedelta
from typing import List, Dict, Optional, Tuple
import json
import logging

from config import DATABASE_CONFIG, DATABASE_PATH

logger = logging.getLogger(__name__)


class DatabaseConnection:
    """Manage SQLite database connections"""

    def __init__(self, db_path: Path = DATABASE_PATH):
        self.db_path = db_path
        self.connection = None

    def connect(self):
        """Establish database connection with configuration"""
        try:
            self.connection = sqlite3.connect(
                self.db_path,
                timeout=DATABASE_CONFIG["connection_timeout"],
                check_same_thread=DATABASE_CONFIG["check_same_thread"],
            )
            self.connection.row_factory = sqlite3.Row

            # Apply pragmas
            cursor = self.connection.cursor()
            cursor.execute(f"PRAGMA journal_mode={DATABASE_CONFIG['pragma_journal_mode']}")
            cursor.execute(f"PRAGMA synchronous={DATABASE_CONFIG['pragma_synchronous']}")
            cursor.execute(f"PRAGMA cache_size={DATABASE_CONFIG['pragma_cache_size']}")
            cursor.execute(f"PRAGMA foreign_keys={1 if DATABASE_CONFIG['pragma_foreign_keys'] else 0}")
            cursor.close()

            logger.info("Database connection established")
            return self.connection
        except Exception as e:
            logger.error(f"Database connection failed: {e}")
            raise

    def close(self):
        """Close database connection"""
        if self.connection:
            self.connection.close()
            logger.info("Database connection closed")

    def execute(self, sql: str, params: Tuple = ()) -> sqlite3.Cursor:
        """Execute SQL query"""
        try:
            cursor = self.connection.cursor()
            cursor.execute(sql, params)
            return cursor
        except Exception as e:
            logger.error(f"SQL execution error: {e}\nSQL: {sql}")
            raise

    def commit(self):
        """Commit transaction"""
        self.connection.commit()

    def rollback(self):
        """Rollback transaction"""
        self.connection.rollback()


class FileManifestModel:
    """Model for file_manifest table"""

    def __init__(self, db: DatabaseConnection):
        self.db = db

    def add_or_update(
        self,
        file_path: str,
        file_name: str,
        file_size: int,
        md5_hash: str,
        status: str = "NEW",
        record_count: int = 0,
    ) -> int:
        """Add or update file manifest"""
        sql = """
            INSERT INTO file_manifest 
            (file_path, file_name, file_size, md5_hash, processing_status, record_count, last_sync_time)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(file_path) DO UPDATE SET
                file_size=excluded.file_size,
                md5_hash=excluded.md5_hash,
                processing_status=excluded.processing_status,
                last_sync_time=excluded.last_sync_time,
                updated_at=CURRENT_TIMESTAMP
        """
        cursor = self.db.execute(
            sql,
            (file_path, file_name, file_size, md5_hash, status, record_count, datetime.now()),
        )
        self.db.commit()
        return cursor.lastrowid

    def get_by_path(self, file_path: str) -> Optional[Dict]:
        """Get manifest entry by file path"""
        sql = "SELECT * FROM file_manifest WHERE file_path = ?"
        cursor = self.db.execute(sql, (file_path,))
        row = cursor.fetchone()
        return dict(row) if row else None

    def get_all(self) -> List[Dict]:
        """Get all manifest entries"""
        sql = "SELECT * FROM file_manifest ORDER BY last_sync_time DESC"
        cursor = self.db.execute(sql)
        return [dict(row) for row in cursor.fetchall()]

    def update_position(self, file_path: str, last_position: int):
        """Update position for incremental files"""
        sql = """
            UPDATE file_manifest 
            SET last_position = ?, last_processed_time = CURRENT_TIMESTAMP
            WHERE file_path = ?
        """
        self.db.execute(sql, (last_position, file_path))
        self.db.commit()


class CompanyModel:
    """Model for company_master table"""

    def __init__(self, db: DatabaseConnection):
        self.db = db

    def add_or_update(
        self,
        symbol: str,
        company_name: str,
        sector: str = None,
        industry: str = None,
        market_cap_crores: float = None,
        exchange: str = None,
    ) -> int:
        """Add or update company"""
        sql = """
            INSERT INTO company_master 
            (symbol, company_name, sector, industry, market_cap_crores, exchange)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(symbol) DO UPDATE SET
                company_name=excluded.company_name,
                sector=excluded.sector,
                industry=excluded.industry,
                market_cap_crores=excluded.market_cap_crores,
                exchange=excluded.exchange,
                updated_at=CURRENT_TIMESTAMP
        """
        cursor = self.db.execute(sql, (symbol, company_name, sector, industry, market_cap_crores, exchange))
        self.db.commit()
        return cursor.lastrowid

    def get_by_symbol(self, symbol: str) -> Optional[Dict]:
        """Get company by symbol"""
        sql = "SELECT * FROM company_master WHERE symbol = ?"
        cursor = self.db.execute(sql, (symbol,))
        row = cursor.fetchone()
        return dict(row) if row else None

    def get_all_active(self) -> List[str]:
        """Get all active company symbols"""
        sql = "SELECT symbol FROM company_master WHERE is_active = 1 ORDER BY symbol"
        cursor = self.db.execute(sql)
        return [row["symbol"] for row in cursor.fetchall()]


class SnapshotModel:
    """Model for raw_5min_snapshots and latest_snapshot"""

    def __init__(self, db: DatabaseConnection):
        self.db = db

    def add_snapshot(
        self,
        symbol: str,
        fetch_timestamp: datetime,
        **metrics,
    ) -> int:
        """Add 5-minute snapshot (skips duplicates by symbol+link+description)"""
        link = metrics.get('link', '')
        description = metrics.get('description', '')
        if link or description:
            dup_sql = "SELECT 1 FROM raw_5min_snapshots WHERE symbol=? AND link=? AND description=? LIMIT 1"
            if self.db.execute(dup_sql, (symbol, link, description)).fetchone():
                return -1  # duplicate, skip

        columns = [
            "symbol",
            "fetch_timestamp",
        ] + list(metrics.keys())
        placeholders = ",".join(["?"] * len(columns))
        values = [symbol, fetch_timestamp] + list(metrics.values())

        sql = f"INSERT INTO raw_5min_snapshots ({','.join(columns)}) VALUES ({placeholders})"
        cursor = self.db.execute(sql, values)
        self.db.commit()
        return cursor.lastrowid

    def get_recent(self, symbol: str, hours: int = 24) -> List[Dict]:
        """Get recent snapshots for a symbol"""
        sql = """
            SELECT * FROM raw_5min_snapshots 
            WHERE symbol = ? AND fetch_timestamp > datetime('now', '-' || ? || ' hours')
            ORDER BY fetch_timestamp DESC
        """
        cursor = self.db.execute(sql, (symbol, hours))
        return [dict(row) for row in cursor.fetchall()]

    def update_latest_snapshot(
        self, symbol: str, score: float, signal_type: str = None, metrics: Dict = None
    ):
        """Update latest snapshot cache"""
        sql = """
            INSERT INTO latest_snapshot 
            (symbol, last_fetch, last_update, latest_signal_score, latest_signal_time)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(symbol) DO UPDATE SET
                last_update=excluded.last_update,
                latest_signal_score=excluded.latest_signal_score,
                latest_signal_time=excluded.latest_signal_time
        """
        self.db.execute(sql, (symbol, datetime.now(), datetime.now(), score, datetime.now()))
        self.db.commit()

    def cleanup_old_snapshots(self, days: int = 7):
        """Delete old raw snapshots"""
        sql = "DELETE FROM raw_5min_snapshots WHERE fetch_timestamp < datetime('now', '-' || ? || ' days')"
        cursor = self.db.execute(sql, (days,))
        self.db.commit()
        return cursor.rowcount


class SignalModel:
    """Model for signal_history table"""

    def __init__(self, db: DatabaseConnection):
        self.db = db

    def add_signal(
        self,
        symbol: str,
        score: float,
        signal_type: str,
        triggers: Dict,
        prediction: str = None,
        timeline: str = None,
    ) -> int:
        """Add new signal"""
        sql = """
            INSERT INTO signal_history 
            (symbol, signal_time, signal_score, signal_type, triggers, prediction, timeline)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """
        triggers_json = json.dumps(triggers)
        cursor = self.db.execute(
            sql,
            (symbol, datetime.now(), score, signal_type, triggers_json, prediction, timeline),
        )
        self.db.commit()
        return cursor.lastrowid

    def get_recent_signals(self, symbol: str, hours: int = 24) -> List[Dict]:
        """Get recent signals for a stock"""
        sql = """
            SELECT * FROM signal_history 
            WHERE symbol = ? AND signal_time > datetime('now', '-' || ? || ' hours')
            ORDER BY signal_time DESC
        """
        cursor = self.db.execute(sql, (symbol, hours))
        return [dict(row) for row in cursor.fetchall()]

    def get_signal_statistics(self, days: int = 30) -> Dict:
        """Get signal statistics"""
        sql = """
            SELECT 
                signal_type,
                COUNT(*) as count,
                AVG(signal_score) as avg_score,
                COUNT(CASE WHEN alert_sent = 1 THEN 1 END) as alerts_sent
            FROM signal_history
            WHERE signal_time > datetime('now', '-' || ? || ' days')
            GROUP BY signal_type
        """
        cursor = self.db.execute(sql, (days,))
        return {row["signal_type"]: dict(row) for row in cursor.fetchall()}


class AlertModel:
    """Model for alert_log table"""

    def __init__(self, db: DatabaseConnection):
        self.db = db

    def add_alert(
        self,
        symbol: str,
        signal_id: int,
        alert_type: str,
        score: float,
        channel: str,
        recipient: str = None,
        status: str = "SENT",
    ) -> int:
        """Add alert log entry"""
        sql = """
            INSERT INTO alert_log 
            (symbol, signal_id, alert_type, score, channel, recipient, status, sent_time)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """
        cursor = self.db.execute(
            sql,
            (symbol, signal_id, alert_type, score, channel, recipient, status, datetime.now()),
        )
        self.db.commit()
        return cursor.lastrowid

    def get_today_alerts(self) -> List[Dict]:
        """Get alerts sent today"""
        sql = """
            SELECT * FROM alert_log 
            WHERE DATE(sent_time) = DATE('now')
            ORDER BY sent_time DESC
        """
        cursor = self.db.execute(sql)
        return [dict(row) for row in cursor.fetchall()]

    def count_alerts_today(self) -> int:
        """Count alerts sent today"""
        sql = "SELECT COUNT(*) as count FROM alert_log WHERE DATE(sent_time) = DATE('now')"
        cursor = self.db.execute(sql)
        return cursor.fetchone()["count"]


class DatabaseInitializer:
    """Initialize database schema"""

    def __init__(self, db: DatabaseConnection):
        self.db = db

    def initialize(self):
        """Create all tables"""
        from database.schema import SCHEMA_SQL

        try:
            # Split schema into individual statements
            statements = SCHEMA_SQL.split(";")
            for statement in statements:
                if statement.strip():
                    self.db.execute(statement.strip())
            self.db.commit()
            logger.info("Database schema initialized successfully")
        except Exception as e:
            logger.error(f"Database initialization failed: {e}")
            self.db.rollback()
            raise

    def verify_tables(self) -> bool:
        """Verify all required tables exist"""
        required_tables = [
            "file_manifest",
            "company_master",
            "raw_5min_snapshots",
            "raw_rss_entries",
            "archive_daily",
            "archive_weekly",
            "archive_quarterly",
            "archive_annual",
            "latest_snapshot",
            "signal_history",
            "alert_log",
            "system_log",
        ]

        sql = "SELECT name FROM sqlite_master WHERE type='table' AND name=?"
        for table in required_tables:
            cursor = self.db.execute(sql, (table,))
            if not cursor.fetchone():
                logger.error(f"Table not found: {table}")
                return False

        logger.info("All required tables exist")
        return True
