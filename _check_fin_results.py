import pyodbc, os, sys

cs = (
    "DRIVER={ODBC Driver 18 for SQL Server};"
    "SERVER=" + os.environ.get("DB_SERVER", "host.docker.internal,1433") + ";"
    "DATABASE=" + os.environ.get("DB_NAME", "StockAnalyzerDBProd") + ";"
    "UID=" + os.environ.get("DB_USER", "sa") + ";"
    "PWD=" + os.environ.get("DB_PASSWORD", "") + ";"
    "TrustServerCertificate=yes;"
)
conn = pyodbc.connect(cs)
cur = conn.cursor()

cur.execute("SELECT COUNT(*), CAST(MIN(created_at) AS VARCHAR(30)), CAST(MAX(created_at) AS VARCHAR(30)) FROM financial_results")
r = cur.fetchone()
print(f"Total records : {r[0]}")
print(f"Earliest      : {r[1]}")
print(f"Latest        : {r[2]}")

cur.execute("SELECT quarter, COUNT(*) as cnt FROM financial_results GROUP BY quarter ORDER BY cnt DESC")
print("\nBy quarter:")
for row in cur.fetchall():
    print(f"  {row[0] or 'NULL'} : {row[1]}")

cur.execute("SELECT COUNT(*) FROM financial_results WHERE created_at >= DATEADD(DAY,-7,GETDATE())")
print(f"\nAdded last 7 days : {cur.fetchone()[0]}")

cur.execute("SELECT COUNT(DISTINCT symbol) FROM financial_results")
print(f"Distinct symbols  : {cur.fetchone()[0]}")

cur.execute("SELECT COUNT(*) FROM raw_5min_snapshots WHERE link LIKE '%IFIndAs%'")
print(f"\nIFIndAs links in raw_5min_snapshots (all time) : {cur.fetchone()[0]}")

cur.execute("SELECT COUNT(*) FROM raw_5min_snapshots WHERE link LIKE '%IFIndAs%' AND fetch_timestamp >= DATEADD(DAY,-7,GETDATE())")
print(f"IFIndAs links in raw_5min_snapshots (last 7d)  : {cur.fetchone()[0]}")

# Latest 5 financial_results rows
cur.execute("SELECT TOP 5 symbol, quarter, fiscal_year, CAST(created_at AS VARCHAR(30)), source_url FROM financial_results ORDER BY created_at DESC")
print("\nLatest 5 financial_results rows:")
for row in cur.fetchall():
    print(f"  {row[0]} | Q{row[1]} FY{row[2]} | {row[3]} | {(row[4] or '')[:80]}")

conn.close()
