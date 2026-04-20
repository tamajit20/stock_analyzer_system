"""
Scheduler and Orchestrator
Manages 5-minute sync cycles and background tasks
"""

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.triggers.cron import CronTrigger
from datetime import datetime, timedelta, timezone
import logging
from typing import Dict, Callable

_IST = timezone(timedelta(hours=5, minutes=30))
def _now_ist(): return datetime.now(_IST).replace(tzinfo=None)

from config import SCHEDULER_CONFIG, DATA_RETENTION_POLICY
from database.models import (
    DatabaseConnection,
    FileManifestModel,
    SnapshotModel,
    SignalModel,
)
from data_aggregator import DataAggregator

logger = logging.getLogger(__name__)


class SyncCycleOrchestrator:
    """Orchestrates 5-minute sync cycles"""

    def __init__(self, db: DatabaseConnection, config: Dict):
        self.db = db
        self.config = config
        self.cycle_count = 0
        self.last_cycle_time = None

    def run_sync_cycle(self):
        """Execute one complete sync cycle"""
        try:
            logger.info(f"Starting sync cycle #{self.cycle_count + 1}")

            # TODO: Implement actual sync logic
            # This will call:
            # 1. FileSyncEngine.sync_files()
            # 2. Parse files
            # 3. De-duplicate
            # 4. Store in database
            # 5. Calculate signals
            # 6. Send alerts

            self.cycle_count += 1
            self.last_cycle_time = _now_ist()

            logger.info(f"Sync cycle #{self.cycle_count} completed successfully")
            return True

        except Exception as e:
            logger.error(f"Sync cycle failed: {e}")
            return False

    def get_status(self) -> Dict:
        """Get orchestrator status"""
        return {
            "cycles_completed": self.cycle_count,
            "last_cycle_time": self.last_cycle_time,
            "uptime": _now_ist() - self.last_cycle_time if self.last_cycle_time else None,
        }


class BackgroundTaskScheduler:
    """Schedule background tasks like archiving"""

    def __init__(self, db: DatabaseConnection, config: Dict):
        self.db = db
        self.config = config
        self.scheduler = BackgroundScheduler()

    def start(self):
        """Start scheduler"""
        if self.scheduler.running:
            logger.warning("Scheduler already running")
            return

        # Daily aggregation + archive at 1 AM
        self.scheduler.add_job(
            self.run_daily_pipeline,
            trigger=CronTrigger(hour=1, minute=0),
            id="daily_pipeline",
            name="Daily Aggregation Pipeline",
        )

        # Weekly aggregation - Sunday at 2 AM
        self.scheduler.add_job(
            self.run_weekly_pipeline,
            trigger=CronTrigger(day_of_week=6, hour=2, minute=0),
            id="weekly_pipeline",
            name="Weekly Aggregation Pipeline",
        )

        # Quarterly aggregation - 1st of Jan/Apr/Jul/Oct at 3 AM
        self.scheduler.add_job(
            self.run_quarterly_pipeline,
            trigger=CronTrigger(month='1,4,7,10', day=1, hour=3, minute=0),
            id="quarterly_pipeline",
            name="Quarterly Aggregation Pipeline",
        )

        # Annual aggregation - April 1st at 4 AM (Indian FY ends March 31)
        self.scheduler.add_job(
            self.run_annual_pipeline,
            trigger=CronTrigger(month=4, day=1, hour=4, minute=0),
            id="annual_pipeline",
            name="Annual Aggregation Pipeline",
        )

        # Retention cleanup - Sunday at 5 AM
        self.scheduler.add_job(
            self.cleanup_old_records,
            trigger=CronTrigger(day_of_week=6, hour=5, minute=0),
            id="weekly_cleanup",
            name="Weekly Retention Cleanup",
        )

        # System health check - every hour
        self.scheduler.add_job(
            self.health_check,
            trigger=IntervalTrigger(hours=1),
            id="hourly_healthcheck",
            name="Hourly Health Check",
        )

        # Sector data refresh - daily at 6 AM (downloads NIFTY 500 CSV for sector info)
        self.scheduler.add_job(
            self.refresh_sector_data,
            trigger=CronTrigger(hour=6, minute=0),
            id="sector_refresh",
            name="Daily Sector Data Refresh",
        )

        self.scheduler.start()
        logger.info("Background scheduler started")

    def stop(self):
        """Stop scheduler"""
        if self.scheduler.running:
            self.scheduler.shutdown()
            logger.info("Background scheduler stopped")

    def run_daily_pipeline(self):
        """Daily: aggregate yesterday's raw data, then enforce retention."""
        try:
            logger.info("Starting daily aggregation pipeline...")
            aggregator = DataAggregator(self.db)

            stats = aggregator.aggregate_daily()  # defaults to yesterday
            logger.info(f"Daily aggregation: {stats}")

            cleanup = aggregator.cleanup_old_data(
                raw_days=DATA_RETENTION_POLICY.get('raw_5min_days', 7),
                daily_days=DATA_RETENTION_POLICY.get('archive_daily_days', 90),
                weekly_days=DATA_RETENTION_POLICY.get('archive_weekly_days', 180),
            )
            logger.info(f"Retention cleanup: {cleanup}")

            logger.info("Daily pipeline completed")
        except Exception as e:
            logger.error(f"Daily pipeline failed: {e}")

    def run_weekly_pipeline(self):
        """Weekly: aggregate last week's daily data."""
        try:
            logger.info("Starting weekly aggregation pipeline...")
            aggregator = DataAggregator(self.db)
            stats = aggregator.aggregate_weekly()  # defaults to last week
            logger.info(f"Weekly aggregation: {stats}")
        except Exception as e:
            logger.error(f"Weekly pipeline failed: {e}")

    def run_quarterly_pipeline(self):
        """Quarterly: aggregate previous quarter's weekly data."""
        try:
            logger.info("Starting quarterly aggregation pipeline...")
            aggregator = DataAggregator(self.db)
            stats = aggregator.aggregate_quarterly()  # defaults to previous quarter
            logger.info(f"Quarterly aggregation: {stats}")
        except Exception as e:
            logger.error(f"Quarterly pipeline failed: {e}")

    def run_annual_pipeline(self):
        """Annual: aggregate previous fiscal year's quarterly data."""
        try:
            logger.info("Starting annual aggregation pipeline...")
            aggregator = DataAggregator(self.db)
            stats = aggregator.aggregate_annual()  # defaults to previous FY
            logger.info(f"Annual aggregation: {stats}")
        except Exception as e:
            logger.error(f"Annual pipeline failed: {e}")

    def cleanup_old_records(self):
        """Cleanup old system_log and raw_rss_entries."""
        try:
            logger.info("Starting weekly cleanup...")

            cleanup_statements = [
                "DELETE FROM system_log WHERE created_at < DATEADD(DAY, -30, SYSDATETIME())",
                "DELETE FROM raw_rss_entries WHERE created_at < DATEADD(DAY, -7, SYSDATETIME())",
            ]

            for stmt in cleanup_statements:
                try:
                    self.db.execute(stmt)
                except Exception as e:
                    logger.warning(f"Cleanup statement skipped (table may not exist): {e}")
            self.db.commit()

            logger.info("Cleanup task completed")
        except Exception as e:
            logger.error(f"Cleanup task failed: {e}")

    def refresh_sector_data(self):
        """Download latest NIFTY 500 sector list and reload SymbolLookup sector data."""
        try:
            logger.info("Refreshing sector data from NIFTY 500 CSV...")
            from download_nse_list import download_nse_sector_list
            success = download_nse_sector_list()
            if success:
                # Reload sector data in the global SymbolLookup instance (if available)
                try:
                    import main as _main_mod
                    lu = _main_mod._get_symbol_lookup()
                    if lu:
                        lu.reload_sector_data()
                        logger.info("SymbolLookup sector data reloaded")
                except Exception as reload_err:
                    logger.warning(f"SymbolLookup reload skipped: {reload_err}")
                logger.info("Sector data refresh complete")
            else:
                logger.warning("Sector data download failed")
        except Exception as e:
            logger.error(f"Sector data refresh failed: {e}")

    def health_check(self):
        """Perform system health check"""
        try:
            from utils.helpers import SystemHealthCheck

            health_check = SystemHealthCheck(self.db)
            db_health = health_check.check_database_health()

            if db_health["status"] != "OK":
                logger.warning(f"Database health issue: {db_health}")
            else:
                logger.debug(
                    f"Health check OK - {db_health['companies_tracked']} companies, "
                    f"{db_health['snapshots_stored']} snapshots"
                )
        except Exception as e:
            logger.error(f"Health check failed: {e}")


class SchedulerManager:
    """Manage all scheduling operations"""

    def __init__(self, db: DatabaseConnection, config: Dict):
        self.db = db
        self.config = config
        self.sync_orchestrator = SyncCycleOrchestrator(db, config)
        self.background_scheduler = BackgroundTaskScheduler(db, config)
        self.main_scheduler = BackgroundScheduler()

    def start(self, sync_callback: Callable = None):
        """Start all schedulers"""
        try:
            # Add 5-minute sync job
            sync_interval = self.config.get("sync_interval_minutes", 5)

            callback = sync_callback or self.sync_orchestrator.run_sync_cycle

            self.main_scheduler.add_job(
                callback,
                trigger=IntervalTrigger(minutes=sync_interval),
                id="sync_cycle",
                name=f"Sync Cycle (every {sync_interval} min)",
                coalesce=True,
                max_instances=1,
            )

            # Start schedulers
            self.main_scheduler.start()
            self.background_scheduler.start()

            logger.info("Scheduler manager started successfully")
            return True
        except Exception as e:
            logger.error(f"Failed to start scheduler: {e}")
            return False

    def stop(self):
        """Stop all schedulers"""
        try:
            if self.main_scheduler.running:
                self.main_scheduler.shutdown()
            if self.background_scheduler.running:
                self.background_scheduler.shutdown()
            logger.info("Scheduler manager stopped")
            return True
        except Exception as e:
            logger.error(f"Error stopping scheduler: {e}")
            return False

    def get_status(self) -> Dict:
        """Get scheduler status"""
        return {
            "main_scheduler": self.main_scheduler.running,
            "background_scheduler": self.background_scheduler.scheduler.running,
            "sync_status": self.sync_orchestrator.get_status(),
            "jobs": [
                {
                    "id": job.id,
                    "name": job.name,
                    "next_run": job.next_run_time,
                }
                for job in self.main_scheduler.get_jobs()
            ],
        }

    def print_status(self):
        """Print scheduler status"""
        status = self.get_status()
        print("\nScheduler Status")
        print("=" * 50)
        print(f"Main Scheduler: {'RUNNING' if status['main_scheduler'] else 'STOPPED'}")
        print(f"Background Scheduler: {'RUNNING' if status['background_scheduler'] else 'STOPPED'}")
        print(f"\nSync Status:")
        print(f"  Cycles Completed: {status['sync_status']['cycles_completed']}")
        print(f"  Last Cycle: {status['sync_status']['last_cycle_time']}")
        print(f"\nScheduled Jobs:")
        for job in status["jobs"]:
            print(f"  • {job['name']}")
            print(f"    Next Run: {job['next_run']}")
