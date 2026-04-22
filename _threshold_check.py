"""Check score distribution to calibrate realistic thresholds."""
import json
from database.models_sqlserver import SQLServerConnection

db = SQLServerConnection()
db.connect()

rows = db.fetch_all("SELECT signal_score FROM signal_history ORDER BY signal_score DESC")
scores = [float(r['signal_score']) for r in rows]

print(f"Total scored: {len(scores)}")
print(f"Max: {max(scores):.1f}  Avg: {sum(scores)/len(scores):.1f}  Min: {min(scores):.1f}")
print()

thresholds = [5, 10, 12, 15, 18, 20, 22, 25, 27, 30]
print("Stocks above each threshold:")
for t in thresholds:
    cnt = sum(1 for s in scores if s >= t)
    print(f"  >= {t:2d}: {cnt:4d} stocks")
