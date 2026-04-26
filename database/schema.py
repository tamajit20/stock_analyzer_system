"""
Database schema initialization
For Stock Analyzer System - SQLite3 database
"""

SCHEMA_SQL = """
-- ============================================================================
-- FILE MANIFEST TABLE
-- Track which files have been processed
-- ============================================================================
CREATE TABLE IF NOT EXISTS file_manifest (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_path TEXT UNIQUE NOT NULL,
    file_name TEXT NOT NULL,
    file_size INTEGER,
    md5_hash TEXT,
    last_position INTEGER DEFAULT 0,
    last_sync_time DATETIME,
    last_processed_time DATETIME,
    processing_status TEXT DEFAULT 'NEW',
    record_count INTEGER DEFAULT 0,
    new_records_count INTEGER DEFAULT 0,
    extraction_notes TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_file_manifest_hash ON file_manifest(md5_hash);
CREATE INDEX IF NOT EXISTS idx_file_manifest_status ON file_manifest(processing_status);
CREATE INDEX IF NOT EXISTS idx_file_manifest_path ON file_manifest(file_path);

-- ============================================================================
-- COMPANY MASTER TABLE
-- Static company information
-- ============================================================================
CREATE TABLE IF NOT EXISTS company_master (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT UNIQUE NOT NULL,
    company_name TEXT NOT NULL,
    sector TEXT,
    industry TEXT,
    market_cap_crores DECIMAL,
    isin TEXT,
    nse_code INTEGER,
    bse_code INTEGER,
    exchange TEXT,
    face_value DECIMAL,
    data_available_from DATETIME,
    is_active BOOLEAN DEFAULT 1,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_company_symbol ON company_master(symbol);
CREATE INDEX IF NOT EXISTS idx_company_sector ON company_master(sector);

-- ============================================================================
-- TIER 1: RAW 5-MINUTE SNAPSHOTS (7 days retention)
-- ============================================================================
CREATE TABLE IF NOT EXISTS raw_5min_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    fetch_timestamp DATETIME NOT NULL,
    
    -- Financial metrics
    revenue_crores DECIMAL,
    profit_crores DECIMAL,
    eps DECIMAL,
    operating_margin DECIMAL,
    net_margin DECIMAL,
    debt_to_equity DECIMAL,
    roe DECIMAL,
    
    -- Holdings
    fii_holding_percent DECIMAL,
    dii_holding_percent DECIMAL,
    promoter_holding_percent DECIMAL,
    
    -- Insider trading
    insider_buys INTEGER DEFAULT 0,
    insider_sells INTEGER DEFAULT 0,
    insider_buy_quantity DECIMAL DEFAULT 0,
    insider_sell_quantity DECIMAL DEFAULT 0,
    insider_buy_value DECIMAL DEFAULT 0,
    insider_sell_value DECIMAL DEFAULT 0,
    insider_sentiment TEXT,
    
    -- Corporate actions
    dividend_announced DECIMAL,
    dividend_ex_date DATE,
    corporate_action TEXT,
    
    -- Governance & Scores
    governance_score DECIMAL,
    brsr_score DECIMAL,
    related_party_transactions DECIMAL,
    regulatory_violations INTEGER DEFAULT 0,
    
    -- RSS entry details
    title TEXT,
    link TEXT,
    description TEXT,
    filing_category TEXT,
    filing_score INTEGER DEFAULT 0,
    filing_content TEXT,
    
    -- Metadata
    data_source TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    
    FOREIGN KEY (symbol) REFERENCES company_master(symbol)
);

CREATE INDEX IF NOT EXISTS idx_raw_symbol ON raw_5min_snapshots(symbol);
CREATE INDEX IF NOT EXISTS idx_raw_timestamp ON raw_5min_snapshots(fetch_timestamp);
CREATE INDEX IF NOT EXISTS idx_raw_symbol_timestamp ON raw_5min_snapshots(symbol, fetch_timestamp);
CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_filing ON raw_5min_snapshots(symbol, link, description);

-- ============================================================================
-- RAW RSS ENTRIES (Before processing)
-- ============================================================================
CREATE TABLE IF NOT EXISTS raw_rss_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_feed TEXT NOT NULL,
    title TEXT,
    link TEXT,
    description TEXT,
    pub_date DATETIME,
    source_file TEXT,
    fetch_timestamp DATETIME NOT NULL,
    parsed BOOLEAN DEFAULT 0,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_rss_source ON raw_rss_entries(source_feed);
CREATE INDEX IF NOT EXISTS idx_rss_timestamp ON raw_rss_entries(fetch_timestamp);
CREATE INDEX IF NOT EXISTS idx_rss_parsed ON raw_rss_entries(parsed);

-- ============================================================================
-- TIER 2: ARCHIVE DAILY (90 days retention)
-- One row per stock per day
-- ============================================================================
CREATE TABLE IF NOT EXISTS archive_daily (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    date DATE NOT NULL,
    
    -- Metrics
    open_metric DECIMAL,
    high_metric DECIMAL,
    low_metric DECIMAL,
    close_metric DECIMAL,
    avg_revenue DECIMAL,
    avg_profit DECIMAL,
    avg_eps DECIMAL,
    
    -- Activity
    insider_activity INTEGER,
    insider_buy_count INTEGER,
    insider_sell_count INTEGER,
    insider_buy_value_total DECIMAL DEFAULT 0,
    insider_sell_value_total DECIMAL DEFAULT 0,
    fii_holdings DECIMAL,
    fii_change_daily DECIMAL,
    
    -- Actions
    dividend_ex_date DATE,
    corporate_action TEXT,
    
    archived_date DATETIME DEFAULT CURRENT_TIMESTAMP,
    
    FOREIGN KEY (symbol) REFERENCES company_master(symbol),
    UNIQUE(symbol, date)
);

CREATE INDEX IF NOT EXISTS idx_archive_daily_symbol ON archive_daily(symbol);
CREATE INDEX IF NOT EXISTS idx_archive_daily_date ON archive_daily(date);

-- ============================================================================
-- TIER 3: ARCHIVE WEEKLY (6 months retention)
-- One row per stock per week
-- ============================================================================
CREATE TABLE IF NOT EXISTS archive_weekly (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    week_start DATE NOT NULL,
    week_end DATE NOT NULL,
    
    -- Aggregates
    revenue_avg DECIMAL,
    revenue_trend TEXT,
    profit_avg DECIMAL,
    profit_trend TEXT,
    margin_avg DECIMAL,
    
    -- Activity
    insider_buys_week INTEGER,
    insider_sells_week INTEGER,
    insider_momentum TEXT,
    fii_change_percent DECIMAL,
    fii_trend TEXT,
    
    -- Actions
    dividend_paid DECIMAL,
    
    archived_date DATETIME DEFAULT CURRENT_TIMESTAMP,
    
    FOREIGN KEY (symbol) REFERENCES company_master(symbol),
    UNIQUE(symbol, week_end)
);

CREATE INDEX IF NOT EXISTS idx_archive_weekly_symbol ON archive_weekly(symbol);
CREATE INDEX IF NOT EXISTS idx_archive_weekly_week ON archive_weekly(week_end);

-- ============================================================================
-- TIER 4: ARCHIVE QUARTERLY (Forever)
-- Core financial snapshot per quarter
-- ============================================================================
CREATE TABLE IF NOT EXISTS archive_quarterly (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    fiscal_year INTEGER NOT NULL,
    quarter TEXT NOT NULL,
    quarter_start DATE,
    quarter_end DATE,
    
    -- Financial
    revenue DECIMAL,
    revenue_growth_qoq DECIMAL,
    revenue_growth_yoy DECIMAL,
    profit DECIMAL,
    profit_growth_qoq DECIMAL,
    profit_growth_yoy DECIMAL,
    eps DECIMAL,
    
    -- Ratios
    operating_margin DECIMAL,
    net_margin DECIMAL,
    roe DECIMAL,
    debt_to_equity DECIMAL,
    
    -- Cash flow
    free_cash_flow DECIMAL,
    
    -- Sentiment
    insider_sentiment TEXT,
    fii_entry_exit TEXT,
    
    -- Governance
    governance_score DECIMAL,
    brsr_score DECIMAL,
    regulatory_violations INTEGER,
    
    archived_date DATETIME DEFAULT CURRENT_TIMESTAMP,
    
    FOREIGN KEY (symbol) REFERENCES company_master(symbol),
    UNIQUE(symbol, fiscal_year, quarter)
);

CREATE INDEX IF NOT EXISTS idx_archive_q_symbol ON archive_quarterly(symbol);
CREATE INDEX IF NOT EXISTS idx_archive_q_year ON archive_quarterly(fiscal_year);

-- ============================================================================
-- TIER 5: ARCHIVE ANNUAL (Forever)
-- Long-term reference data
-- ============================================================================
CREATE TABLE IF NOT EXISTS archive_annual (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    fiscal_year INTEGER NOT NULL,
    
    -- Financial
    revenue DECIMAL,
    revenue_cagr_3yr DECIMAL,
    profit DECIMAL,
    profit_cagr_3yr DECIMAL,
    eps DECIMAL,
    
    -- Dividend
    dividend_per_share DECIMAL,
    
    -- Balance sheet
    debt_to_equity DECIMAL,
    market_cap_crores DECIMAL,
    
    -- Classification
    sector TEXT,
    industry TEXT,
    
    archived_date DATETIME DEFAULT CURRENT_TIMESTAMP,
    
    FOREIGN KEY (symbol) REFERENCES company_master(symbol),
    UNIQUE(symbol, fiscal_year)
);

CREATE INDEX IF NOT EXISTS idx_archive_annual_symbol ON archive_annual(symbol);
CREATE INDEX IF NOT EXISTS idx_archive_annual_year ON archive_annual(fiscal_year);

-- ============================================================================
-- LATEST SNAPSHOT (Always current)
-- Dashboard cache - updated every sync
-- ============================================================================
CREATE TABLE IF NOT EXISTS latest_snapshot (
    id INTEGER PRIMARY KEY,
    symbol TEXT UNIQUE NOT NULL,
    last_fetch DATETIME,
    last_update DATETIME,
    
    current_revenue DECIMAL,
    current_profit DECIMAL,
    current_eps DECIMAL,
    latest_fii_holding DECIMAL,
    latest_insider_sentiment TEXT,
    latest_signal_score DECIMAL,
    latest_signal_time DATETIME,
    
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    
    FOREIGN KEY (symbol) REFERENCES company_master(symbol)
);

CREATE INDEX IF NOT EXISTS idx_latest_symbol ON latest_snapshot(symbol);
CREATE INDEX IF NOT EXISTS idx_latest_score ON latest_snapshot(latest_signal_score);

-- ============================================================================
-- SIGNAL HISTORY
-- Log of all signals detected
-- ============================================================================
CREATE TABLE IF NOT EXISTS signal_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    signal_time DATETIME NOT NULL,
    signal_score DECIMAL,
    signal_type TEXT,
    
    -- Signal details
    triggers TEXT,  -- JSON: which signals triggered
    prediction TEXT,  -- Expected % gain
    timeline TEXT,  -- When expected
    
    -- Alert info
    alert_sent BOOLEAN DEFAULT 0,
    alert_channels TEXT,  -- EMAIL, SMS, DASHBOARD
    
    -- Outcome tracking
    outcome_price_now DECIMAL,
    outcome_price_later DECIMAL,
    outcome_actual_percent DECIMAL,
    outcome_correct BOOLEAN,
    accuracy DECIMAL,
    
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    archived_date DATETIME,
    
    FOREIGN KEY (symbol) REFERENCES company_master(symbol)
);

CREATE INDEX IF NOT EXISTS idx_signal_symbol ON signal_history(symbol);
CREATE INDEX IF NOT EXISTS idx_signal_time ON signal_history(signal_time);
CREATE INDEX IF NOT EXISTS idx_signal_score ON signal_history(signal_score);
CREATE INDEX IF NOT EXISTS idx_signal_type ON signal_history(signal_type);

-- ============================================================================
-- ALERT LOG
-- Track all alerts sent
-- ============================================================================
CREATE TABLE IF NOT EXISTS alert_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    signal_id INTEGER,
    
    alert_type TEXT,  -- BUY, SELL, HOLD, WATCH
    score DECIMAL,
    
    channel TEXT,  -- DASHBOARD, EMAIL, SMS
    recipient TEXT,
    status TEXT,  -- SENT, FAILED, PENDING
    
    sent_time DATETIME,
    response TEXT,
    error_message TEXT,
    
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    
    FOREIGN KEY (symbol) REFERENCES company_master(symbol),
    FOREIGN KEY (signal_id) REFERENCES signal_history(id)
);

CREATE INDEX IF NOT EXISTS idx_alert_symbol ON alert_log(symbol);
CREATE INDEX IF NOT EXISTS idx_alert_time ON alert_log(sent_time);
CREATE INDEX IF NOT EXISTS idx_alert_channel ON alert_log(channel);

-- ============================================================================
-- SYSTEM LOG
-- Application-level logging
-- ============================================================================
CREATE TABLE IF NOT EXISTS system_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    log_level TEXT,
    component TEXT,
    message TEXT,
    details TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_syslog_level ON system_log(log_level);
CREATE INDEX IF NOT EXISTS idx_syslog_component ON system_log(component);
CREATE INDEX IF NOT EXISTS idx_syslog_time ON system_log(created_at);

-- ============================================================================
-- UPCOMING EVENTS
-- Persistent store for calendar events (board meetings, dividends, etc.)
-- ============================================================================
CREATE TABLE IF NOT EXISTS upcoming_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    raw_snapshot_id INTEGER,
    symbol TEXT NOT NULL,
    title TEXT,
    description TEXT,
    filing_category TEXT,
    pub_date DATETIME,
    event_date DATE,
    event_time TEXT,
    event_end_time TEXT,
    dividend_ex_date DATE,
    link TEXT,
    corporate_action TEXT,
    source_file TEXT,
    filing_content TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_upcoming_symbol ON upcoming_events(symbol);
CREATE INDEX IF NOT EXISTS idx_upcoming_event_date ON upcoming_events(event_date);
CREATE INDEX IF NOT EXISTS idx_upcoming_pub_date ON upcoming_events(pub_date);
"""

# SQL for cleanup (to be run periodically)
CLEANUP_SQL = """
-- Delete raw 5-min snapshots older than 7 days
DELETE FROM raw_5min_snapshots 
WHERE fetch_timestamp < datetime('now', '-7 days');

-- Delete daily archives older than 90 days
DELETE FROM archive_daily 
WHERE date < date('now', '-90 days');

-- Delete weekly archives older than 180 days
DELETE FROM archive_weekly 
WHERE week_end < date('now', '-180 days');

-- Delete old system logs
DELETE FROM system_log 
WHERE created_at < datetime('now', '-30 days');
"""
