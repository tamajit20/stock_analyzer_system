"""
Main Application Entry Point
Stock Analyzer System - Core System v1.0
"""

import sys
import time
import ssl
import urllib.request
import urllib.error
from pathlib import Path
from datetime import datetime, timedelta, timezone
from typing import Dict

# IST = UTC+5:30
_IST = timezone(timedelta(hours=5, minutes=30))
def _now_ist(): return datetime.now(_IST).replace(tzinfo=None)

# Add project to path
sys.path.insert(0, str(Path(__file__).parent))

from config import (
    ARCHIVE_DIR,
    SYNC_FOLDERS,
    ALERT_CONFIG,
    SIGNAL_THRESHOLDS,
    SCHEDULER_CONFIG,
    TEST_MODE,
    RSS_FEEDS,
    DATA_SOURCE_ROOT,
    RSS_FEEDS_DIR,
    DOWNLOAD_RETRY,
    validate_config,
)
from database.models_sqlserver import (
    SQLServerConnection,
    DatabaseInitializer,
    FileManifestModel,
    CompanyModel,
    SnapshotModel,
    SignalModel,
    UnmatchedRecordModel,
    FinancialResultsModel,
)
from sync_engine.file_sync import FileSyncEngine, FileSyncStats
from sync_engine.file_archive import FileArchiveManager
from sync_engine.deduplicator import DeduplicationEngine, DuplicationStats
from parsers.rss_parser import RSSParser, DataExtractor
from filing_scorer import classify_filing
from filing_downloader import extract_filing_content, parse_xbrl_structured_data, parse_ifindas_structured, _logged_issues_cache
from analysis.signal_scorer import SignalScorer, SignalClassifier, SignalExplainer
from alerts.alert_manager import AlertManager, AlertFilter, AlertLogger
from scheduler.scheduler import SchedulerManager
from symbol_lookup import get_symbol_lookup as _get_symbol_lookup
from utils.helpers import (
    setup_logging,
    SyncCycleTimer,
    ConfigValidator,
    SystemHealthCheck,
)

logger = setup_logging("stock_analyzer")


class StockAnalyzerApp:
    """Main application class"""

    def _ensure_job_tables(self):
        """Create/migrate single job tracking table."""
        try:
            # Create table with trigger_pending column
            self.db.execute("""
                IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'job_last_execution')
                CREATE TABLE job_last_execution (
                    job_id           NVARCHAR(50) NOT NULL PRIMARY KEY,
                    last_status      NVARCHAR(20),
                    result_message   NVARCHAR(500),
                    started_at       DATETIME2,
                    completed_at     DATETIME2,
                    duration_seconds FLOAT,
                    trigger_pending  BIT NOT NULL DEFAULT 0
                )
            """)
            # Add trigger_pending to existing table if missing (migration)
            self.db.execute("""
                IF NOT EXISTS (SELECT * FROM sys.columns
                               WHERE object_id = OBJECT_ID('job_last_execution') AND name = 'trigger_pending')
                    ALTER TABLE job_last_execution ADD trigger_pending BIT NOT NULL DEFAULT 0
            """)
            # Drop legacy trigger queue table
            self.db.execute("""
                IF EXISTS (SELECT * FROM sys.tables WHERE name = 'job_trigger_requests')
                DROP TABLE job_trigger_requests
            """)
            self.db.commit()
        except Exception as e:
            logger.warning(f"Could not ensure job tables: {e}")

    def __init__(self):
        """Initialize application"""
        logger.info("Initializing Stock Analyzer System v1.0")

        # Check configuration
        if not validate_config():
            logger.error("Configuration validation failed")
            sys.exit(1)

        if not ConfigValidator.validate_sync_folders(SYNC_FOLDERS):
            logger.warning("Some sync folders not found")

        ConfigValidator.validate_alert_config(ALERT_CONFIG)

        # Initialize database (SQL Server)
        self.db = SQLServerConnection()
        self.db.connect()

        initializer = DatabaseInitializer(self.db)
        initializer.initialize()
        if not initializer.verify_tables():
            logger.error("Database verification failed")
            sys.exit(1)

        # Ensure job tracking tables exist (created here and in dashboard_server)
        self._ensure_job_tables()

        # Initialize components
        self.file_sync = FileSyncEngine(self.db)
        self.file_archive = FileArchiveManager(self.db, ARCHIVE_DIR)
        self.dedup_engine = DeduplicationEngine(self.db)
        self.rss_parser = RSSParser()
        self.signal_scorer = SignalScorer(self.db)
        self.alert_manager = AlertManager(ALERT_CONFIG, self.db)
        self.alert_filter = AlertFilter(ALERT_CONFIG)
        self.alert_logger = AlertLogger(self.db)
        self.scheduler = SchedulerManager(self.db, SCHEDULER_CONFIG)
        self.unmatched_records = UnmatchedRecordModel(self.db)

        # Counters
        self.sync_cycle_count = 0
        self.total_signals = 0

        logger.info("Application initialized successfully")

    def _download_rss_feeds(self) -> int:
        """Download RSS feed XMLs from configured URLs into sync folders."""
        enabled_feeds = [f for f in RSS_FEEDS if f.get("enabled")]
        if not enabled_feeds:
            return 0

        # SSL context that skips verification (exchange sites sometimes have cert issues)
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE

        max_retries = DOWNLOAD_RETRY["max_retries"]
        backoff_base = DOWNLOAD_RETRY["backoff_base"]
        backoff_factor = DOWNLOAD_RETRY["backoff_factor"]
        backoff_max = DOWNLOAD_RETRY["backoff_max"]
        retry_on_status = DOWNLOAD_RETRY["retry_on_status"]
        rss_timeout = DOWNLOAD_RETRY["rss_timeout"]

        downloaded = 0
        for feed in enabled_feeds:
            exchange = feed.get("exchange", "OTHER")
            url = feed["url"]
            filename = url.split("/")[-1]
            dest_dir = RSS_FEEDS_DIR / exchange
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest_file = dest_dir / filename

            last_error = None
            for attempt in range(1, max_retries + 2):
                try:
                    req = urllib.request.Request(url, headers={
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) StockAnalyzer/1.0"
                    })
                    with urllib.request.urlopen(req, timeout=rss_timeout, context=ctx) as resp:
                        data = resp.read()
                    if len(data) > 100:
                        dest_file.write_bytes(data)
                        downloaded += 1
                        if attempt > 1:
                            logger.info(f"RSS feed downloaded on attempt {attempt}: {feed['name']}")
                        last_error = None
                        break  # success
                    else:
                        logger.warning(f"Empty response from {url}")
                        break  # empty response is not retryable
                except urllib.error.HTTPError as e:
                    last_error = e
                    if e.code not in retry_on_status:
                        logger.warning(f"RSS download HTTP {e.code} (not retryable): {feed['name']}")
                        break
                    logger.warning(f"RSS download HTTP {e.code} (attempt {attempt}/{max_retries + 1}): {feed['name']}")
                except (urllib.error.URLError, TimeoutError, OSError) as e:
                    last_error = e
                    logger.warning(f"RSS download error (attempt {attempt}/{max_retries + 1}): {feed['name']} — {e}")
                except Exception as e:
                    last_error = e
                    logger.warning(f"RSS download error (attempt {attempt}/{max_retries + 1}): {feed['name']} — {e}")

                if attempt <= max_retries:
                    delay = min(backoff_base * (backoff_factor ** (attempt - 1)), backoff_max)
                    time.sleep(delay)

            if last_error:
                logger.warning(f"Failed to download {feed['name']} after {max_retries + 1} attempts: {last_error}")

        return downloaded

    def _check_and_run_triggers(self, include_sync_cycle: bool = False):
        """Claim pending manual triggers and dispatch supported jobs immediately."""
        try:
            trigger_db = SQLServerConnection()
            trigger_db.connect()
            if include_sync_cycle:
                rows = trigger_db.fetch_all("""
                    UPDATE job_last_execution
                    SET last_status = 'RUNNING',
                        trigger_pending = 0,
                        started_at = ?,
                        completed_at = NULL,
                        duration_seconds = NULL,
                        result_message = 'Manual trigger dispatched'
                    OUTPUT inserted.job_id
                    WHERE trigger_pending = 1
                      AND ISNULL(last_status, '') <> 'RUNNING'
                """, (_now_ist(),))
            else:
                rows = trigger_db.fetch_all("""
                    UPDATE job_last_execution
                    SET last_status = 'RUNNING',
                        trigger_pending = 0,
                        started_at = ?,
                        completed_at = NULL,
                        duration_seconds = NULL,
                        result_message = 'Manual trigger dispatched'
                    OUTPUT inserted.job_id
                    WHERE trigger_pending = 1
                      AND job_id <> 'sync_cycle'
                      AND ISNULL(last_status, '') <> 'RUNNING'
                """, (_now_ist(),))
            if not rows:
                trigger_db.close()
                return
            trigger_db.commit()
            trigger_db.close()

            for row in rows:
                job_id = row['job_id']
                try:
                    if job_id == 'sync_cycle':
                        logger.info("Trigger sync_cycle: claimed for current cycle execution")
                        continue

                    dispatched = self.scheduler.background_scheduler.trigger_job_now(job_id)
                    if dispatched:
                        logger.info(f"Trigger {job_id}: dispatched for immediate execution")
                    else:
                        self.db.execute("""
                            UPDATE job_last_execution SET
                                last_status = 'ERROR',
                                result_message = ?,
                                completed_at = ?,
                                duration_seconds = 0,
                                trigger_pending = 0
                            WHERE job_id = ?
                        """, (f"Unknown or unsupported manual job id: {job_id}", _now_ist(), job_id))
                        self.db.commit()
                except Exception as je:
                    result_msg = str(je)[:400]
                    logger.error(f"Triggered job {job_id} failed: {je}")
                    self.db.execute("""
                        UPDATE job_last_execution SET
                            last_status = 'ERROR',
                            result_message = ?,
                            completed_at = ?,
                            duration_seconds = 0,
                            trigger_pending = 0
                        WHERE job_id = ?
                    """, (result_msg, _now_ist(), job_id))
                    self.db.commit()

        except Exception as e:
            logger.error(f"_check_and_run_triggers failed: {e}")

    def run_sync_cycle(self) -> Dict:
        """Execute one complete sync cycle"""
        timer = SyncCycleTimer()
        timer.start_cycle()
        # Reset per-cycle issue dedup so every run logs fresh issues
        _logged_issues_cache.clear()

        try:
            self.sync_cycle_count += 1
            logger.info(f"=== Starting Sync Cycle #{self.sync_cycle_count} ===")

            # Process any manually triggered jobs before running the cycle
            self._check_and_run_triggers(include_sync_cycle=True)

            cycle_stats = {
                "cycle_number": self.sync_cycle_count,
                "start_time": _now_ist(),
                "files_synced": 0,
                "records_processed": 0,
                "signals_generated": 0,
                "alerts_sent": 0,
            }

            # Mark sync_cycle as RUNNING in DB
            try:
                self.db.execute("""
                    MERGE job_last_execution AS t
                    USING (VALUES (?, ?)) AS s (job_id, started_at)
                    ON t.job_id = s.job_id
                    WHEN MATCHED THEN UPDATE SET
                        last_status = 'RUNNING', started_at = s.started_at,
                        completed_at = NULL, duration_seconds = NULL, trigger_pending = 0
                    WHEN NOT MATCHED THEN INSERT
                        (job_id, last_status, started_at, trigger_pending)
                    VALUES (s.job_id, 'RUNNING', s.started_at, 0);
                """, ('sync_cycle', cycle_stats["start_time"]))
                self.db.commit()
            except Exception as _se:
                logger.debug(f"Could not mark sync_cycle as RUNNING: {_se}")

            # Step 0: Download RSS feeds from URLs
            timer.mark_checkpoint("download_start")
            logger.info("Step 0: Downloading RSS feeds from URLs...")
            dl_count = self._download_rss_feeds()
            logger.info(f"  Downloaded {dl_count} RSS feeds")
            timer.mark_checkpoint("download_end")

            # Step 1: Sync files
            timer.mark_checkpoint("file_sync_start")
            logger.info("Step 1: Scanning and syncing files...")

            files_to_process = self.file_sync.get_files_to_process(SYNC_FOLDERS)
            cycle_stats["files_synced"] = len(files_to_process)
            logger.info(f"  Found {len(files_to_process)} files to process")

            timer.mark_checkpoint("file_sync_end")

            # Step 2: Parse files and extract records
            timer.mark_checkpoint("parsing_start")
            logger.info("Step 2: Parsing files...")

            all_records = []
            files_processed_successfully = []
            
            for file_info in files_to_process:
                file_path = Path(file_info["path"])
                try:
                    records = self.rss_parser.parse_file(file_path)
                    # Tag each record with exchange (NSE/BSE) and source filename
                    parts = file_path.parts
                    exchange = "NSE"  # default
                    for p in parts:
                        if p.upper() in ("NSE", "BSE"):
                            exchange = p.upper()
                            break
                    source_filename = file_path.name
                    for rec in records:
                        rec["_exchange"] = exchange
                        rec["_source_file"] = source_filename
                    all_records.extend(records)

                    # Track successfully parsed files — manifest and archive
                    # are updated only AFTER DB write succeeds (see Step 4 below).
                    files_processed_successfully.append(file_path)
                    
                except Exception as e:
                    logger.error(f"Error parsing {file_path}: {e}")

            logger.info(f"  Parsed {len(all_records)} records total")
            timer.mark_checkpoint("parsing_end")

            # Step 3: De-duplication
            timer.mark_checkpoint("dedup_start")
            logger.info("Step 3: De-duplicating records...")

            unique_records = self.dedup_engine.deduplicate_rss_entries(all_records)
            cycle_stats["records_processed"] = len(unique_records)
            logger.info(
                f"  De-duplication: {len(all_records)} -> {len(unique_records)} unique"
            )

            timer.mark_checkpoint("dedup_end")

            # Step 4: Store in database
            timer.mark_checkpoint("storage_start")
            logger.info("Step 4: Storing records...")

            snapshot_model = SnapshotModel(self.db)
            company_model = CompanyModel(self.db)

            stored_count = 0
            skipped_count = 0
            for record in unique_records:
                try:
                    symbol = record.get("symbol")
                    if symbol:
                        # Use official company name from NSE master CSV when available
                        # (always overwrites RSS-title garbage in company_master).
                        # When not found in CSV, pass None so the DB COALESCE keeps
                        # any existing stored name rather than overwriting with an RSS title.
                        _lu = _get_symbol_lookup()
                        csv_name = _lu.get_company_name(symbol) if _lu else None
                        face_value = _lu.get_face_value(symbol) if _lu else None
                        company_model.add_or_update(
                            symbol=symbol,
                            company_name=csv_name,  # None if not in CSV — COALESCE keeps existing
                            company_name_fallback=record.get("title", "Unknown"),  # only for new inserts
                            exchange=record.get("_exchange"),
                            face_value=face_value,
                            sector=_lu.get_sector(symbol) if _lu else None,
                            industry=_lu.get_industry(symbol) if _lu else None,
                        )

                        # Download filing content for deeper analysis
                        filing_content = extract_filing_content(
                            record.get("link", "")
                        )

                        # Classify filing using description + downloaded content
                        filing_cat, filing_score = classify_filing(
                            record.get("title", ""),
                            record.get("description", ""),
                            record.get("link", ""),
                            filing_content,
                        )

                        # Parse structured data from XBRL (insider trading, shareholding, RPT, BRSR)
                        structured_data = parse_xbrl_structured_data(
                            record.get("link", "")
                        )

                        # Build snapshot kwargs
                        snapshot_kwargs = dict(
                            data_source=record.get("_exchange", "RSS"),
                            source_file=record.get("_source_file", ""),
                            title=record.get("title", ""),
                            link=record.get("link", ""),
                            description=record.get("description", ""),
                            filing_category=filing_cat,
                            filing_score=filing_score,
                            filing_content=filing_content,
                            pub_date=record.get("pub_date"),
                        )

                        # Merge structured XBRL fields if parsed
                        if structured_data:
                            for col in ('insider_buys', 'insider_sells',
                                        'insider_buy_quantity', 'insider_sell_quantity',
                                        'insider_buy_value', 'insider_sell_value',
                                        'insider_sentiment',
                                        'promoter_holding_percent', 'fii_holding_percent',
                                        'dii_holding_percent',
                                        'related_party_transactions',
                                        'brsr_score', 'regulatory_violations',
                                        'governance_score', 'corporate_action',
                                        'dividend_announced'):
                                if col in structured_data:
                                    snapshot_kwargs[col] = structured_data[col]

                        # Fallback: extract corporate actions from description
                        # text when XBRL didn't produce corporate_action or
                        # dividend data (BSE descriptions often mention these).
                        if not snapshot_kwargs.get('corporate_action') and not snapshot_kwargs.get('dividend_announced'):
                            desc = record.get("description", "")
                            if desc:
                                ca_data = DataExtractor.extract_corporate_action_data(desc)
                                if ca_data.get('corporate_action'):
                                    snapshot_kwargs['corporate_action'] = ca_data['corporate_action']
                                if ca_data.get('dividend_announced'):
                                    snapshot_kwargs['dividend_announced'] = ca_data['dividend_announced']

                        # Parse IFIndAs structured financial results (BSE quarterly/annual)
                        link_url = record.get("link", "")
                        if link_url and 'ifindas.html' in link_url.lower():
                            ifindas_data = parse_ifindas_structured(link_url)
                            if ifindas_data:
                                # Store in financial_results table (persistent, beyond 7-day TTL)
                                try:
                                    fin_model = FinancialResultsModel(self.db)
                                    fin_model.upsert(symbol, ifindas_data)
                                except Exception as _fe:
                                    logger.warning("Failed to store financial result for %s: %s", symbol, _fe)
                                # Merge financial metrics into snapshot (for immediate signal scoring)
                                snap_fin = ifindas_data.get('_snapshot_data', {})
                                for col, val in snap_fin.items():
                                    snapshot_kwargs[col] = val
                                # Use the structured text summary as filing_content if it's richer
                                if ifindas_data.get('_text_summary') and len(
                                        ifindas_data['_text_summary']) > len(filing_content):
                                    snapshot_kwargs['filing_content'] = ifindas_data['_text_summary']

                        # Store snapshot (returns -1 if duplicate)
                        row_id = snapshot_model.add_snapshot(
                            symbol=symbol,
                            fetch_timestamp=_now_ist(),
                            **snapshot_kwargs,
                        )
                        if row_id == -1:
                            skipped_count += 1
                        else:
                            stored_count += 1
                    else:
                        # No symbol extracted - store for manual review.
                        # Skip filing content download — unmatched table has no content column
                        # and downloading 270+ files per cycle costs 300+ seconds.
                        filing_cat, filing_score = classify_filing(
                            record.get("title", ""),
                            record.get("description", ""),
                            record.get("link", ""),
                            "",  # no content needed for classification
                        )
                        self.unmatched_records.add_unmatched(
                            title=record.get("title", ""),
                            link=record.get("link", ""),
                            description=record.get("description", ""),
                            pub_date=record.get("pub_date", _now_ist()),
                            source_file=record.get("_source_file", ""),
                            data_source=record.get("_exchange", "RSS"),
                            filing_category=filing_cat,
                            filing_score=filing_score,
                        )
                        skipped_count += 1

                except Exception as e:
                    logger.error(f"Error storing record {record}: {e}")

            logger.info(f"  Stored {stored_count} records, skipped {skipped_count} (no symbol)")
            timer.mark_checkpoint("storage_end")

            # Step 4.5: Archive files and update manifests — only after DB write succeeds.
            # Doing this after DB write ensures a restart can safely reprocess any
            # files that were parsed but never stored (they won't have been archived yet).
            timer.mark_checkpoint("archive_start")
            logger.info("Step 4.5: Archiving processed files...")

            if files_processed_successfully:
                archive_stats = self.file_archive.archive_batch(
                    files_processed_successfully,
                    file_type="RSS"
                )
                cycle_stats["files_archived"] = archive_stats["successful"]
                cycle_stats["archive_failures"] = archive_stats["failed"]
                logger.info(
                    f"  Archived {archive_stats['successful']} files, "
                    f"{archive_stats['failed']} failures"
                )
                # Mark manifest PROCESSED only for files that were archived
                # (i.e. DB write completed for this cycle).
                for file_path in files_processed_successfully:
                    try:
                        self.file_sync.scanner.update_manifest(
                            file_path,
                            "PROCESSED",
                            record_count=0,  # already committed to DB
                        )
                    except Exception as _me:
                        logger.warning("Failed to update manifest for %s: %s", file_path, _me)

            timer.mark_checkpoint("archive_end")

            # Step 5: Calculate signals — only for symbols active this cycle
            timer.mark_checkpoint("signal_start")
            logger.info("Step 5: Calculating signals...")

            # Score only symbols that had records stored/processed this cycle.
            # Scoring all ~2000 companies every cycle wastes time on stocks with no new data.
            symbols_this_cycle = list({
                r.get("symbol") for r in unique_records if r.get("symbol")
            })
            signals_generated = 0

            for symbol in symbols_this_cycle:
                try:
                    score, score_breakdown = self.signal_scorer.calculate_total_score(
                        symbol
                    )

                    if score > SIGNAL_THRESHOLDS.get("buy_signal", 18):
                        signal_type, desc = SignalClassifier.classify_signal(
                            score,
                            SIGNAL_THRESHOLDS,
                            score_breakdown  # Pass breakdown so classifier can check if data exists
                        )

                        # Generate explanation
                        explanation = SignalExplainer.explain_signal(
                            symbol, score, score_breakdown
                        )

                        # Store signal
                        signal_model = SignalModel(self.db)
                        signal_id = signal_model.add_signal(
                            symbol=symbol,
                            score=score,
                            signal_type=signal_type,
                            triggers=score_breakdown,
                            prediction="Expected upside based on multiple signals",
                            timeline="1-4 weeks",
                        )

                        signals_generated += 1
                        self.total_signals += 1

                        # Persist BUY / BUY_STRONG to notification_history so the
                        # dashboard bell icon shows it across sessions and page reloads.
                        if signal_type in ("BUY", "BUY_STRONG"):
                            try:
                                icon = "🔥" if signal_type == "BUY_STRONG" else "📈"
                                notif_title = f"{icon} {signal_type}: {symbol}"
                                comps = []
                                for _k, _label in (("insider", "Insider"), ("financial", "Fin"),
                                                   ("fii", "FII"), ("governance", "Gov"), ("filing", "Filing")):
                                    _v = score_breakdown.get(_k, 0) or 0
                                    if _v > 0:
                                        comps.append(f"{_label}:{_v:.0f}")
                                notif_msg = f"Score {score:.1f}/100" + (f" | {', '.join(comps)}" if comps else "")
                                # Dedup: skip if same title exists within last 6 hours
                                _dup = self.db.scalar(
                                    "SELECT COUNT(*) FROM notification_history"
                                    " WHERE title = ? AND created_at >= DATEADD(hour, -6, SYSDATETIME())",
                                    (notif_title,)
                                )
                                if not _dup:
                                    self.db.execute(
                                        "INSERT INTO notification_history (title, message, notif_type)"
                                        " VALUES (?, ?, ?)",
                                        (notif_title, notif_msg, signal_type.lower())
                                    )
                                    self.db.commit()
                                    logger.info(f"Notification persisted: {notif_title}")
                            except Exception as _ne:
                                logger.warning(f"Could not write notification for {symbol}: {_ne}")

                        # Check alert filter
                        if self.alert_filter.should_send_alert(symbol):
                            # Send alert
                            alert_result = self.alert_manager.send_alert(
                                symbol, score, signal_type, explanation, signal_id
                            )
                            self.alert_filter.record_alert(symbol)
                            cycle_stats["alerts_sent"] += len(
                                alert_result.get("channels_sent", [])
                            )
                            self.alert_logger.log_alert(
                                symbol, signal_id, signal_type, score, "dashboard"
                            )

                except Exception as e:
                    logger.error(f"Error calculating signal for {symbol}: {e}")

            cycle_stats["signals_generated"] = signals_generated
            logger.info(f"  Generated {signals_generated} signals")

            timer.mark_checkpoint("signal_end")

            # Step 6: Cleanup
            self.dedup_engine.clear_session_cache()
            timer.mark_checkpoint("cleanup")

            timer.end_cycle()
            cycle_stats["end_time"] = _now_ist()
            cycle_stats["duration_seconds"] = timer.get_cycle_time()

            # Record timing for Jobs Status page
            try:
                self.db.execute("""
                    UPDATE job_last_execution SET
                        last_status = 'DONE',
                        result_message = ?,
                        completed_at = ?,
                        duration_seconds = ?,
                        trigger_pending = 0
                    WHERE job_id = 'sync_cycle'
                """, (
                    f"Cycle #{self.sync_cycle_count}: {cycle_stats.get('rss_entries_added', 0)} entries added",
                    cycle_stats["end_time"],
                    cycle_stats["duration_seconds"],
                ))
                self.db.commit()
            except Exception as rec_err:
                logger.debug(f"Could not record sync_cycle timing: {rec_err}")

            logger.info(timer.get_report())
            logger.info(f"=== Sync Cycle #{self.sync_cycle_count} Complete ===\n")

            return cycle_stats

        except Exception as e:
            logger.error(f"Sync cycle failed: {e}", exc_info=True)
            try:
                _err_now = _now_ist()
                self.db.execute("""
                    UPDATE job_last_execution SET
                        last_status = 'ERROR', result_message = ?,
                        completed_at = ?, duration_seconds = ?, trigger_pending = 0
                    WHERE job_id = 'sync_cycle'
                """, (str(e)[:400], _err_now, (_err_now - cycle_stats.get("start_time", _err_now)).total_seconds()))
                self.db.commit()
            except Exception:
                pass
            return {
                "cycle_number": self.sync_cycle_count,
                "error": str(e),
            }

    def start(self):
        """Start the application"""
        try:
            logger.info("Starting application...")

            if TEST_MODE.get("enabled"):
                logger.info("TEST MODE ENABLED - Running single cycle")
                self.run_sync_cycle()
                return

            logger.info("Starting scheduler...")
            # Start schedulers first so manual-trigger polling is active even
            # during the initial sync cycle at process startup.
            self.scheduler.start(
                sync_callback=self.run_sync_cycle,
                trigger_callback=self._check_and_run_triggers,
            )
            # Run first cycle immediately, then continue on the 5-minute schedule.
            self.run_sync_cycle()
            self.scheduler.print_status()

            logger.info("Application started successfully. Press Ctrl+C to stop.")

            # Keep application running
            try:
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                logger.info("Shutdown signal received")
                self.stop()

        except Exception as e:
            logger.error(f"Failed to start application: {e}", exc_info=True)
            sys.exit(1)

    def stop(self):
        """Stop the application"""
        logger.info("Stopping application...")

        try:
            self.scheduler.stop()
            self.db.close()
            logger.info("Application stopped successfully")
        except Exception as e:
            logger.error(f"Error during shutdown: {e}")

    def print_status(self):
        """Print application status"""
        print("\n" + "=" * 60)
        print("STOCK ANALYZER SYSTEM - Status Report")
        print("=" * 60)
        print(f"Sync Cycles: {self.sync_cycle_count}")
        print(f"Total Signals: {self.total_signals}")
        print(f"Alert Stats: {self.alert_filter.get_stats()}\n")

        health_check = SystemHealthCheck(self.db)
        print(health_check.get_health_report())
        print("\n" + "=" * 60)


def main():
    """Main entry point"""
    try:
        app = StockAnalyzerApp()
        app.start()
    except KeyboardInterrupt:
        logger.info("Interrupted by user")
    except Exception as e:
        logger.error(f"Fatal error: {e}", exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
