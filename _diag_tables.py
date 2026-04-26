import pyodbc
conn = pyodbc.connect(
    'DRIVER={ODBC Driver 17 for SQL Server};SERVER=TAMAJITLAPTOP\\SQLEXPRESS;'
    'DATABASE=StockAnalyzerDBProd;Trusted_Connection=yes;TrustServerCertificate=yes;'
)
cur = conn.cursor()
cur.execute("SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_TYPE='BASE TABLE' ORDER BY TABLE_NAME")
tables = [r[0] for r in cur.fetchall()]
print("TABLES:", tables)

# Check columns of rss_entries / snapshots for event data
for tbl in tables:
    if any(kw in tbl.lower() for kw in ['snapshot', 'rss', 'action', 'event', 'meeting', 'dividend', 'signal']):
        cur.execute(f"SELECT COLUMN_NAME, DATA_TYPE FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME='{tbl}' ORDER BY ORDINAL_POSITION")
        cols = cur.fetchall()
        print(f"\n--- {tbl} ---")
        for c in cols:
            print(f"  {c[0]:40s} {c[1]}")
