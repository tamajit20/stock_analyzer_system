"""Show today's WATCH/BUY/STRONG_BUY signals with component breakdowns."""
import sys
sys.path.insert(0, '.')
from database.models import DatabaseConnection

db = DatabaseConnection()
db.connect()

# First check columns
cols = db.fetch_all("SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME='signal_history' ORDER BY ORDINAL_POSITION")
print("Columns:", [c['COLUMN_NAME'] for c in cols])

rows = db.fetch_all("""
    SELECT TOP 50 symbol, signal_type, signal_score,
           JSON_VALUE(triggers, '$.insider') as insider,
           JSON_VALUE(triggers, '$.financial') as financial,
           JSON_VALUE(triggers, '$.fii') as fii,
           JSON_VALUE(triggers, '$.shareholding') as shareholding,
           JSON_VALUE(triggers, '$.filing') as filing,
           JSON_VALUE(triggers, '$.governance') as governance
    FROM signal_history
    WHERE CAST(created_at AS DATE) = CAST(GETDATE() AS DATE)
      AND signal_type IN ('WATCH','BUY','STRONG_BUY')
    ORDER BY signal_score DESC
""")

print(f"\n{'Symbol':<15} {'Type':<12} {'Score':>6} {'Ins':>5} {'Fin':>5} {'FII':>5} {'Shr':>5} {'Fil':>5} {'Gov':>5}")
print('-' * 70)
for r in rows:
    print(
        f"{r['symbol']:<15} {r['signal_type']:<12} {float(r['signal_score'] or 0):>6.1f}"
        f" {float(r['insider'] or 0):>5.0f}"
        f" {float(r['financial'] or 0):>5.0f}"
        f" {float(r['fii'] or 0):>5.0f}"
        f" {float(r['shareholding'] or 0):>5.0f}"
        f" {float(r['filing'] or 0):>5.0f}"
        f" {float(r['governance'] or 0):>5.0f}"
    )

print(f"\nTotal: {len(rows)} rows")
db.close()
