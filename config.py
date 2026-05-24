# ============================================================================
# PARSER ENGINE CONFIGURATION
# ============================================================================
# Set to 'legacy' for current hardcoded logic, 'modular' for new plugin/registry-based parser
PARSER_ENGINE = 'modular'  # Options: 'legacy', 'modular'

"""
Stock Analyzer System - Central Configuration File
All system settings, paths, thresholds, and credentials
"""

import os
from pathlib import Path
from datetime import datetime, timedelta, timezone

_IST = timezone(timedelta(hours=5, minutes=30))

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
# Override via DATA_SOURCE_ROOT env var (used in Docker: /data/files)
import os as _os
DATA_SOURCE_ROOT = Path(_os.environ.get("DATA_SOURCE_ROOT", "d:/Share/StockAnalyzer/Files"))

# Writable directory for downloaded RSS feeds.
# Local: defaults to DATA_SOURCE_ROOT/RSSFeeds (same as before).
# Docker: set RSS_FEEDS_DIR=/app/rss_feeds to write inside the container
#         (avoids the read-only volume mount error).
RSS_FEEDS_DIR = Path(_os.environ.get("RSS_FEEDS_DIR", str(DATA_SOURCE_ROOT / "RSSFeeds")))

SYNC_FOLDERS = [
    {
        "name": "NSE_RSS_Feeds",
        "path": RSS_FEEDS_DIR / "NSE",
        "pattern": "*.xml",
        "type": "RSS",
        "enabled": True,
    },
    {
        "name": "BSE_RSS_Feeds",
        "path": RSS_FEEDS_DIR / "BSE",
        "pattern": "*.xml",
        "type": "RSS",
        "enabled": True,
    },
    {
        "name": "PIB_RSS_Feeds",
        "path": RSS_FEEDS_DIR / "PIB",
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
    # ================= BSE (Bombay Stock Exchange) — disabled =================
    # {
    #     "exchange": "BSE",
    #     "name": "Sensex RSS",
    #     "url": "https://www.bseindia.com/data/xml/sensexrss.xml",
    #     "enabled": True,
    #     "file_type": "RSS",
    # },
    # {
    #     "exchange": "BSE",
    #     "name": "Notices",
    #     "url": "https://www.bseindia.com/data/xml/notices.xml",
    #     "enabled": True,
    #     "file_type": "RSS",
    # },
    # {
    #     "exchange": "BSE",
    #     "name": "Announcements",
    #     "url": "https://www.bseindia.com/data/xml/announcements.xml",
    #     "enabled": True,
    #     "file_type": "RSS",
    # },
    # {
    #     "exchange": "BSE",
    #     "name": "Corporate Actions",
    #     "url": "https://www.bseindia.com/data/XML/CorpActionFeed.xml",
    #     "enabled": True,
    #     "file_type": "RSS",
    # },
    # {
    #     "exchange": "BSE",
    #     "name": "Voting Results",
    #     "url": "https://www.bseindia.com/data/XML/VotingResultFeed.xml",
    #     "enabled": True,
    #     "file_type": "RSS",
    # },
    # {
    #     "exchange": "BSE",
    #     "name": "Annual Reports",
    #     "url": "https://www.bseindia.com/Data/XML/AnnualReportFeed.xml",
    #     "enabled": True,
    #     "file_type": "RSS",
    # },
    # {
    #     "exchange": "BSE",
    #     "name": "Insider Trading",
    #     "url": "https://www.bseindia.com/Data/XML/InsiderTradingFeed.xml",
    #     "enabled": True,
    #     "file_type": "RSS",
    # },
    # {
    #     "exchange": "BSE",
    #     "name": "Financial Results",
    #     "url": "https://www.bseindia.com/Data/XML/FinancialResultsFeed.xml",
    #     "enabled": True,
    #     "file_type": "RSS",
    # },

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
    "enabled_channels": [],  # Disabled for export mode — enable via config when needed
    "email": {
        "enabled": False,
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
        "enabled": False,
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
    "buy_signal": 40,      # Score >= 40 = BUY — needs strong fundamentals PLUS a catalyst
    "hold_signal": 22,     # Score 22-40 = HOLD — quality company, watch for catalyst
    "watch_signal": 15,    # Score 15-22 = WATCH — some signals present
    "strong_signal": 58,   # Score >= 58 = STRONG_BUY — multiple real catalysts firing (insider buy, FII increase, etc.)
}

SCORING_WEIGHTS = {
    "insider": 25,          # Insider trading activity weight (strongest short-term predictor)
    "financial": 25,        # Financial results weight
    "fii": 15,              # FII/Foreign investor activity weight (confirmatory)
    "shareholding": 10,     # Shareholding pattern change (promoter + DII trend)
    "governance": 15,       # Governance/BRSR score weight (slow-moving)
    "filing": 15,           # Filing classification score weight (event-driven)
    "price_momentum": 15,   # EOD price momentum (volume surge, 52W high, delivery %)
}

# Theoretical max raw score each component can achieve.
# Used to normalize raw scores to 0-100 before applying weights.
COMPONENT_MAX_RAW = {
    "insider": 70,          # multiple_buys(15) + different_designations(25) + ceo_bonus(10) + value_above_500cr(35) → 70 (best realistic path)
    "financial": 100,       # growth(30) + quality(30) + magnitude(13) + margins(20) + fcf(10) = ~103 — set high so only exceptional companies approach 100
    "fii": 40,              # change(20) + reentry(10) + absolute(6) = 36 realistic max
    "shareholding": 35,     # promoter_change(20) + promoter_level(5) + dii_change(8) = 33 realistic max
    "governance": 42,       # brsr(12) + gov(10) + dividend(12) + corp_action(5) + rpt(0) = 39 realistic max
    "filing": 100,          # filing_scorer already outputs 0-100, no rescaling needed
    "price_momentum": 55,   # 52W_high(12) + 5d_return(12) + 20DMA(8) + vol_surge(10) + delivery(8) + vol_trend(5) = 55 realistic max
}

# Insider scoring details
INSIDER_SCORING = {
    "no_activity": 0,
    "single_buy": 5,
    "multiple_buys": 15,
    "different_designations": 25,
    "ceo_chairman_bonus": 10,
    "heavy_selling_penalty": -15,
    # Value-based scoring (trade value in crores)
    # Applied as bonus ON TOP of count-based score
    "value_below_1cr": 0,         # < 1 Cr — trivial / routine ESOP
    "value_1_to_10cr": 5,         # 1–10 Cr — meaningful for small-caps
    "value_10_to_50cr": 12,       # 10–50 Cr — significant for mid-caps
    "value_50_to_100cr": 20,      # 50–100 Cr — serious conviction
    "value_100_to_500cr": 28,     # 100–500 Cr — major promoter bet
    "value_above_500cr": 35,      # > 500 Cr — massive conviction, rare
    # Net sell value penalty (when sell value > buy value)
    "sell_value_10_to_50cr": -8,
    "sell_value_50_to_100cr": -15,
    "sell_value_above_100cr": -25,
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
    # Absolute profit magnitude tiers (in crores)
    # NOTE: Reduced vs raw growth metrics — scale alone is already priced in by market cap.
    # These confirm earnings quality but should NOT dominate the score.
    "profit_above_1000cr": 8,        # > 1000 Cr — large-cap (was 15; market already knows this)
    "profit_100_to_1000cr": 5,       # 100–1000 Cr — solid mid-cap
    "profit_10_to_100cr": 3,         # 10–100 Cr — small-cap with real profits
    "profit_below_10cr": 0,          # < 10 Cr — micro-cap / early stage
    "profit_negative_penalty": -10,  # Net loss
    # Absolute revenue magnitude tiers (in crores)
    "revenue_above_10000cr": 5,      # > 10,000 Cr — established (was 10; already priced in)
    "revenue_1000_to_10000cr": 3,    # 1000–10,000 Cr — solid scale
    "revenue_100_to_1000cr": 2,      # 100–1000 Cr — growing
    "revenue_below_100cr": 0,        # < 100 Cr — early stage
    # Operating cash flow (sourced from IFIndAs financial results)
    "positive_ocf_bonus": 5,         # FCF-positive company
    "negative_ocf_penalty": -5,      # Cash burn
    # Net margin % — relative metric (rewards efficient small-caps)
    "net_margin_above_20pct": 10,
    "net_margin_10_20pct": 6,
    "net_margin_5_10pct": 3,
    "net_margin_negative": -5,
    # ROE % — return on equity (normalised by equity base, scale-independent)
    "roe_above_25pct": 10,
    "roe_15_25pct": 7,
    "roe_10_15pct": 4,
    "roe_5_10pct": 2,
    "roe_negative": -5,
    # Governance / audit quality
    "qualified_audit_penalty": 15,   # Qualified/adverse/disclaimer opinion — major red flag
    "sme_risk_penalty": 5,           # SME platform stock — higher risk profile
    # Liquidity (current ratio)
    "current_ratio_good": 5,         # >= 2.0 — healthy liquidity buffer
    "current_ratio_ok": 3,           # 1.5–2.0 — adequate
    "current_ratio_bad": -8,         # < 1.0 — liquidity crisis risk
    # Interest coverage (EBITDA / interest expense)
    "interest_coverage_good": 5,     # >= 5× — very comfortably covered
    "interest_coverage_ok": 3,       # 2–5× — manageable
    "interest_coverage_bad": -10,    # < 1× — cannot service debt from operations
    # EBITDA margin %
    "ebitda_margin_above_25": 5,     # > 25% — excellent operational efficiency
    "ebitda_margin_above_15": 3,     # 15–25% — good
    "ebitda_margin_above_10": 1,     # 10–15% — acceptable
    # Free cash flow quality
    "positive_fcf_bonus": 5,         # Positive FCF — cash generative business
    "negative_fcf_penalty": -3,      # Negative FCF — burning cash
}

# FII scoring details
FII_SCORING = {
    "stable_static": 0,           # No FII movement = no signal (was 5 free points — removed)
    "increase_0_5_1pct": 10,
    "increase_1_2pct": 15,
    "increase_2pct_plus": 20,
    "reentry_bonus": 10,
    "heavy_exit_penalty": -15,
    # Absolute FII holding level — reduced: high FII is already priced in by the market.
    # These are confirmatory context, not buy signals.
    "fii_above_30pct": 6,            # > 30% — deep institutional ownership (was 15)
    "fii_20_to_30pct": 4,            # 20-30% — strong FII presence (was 10)
    "fii_10_to_20pct": 2,            # 10-20% — moderate FII interest (was 6)
    "fii_5_to_10pct": 1,             # 5-10% — some FII presence (was 3)
    "fii_below_5pct": 0,             # < 5% — negligible FII presence
}

# Shareholding pattern change scoring (promoter + DII quarter-on-quarter change)
SHAREHOLDING_SCORING = {
    # Promoter holding change (absolute % point change between two most recent filings)
    "promoter_increase_2pct_plus":   20,  # Promoter aggressively buying — very bullish
    "promoter_increase_1_2pct":      14,  # Meaningful promoter increase
    "promoter_increase_0_5_1pct":     8,  # Moderate increase
    "promoter_increase_0_0_5pct":     3,  # Marginal increase
    "promoter_stable":                 0,  # No change
    "promoter_decrease_0_1pct":       -5,  # Small reduction (pledge release, minor sale)
    "promoter_decrease_1_2pct":      -12,  # Moderate selling
    "promoter_decrease_2pct_plus":   -20,  # Heavy promoter offloading — bearish
    # Absolute promoter holding level — reduced: static holding is already priced in.
    # Changes (above) are the signal; absolute level is just context.
    "promoter_above_70pct":           5,  # > 70% — very high founder alignment (was 10)
    "promoter_50_70pct":              3,  # 50–70% — good (was 7)
    "promoter_30_50pct":              2,  # 30–50% — moderate (was 4)
    "promoter_below_30pct":           0,  # < 30% — limited skin in game
    # DII (Domestic Institutional) change — confirmatory institutional signal
    "dii_increase_1pct_plus":         8,  # Mutual funds / LIC buying
    "dii_increase_0_1pct":            4,  # Small DII increase
    "dii_stable":                      0,
    "dii_decrease_1pct_plus":         -5,  # DII reducing exposure
}

# Governance scoring details
GOVERNANCE_SCORING = {
    "brsr_60_70": 5,
    "brsr_70_80": 8,
    "brsr_80_plus": 12,
    "governance_high_bonus": 10,       # governance_score >= 80 (voting, complaints, real governance data)
    "governance_mid_bonus": 3,         # governance_score 70-79 (raised threshold in scorer; reduced from 5)
    "governance_low_penalty": -10,     # governance_score < 40
    "no_related_party_issues_bonus": 5,
    "regulatory_violations_penalty": -20,
    "positive_corporate_action_bonus": 5,  # Order wins, fund raising
    # Tiered RPT scoring (related_party_transactions in rupees from XBRL)
    "rpt_below_10cr": 0,              # < 10 Cr — normal for small companies, NOT a positive signal (was 5)
    "rpt_10_to_100cr": 0,             # 10–100 Cr — normal range, neutral
    "rpt_100_to_500cr": -5,           # 100–500 Cr — elevated, mild concern
    "rpt_above_500cr": -6,            # > 500 Cr — elevated, but normal for conglomerates
    # Dividend tiers as % of face value (standard Indian market metric)
    # e.g. ₹10 dividend on ₹2 FV = 500% → top tier
    # NOTE: Token dividends removed as buy signal — only meaningful dividends score
    "dividend_pct_above_500": 12,     # > 500% of FV — very generous (e.g. ₹10 on ₹2 FV)
    "dividend_pct_200_to_500": 8,     # 200–500% of FV — strong
    "dividend_pct_50_to_200": 5,      # 50–200% of FV — decent
    "dividend_pct_below_50": 0,       # < 50% of FV — token, not a buy signal (was 2)
    "no_dividend": 0,
}

# Price momentum scoring (from NSE EOD Bhavcopy)
# Raw score max = 55 (normalised by COMPONENT_MAX_RAW["price_momentum"] = 55)
PRICE_MOMENTUM_SCORING = {
    # 52-week high proximity (breakout confirmation)
    "near_52w_high_3pct":  12,   # within 3% of 52W high — breakout zone
    "near_52w_high_10pct":  7,   # within 10% of 52W high — approaching
    "near_52w_high_20pct":  3,   # within 20% — moderate strength
    "near_52w_low_5pct":  -10,   # within 5% of 52W low — under pressure

    # 5-day price return
    "return_5d_above_8pct":  12,
    "return_5d_4_8pct":       8,
    "return_5d_2_4pct":       5,
    "return_5d_below_neg8":  -10,
    "return_5d_neg4_neg8":    -5,

    # Price vs 20-day moving average
    "above_20dma_2pct":   8,    # > 2% above 20-DMA — confirmed uptrend
    "above_20dma":        4,    # just above 20-DMA
    "below_20dma_5pct":  -3,    # > 5% below 20-DMA — weak trend

    # Volume surge (today vs 20-day avg)
    "vol_surge_2_5x":  10,      # 2.5× avg — strong accumulation signal
    "vol_surge_2x":     7,      # 2.0× avg — meaningful
    "vol_surge_1_5x":   4,      # 1.5× avg — moderate

    # Delivery % (genuine buying vs intraday speculation)
    # Applied only when volume is also above average (vol_ratio >= 1.5)
    "high_delivery_on_surge":  8,   # delivery >= 65% + vol surge >= 1.5×
    "high_delivery":           4,   # delivery >= 50% (any volume)

    # Sustained volume trend (5-day avg vs prior 20-day baseline)
    # Confirms that high volume is persistent, not just a single-day anomaly
    "vol_trend_2x":   5,    # 5d avg >= 2x prior baseline — strong sustained accumulation
    "vol_trend_1_5x": 3,    # 5d avg >= 1.5x prior baseline — moderate sustained trend
}

# Cross-timeline correlation weights
TIMELINE_WEIGHTS = {
    "2_day": 0.40,  # Most recent - 40% weight
    "7_day": 0.30,  # Confirmed trend - 30% weight
    "30_day": 0.20,  # Medium validation - 20% weight
    "90_day": 0.10,  # Context - 10% weight
}

# Signal scorer — timeline weighting thresholds (used in _apply_timeline_weighting)
TIMELINE_THRESHOLDS = {
    "recent_insider_multiplier": 10,    # insider_buys * N for 2-day score
    "week_buy_threshold": 3,            # min buys in 7 days to trigger boost
    "week_boost": 5,                    # points added for 7-day signal
    "month_net_buy_margin": 2,          # buys must exceed sells by this much
    "month_boost": 5,                   # points added for 30-day momentum
    "fii_positive_day_ratio": 0.6,      # 60% positive days = FII consistency
    "fii_60day_boost": 5,               # points added for consistent FII inflow
}

# Signal scorer — filing blend & historical adjustment limits
SIGNAL_SCORER_PARAMS = {
    "filing_blend_best_weight": 0.60,   # weight of best filing in blend
    "filing_blend_avg_weight": 0.40,    # weight of average filing in blend
    "historical_adj_max": 15,           # max absolute historical adjustment (±)
    "fii_trend_max": 5,                 # max ±5 for FII trend
    "insider_trend_max": 4,             # max ±4 for insider trend
    "filing_trend_max": 3,              # max ±3 for filing trend
    "financial_trend_max": 3,           # max ±3 for financial trend
    "filing_quality_threshold": 70,     # score >= this = "high quality" filing day
    # No-catalyst cap: when insider=0, FII=0, shareholding=0, cap final score here.
    # Set BELOW the BUY threshold (40) so that reaching BUY or STRONG_BUY requires
    # at least one real dynamic catalyst (insider buying, FII increase, promoter/DII shift).
    # Without a catalyst, max signal is HOLD (28-39). This ensures only stocks with
    # active buying pressure can become investable signals.
    "no_catalyst_score_cap": 39,
    # Strong-earnings exception: if financial AND filing both score above these thresholds,
    # the no-catalyst cap is raised to no_catalyst_earnings_cap instead of 39.
    # This allows a genuinely strong earnings result (high financial score + quality filing)
    # to trigger BUY — but STRONG_BUY (58+) still requires insider/FII/promoter movement.
    "no_catalyst_earnings_exception_fin_min": 70,  # financial normalized must be >= 70
    "no_catalyst_earnings_exception_fil_min": 70,  # filing normalized must be >= 70
    "no_catalyst_earnings_cap": 52,               # raised cap for earnings exception (BUY allowed, STRONG_BUY not)
    # Acquisition / M&A exception: only real external deals qualify (>=72 excludes New Co=62,
    # JV=68, and base/no-content=70; SAST/own-share purchases excluded by code logic).
    # STRONG_BUY (58+) still requires an active dynamic catalyst (insider/FII/promoter).
    "no_catalyst_ma_exception_filing_min": 70,   # M&A filing_score >= this qualifies (excludes SAST only)
    "no_catalyst_ma_cap": 55,                    # raised cap for full M&A exception (BUY allowed, STRONG_BUY not)
    "no_catalyst_ma_floor": 40,                  # Full M&A floor: Large/Mid/Small deal guarantees BUY-level score
    "no_catalyst_ma_stake_floor": 36,            # Stake acquisition floor: minority stake, lower confidence
    # Buyback exception: active/large buyback signals management undervaluation confidence
    "no_catalyst_buyback_exception_filing_min": 87,  # Buyback filing_score >= this qualifies (active/large)
    "no_catalyst_buyback_cap": 40,               # capped at HOLD max — buyback alone never reaches BUY tab
    "no_catalyst_buyback_floor": 36,             # Buyback floor: modest HOLD-level signal
    # Order win exception: tiered by order value (encoded in filing_score)
    # Score tiers: >=1000Cr=95, 100-1000Cr=90, 10-100Cr=80, <10Cr=65-70
    "no_catalyst_order_exception_filing_min": 80,   # minimum order win score to qualify (>=10 Cr)
    "no_catalyst_order_large_threshold": 90,        # >=100 Cr order
    "no_catalyst_order_large_cap": 55,              # raised cap for large order win
    "no_catalyst_order_large_floor": 42,            # large order floor (strong BUY signal)
    "no_catalyst_order_mid_floor": 38,              # 10-100 Cr order floor
    # SAST Acquisition exception: large outside-buyer SAST filings get a floor (not cap lift)
    # SAST-Disposal (15) and generic SAST/Takeover (45) are excluded naturally by score threshold.
    "sast_large_exception_score_min": 88,           # SAST Acquisition >= 100 Cr (score 88+)
    "sast_mid_exception_score_min": 80,             # SAST Acquisition >= 10 Cr (score 80+)
    "sast_large_floor": 36,                         # floor for large SAST buy (stake M&A level)
    "sast_mid_floor": 33,                           # floor for mid SAST buy (modest HOLD-level)
    # Promoter Pledge Release: debt paydown signals promoter confidence
    "pledge_release_major_floor": 34,               # Major Release >=20% pledged shares released
    "pledge_release_standard_floor": 32,            # Standard Release >=5%
    # Credit rating penalty: soft score deduction — preserves strong insider/FII signals
    "credit_downgrade_score_penalty": 5,            # subtracted from final_score on downgrade
    "credit_default_score_penalty": 10,             # subtracted on actual default rating
    # Catalyst floor: if ANY filing reaches this score threshold, guarantee a minimum
    # total_score regardless of other components being flat.
    # Prevents powerful single events from being buried by composite averaging.
    "catalyst_filing_threshold": 65,   # filing_score >= this = "catalyst event"
    "catalyst_score_floor": 32,        # if catalyst present, total score >= this (WATCH minimum)
}

# ============================================================================
# FILING SCORER CONFIGURATION
# ============================================================================

# Filing classification rules: (category, score, keywords_in_description, keywords_in_link)
# Scores: 80-100 Very High | 60-79 High | 40-59 Medium | 20-39 Low | 0-19 Noise
FILING_RULES_CONFIG = [
    # Very High Value (80-100)
    ("Insider Trading - Buy", 95, ["insider buy"], []),
    ("Buyback", 85, ["buy-back", "buyback", "purpose:buy back"], []),
    ("Bonus Issue", 60, ["purpose:bonus"], []),
    ("Stock Split", 45, ["face value split", "sub-division"], []),
    ("IPO Filing", 80, ["filled adv for its ipo", "filled prosp for its ipo", "ipo"], []),
    # High Value (60-79)
    ("Financial Results", 75, ["period end date", "quarter ending", "financial result", "period ended"], ["financialresult"]),
    ("Order Win", 75, ["order worth", "bagging/receiving order", "intimation of receipt of order"], []),
    ("Promoter Pledge - Release", 70, ["release of pledge", "pledge released", "pledge revoked"], []),
    ("Dividend", 70, ["dividend", "purpose:dividend"], []),
    ("Shareholding Change", 65, ["financial year", "submission type"], ["shareholding"]),
    # Negative signals
    ("Insider Trading - Sell", 15, ["insider sell"], []),
    # Catch-all for InsiderTrading feed entries (direction resolved via XBRL content)
    # BSE: link contains 'insider_trading'; description has 'type of security : equity'
    # NSE: link contains 'insider_trading'
    ("Insider Trading", 50, ["type of security : equity"], ["insider_trading"]),
    ("Promoter Pledge", 30, ["encumbered", "promoter pledge", "name of promoter", "name of the promoter"], []),
    # Medium Value (40-59)
    ("Board Meeting", 55, ["board meeting", "meeting date"], ["boardmeeting", "pibm"]),
    ("Credit Rating", 55, ["credit rating"], []),
    ("Analyst/Investor Meet", 50, ["analyst", "investor", "conference call", "earnings conference", "schedule of meet"], []),
    ("Annual Report", 50, ["as on date"], ["annual_report"]),
    ("Rumour Verification", 50, ["rumour verification"], []),
    ("Product Recall", 50, ["product recall"], []),
    # Low-Medium Value (30-49)
    # Keywords: "kmp" / "key managerial personnel" catch filings that never use the word "director"
    # "cessation" = Indian exchange term for a director leaving the board
    ("Director Change", 48, ["director", "retirement of director", "appointment", "resignation",
                              "cessation", "kmp", "key managerial personnel"], []),
    # Subsidiary / Incorporation — must come BEFORE Acquisition / M&A to prevent false M&A tagging
    # NSE links use "newSubsidiary" / "newCoIncorporation"; BSE uses "incorporation" in description
    # NOTE: keep keywords specific — avoid bare "incorporat" which grabs M&A filings mentioning
    # "to be incorporated companies"
    ("Subsidiary / Incorporation", 45,
     ["new co incorporation", "new company incorporated", "incorporated a new company",
      "incorporation of a new", "wholly owned subsidiary incorporated",
      "incorporation of a subsidiary", "incorporation of subsidiary"],
     ["newcoincorporation", "newsubsidiary"]),
    # M&A / Expansion — genuine acquisitions, JVs, mergers
    # NOTE: bare "acquisition" is intentionally excluded — it matches SAST own-share purchase
    # disclosures (e.g. "Acquisition of 50,000 equity shares"). Those are routed to _classify_sast()
    # by the pre-filter in classify_filing(). Only phrases that unambiguously mean acquiring
    # ANOTHER company or entering a JV/merger are listed here.
    # "acquisition including" catches XBRL M&A titles like
    #   "Acquisition (including agreement to acquire)-XBRL"
    ("Acquisition / M&A", 70,
     ["acquisition including", "agreement to acquire", "definitive agreement",
      "joint venture agreement", "jv agreement", "scheme of amalgamation",
      "strategic acquisition", "acquisition of company", "acquire stake",
      "acquisition of stake", "% stake in",
      "acquisition of shares in", "acquisition of business", "merger agreement",
      "takeover offer"],
     ["jointventure", "amalgamation"]),
    ("Subsidiary Update", 35, ["subsidiary", "dissolution", "wholly owned"], []),
    ("Corporate Governance", 35, ["corporate governance"], ["corporate_governance"]),
    ("Voting Results", 35, ["voting", "postal ballot", "resolution"], ["voting"]),
    ("New Store/Expansion", 35, ["opening of a new", "expansion", "new retail"], []),
    ("Land/Property", 35, ["sale of land", "completion of sale"], []),
    ("Newspaper Publication", 30, ["newspaper", "publication", "public announcement", "corrigendum"], []),
    # Low Value (10-29)
    ("Regulatory Certificate", 20, ["reg.", "certificate", "reg 74"], []),
    ("Debt Interest Payment", 15, ["payment of interest", "debt/others"], []),
    ("Debt Instrument Disclosure", 15, ["cp-ni-disclosure", "disclosure document"], []),
    ("General Update", 15, ["as per attachment", "corporate announcement", "general update"], []),
    ("Type of Security", 15, ["type of security"], []),
    ("BRSR/Sustainability", 15, ["original submission date"], ["brsr"]),
]

# SAST value tiers (score for buy-side SAST by transaction value in crores)
SAST_VALUE_TIERS = {
    "above_1000cr": 95,
    "100_to_1000cr": 88,
    "10_to_100cr": 80,
    "default": 80,
    "disposal": 15,
}

# Acquisition / M&A score tiers
ACQUISITION_SCORES = {
    "large": 85,        # Deal value ≥ 500 Cr
    "mid": 78,          # 100–500 Cr
    "small": 72,        # 10–100 Cr
    "stake": 72,        # Stake acquisition, value unknown
    "jv": 68,           # Joint venture
    "new_co": 62,       # New company incorporation (no stated value)
    "intl_bonus": 5,    # Overseas / international expansion bonus
}

# Board meeting agenda boost values
BOARD_MEETING_BOOSTS = {
    "fund raising": 10, "buyback": 15, "buy-back": 15, "buy back": 15,
    "dividend": 10, "bonus": 10, "split": 10, "preferential issue": 10,
    "financial result": 5, "acquisition": 10, "merger": 10,
    "rights issue": 10, "qip": 10,
}
BOARD_MEETING_KEY_AGENDA_CAP = 80
BOARD_MEETING_STANDARD_CAP = 65

# Buyback score tiers
BUYBACK_SCORES = {
    "active_large": 95,     # Active + ≥1000 Cr
    "active_mid": 92,       # Active + ≥100 Cr
    "active_default": 90,   # Active, size unknown
    "passive_large": 90,    # Not active + ≥1000 Cr
    "passive_mid": 87,      # Not active + ≥100 Cr
}

# Order win score tiers (by value in crores)
ORDER_WIN_SCORES = {
    "above_1000cr": 95,
    "100_to_1000cr": 90,
    "10_to_100cr": 80,
    "1_to_10cr": 70,
    "below_1cr": 65,
}

# Promoter pledge severity tiers (by percentage pledged)
PLEDGE_SCORES = {
    "release_major": 80,     # Release ≥20%
    "release_standard": 72,  # Release ≥5%
    "release_default": 70,   # Release, % unknown
    "ndu": 40,               # Non-disposal undertaking
    "creation_very_high": 12,   # >50% pledged
    "creation_high": 18,        # >20% pledged
    "creation_moderate": 25,    # >5% pledged
    "creation_default": 25,     # Created, % unknown
}

# Dividend per-share bonus tiers
DIVIDEND_SCORES = {
    "per_share_above_50": 12,
    "per_share_20_to_50": 8,
    "per_share_5_to_20": 4,
    "special_base": 78,
    "interim_base": 72,
    "final_base": 72,
    "cap": 95,
    # % of face value tiers (used when face value is known — preferred over flat ₹ tiers)
    "pct_above_500": 12,    # >500% of FV — very generous (e.g. ₹10 on ₹2 FV)
    "pct_200_to_500": 8,    # 200–500% of FV — strong
    "pct_50_to_200": 5,     # 50–200% of FV — decent
    "pct_below_50": 2,      # <50% of FV — token
}

# Credit rating sub-scores
CREDIT_RATING_SCORES = {
    "upgrade": 80,
    "downgrade": 25,
    "default": 15,
    "negative_outlook": 40,
    "positive_outlook": 70,
    "under_watch": 50,
    "reaffirmed": 58,
    "withdrawn": 35,
}

# Financial results content analysis scores
FINANCIAL_RESULTS_SCORES = {
    "profit_growth": 85,
    "loss_decline": 55,
}

# Director change sub-scores
DIRECTOR_CHANGE_SCORES = {
    "open_offer": 75,       # Someone wants to acquire via open offer — strong positive catalyst
    "appointment": 52,      # New director / change — neutral/positive, surfaces in dashboard
    "resignation": 25,      # Warning signal — director leaving
    "key_resignation": 15,  # Strong warning — CEO/MD/CFO/Chairman/Independent director leaving
}

# Rumour verification sub-scores
RUMOUR_SCORES = {
    "denied": 45,
    "confirmed": 60,
}

# Unclassified / fallback scores
FALLBACK_SCORES = {
    "other_corporate": 25,
    "unclassified": 10,
}

# Time decay tiers (age_days → multiplier)
TIME_DECAY_TIERS = [
    (90, 1.0),      # 0-3 months: full value
    (180, 0.75),    # 3-6 months
    (365, 0.5),     # 6-12 months
    (730, 0.25),    # 1-2 years
]
TIME_DECAY_FLOOR = 0.05         # 2+ years
TIME_DECAY_UNKNOWN = 0.5        # unknown date

# Stock rating formula weights
RATING_FORMULA = {
    "top_n": 5,
    "weights": [3, 2.5, 2, 1.5, 1],
    "high_value_threshold": 60,
    "diversity_bonus_per_category": 2,
    "diversity_bonus_max": 10,
    "volume_bonus_per_filing": 0.5,
    "volume_bonus_max": 5,
    "recent_decay_threshold": 0.5,     # decay >= this counts as "recent"
    # Financial health bonus (sourced from financial_results table)
    # Capped at ±15 so it influences but doesn't dominate filing-based score
    "financial_health_bonus_max": 25,    # raised: liquidity + coverage + FCF add headroom
    "financial_health_penalty_max": -10,
    # EOD trading volume trend bonus (sourced from eod_prices table)
    # 5-day avg vs prior 20-day baseline — sustained accumulation signal
    "eod_vol_trend_bonus_max": 5,        # max bonus for rising volume trend
    "eod_vol_trend_penalty_max": -3,     # max penalty for drying-up volume
}

# ============================================================================
# DATA RETENTION & ARCHIVING
# ============================================================================
DATA_RETENTION_POLICY = {
    "raw_5min_days": 14, # Keep raw 5-min snapshots for 14 days (matches M&A significance window)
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
    "sync_interval_minutes": 45,  # Run sync (RSS download + process) every 45 minutes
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
# EXPORT CONFIGURATION
# ============================================================================
EXPORT_CONFIG = {
    "feed_digest_max_items": 50,
    "feed_digest_categories": [
        "Board Meeting",
        "Financial Results",
        "Dividend",
        "Insider Trading",
        "Corporate Action",
        "Buyback",
        "Stock Split",
        "SAST",
        "Shareholding Pattern",
        "Analyst/Investor Meet",
        "Offer Documents",
        "Related Party",
    ],
    "feed_digest_min_score": 1,
    "include_filing_content": True,
    "filing_content_max_chars": 10000,
}

# ============================================================================
# PIPELINE FLAGS — toggle sync/scoring/alerts/archive jobs (reversible)
# ============================================================================
def _env_bool(key: str, default: bool) -> bool:
    val = _os.environ.get(key)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


PIPELINE_FLAGS = {
    "sync_enabled": _env_bool("PIPELINE_SYNC_ENABLED", True),
    "sync_on_startup": _env_bool("PIPELINE_SYNC_ON_STARTUP", True),
    "rss_download_enabled": _env_bool("PIPELINE_RSS_DOWNLOAD_ENABLED", True),
    "filing_download_enabled": _env_bool("PIPELINE_FILING_DOWNLOAD_ENABLED", True),
    # Signal / score calculation (SignalScorer → signal_history)
    "inline_scoring_enabled": _env_bool("PIPELINE_INLINE_SCORING_ENABLED", False),
    "inline_alerts_enabled": _env_bool("PIPELINE_INLINE_ALERTS_ENABLED", False),
    # Notifications (notification_history, bell icon, event/scoring alerts)
    "notifications_enabled": _env_bool("PIPELINE_NOTIFICATIONS_ENABLED", False),
    "file_archive_enabled": _env_bool("PIPELINE_FILE_ARCHIVE_ENABLED", True),
    "background_scheduler_enabled": _env_bool("PIPELINE_BACKGROUND_SCHEDULER_ENABLED", True),
    "jobs": {
        "signal_scoring": _env_bool("PIPELINE_JOB_SIGNAL_SCORING", False),
        "daily_pipeline": False,
        "weekly_pipeline": False,
        "quarterly_pipeline": False,
        "annual_pipeline": False,
        "weekly_cleanup": True,
        "hourly_healthcheck": True,
        "sector_refresh": False,
        "eod_download": False,
        "eod_archival": False,
        "upcoming_events_alert": False,
        "upcoming_events_proximity": False,
    },
}


def pipeline_job_enabled(job_id: str) -> bool:
    """Return whether a scheduler job may run (cron or manual trigger)."""
    jobs = PIPELINE_FLAGS.get("jobs", {})
    if job_id == "signal_scoring":
        return bool(jobs.get("signal_scoring", False))
    if job_id in (
        "upcoming_events_alert",
        "upcoming_events_noon",
        "upcoming_events_day_before_am",
        "upcoming_events_day_before_pm",
        "upcoming_events_event_day_am",
        "upcoming_events_proximity",
    ):
        if job_id == "upcoming_events_proximity":
            return bool(jobs.get("upcoming_events_proximity", False)) and PIPELINE_FLAGS.get(
                "notifications_enabled", False
            )
        return bool(jobs.get("upcoming_events_alert", False)) and PIPELINE_FLAGS.get(
            "notifications_enabled", False
        )
    return bool(jobs.get(job_id, True))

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
# DOWNLOAD RETRY SETTINGS
# ============================================================================
DOWNLOAD_RETRY = {
    "max_retries": 3,          # Total attempts = 1 + max_retries
    "backoff_base": 1.0,       # Base delay in seconds
    "backoff_factor": 2.0,     # Exponential multiplier (1s, 2s, 4s)
    "backoff_max": 10.0,       # Cap on delay between retries
    "retry_on_status": [400, 404, 429, 500, 502, 503, 504],  # HTTP status codes to retry (now includes 400, 404)
    "rss_timeout": 30,         # Timeout for RSS feed downloads
    "filing_timeout": 20,      # Timeout for filing/XBRL downloads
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
    # All values can be overridden via environment variables (used in Docker)
    "server":   _os.environ.get("DB_SERVER",   r"TAMAJITLAPTOP\SQLEXPRESS"),
    "database": _os.environ.get("DB_NAME",     "StockAnalyzerDBProd"),
    "username": _os.environ.get("DB_USER",     ""),   # blank = Windows auth
    "password": _os.environ.get("DB_PASSWORD", ""),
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
    timestamp = datetime.now(_IST).strftime("%Y%m%d")
    return LOG_DIR / f"{log_type}_{timestamp}.log"


def validate_config() -> bool:
    """Validate that all required paths exist or can be created"""
    try:
        # Check data source root
        if not DATA_SOURCE_ROOT.exists():
            print(f"WARNING: Data source root not found: {DATA_SOURCE_ROOT}")
            return False

        # Auto-create RSS feed dirs (needed in Docker where they start empty)
        for f in SYNC_FOLDERS:
            p = Path(f["path"])
            try:
                p.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass  # read-only mount — that's fine, just skip

        # Check at least one sync folder exists (after attempted creation)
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
