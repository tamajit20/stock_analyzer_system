from database.models_sqlserver import SQLServerConnection
from config import DATABASE_CONFIG
db = SQLServerConnection(DATABASE_CONFIG['server'], DATABASE_CONFIG['database'])
db.connect()

# Check suspicious values - show their descriptions
suspicious = db.fetch_all("""
    SELECT id, symbol, dividend_announced, description, corporate_action
    FROM raw_5min_snapshots
    WHERE dividend_announced IS NOT NULL
      AND dividend_announced != 1.0
      AND corporate_action LIKE '%DIVIDEND%'
    ORDER BY symbol, id
""")

# Flag values that look potentially wrong (> 50 or specific ones)
print(f"Total rows with dividend amounts: {len(suspicious)}")
print()
print("=== Rows with amounts > 50 (potentially face-value based) ===")
for r in suspicious:
    val = float(r['dividend_announced'])
    if val > 50:
        desc = (r['description'] or '')[:200]
        print(f"  id={r['id']} | {r['symbol']:20s} | amount={val:.2f}")
        print(f"    desc: {desc}")
        print()

print("=== DCBBANK and PATANJALI remaining rows ===")
for r in suspicious:
    if r['symbol'] in ('DCBBANK', 'PATANJALI'):
        desc = (r['description'] or '')[:200]
        print(f"  id={r['id']} | {r['symbol']:20s} | amount={float(r['dividend_announced']):.2f}")
        print(f"    desc: {desc}")
        print()
