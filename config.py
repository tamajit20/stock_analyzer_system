"""
Stock Analyzer System - Central Configuration File
All system settings, paths, thresholds, and credentials
"""

import os
from pathlib import Path
from datetime import datetime

# ============================================================================
# PROJECT PATHS
# ============================================================================
PROJECT_ROOT = Path(__file__).parent
DATABASE_PATH = PROJECT_ROOT / "database" / "stock_analyzer.db"
LOG_DIR = PROJECT_ROOT / "logs"
ARCHIVE_DIR = PROJECT_ROOT / "archive"

# Ensure directories exist
LOG_DIR.mkdir(exist_ok=True)
ARCHIVE_DIR.mkdir(exist_ok=True)

# ============================================================================
# DATA SOURCE CONFIGURATION
# ============================================================================
# All folders to sync from
DATA_SOURCE_ROOT = Path("d:/Share/StockAnalyzer/Files")

SYNC_FOLDERS = [
    {
        "name": "NSE_RSS_Feeds",
        "path": DATA_SOURCE_ROOT / "RSSFeeds" / "NSE",
        "pattern": "*.xml",
        "type": "RSS",
        "enabled": True,
    },
    {
        "name": "BSE_RSS_Feeds",
        "path": DATA_SOURCE_ROOT / "RSSFeeds" / "BSE",
        "pattern": "*.xml",
        "type": "RSS",
        "enabled": True,
    },
    {
        "name": "PIB_RSS_Feeds",
        "path": DATA_SOURCE_ROOT / "RSSFeeds" / "PIB",
        "pattern": "*.xml",
        "type": "RSS",
        "enabled": True,
    },
    {
        "name": "RPT_XBRL_Financial",
        "path": DATA_SOURCE_ROOT / "RPT_1637801_20032026021302_WEB",
        "pattern": "*.xbrl",
        "type": "XBRL",
        "enabled": True,
    },
    {
        "name": "RPT_BRSR",
        "path": DATA_SOURCE_ROOT / "RPT_1637801_20032026021302_WEB",
        "pattern": "*brsr*",
        "type": "XBRL",
        "enabled": True,
    },
]

# ============================================================================
# RSS FEEDS CONFIGURATION (URLs to download)
# ============================================================================
RSS_FEEDS = [
    # ================= BSE (Bombay Stock Exchange) =================
    {
        "exchange": "BSE",
        "name": "Sensex RSS",
        "url": "https://www.bseindia.com/data/xml/sensexrss.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "BSE",
        "name": "Notices",
        "url": "https://www.bseindia.com/data/xml/notices.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "BSE",
        "name": "Announcements",
        "url": "https://www.bseindia.com/data/xml/announcements.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "BSE",
        "name": "Corporate Actions",
        "url": "https://www.bseindia.com/data/XML/CorpActionFeed.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "BSE",
        "name": "Voting Results",
        "url": "https://www.bseindia.com/data/XML/VotingResultFeed.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "BSE",
        "name": "Annual Reports",
        "url": "https://www.bseindia.com/Data/XML/AnnualReportFeed.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "BSE",
        "name": "Insider Trading",
        "url": "https://www.bseindia.com/Data/XML/InsiderTradingFeed.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "BSE",
        "name": "Financial Results",
        "url": "https://www.bseindia.com/Data/XML/FinancialResultsFeed.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    
    # ================= NSE (National Stock Exchange) =================
    {
        "exchange": "NSE",
        "name": "Online Announcements",
        "url": "https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "NSE",
        "name": "Annual Reports",
        "url": "https://nsearchives.nseindia.com/content/RSS/Annual_Reports.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "NSE",
        "name": "Board Meetings",
        "url": "https://nsearchives.nseindia.com/content/RSS/Board_Meetings.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "NSE",
        "name": "BRSR",
        "url": "https://nsearchives.nseindia.com/content/RSS/brsr.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "NSE",
        "name": "Corporate Actions",
        "url": "https://nsearchives.nseindia.com/content/RSS/Corporate_action.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "NSE",
        "name": "Corporate Governance",
        "url": "https://nsearchives.nseindia.com/content/RSS/Corporate_Governance.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "NSE",
        "name": "Daily Buyback",
        "url": "https://nsearchives.nseindia.com/content/RSS/Daily_Buyback.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "NSE",
        "name": "Financial Results",
        "url": "https://nsearchives.nseindia.com/content/RSS/Financial_Results.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "NSE",
        "name": "Insider Trading",
        "url": "https://nsearchives.nseindia.com/content/RSS/Insider_Trading.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "NSE",
        "name": "Investor Complaints",
        "url": "https://nsearchives.nseindia.com/content/RSS/Investor_Complaints.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "NSE",
        "name": "Offer Documents",
        "url": "https://nsearchives.nseindia.com/content/RSS/Offer_Documents.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "NSE",
        "name": "Related Party Transactions",
        "url": "https://nsearchives.nseindia.com/content/RSS/Related_Party_Trans.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "NSE",
        "name": "SAST Regulation 29",
        "url": "https://nsearchives.nseindia.com/content/RSS/Sast_Regulation29.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "NSE",
        "name": "SAST Regulation 31",
        "url": "https://nsearchives.nseindia.com/content/RSS/Sast_Regulation31.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "NSE",
        "name": "SAST Reason for Encumbrance",
        "url": "https://nsearchives.nseindia.com/content/RSS/Sast_ReasonForEncumbrance.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "NSE",
        "name": "Secretarial Compliance",
        "url": "https://nsearchives.nseindia.com/content/RSS/Secretarial_Compliance.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "NSE",
        "name": "Share Transfers",
        "url": "https://nsearchives.nseindia.com/content/RSS/Share_Transfers.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "NSE",
        "name": "Shareholding Pattern",
        "url": "https://nsearchives.nseindia.com/content/RSS/Shareholding_Pattern.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "NSE",
        "name": "Statement of Deviation",
        "url": "https://nsearchives.nseindia.com/content/RSS/Statement_Of_Deviation.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "NSE",
        "name": "Unitholding Patterns",
        "url": "https://nsearchives.nseindia.com/content/RSS/Unitholding_Patterns.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "NSE",
        "name": "Voting Results",
        "url": "https://nsearchives.nseindia.com/content/RSS/Voting_Results.xml",
        "enabled": True,
        "file_type": "RSS",
    },
    {
        "exchange": "NSE",
        "name": "Circulars",
        "url": "https://nsearchives.nseindia.com/content/RSS/Circulars.xml",
        "enabled": True,
        "file_type": "RSS",
    },
]

# ============================================================================
# ALERT CONFIGURATION
# ============================================================================
ALERT_CONFIG = {
    "enabled_channels": ["dashboard", "email"],  # Options: dashboard, email, sms
    "email": {
        "enabled": True,
        "recipients": ["tamajit20@gmail.com"],
        "smtp_server": "smtp.gmail.com",  # Configure if using real email
        "smtp_port": 587,
        "from_address": "stock-analyzer@noreply.com",
        "use_auth": False,  # Set True and configure credentials for real SMTP
    },
    "sms": {
        "enabled": False,
        "recipient": None,  # Phone number
        "provider": "twilio",  # Options: twilio, aws_sns
    },
    "dashboard": {
        "enabled": True,
        "update_interval_seconds": 5,
    },
    # Alert timing
    "send_during_market_hours_only": False,  # Setting to False = 24/7 alerts
    "market_open_time": "09:15",  # IST
    "market_close_time": "15:30",  # IST
    "min_alerts_per_day": 1,  # Minimum alerts before grouping
    "max_alerts_per_day": 10,  # Maximum daily alerts before batching
    "alert_batch_time": "16:00",  # Time to send batch if threshold reached
}

# ============================================================================
# FILE ARCHIVE CONFIGURATION
# ============================================================================
# After files are processed, move them to archive folder for storage
ARCHIVE_CONFIG = {
    "enabled": True,  # Enable file archiving
    "archive_dir": ARCHIVE_DIR,  # Directory to archive files
    "organize_by_date": True,  # Organize archives in YYYY/MM/DD structure
    "organize_by_type": True,  # Also organize by file type (RSS, XBRL, etc.)
    "cleanup_days": 365,  # Delete archived files older than 365 days
    "cleanup_frequency": "daily",  # Run cleanup daily
    "cleanup_time": "02:00",  # Run cleanup at 2:00 AM
    "auto_archive_on_process": True,  # Automatically archive files after processing
}

# ============================================================================
# SIGNAL THRESHOLDS & SCORING
# ============================================================================
SIGNAL_THRESHOLDS = {
    "buy_signal": 75,  # Score > 75 = BUY alert
    "hold_signal": 50,  # Score 50-75 = HOLD
    "watch_signal": 30,  # Score 30-50 = WATCH
    "strong_signal": 85,  # Score > 85 = SMS alert (if enabled)
}

SCORING_WEIGHTS = {
    "insider": 30,  # Insider trading activity weight
    "financial": 25,  # Financial results weight
    "fii": 25,  # FII/Foreign investor activity weight
    "governance": 20,  # Governance/BRSR score weight
    "filing": 25,  # Filing classification score weight
}

# Insider scoring details
INSIDER_SCORING = {
    "no_activity": 0,
    "single_buy": 5,
    "multiple_buys": 15,
    "different_designations": 25,
    "ceo_chairman_bonus": 10,
    "heavy_selling_penalty": -15,
}

# Financial scoring details
FINANCIAL_SCORING = {
    "profit_growth_5_10pct": 5,
    "profit_growth_10_20pct": 10,
    "profit_growth_20pct_plus": 15,
    "margin_improvement_200bps": 5,
    "revenue_growth_15pct_plus": 10,
    "debt_reduced_bonus": 5,
    "debt_increased_penalty": -10,
}

# FII scoring details
FII_SCORING = {
    "stable_static": 5,
    "increase_0_5_1pct": 10,
    "increase_1_2pct": 15,
    "increase_2pct_plus": 20,
    "reentry_bonus": 10,
    "heavy_exit_penalty": -15,
}

# Governance scoring details
GOVERNANCE_SCORING = {
    "brsr_60_70": 5,
    "brsr_70_80": 8,
    "brsr_80_plus": 12,
    "governance_high_bonus": 10,       # governance_score >= 80 (voting, complaints)
    "governance_mid_bonus": 5,         # governance_score 60-79
    "governance_low_penalty": -10,     # governance_score < 40
    "no_related_party_issues_bonus": 5,
    "regulatory_violations_penalty": -20,
    "positive_corporate_action_bonus": 5,  # Order wins, fund raising
}

# Cross-timeline correlation weights
TIMELINE_WEIGHTS = {
    "2_day": 0.40,  # Most recent - 40% weight
    "7_day": 0.30,  # Confirmed trend - 30% weight
    "30_day": 0.20,  # Medium validation - 20% weight
    "90_day": 0.10,  # Context - 10% weight
}

# ============================================================================
# DATA RETENTION & ARCHIVING
# ============================================================================
DATA_RETENTION_POLICY = {
    "raw_5min_days": 7,  # Keep raw 5-min snapshots for 7 days
    "archive_daily_days": 90,  # Keep daily aggregates for 90 days
    "archive_weekly_days": 180,  # Keep weekly for 6 months
    "archive_quarterly_forever": True,  # Keep quarterly forever
    "archive_annual_forever": True,  # Keep annual forever
}

# ============================================================================
# DATA WINDOWS FOR CORRELATION
# ============================================================================
DATA_WINDOWS = {
    "immediate": 2,  # 2-day immediate window
    "short_term": 7,  # 7-day short-term window
    "medium_term": 30,  # 30-day medium-term window
    "long_term": 90,  # 90-day long-term window
    "annual": 365,  # 365-day annual window
}

# ============================================================================
# SCHEDULER CONFIGURATION
# ============================================================================
SCHEDULER_CONFIG = {
    "sync_interval_minutes": 5,  # Run sync every 5 minutes
    "archive_time": "01:00",  # Run archive at 1:00 AM
    "archive_day_frequency": "daily",  # Archive daily
    "archive_weekly_day": "Sunday",  # Weekly archive on Sunday
    "max_cycle_time_seconds": 240,  # Max 4 minutes per cycle
    "retry_attempts": 3,
    "retry_backoff_seconds": [10, 20, 40],  # Exponential backoff
}

# ============================================================================
# STOCK TRACKING CONFIGURATION
# ============================================================================
STOCK_CONFIG = {
    "auto_discover": True,  # Auto-discover stocks from feeds
    "stock_list": None,  # Set to list of symbols if using predefined
    "track_all_rss_stocks": True,  # Track whatever comes in RSS feeds
}

# ============================================================================
# LOGGING CONFIGURATION
# ============================================================================
LOGGING_CONFIG = {
    "level": "INFO",  # DEBUG, INFO, WARNING, ERROR, CRITICAL
    "format": "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    "max_file_size_mb": 10,
    "backup_count": 5,
}

# ============================================================================
# TEST/DEMO MODE CONFIGURATION
# ============================================================================
TEST_MODE = {
    "enabled": False,
    "demo_signals": False,  # Generate dummy signals for testing
    "demo_signal_interval_minutes": 10,  # Send demo signal every 10 min
    "demo_stocks": ["INFY", "TCS", "RELIANCE", "HDFC", "WIPRO"],
    "demo_min_score": 70,
    "demo_max_score": 95,
    "send_demo_alerts": False,  # Don't actually send alerts for demo
}

# ============================================================================
# PROCESSING LIMITS & SAFETY
# ============================================================================
PROCESSING_LIMITS = {
    "max_records_per_cycle": 10000,
    "max_file_size_mb": 100,
    "max_memory_percent": 80,
    "archive_task_timeout_seconds": 1800,
    "file_lock_timeout_seconds": 30,
}

# ============================================================================
# DATABASE OPTIMIZATION
# ============================================================================
DATABASE_CONFIG = {
    # SQL Server settings
    "server": r"TAMAJITLAPTOP\SQLEXPRESS",
    "database": "StockAnalyzerDB",
    "connection_timeout": 30,
    # Legacy SQLite settings (kept for reference)
    "pragma_journal_mode": "WAL",
    "pragma_synchronous": "NORMAL",
    "pragma_cache_size": -64000,
    "pragma_foreign_keys": True,
    "check_same_thread": False,
}

# ============================================================================
# HELPER FUNCTIONS
# ============================================================================
def get_log_file(log_type: str = "main") -> Path:
    """Get log file path with timestamp"""
    timestamp = datetime.now().strftime("%Y%m%d")
    return LOG_DIR / f"{log_type}_{timestamp}.log"


def validate_config() -> bool:
    """Validate that all required paths exist or can be created"""
    try:
        # Check data source root
        if not DATA_SOURCE_ROOT.exists():
            print(f"WARNING: Data source root not found: {DATA_SOURCE_ROOT}")
            return False

        # Check at least one sync folder exists
        existing_folders = [f for f in SYNC_FOLDERS if Path(f["path"]).exists()]
        if not existing_folders:
            print("WARNING: No sync folders found. Check SYNC_FOLDERS paths.")
            return False

        print(f"[OK] Config validation passed. Found {len(existing_folders)} active sync folders.")
        return True
    except Exception as e:
        print(f"ERROR during config validation: {e}")
        return False


# ============================================================================
# CONSTANTS
# ============================================================================
COMPANY_NAME = "Stock Analyzer System"
VERSION = "1.0"
PHASE = "Core System (No AI)"
