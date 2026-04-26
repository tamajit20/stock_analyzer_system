import pyodbc, re
from datetime import datetime, timedelta

conn = pyodbc.connect(
    'DRIVER={ODBC Driver 17 for SQL Server};SERVER=TAMAJITLAPTOP\\SQLEXPRESS;'
    'DATABASE=StockAnalyzerDBProd;Trusted_Connection=yes;TrustServerCertificate=yes;'
)
cur = conn.cursor()

# Find entries where description has a future date
cur.execute("""
SELECT TOP 100 symbol, title, description, filing_category, pub_date, dividend_ex_date
FROM raw_5min_snapshots
WHERE filing_category IN (
    'Board Meeting','Board Meeting - Key Agenda','Financial Results',
    'Dividend','Analyst/Investor Meet','Dividend - Final','Dividend - Interim',
    'Financial Results - Profit/Growth', 'Financial Results - Loss/Decline'
)
AND pub_date >= DATEADD(day,-14,GETDATE())
ORDER BY pub_date DESC
""")
rows = cur.fetchall()
print(f"Found {len(rows)} rows")
for r in rows:
    desc = r[2] or ''
    # extract meeting date from description
    m = re.search(r'[Mm]eeting\s*[Dd]ate\s*[:\-]?\s*(\d{1,2}[-/ ][A-Za-z]{3}[-/ ]\d{4})', desc)
    dt_str = m.group(1).strip() if m else ''
    ex_date = r[5]
    print(f'[{r[3]}] {r[0]} | pub={str(r[4])[:10]} | ex_date={ex_date} | meeting_dt="{dt_str}"')
    if desc and (dt_str or ex_date):
        print(f'  desc: {desc[:200]}')
