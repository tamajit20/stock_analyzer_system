"""
Utility and Helper Functions
"""

import logging
from pathlib import Path
from datetime import datetime, timedelta, timezone
from typing import Dict, List
import sys

from config import LOGGING_CONFIG, LOG_DIR

_IST = timezone(timedelta(hours=5, minutes=30))


def business_days_between(start: datetime, end: datetime) -> int:
    """Count weekdays (Mon–Fri) between two datetimes, excluding weekends.
    Used for time-decay calculations so Saturday/Sunday don't age filings."""
    d1 = start.date() if hasattr(start, 'date') else start
    d2 = end.date() if hasattr(end, 'date') else end
    if d1 >= d2:
        return 0
    total = (d2 - d1).days
    full_weeks, rem = divmod(total, 7)
    bd = full_weeks * 5
    start_dow = d1.weekday()  # 0=Mon, 6=Sun
    for i in range(rem):
        if (start_dow + i) % 7 < 5:
            bd += 1
    return bd


def setup_logging(name: str = "stock_analyzer") -> logging.Logger:
    """Setup logging configuration"""
    logger = logging.getLogger(name)
    logger.setLevel(LOGGING_CONFIG["level"])

    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(LOGGING_CONFIG["level"])

    # File handler
    log_file = LOG_DIR / f"{name}_{datetime.now(_IST).strftime('%Y%m%d')}.log"
    file_handler = logging.FileHandler(log_file)
    file_handler.setLevel(LOGGING_CONFIG["level"])

    # Formatter
    formatter = logging.Formatter(LOGGING_CONFIG["format"])
    console_handler.setFormatter(formatter)
    file_handler.setFormatter(formatter)

    # Add handlers
    if not logger.handlers:
        logger.addHandler(console_handler)
        logger.addHandler(file_handler)

    logger.info(f"Logging initialized: {name}")

    # Suppress noisy pdfminer/fonttools warnings that flood output during PDF extraction
    logging.getLogger('pdfminer').setLevel(logging.ERROR)
    logging.getLogger('pdfplumber').setLevel(logging.ERROR)

    return logger


class SyncCycleTimer:
    """Track timing of sync cycles"""

    def __init__(self):
        self.cycle_start = None
        self.cycle_end = None
        self.checkpoint_times = {}

    def start_cycle(self):
        """Mark start of sync cycle"""
        self.cycle_start = datetime.now()
        self.checkpoint_times = {}

    def mark_checkpoint(self, name: str):
        """Mark a checkpoint in the cycle"""
        self.checkpoint_times[name] = datetime.now()

    def end_cycle(self):
        """Mark end of sync cycle"""
        self.cycle_end = datetime.now()

    def get_cycle_time(self) -> float:
        """Get total cycle time in seconds"""
        if self.cycle_start and self.cycle_end:
            return (self.cycle_end - self.cycle_start).total_seconds()
        return 0

    def get_checkpoint_times(self) -> Dict[str, float]:
        """Get times for each checkpoint"""
        result = {}
        for name, checkpoint_time in self.checkpoint_times.items():
            if self.cycle_start:
                result[name] = (checkpoint_time - self.cycle_start).total_seconds()
        return result

    def get_report(self) -> str:
        """Get formatted timing report"""
        report = "Sync Cycle Timing Report\n"
        report += "=" * 40 + "\n"

        for name, seconds in self.get_checkpoint_times().items():
            report += f"{name:.<30} {seconds:>6.2f}s\n"

        total = self.get_cycle_time()
        report += "-" * 40 + "\n"
        report += f"{'Total':.<30} {total:>6.2f}s\n"
        report += "=" * 40

        return report


class DataValidator:
    """Validate data before database insertion"""

    @staticmethod
    def is_valid_symbol(symbol: str) -> bool:
        """Check if symbol is valid"""
        if not symbol:
            return False
        if len(symbol) > 10:
            return False
        if not symbol.replace("&", "").isalnum():
            return False
        return True

    @staticmethod
    def is_valid_price(price: float) -> bool:
        """Check if price is valid"""
        return price and price > 0 and price < 1000000

    @staticmethod
    def is_valid_percentage(value: float) -> bool:
        """Check if value is valid percentage"""
        return value is not None and 0 <= value <= 100

    @staticmethod
    def is_valid_date(date) -> bool:
        """Check if date is valid"""
        if not date:
            return False
        if hasattr(date, "date"):
            return date.date() <= datetime.now(_IST).date()
        return False

    @staticmethod
    def validate_snapshot(snapshot: Dict) -> bool:
        """Validate snapshot data"""
        if not snapshot.get("symbol"):
            return False

        # Check key fields
        required_fields = ["symbol", "fetch_timestamp"]
        for field in required_fields:
            if field not in snapshot:
                return False

        return True


class ConfigValidator:
    """Validate configuration settings"""

    @staticmethod
    def validate_sync_folders(sync_folders: List[Dict]) -> bool:
        """Validate that sync folders are accessible"""
        valid_folders = 0
        for folder_config in sync_folders:
            path = Path(folder_config.get("path", ""))
            if path.exists():
                valid_folders += 1
            else:
                print(f"WARNING: Sync folder does not exist: {path}")

        if valid_folders == 0:
            print("ERROR: No sync folders are accessible")
            return False

        print(f"[OK] {valid_folders} sync folders accessible")
        return True

    @staticmethod
    def validate_alert_config(alert_config: Dict) -> bool:
        """Validate alert configuration"""
        enabled_channels = alert_config.get("enabled_channels", [])

        if not enabled_channels:
            print("WARNING: No alert channels enabled")
            return True

        if "email" in enabled_channels:
            recipients = alert_config.get("email", {}).get("recipients", [])
            if not recipients:
                print("WARNING: Email channel enabled but no recipients configured")

        if "sms" in enabled_channels:
            recipient = alert_config.get("sms", {}).get("recipient")
            if not recipient:
                print("WARNING: SMS channel enabled but no recipient configured")

        print(f"[OK] Alert channels validated: {', '.join(enabled_channels)}")
        return True


class PerformanceMonitor:
    """Monitor system performance"""

    def __init__(self):
        self.metrics = {}

    def record_metric(self, name: str, value: float):
        """Record a performance metric"""
        if name not in self.metrics:
            self.metrics[name] = []
        self.metrics[name].append(value)

    def get_average(self, name: str) -> float:
        """Get average value for metric"""
        if name not in self.metrics or not self.metrics[name]:
            return 0
        return sum(self.metrics[name]) / len(self.metrics[name])

    def get_stats(self) -> Dict:
        """Get all statistics"""
        stats = {}
        for name, values in self.metrics.items():
            stats[name] = {
                "average": sum(values) / len(values) if values else 0,
                "min": min(values) if values else 0,
                "max": max(values) if values else 0,
                "count": len(values),
            }
        return stats

    def print_report(self):
        """Print performance report"""
        print("\nPerformance Report")
        print("=" * 50)
        for name, stats in self.get_stats().items():
            print(f"\n{name}:")
            print(f"  Average: {stats['average']:.2f}")
            print(f"  Min: {stats['min']:.2f}")
            print(f"  Max: {stats['max']:.2f}")
            print(f"  Count: {stats['count']}")


class SystemHealthCheck:
    """Check system health"""

    def __init__(self, db_connection):
        self.db = db_connection

    def check_database_health(self) -> Dict:
        """Check database health"""
        try:
            cursor = self.db.execute("SELECT COUNT(*) as count FROM company_master")
            companies = cursor.fetchone()["count"]

            cursor = self.db.execute("SELECT COUNT(*) as count FROM raw_5min_snapshots")
            snapshots = cursor.fetchone()["count"]

            cursor = self.db.execute("SELECT COUNT(*) as count FROM signal_history")
            signals = cursor.fetchone()["count"]

            return {
                "status": "OK",
                "companies_tracked": companies,
                "snapshots_stored": snapshots,
                "signals_generated": signals,
            }
        except Exception as e:
            return {"status": "ERROR", "message": str(e)}

    def check_disk_space(self) -> Dict:
        """Check available disk space"""
        try:
            import shutil

            stat = shutil.disk_usage(LOG_DIR)
            return {
                "total": stat.total,
                "used": stat.used,
                "free": stat.free,
                "percent_used": (stat.used / stat.total) * 100,
            }
        except Exception as e:
            return {"status": "ERROR", "message": str(e)}

    def get_health_report(self) -> str:
        """Get comprehensive health report"""
        report = "System Health Report\n"
        report += "=" * 50 + "\n"

        db_health = self.check_database_health()
        report += "\nDatabase:\n"
        if db_health["status"] == "OK":
            report += f"  Companies: {db_health['companies_tracked']}\n"
            report += f"  Snapshots: {db_health['snapshots_stored']}\n"
            report += f"  Signals: {db_health['signals_generated']}\n"
        else:
            report += f"  Status: ERROR - {db_health['message']}\n"

        disk_space = self.check_disk_space()
        report += "\nDisk Space:\n"
        if "percent_used" in disk_space:
            report += f"  Total: {disk_space['total'] / (1024**3):.1f} GB\n"
            report += f"  Used: {disk_space['used'] / (1024**3):.1f} GB\n"
            report += f"  Free: {disk_space['free'] / (1024**3):.1f} GB\n"
            report += f"  Used: {disk_space['percent_used']:.1f}%\n"

        report += "=" * 50

        return report
