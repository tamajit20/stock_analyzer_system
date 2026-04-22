"""Diagnostic: check DB state and why scoring may be skipping everything."""
import logging
logging.basicConfig(level=logging.WARNING)

from database.models_sqlserver import SQLServerConnection
from config import DATABASE_CONFIG

db = SQLServerConnection()
db.connect()
print(f"Connected to: {db.server}  DB: {db.database}")

# 1) signal_history rows
cnt = db.fetch_one("SELECT COUNT(*) AS cnt FROM signal_history")
print(f"signal_history rows: {cnt['cnt']}")

# 2) Most recent fetch_timestamp in raw_5min_snapshots
r = db.fetch_one("SELECT MAX(fetch_timestamp) AS latest FROM raw_5min_snapshots")
print(f"Most recent snapshot: {r['latest']}")

# 3) How many snapshots are within last 48h?
r2 = db.fetch_one(
    "SELECT COUNT(*) AS cnt FROM raw_5min_snapshots WHERE fetch_timestamp >= DATEADD(HOUR, -48, SYSDATETIME())"
)
print(f"Snapshots within last 48h: {r2['cnt']}")

# 4) How many distinct symbols have snapshots within last 48h?
r3 = db.fetch_one(
    "SELECT COUNT(DISTINCT symbol) AS cnt FROM raw_5min_snapshots WHERE fetch_timestamp >= DATEADD(HOUR, -48, SYSDATETIME())"
)
print(f"Distinct symbols with data in last 48h: {r3['cnt']}")

# 5) Check if 360ONE (which scored in test) has recent data
r4 = db.fetch_all(
    "SELECT TOP 3 symbol, fetch_timestamp, filing_category, filing_score FROM raw_5min_snapshots WHERE symbol='360ONE' ORDER BY fetch_timestamp DESC"
)
print(f"360ONE recent rows:")
for row in r4:
    print(f"  {row}")

# 6) Test direct call to calculate_total_score for one symbol
from analysis.signal_scorer import SignalScorer
scorer = SignalScorer(db)
score, breakdown = scorer.calculate_total_score("360ONE")
print(f"\n360ONE score: {score}")
print(f"360ONE breakdown keys: {list(breakdown.keys()) if breakdown else 'EMPTY'}")
