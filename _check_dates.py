import pyodbc
conn = pyodbc.connect('DRIVER={ODBC Driver 17 for SQL Server};SERVER=TAMAJITLAPTOP\\SQLEXPRESS;DATABASE=StockAnalyzerDBProd;UID=stockapp;PWD=Kolkata@1;TrustServerCertificate=yes')
cursor = conn.cursor()
cursor.execute("""SELECT TOP 10 id, symbol, fetch_timestamp, created_at, source_file, filing_category 
FROM raw_5min_snapshots ORDER BY created_at DESC""")
cols = [c[0] for c in cursor.description]
for row in cursor.fetchall():
    d = dict(zip(cols, row))
    print(f"  id={d['id']}, sym={d['symbol']}, fetch={d['fetch_timestamp']}, created={d['created_at']}, file={d['source_file']}, cat={d['filing_category']}")
conn.close()
