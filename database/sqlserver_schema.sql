-- ============================================================================
-- SQL SERVER SCHEMA - Stock Analyzer System
-- Server: TAMAJITLAPTOP\SQLEXPRESS
--
-- This file is DB-agnostic. Connect to the target database before running:
--   Local/test : sqlcmd -S "...\SQLEXPRESS" -E -d StockAnalyzerDB    -i sqlserver_schema.sql
--   Docker/prod: sqlcmd -S "...\SQLEXPRESS" -E -d StockAnalyzerDBProd -i sqlserver_schema.sql
--
-- To create the database first:
--   sqlcmd -S "...\SQLEXPRESS" -E -Q "CREATE DATABASE StockAnalyzerDBProd;"
-- ============================================================================

-- ============================================================================
-- FILE MANIFEST TABLE
-- Track which files have been processed
-- ============================================================================
CREATE TABLE file_manifest (
    id INT PRIMARY KEY IDENTITY(1,1),
    file_path NVARCHAR(500) UNIQUE NOT NULL,
    file_name NVARCHAR(255) NOT NULL,
    file_size BIGINT,
    md5_hash NVARCHAR(32),
    last_position BIGINT DEFAULT 0,
    last_sync_time DATETIME2,
    last_processed_time DATETIME2,
    processing_status NVARCHAR(50) DEFAULT 'NEW',
    record_count INT DEFAULT 0,
    new_records_count INT DEFAULT 0,
    extraction_notes NVARCHAR(MAX),
    created_at DATETIME2 DEFAULT SYSDATETIME(),
    updated_at DATETIME2 DEFAULT SYSDATETIME()
);

CREATE INDEX idx_file_manifest_hash ON file_manifest(md5_hash);
CREATE INDEX idx_file_manifest_status ON file_manifest(processing_status);
CREATE INDEX idx_file_manifest_path ON file_manifest(file_path);

-- ============================================================================
-- COMPANY MASTER TABLE
-- Static company information
-- ============================================================================
CREATE TABLE company_master (
    id INT PRIMARY KEY IDENTITY(1,1),
    symbol NVARCHAR(20) UNIQUE NOT NULL,
    company_name NVARCHAR(255) NOT NULL,
    sector NVARCHAR(100),
    industry NVARCHAR(100),
    market_cap_crores DECIMAL(15,2),
    isin NVARCHAR(20),
    nse_code INT,
    bse_code INT,
    exchange NVARCHAR(10),
    face_value DECIMAL(10,2),
    data_available_from DATETIME2,
    is_active BIT DEFAULT 1,
    created_at DATETIME2 DEFAULT SYSDATETIME(),
    updated_at DATETIME2 DEFAULT SYSDATETIME()
);

CREATE INDEX idx_company_symbol ON company_master(symbol);
CREATE INDEX idx_company_sector ON company_master(sector);

-- ============================================================================
-- TIER 1: RAW 5-MINUTE SNAPSHOTS (7 days retention)
-- ============================================================================
CREATE TABLE raw_5min_snapshots (
    id INT PRIMARY KEY IDENTITY(1,1),
    symbol NVARCHAR(20) NOT NULL,
    fetch_timestamp DATETIME2 NOT NULL,
    
    -- Financial metrics
    revenue_crores DECIMAL(15,2),
    profit_crores DECIMAL(15,2),
    eps DECIMAL(10,2),
    operating_margin DECIMAL(5,2),
    net_margin DECIMAL(5,2),
    debt_to_equity DECIMAL(10,2),
    roe DECIMAL(5,2),
    
    -- Holdings
    fii_holding_percent DECIMAL(5,2),
    dii_holding_percent DECIMAL(5,2),
    promoter_holding_percent DECIMAL(5,2),
    
    -- Insider trading
    insider_buys INT DEFAULT 0,
    insider_sells INT DEFAULT 0,
    insider_buy_quantity DECIMAL(15,2) DEFAULT 0,
    insider_sell_quantity DECIMAL(15,2) DEFAULT 0,
    insider_buy_value DECIMAL(18,2) DEFAULT 0,
    insider_sell_value DECIMAL(18,2) DEFAULT 0,
    insider_sentiment NVARCHAR(50),
    
    -- Corporate actions
    dividend_announced DECIMAL(10,2),
    dividend_ex_date DATE,
    corporate_action NVARCHAR(500),
    
    -- Governance & Scores
    governance_score DECIMAL(5,2),
    brsr_score DECIMAL(5,2),
    related_party_transactions DECIMAL(15,2),
    regulatory_violations INT DEFAULT 0,
    
    -- Filing / RSS entry fields
    title NVARCHAR(MAX),
    link NVARCHAR(500),
    description NVARCHAR(MAX),
    filing_category NVARCHAR(100),
    filing_score DECIMAL(5,2),
    filing_content NVARCHAR(MAX),

    -- Metadata
    data_source NVARCHAR(100),             -- 'NSE' or 'BSE'
    source_file NVARCHAR(200),             -- RSS filename e.g. 'insider_trading.xml'
    insider_buy_value DECIMAL(18,2) DEFAULT 0,
    insider_sell_value DECIMAL(18,2) DEFAULT 0,
    created_at DATETIME2 DEFAULT SYSDATETIME(),
    
    FOREIGN KEY (symbol) REFERENCES company_master(symbol)
);

CREATE INDEX idx_raw_symbol ON raw_5min_snapshots(symbol);
CREATE INDEX idx_raw_timestamp ON raw_5min_snapshots(fetch_timestamp);
CREATE INDEX idx_raw_symbol_timestamp ON raw_5min_snapshots(symbol, fetch_timestamp);

-- ============================================================================
-- RAW RSS ENTRIES (Before processing)
-- ============================================================================
CREATE TABLE raw_rss_entries (
    id INT PRIMARY KEY IDENTITY(1,1),
    source_feed NVARCHAR(255) NOT NULL,
    title NVARCHAR(MAX),
    link NVARCHAR(500),
    description NVARCHAR(MAX),
    pub_date DATETIME2,
    source_file NVARCHAR(500),
    fetch_timestamp DATETIME2 NOT NULL,
    parsed BIT DEFAULT 0,
    created_at DATETIME2 DEFAULT SYSDATETIME()
);

CREATE INDEX idx_rss_source ON raw_rss_entries(source_feed);
CREATE INDEX idx_rss_timestamp ON raw_rss_entries(fetch_timestamp);
CREATE INDEX idx_rss_parsed ON raw_rss_entries(parsed);

-- ============================================================================
-- TIER 2: ARCHIVE DAILY (90 days retention)
-- One row per stock per day
-- ============================================================================
CREATE TABLE archive_daily (
    id INT PRIMARY KEY IDENTITY(1,1),
    symbol NVARCHAR(20) NOT NULL,
    date DATE NOT NULL,
    
    -- Metrics
    open_metric DECIMAL(10,2),
    high_metric DECIMAL(10,2),
    low_metric DECIMAL(10,2),
    close_metric DECIMAL(10,2),
    avg_revenue DECIMAL(15,2),
    avg_profit DECIMAL(15,2),
    avg_eps DECIMAL(10,2),
    
    -- Activity
    insider_activity INT,
    insider_buy_count INT,
    insider_sell_count INT,
    insider_buy_value_total DECIMAL(18,2) DEFAULT 0,
    insider_sell_value_total DECIMAL(18,2) DEFAULT 0,
    fii_holdings DECIMAL(5,2),
    fii_change_daily DECIMAL(5,2),
    
    -- Actions
    dividend_ex_date DATE,
    corporate_action NVARCHAR(500),
    
    -- Filing aggregates
    filing_count INT DEFAULT 0,
    max_filing_score DECIMAL(5,2),
    avg_filing_score DECIMAL(5,2),
    top_filing_category NVARCHAR(100),
    
    archived_date DATETIME2 DEFAULT SYSDATETIME(),
    
    FOREIGN KEY (symbol) REFERENCES company_master(symbol),
    UNIQUE(symbol, date)
);

CREATE INDEX idx_archive_daily_symbol ON archive_daily(symbol);
CREATE INDEX idx_archive_daily_date ON archive_daily(date);

-- ============================================================================
-- TIER 3: ARCHIVE WEEKLY (6 months retention)
-- One row per stock per week
-- ============================================================================
CREATE TABLE archive_weekly (
    id INT PRIMARY KEY IDENTITY(1,1),
    symbol NVARCHAR(20) NOT NULL,
    week_start DATE NOT NULL,
    week_end DATE NOT NULL,
    
    -- Aggregates
    revenue_avg DECIMAL(15,2),
    revenue_trend NVARCHAR(50),
    profit_avg DECIMAL(15,2),
    profit_trend NVARCHAR(50),
    margin_avg DECIMAL(5,2),
    
    -- Activity
    insider_buys_week INT,
    insider_sells_week INT,
    insider_momentum NVARCHAR(50),
    fii_change_percent DECIMAL(5,2),
    fii_trend NVARCHAR(50),
    
    -- Actions
    dividend_paid DECIMAL(10,2),
    
    -- Filing aggregates
    filing_count_week INT DEFAULT 0,
    max_filing_score_week DECIMAL(5,2),
    avg_filing_score_week DECIMAL(5,2),
    
    archived_date DATETIME2 DEFAULT SYSDATETIME(),
    
    FOREIGN KEY (symbol) REFERENCES company_master(symbol),
    UNIQUE(symbol, week_end)
);

CREATE INDEX idx_archive_weekly_symbol ON archive_weekly(symbol);
CREATE INDEX idx_archive_weekly_week ON archive_weekly(week_end);

-- ============================================================================
-- TIER 4: ARCHIVE QUARTERLY (Forever)
-- Core financial snapshot per quarter
-- ============================================================================
CREATE TABLE archive_quarterly (
    id INT PRIMARY KEY IDENTITY(1,1),
    symbol NVARCHAR(20) NOT NULL,
    fiscal_year INT NOT NULL,
    quarter NVARCHAR(5) NOT NULL,
    quarter_start DATE,
    quarter_end DATE,
    
    -- Financial
    revenue DECIMAL(15,2),
    revenue_growth_qoq DECIMAL(5,2),
    revenue_growth_yoy DECIMAL(5,2),
    profit DECIMAL(15,2),
    profit_growth_qoq DECIMAL(5,2),
    profit_growth_yoy DECIMAL(5,2),
    eps DECIMAL(10,2),
    
    -- Ratios
    operating_margin DECIMAL(5,2),
    net_margin DECIMAL(5,2),
    roe DECIMAL(5,2),
    debt_to_equity DECIMAL(10,2),
    
    -- Cash flow
    free_cash_flow DECIMAL(15,2),
    
    -- Sentiment
    insider_sentiment NVARCHAR(50),
    fii_entry_exit NVARCHAR(50),
    
    -- Governance
    governance_score DECIMAL(5,2),
    brsr_score DECIMAL(5,2),
    regulatory_violations INT,
    
    -- Filing aggregates
    filing_count_qtr INT DEFAULT 0,
    max_filing_score_qtr DECIMAL(5,2),
    avg_filing_score_qtr DECIMAL(5,2),
    
    archived_date DATETIME2 DEFAULT SYSDATETIME(),
    
    FOREIGN KEY (symbol) REFERENCES company_master(symbol),
    UNIQUE(symbol, fiscal_year, quarter)
);

CREATE INDEX idx_archive_q_symbol ON archive_quarterly(symbol);
CREATE INDEX idx_archive_q_year ON archive_quarterly(fiscal_year);

-- ============================================================================
-- TIER 5: ARCHIVE ANNUAL (Forever)
-- Long-term reference data
-- ============================================================================
CREATE TABLE archive_annual (
    id INT PRIMARY KEY IDENTITY(1,1),
    symbol NVARCHAR(20) NOT NULL,
    fiscal_year INT NOT NULL,
    
    -- Financial
    revenue DECIMAL(15,2),
    revenue_cagr_3yr DECIMAL(5,2),
    profit DECIMAL(15,2),
    profit_cagr_3yr DECIMAL(5,2),
    eps DECIMAL(10,2),
    
    -- Dividend
    dividend_per_share DECIMAL(10,2),
    
    -- Balance sheet
    debt_to_equity DECIMAL(10,2),
    market_cap_crores DECIMAL(15,2),
    
    -- Classification
    sector NVARCHAR(100),
    industry NVARCHAR(100),
    
    archived_date DATETIME2 DEFAULT SYSDATETIME(),
    
    FOREIGN KEY (symbol) REFERENCES company_master(symbol),
    UNIQUE(symbol, fiscal_year)
);

CREATE INDEX idx_archive_annual_symbol ON archive_annual(symbol);
CREATE INDEX idx_archive_annual_year ON archive_annual(fiscal_year);

-- ============================================================================
-- LATEST SNAPSHOT (Always current)
-- Dashboard cache - updated every sync
-- ============================================================================
CREATE TABLE latest_snapshot (
    id INT PRIMARY KEY IDENTITY(1,1),
    symbol NVARCHAR(20) UNIQUE NOT NULL,
    last_fetch DATETIME2,
    last_update DATETIME2,
    
    current_revenue DECIMAL(15,2),
    current_profit DECIMAL(15,2),
    current_eps DECIMAL(10,2),
    latest_fii_holding DECIMAL(5,2),
    latest_insider_sentiment NVARCHAR(50),
    latest_signal_score DECIMAL(5,2),
    latest_signal_time DATETIME2,
    
    updated_at DATETIME2 DEFAULT SYSDATETIME(),
    
    FOREIGN KEY (symbol) REFERENCES company_master(symbol)
);

CREATE INDEX idx_latest_symbol ON latest_snapshot(symbol);
CREATE INDEX idx_latest_score ON latest_snapshot(latest_signal_score);

-- ============================================================================
-- SIGNAL HISTORY
-- Log of all signals detected
-- ============================================================================
CREATE TABLE signal_history (
    id INT PRIMARY KEY IDENTITY(1,1),
    symbol NVARCHAR(20) NOT NULL,
    signal_time DATETIME2 NOT NULL,
    signal_score DECIMAL(5,2),
    signal_type NVARCHAR(50),
    
    -- Signal details
    triggers NVARCHAR(MAX),  -- JSON: which signals triggered
    prediction NVARCHAR(50),  -- Expected % gain
    timeline NVARCHAR(100),  -- When expected
    
    -- Alert info
    alert_sent BIT DEFAULT 0,
    alert_channels NVARCHAR(255),  -- EMAIL, SMS, DASHBOARD
    
    -- Outcome tracking
    outcome_price_now DECIMAL(10,2),
    outcome_price_later DECIMAL(10,2),
    outcome_actual_percent DECIMAL(5,2),
    outcome_correct BIT,
    accuracy DECIMAL(5,2),
    
    created_at DATETIME2 DEFAULT SYSDATETIME(),
    archived_date DATETIME2,
    
    FOREIGN KEY (symbol) REFERENCES company_master(symbol)
);

CREATE INDEX idx_signal_symbol ON signal_history(symbol);
CREATE INDEX idx_signal_time ON signal_history(signal_time);
CREATE INDEX idx_signal_score ON signal_history(signal_score);
CREATE INDEX idx_signal_type ON signal_history(signal_type);

-- ============================================================================
-- ALERT LOG
-- Track all alerts sent
-- ============================================================================
CREATE TABLE alert_log (
    id INT PRIMARY KEY IDENTITY(1,1),
    symbol NVARCHAR(20) NOT NULL,
    signal_id INT,
    
    alert_type NVARCHAR(50),  -- BUY, SELL, HOLD, WATCH
    score DECIMAL(5,2),
    
    channel NVARCHAR(50),  -- DASHBOARD, EMAIL, SMS
    recipient NVARCHAR(255),
    status NVARCHAR(50),  -- SENT, FAILED, PENDING
    
    sent_time DATETIME2,
    response NVARCHAR(MAX),
    error_message NVARCHAR(MAX),
    
    created_at DATETIME2 DEFAULT SYSDATETIME(),
    
    FOREIGN KEY (symbol) REFERENCES company_master(symbol),
    FOREIGN KEY (signal_id) REFERENCES signal_history(id)
);

CREATE INDEX idx_alert_symbol ON alert_log(symbol);
CREATE INDEX idx_alert_time ON alert_log(sent_time);
CREATE INDEX idx_alert_channel ON alert_log(channel);

-- ============================================================================
-- SYSTEM LOG
-- Application-level logging
-- ============================================================================
CREATE TABLE system_log (
    id INT PRIMARY KEY IDENTITY(1,1),
    log_level NVARCHAR(50),
    component NVARCHAR(100),
    message NVARCHAR(MAX),
    details NVARCHAR(MAX),
    created_at DATETIME2 DEFAULT SYSDATETIME()
);

CREATE INDEX idx_syslog_level ON system_log(log_level);
CREATE INDEX idx_syslog_component ON system_log(component);
CREATE INDEX idx_syslog_time ON system_log(created_at);

-- ============================================================================
-- UNMATCHED RECORDS
-- RSS entries that couldn't be matched to a stock symbol
-- Used for debugging symbol extraction and manual review
-- ============================================================================
CREATE TABLE unmatched_records (
    id INT PRIMARY KEY IDENTITY(1,1),
    title NVARCHAR(MAX) NOT NULL,
    link NVARCHAR(500),
    description NVARCHAR(MAX),
    pub_date DATETIME2,
    source_file NVARCHAR(200),
    data_source NVARCHAR(100),  -- 'NSE' or 'BSE'
    
    -- Extraction details
    extraction_attempt NVARCHAR(MAX),  -- What symbol extraction was attempted
    filing_category NVARCHAR(100),
    filing_score DECIMAL(5,2),
    
    -- Manual review
    suggested_symbol NVARCHAR(20),  -- Manually assigned symbol
    review_status NVARCHAR(50),  -- NEW, REVIEWED, ASSIGNED, REJECTED
    reviewer_notes NVARCHAR(MAX),
    
    created_at DATETIME2 DEFAULT SYSDATETIME(),
    reviewed_at DATETIME2
);

CREATE INDEX idx_unmatched_source ON unmatched_records(source_file);
CREATE INDEX idx_unmatched_status ON unmatched_records(review_status);
CREATE INDEX idx_unmatched_date ON unmatched_records(created_at);

GO

-- ============================================================================
-- FILE ISSUES
-- Log of failed or unknown file types/schemas encountered
-- ============================================================================
CREATE TABLE file_issues (
    id INT PRIMARY KEY IDENTITY(1,1),
    timestamp DATETIME2 DEFAULT SYSDATETIME(),
    url NVARCHAR(500) NOT NULL,
    file_type NVARCHAR(20),         -- e.g., 'pdf', 'xml', 'zip', 'xlsx'
    issue_type NVARCHAR(100),       -- e.g., 'EXTRACTION_FAILED', 'UNKNOWN_TYPE', 'CORRUPT_FILE'
    message NVARCHAR(255),          -- Error or issue description
    sample NVARCHAR(500)            -- Sample of problematic content
);

CREATE INDEX idx_file_issues_timestamp ON file_issues(timestamp DESC);
CREATE INDEX idx_file_issues_type ON file_issues(file_type);
CREATE INDEX idx_file_issues_issue ON file_issues(issue_type);

GO

-- ============================================================================
-- UPCOMING EVENTS
-- Persistent store for calendar events (board meetings, dividends, etc.)
-- Separate from raw_5min_snapshots so retention doesn't delete future events.
-- Records are removed once the event date passes (via daily cleanup).
-- ============================================================================
CREATE TABLE upcoming_events (
    id INT PRIMARY KEY IDENTITY(1,1),
    raw_snapshot_id INT,               -- Source row in raw_5min_snapshots (no FK — will be purged)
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
);

CREATE INDEX idx_upcoming_symbol ON upcoming_events(symbol);
CREATE INDEX idx_upcoming_event_date ON upcoming_events(event_date);
CREATE INDEX idx_upcoming_pub_date ON upcoming_events(pub_date);

GO

-- ============================================================================
-- VERIFY ALL TABLES CREATED
-- ============================================================================
SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_TYPE = 'BASE TABLE'
ORDER BY TABLE_NAME;

GO
