import pyodbc
conn = pyodbc.connect(
    'DRIVER={ODBC Driver 17 for SQL Server};'
    'SERVER=TAMAJITLAPTOP\\SQLEXPRESS;'
    'DATABASE=StockAnalyzerDBProd;'
    'Trusted_Connection=yes;TrustServerCertificate=yes'
)
cur = conn.cursor()

cur.execute('SELECT COUNT(*) FROM file_issues')
print('file_issues remaining:', cur.fetchone()[0])

cur.execute('''
SELECT
    CASE
        WHEN LOWER(url) LIKE '%/xbrl/outcome_%' THEN 'OUTCOME_'
        WHEN LOWER(url) LIKE '%/xbrl/ann_agreement_%' THEN 'ANN_AGREEMENT_'
        WHEN LOWER(url) LIKE '%/xbrl/cim_%' OR LOWER(url) LIKE '%/xbrl/cimg_%' THEN 'CIMG/CIM'
        WHEN LOWER(url) LIKE '%insider_trading_new.aspx%' THEN 'BSE_INSIDER_PAGE'
        WHEN LOWER(url) LIKE '%xml_closure_trading_window%' THEN 'TRADING_WINDOW'
        WHEN LOWER(url) LIKE '%/xbrlfiles/ifnbfc%' THEN 'IFNBFC'
        WHEN LOWER(url) LIKE '%/xbrlfiles/ifli%' THEN 'IFLI'
        ELSE 'OTHER'
    END AS url_type,
    COUNT(*) as cnt
FROM file_issues
GROUP BY
    CASE
        WHEN LOWER(url) LIKE '%/xbrl/outcome_%' THEN 'OUTCOME_'
        WHEN LOWER(url) LIKE '%/xbrl/ann_agreement_%' THEN 'ANN_AGREEMENT_'
        WHEN LOWER(url) LIKE '%/xbrl/cim_%' OR LOWER(url) LIKE '%/xbrl/cimg_%' THEN 'CIMG/CIM'
        WHEN LOWER(url) LIKE '%insider_trading_new.aspx%' THEN 'BSE_INSIDER_PAGE'
        WHEN LOWER(url) LIKE '%xml_closure_trading_window%' THEN 'TRADING_WINDOW'
        WHEN LOWER(url) LIKE '%/xbrlfiles/ifnbfc%' THEN 'IFNBFC'
        WHEN LOWER(url) LIKE '%/xbrlfiles/ifli%' THEN 'IFLI'
        ELSE 'OTHER'
    END
ORDER BY cnt DESC
''')
print('Remaining by type:')
for r in cur.fetchall():
    print(f'  {r[0]:30s}  {r[1]}')

cur.execute("SELECT COUNT(*) FROM raw_5min_snapshots WHERE data_source='BACKFILL'")
print('Backfill rows inserted:', cur.fetchone()[0])

cur.execute('''
    SELECT TOP 10 symbol, corporate_action, dividend_announced, governance_score
    FROM raw_5min_snapshots WHERE data_source=? ORDER BY id DESC
''', ('BACKFILL',))
print('Sample backfill rows:')
for r in cur.fetchall():
    print(f'  {str(r[0]):15s}  ca={str(r[1])[:50]}  div={r[2]}  gov={r[3]}')

conn.close()
