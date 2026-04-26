import pyodbc
from datetime import datetime, timedelta

conn = pyodbc.connect(
    'DRIVER={ODBC Driver 17 for SQL Server};SERVER=TAMAJITLAPTOP\\SQLEXPRESS;'
    'DATABASE=StockAnalyzerDBProd;Trusted_Connection=yes;TrustServerCertificate=yes;'
)
cur = conn.cursor()

# 1. What filing_category values exist?
print("=== filing_category values in raw_5min_snapshots ===")
cur.execute("SELECT DISTINCT filing_category, COUNT(*) as cnt FROM raw_5min_snapshots WHERE filing_category IS NOT NULL GROUP BY filing_category ORDER BY cnt DESC")
for r in cur.fetchall():
    print(f"  {r[0]:50s}  {r[1]}")

# 2. Sample board meeting / financial results titles
print("\n=== Sample board meeting titles ===")
cur.execute("""
SELECT TOP 20 symbol, title, pub_date, filing_category, description
FROM raw_5min_snapshots
WHERE title LIKE '%board meeting%' OR title LIKE '%Board Meeting%'
   OR filing_category LIKE '%Board Meeting%'
ORDER BY pub_date DESC
""")
for r in cur.fetchall():
    print(f"  [{r[3]}] {r[0]} | {r[1][:80] if r[1] else ''} | {str(r[2])[:19]}")

# 3. Sample financial results
print("\n=== Sample financial result titles ===")
cur.execute("""
SELECT TOP 20 symbol, title, pub_date, filing_category
FROM raw_5min_snapshots
WHERE filing_category LIKE '%Financial%' OR filing_category LIKE '%Result%'
   OR title LIKE '%financial result%' OR title LIKE '%Financial Result%'
ORDER BY pub_date DESC
""")
for r in cur.fetchall():
    print(f"  [{r[3]}] {r[0]} | {r[1][:80] if r[1] else ''} | {str(r[2])[:19]}")

# 4. Raw RSS entries - what do they look like for future dates?
print("\n=== Recent raw_rss_entries ===")
cur.execute("""
SELECT TOP 20 title, pub_date, fetch_timestamp, description
FROM raw_rss_entries
ORDER BY pub_date DESC
""")
for r in cur.fetchall():
    print(f"  {r[1]} | {r[0][:80] if r[0] else ''}")
    if r[3]:
        print(f"    desc: {str(r[3])[:120]}")

# 5. Check description field of snapshots for date patterns (e.g. "meeting on 28-Apr-2026")
print("\n=== Snapshot descriptions with date-like content ===")
cur.execute("""
SELECT TOP 10 symbol, title, description, filing_category, pub_date
FROM raw_5min_snapshots
WHERE description LIKE '%meeting%' OR description LIKE '%result%'
ORDER BY pub_date DESC
""")
for r in cur.fetchall():
    print(f"  {r[0]} [{r[3]}] {r[4]}")
    print(f"    title: {r[1][:80] if r[1] else ''}")
    print(f"    desc:  {str(r[2])[:200] if r[2] else ''}")
