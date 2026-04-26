from database.models_sqlserver import SQLServerConnection
from config import DATABASE_CONFIG
db = SQLServerConnection(DATABASE_CONFIG['server'], DATABASE_CONFIG['database'])
db.connect()

# archive_daily
r = db.fetch_one("SELECT COUNT(*) as n FROM archive_daily WHERE corporate_action LIKE '%DIVIDEND%'")
print('archive_daily (DIVIDEND action rows):', r)

# archive_weekly - dividend_paid
r = db.fetch_one("SELECT COUNT(*) as n FROM archive_weekly WHERE dividend_paid IS NOT NULL")
print('archive_weekly (dividend_paid not null):', r)
r2 = db.fetch_one("SELECT MIN(dividend_paid) as mn, MAX(dividend_paid) as mx FROM archive_weekly WHERE dividend_paid IS NOT NULL")
print('archive_weekly dividend_paid range:', r2)

# archive_annual - dividend_per_share
r = db.fetch_one("SELECT COUNT(*) as n FROM archive_annual WHERE dividend_per_share IS NOT NULL")
print('archive_annual (dividend_per_share not null):', r)
r2 = db.fetch_one("SELECT MIN(dividend_per_share) as mn, MAX(dividend_per_share) as mx FROM archive_annual WHERE dividend_per_share IS NOT NULL")
print('archive_annual dividend_per_share range:', r2)

# signal_history
r = db.fetch_one("SELECT COUNT(*) as n FROM signal_history")
print('signal_history total rows:', r)

# raw_5min_snapshots summary after fix
r = db.fetch_one("SELECT COUNT(*) as n FROM raw_5min_snapshots WHERE corporate_action LIKE '%DIVIDEND%'")
print('raw_5min_snapshots (DIVIDEND action rows):', r)
r2 = db.fetch_all("SELECT symbol, dividend_announced FROM raw_5min_snapshots WHERE corporate_action LIKE '%DIVIDEND%' AND dividend_announced IS NOT NULL AND dividend_announced != 1.0 ORDER BY symbol")
print('raw_5min_snapshots with actual dividend amounts:')
for row in r2:
    print(f"  {row['symbol']:20s}  {float(row['dividend_announced']):.2f}")
