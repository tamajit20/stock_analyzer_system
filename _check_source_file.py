from database.models_sqlserver import SQLServerConnection
db = SQLServerConnection()
db.connect()
# Check NSE event filings with time data
rows = db.fetch_all(
    "SELECT TOP 15 exchange, filing_category, description "
    "FROM raw_5min_snapshots "
    "WHERE filing_category IN ('Board Meeting','Financial Results','General Meeting','Analyst/Investor Meet') "
    "AND exchange = 'NSE' "
    "AND (description LIKE '%Time:%' OR description LIKE '%:00 AM%' OR description LIKE '%:30 AM%' "
    "     OR description LIKE '%:00 PM%' OR description LIKE '%:30 PM%') "
    "AND pub_date >= DATEADD(day,-30,GETDATE()) "
    "ORDER BY id DESC"
)
for r in rows:
    print(r['exchange'], '|', r['filing_category'], '|', repr((r['description'] or '')[:160]))
print(f'Found {len(rows)} NSE rows with time data')

# Also check NSE board meeting date format
rows2 = db.fetch_all(
    "SELECT TOP 5 exchange, filing_category, description "
    "FROM raw_5min_snapshots "
    "WHERE filing_category IN ('Board Meeting','Financial Results') "
    "AND exchange = 'NSE' "
    "AND pub_date >= DATEADD(day,-7,GETDATE()) "
    "ORDER BY id DESC"
)
print('\\n--- NSE recent event descriptions ---')
for r in rows2:
    print(r['exchange'], '|', r['filing_category'], '|', repr((r['description'] or '')[:150]))
db.close()
