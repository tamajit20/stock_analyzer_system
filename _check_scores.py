"""Check score distribution in signal_history."""
from database.models_sqlserver import SQLServerConnection
import json

db = SQLServerConnection()
db.connect()

rows = db.fetch_all("""
    SELECT signal_type, COUNT(*) AS cnt, 
           CAST(AVG(signal_score) AS DECIMAL(10,1)) AS avg_score, 
           CAST(MAX(signal_score) AS DECIMAL(10,1)) AS max_score
    FROM signal_history
    GROUP BY signal_type ORDER BY max_score DESC
""")
print("Score distribution:")
for r in rows:
    print(f"  {r['signal_type']:10s}  count={r['cnt']}  avg={r['avg_score']}  max={r['max_score']}")

top = db.fetch_all("""
    SELECT TOP 20 symbol, signal_score, signal_type, triggers
    FROM signal_history ORDER BY signal_score DESC
""")
print("\nTop 20 scores:")
for r in top:
    bd = json.loads(r['triggers'] or '{}')
    comp = {k: round(float(v), 1) for k, v in bd.items()
            if k in ('insider', 'financial', 'fii', 'governance', 'filing', 'total') and v}
    print(f"  {r['symbol']:15s}  score={float(r['signal_score']):5.1f}  {comp}")
