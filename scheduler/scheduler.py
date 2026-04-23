"""
Scheduler and Orchestrator
Manages 5-minute sync cycles and background tasks
"""

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.triggers.cron import CronTrigger
from datetime import datetime, timedelta, timezone
import logging
from typing import Dict, Callable

_IST = timezone(timedelta(hours=5, minutes=30))
def _now_ist(): return datetime.now(_IST).replace(tzinfo=None)

from config import SCHEDULER_CONFIG, DATA_RETENTION_POLICY, SIGNAL_THRESHOLDS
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

    @property
    def running(self) -> bool:
        return self.scheduler.running

    def _create_job_db(self) -> DatabaseConnection:
        """Create a dedicated DB connection for a background job thread."""
        job_db = DatabaseConnection()
        job_db.connect()
        return job_db

    def _resolve_job_fn(self, job_id: str):
        return {
            'signal_scoring': self.run_signal_scoring_pipeline,
            'daily_pipeline': self.run_daily_pipeline,
            'weekly_pipeline': self.run_weekly_pipeline,
            'quarterly_pipeline': self.run_quarterly_pipeline,
            'annual_pipeline': self.run_annual_pipeline,
            'weekly_cleanup': self.cleanup_old_records,
            'hourly_healthcheck': self.health_check,
            'sector_refresh': self.refresh_sector_data,
        }.get(job_id)

    def trigger_job_now(self, job_id: str) -> bool:
        """Dispatch a one-off immediate run for a supported background job."""
        fn = self._resolve_job_fn(job_id)
        if not fn:
            return False

        run_at = datetime.now(_IST)
        self.scheduler.add_job(
            lambda: self._timed_job(job_id, fn),
            trigger=DateTrigger(run_date=run_at),
            id=f"manual_{job_id}_{run_at.strftime('%Y%m%d%H%M%S%f')}",
            name=f"Manual {job_id}",
        )
        return True

    def _timed_job(self, job_id: str, fn: Callable):
        """Run fn(), writing RUNNING at start and DONE/ERROR at end to job_last_execution."""
        started = _now_ist()
        job_db = None
        active_db = self.db

        try:
            job_db = self._create_job_db()
            active_db = job_db
        except Exception as conn_err:
            logger.error("Could not open dedicated DB connection for %s: %s", job_id, conn_err)

        # ── Write RUNNING at job start ────────────────────────────────────────
        try:
            active_db.execute("""
                MERGE job_last_execution AS t
                USING (VALUES (?, ?)) AS s (job_id, started_at)
                ON t.job_id = s.job_id
                WHEN MATCHED THEN UPDATE SET
                    last_status = 'RUNNING', started_at = s.started_at,
                    completed_at = NULL, duration_seconds = NULL, trigger_pending = 0
                WHEN NOT MATCHED THEN INSERT
                    (job_id, last_status, started_at, trigger_pending)
                VALUES (s.job_id, 'RUNNING', s.started_at, 0);
            """, (job_id, started))
            active_db.commit()
        except Exception as se:
            logger.warning(f"Could not mark {job_id} as RUNNING: {se}")

        exec_status = 'DONE'
        result_msg = 'Completed successfully'
        try:
            fn(db=active_db)
        except Exception as e:
            exec_status = 'ERROR'
            result_msg = str(e)[:400]
            logger.error(f"Scheduled job {job_id} failed: {e}")
        finally:
            completed = _now_ist()
            duration = (completed - started).total_seconds()
            try:
                active_db.execute("""
                    UPDATE job_last_execution SET
                        last_status = ?, result_message = ?,
                        completed_at = ?, duration_seconds = ?, trigger_pending = 0
                    WHERE job_id = ?
                """, (exec_status, result_msg, completed, duration, job_id))
                active_db.commit()
                logger.debug(f"Recorded execution: {job_id} {exec_status} {duration:.1f}s")
            except Exception as rec_err:
                logger.warning(f"Could not record execution timing for {job_id}: {rec_err}")
            finally:
                if job_db:
                    try:
                        job_db.close()
                    except Exception:
                        pass

    def start(self):
        """Start scheduler"""
        if self.scheduler.running:
            logger.warning("Scheduler already running")
            return

        # Daily aggregation + archive at 1 AM
        self.scheduler.add_job(
            lambda: self._timed_job('daily_pipeline', self.run_daily_pipeline),
            trigger=CronTrigger(hour=1, minute=0),
            id="daily_pipeline",
            name="Daily Aggregation Pipeline",
        )

        # Signal scoring - every 15 min, 24x7 (data arrives continuously)
        self.scheduler.add_job(
            lambda: self._timed_job('signal_scoring', self.run_signal_scoring_pipeline),
            trigger=IntervalTrigger(minutes=15),
            id="signal_scoring",
            name="Signal Scoring (every 15 min)",
        )

        # Weekly aggregation - Sunday at 2 AM
        self.scheduler.add_job(
            lambda: self._timed_job('weekly_pipeline', self.run_weekly_pipeline),
            trigger=CronTrigger(day_of_week=6, hour=2, minute=0),
            id="weekly_pipeline",
            name="Weekly Aggregation Pipeline",
        )

        # Quarterly aggregation - 1st of Jan/Apr/Jul/Oct at 3 AM
        self.scheduler.add_job(
            lambda: self._timed_job('quarterly_pipeline', self.run_quarterly_pipeline),
            trigger=CronTrigger(month='1,4,7,10', day=1, hour=3, minute=0),
            id="quarterly_pipeline",
            name="Quarterly Aggregation Pipeline",
        )

        # Annual aggregation - April 1st at 4 AM (Indian FY ends March 31)
        self.scheduler.add_job(
            lambda: self._timed_job('annual_pipeline', self.run_annual_pipeline),
            trigger=CronTrigger(month=4, day=1, hour=4, minute=0),
            id="annual_pipeline",
            name="Annual Aggregation Pipeline",
        )

        # Retention cleanup - Sunday at 5 AM
        self.scheduler.add_job(
            lambda: self._timed_job('weekly_cleanup', self.cleanup_old_records),
            trigger=CronTrigger(day_of_week=6, hour=5, minute=0),
            id="weekly_cleanup",
            name="Weekly Retention Cleanup",
        )

        # System health check - every hour
        self.scheduler.add_job(
            lambda: self._timed_job('hourly_healthcheck', self.health_check),
            trigger=IntervalTrigger(hours=1),
            id="hourly_healthcheck",
            name="Hourly Health Check",
        )

        # Sector data refresh - daily at 6 AM (downloads NIFTY 500 CSV for sector info)
        self.scheduler.add_job(
            lambda: self._timed_job('sector_refresh', self.refresh_sector_data),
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

    def run_signal_scoring_pipeline(self, db: DatabaseConnection = None):
        """Score every active symbol with the composite SignalScorer and persist to
        signal_history.  Runs every 15 min 24x7 — data arrives continuously from NSE/BSE.

        BUY / HOLD / WATCH / EXIT signals are derived from the score:
          >= strong_signal (22) → STRONG_BUY
          >= buy_signal    (18) → BUY
          >= hold_signal   (12) → HOLD
          >= watch_signal   (8) → WATCH
          else                  → NEUTRAL
        """
        try:
            from analysis.signal_scorer import SignalScorer
            from database.models import SignalModel

            logger.info("Starting signal scoring pipeline...")
            active_db = db or self.db
            scorer = SignalScorer(active_db)
            signal_model = SignalModel(active_db)

            # All symbols with activity AND a company_master record (FK required)
            rows = active_db.fetch_all("""
                SELECT DISTINCT s.symbol
                FROM raw_5min_snapshots s
                INNER JOIN company_master cm ON cm.symbol = s.symbol
                UNION
                SELECT DISTINCT a.symbol
                FROM archive_daily a
                INNER JOIN company_master cm ON cm.symbol = a.symbol
                WHERE a.date >= DATEADD(DAY, -90, GETDATE())
            """)
            symbols = [r['symbol'] for r in rows if r.get('symbol')]
            logger.info(f"Signal scoring: {len(symbols)} symbols to process")

            stats = {"scored": 0, "skipped": 0, "errors": 0,
                     "strong_buy": 0, "buy": 0, "hold": 0, "watch": 0, "neutral": 0}

            for symbol in symbols:
                try:
                    score, breakdown = scorer.calculate_total_score(symbol)
                    # Skip symbols with no data at all
                    if score == 0 and not breakdown:
                        stats["skipped"] += 1
                        continue

                    # Determine signal type and human-readable fields
                    strong_thr = SIGNAL_THRESHOLDS.get("strong_signal", 85)
                    buy_thr    = SIGNAL_THRESHOLDS.get("buy_signal", 75)
                    hold_thr   = SIGNAL_THRESHOLDS.get("hold_signal", 50)
                    watch_thr  = SIGNAL_THRESHOLDS.get("watch_signal", 30)

                    if score >= strong_thr:
                        signal_type = "STRONG_BUY"
                        prediction  = "15-25% gain potential"
                        timeline    = "7-21 days"
                        stats["strong_buy"] += 1
                    elif score >= buy_thr:
                        signal_type = "BUY"
                        prediction  = "5-15% gain potential"
                        timeline    = "14-30 days"
                        stats["buy"] += 1
                    elif score >= hold_thr:
                        signal_type = "HOLD"
                        prediction  = "Hold position"
                        timeline    = "30-90 days"
                        stats["hold"] += 1
                    elif score >= watch_thr:
                        signal_type = "WATCH"
                        prediction  = "Monitor for entry"
                        timeline    = "Watch closely"
                        stats["watch"] += 1
                    else:
                        signal_type = "NEUTRAL"
                        prediction  = "No clear signal"
                        timeline    = "N/A"
                        stats["neutral"] += 1

                    signal_model.upsert_daily_score(
                        symbol=symbol,
                        score=round(score, 2),
                        signal_type=signal_type,
                        breakdown=breakdown,
                        prediction=prediction,
                        timeline=timeline,
                    )
                    stats["scored"] += 1

                except Exception as sym_err:
                    logger.warning(f"Signal scoring failed for {symbol}: {sym_err}")
                    stats["errors"] += 1

            logger.info(f"Signal scoring pipeline complete: {stats}")

            # ── Phase 3: EXIT notifications ──────────────────────────────
            # Detect symbols whose score dropped ≥8 pts from their 30-day peak
            # and create a notification in notification_history so it appears
            # in the dashboard Alerts tab.  Deduplication: skip if same title
            # already inserted within the last 15 minutes (one scoring cycle).
            try:
                exit_candidates = signal_model.get_exit_candidates(
                    score_drop_threshold=8.0, days=30
                )
                exit_alerts_sent = 0
                for ex in exit_candidates:
                    sym   = ex['symbol']
                    drop  = round(float(ex.get('score_drop')    or 0), 1)
                    peak  = round(float(ex.get('peak_score')    or 0), 1)
                    curr  = round(float(ex.get('current_score') or 0), 1)
                    title = f"EXIT SIGNAL: {sym}"
                    msg   = (f"Score dropped {drop} pts from 30-day peak "
                             f"({peak} → {curr}). Consider booking profits.")
                    # Skip if this exact alert was already sent in the last 15 min
                    dup = active_db.fetch_one(
                        "SELECT COUNT(*) AS cnt FROM notification_history "
                        "WHERE title = ? AND created_at >= DATEADD(MINUTE, -15, SYSDATETIME())",
                        (title,)
                    )
                    if not dup or int(dup.get('cnt') or 0) == 0:
                        active_db.execute(
                            "INSERT INTO notification_history (title, message, notif_type) "
                            "VALUES (?, ?, ?)",
                            (title, msg, 'warning')
                        )
                        active_db.commit()
                        exit_alerts_sent += 1

                if exit_candidates:
                    logger.info(
                        f"Exit alerts: {exit_alerts_sent} new notifications "
                        f"({len(exit_candidates)} candidates total)"
                    )
            except Exception as exit_err:
                logger.warning(f"Exit notification step failed: {exit_err}")

        except Exception as e:
            logger.error(f"Signal scoring pipeline failed: {e}")

    def run_daily_pipeline(self, db: DatabaseConnection = None):
        """Daily: aggregate yesterday's raw data, then enforce retention."""
        try:
            logger.info("Starting daily aggregation pipeline...")
            aggregator = DataAggregator(db or self.db)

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

    def run_weekly_pipeline(self, db: DatabaseConnection = None):
        """Weekly: aggregate last week's daily data."""
        try:
            logger.info("Starting weekly aggregation pipeline...")
            aggregator = DataAggregator(db or self.db)
            stats = aggregator.aggregate_weekly()  # defaults to last week
            logger.info(f"Weekly aggregation: {stats}")
        except Exception as e:
            logger.error(f"Weekly pipeline failed: {e}")

    def run_quarterly_pipeline(self, db: DatabaseConnection = None):
        """Quarterly: aggregate previous quarter's weekly data."""
        try:
            logger.info("Starting quarterly aggregation pipeline...")
            aggregator = DataAggregator(db or self.db)
            stats = aggregator.aggregate_quarterly()  # defaults to previous quarter
            logger.info(f"Quarterly aggregation: {stats}")
        except Exception as e:
            logger.error(f"Quarterly pipeline failed: {e}")

    def run_annual_pipeline(self, db: DatabaseConnection = None):
        """Annual: aggregate previous fiscal year's quarterly data."""
        try:
            logger.info("Starting annual aggregation pipeline...")
            aggregator = DataAggregator(db or self.db)
            stats = aggregator.aggregate_annual()  # defaults to previous FY
            logger.info(f"Annual aggregation: {stats}")
        except Exception as e:
            logger.error(f"Annual pipeline failed: {e}")

    def cleanup_old_records(self, db: DatabaseConnection = None):
        """Cleanup old system_log and raw_rss_entries."""
        try:
            logger.info("Starting weekly cleanup...")
            active_db = db or self.db

            cleanup_statements = [
                "DELETE FROM system_log WHERE created_at < DATEADD(DAY, -30, SYSDATETIME())",
                "DELETE FROM raw_rss_entries WHERE created_at < DATEADD(DAY, -7, SYSDATETIME())",
            ]

            for stmt in cleanup_statements:
                try:
                    active_db.execute(stmt)
                except Exception as e:
                    logger.warning(f"Cleanup statement skipped (table may not exist): {e}")
            active_db.commit()

            logger.info("Cleanup task completed")
        except Exception as e:
            logger.error(f"Cleanup task failed: {e}")

    def refresh_sector_data(self, db: DatabaseConnection = None):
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

    def health_check(self, db: DatabaseConnection = None):
        """Perform system health check"""
        try:
            from utils.helpers import SystemHealthCheck

            health_check = SystemHealthCheck(db or self.db)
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

    def start(self, sync_callback: Callable = None, trigger_callback: Callable = None):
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

            if trigger_callback:
                self.main_scheduler.add_job(
                    trigger_callback,
                    trigger=IntervalTrigger(seconds=10),
                    id="manual_trigger_poll",
                    name="Manual Trigger Poller",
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
