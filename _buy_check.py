"""Check buy candidates."""
import json
from database.models_sqlserver import SQLServerConnection, SignalModel

db = SQLServerConnection()
db.connect()
signal_model = SignalModel(db)

# Show BUY/STRONG_BUY in signal_history
rows = db.fetch_all("""
    SELECT TOP 20 symbol, signal_score, signal_type, triggers
    FROM signal_history 
    WHERE signal_type IN ('BUY', 'STRONG_BUY')
    ORDER BY signal_score DESC
""")
print(f"BUY/STRONG_BUY in signal_history: {len(rows)}")
for r in rows:
    bd = json.loads(r['triggers'] or '{}')
    comp = {k: round(float(v), 1) for k, v in bd.items()
            if k in ('insider', 'financial', 'fii', 'governance', 'filing', 'total') and v}
    print(f"  {r['symbol']:15s}  score={float(r['signal_score']):5.1f}  type={r['signal_type']:10s}  {comp}")

print()
# Test get_buy_candidates()
buys = signal_model.get_buy_candidates(min_score=18, days=1)
print(f"get_buy_candidates(min_score=18) returned: {len(buys)}")
for b in buys[:10]:
    print(f"  {b['symbol']:15s}  score={float(b['signal_score']):5.1f}")
