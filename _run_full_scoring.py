"""Run full signal scoring pipeline across all company_master symbols."""
import logging
logging.basicConfig(level=logging.WARNING, format='%(levelname)s %(name)s: %(message)s')

import time
from database.models_sqlserver import SQLServerConnection, SignalModel
from analysis.signal_scorer import SignalScorer
from config import SIGNAL_THRESHOLDS

db = SQLServerConnection()
db.connect()
print(f"Connected to: {db.server}  DB: {db.database}")

# Quick sanity check: can 360ONE score?
scorer = SignalScorer(db)
_test_score, _test_bd = scorer.calculate_total_score("360ONE")
print(f"SANITY CHECK — 360ONE score={_test_score:.2f}  breakdown_empty={not _test_bd}")

signal_model = SignalModel(db)

# All symbols in company_master that have recent activity
rows = db.fetch_all("""
    SELECT DISTINCT s.symbol
    FROM raw_5min_snapshots s
    INNER JOIN company_master cm ON cm.symbol = s.symbol
    UNION
    SELECT DISTINCT a.symbol
    FROM archive_daily a
    INNER JOIN company_master cm ON cm.symbol = a.symbol
    WHERE a.date >= DATEADD(DAY, -90, GETDATE())
""")
symbols = [r['symbol'] for r in rows]
total = len(symbols)
print(f"Scoring {total} symbols... first 5: {symbols[:5]}")
print(f"360ONE in list: {'360ONE' in symbols}")

# Quick test on first 3 symbols before main loop
for _s in symbols[:3]:
    _sc, _bd = scorer.calculate_total_score(_s)
    print(f"  PRE-LOOP {_s}: score={_sc:.2f}  empty={not _bd}")


stats = {"scored": 0, "skipped": 0, "errors": 0,
         "strong_buy": 0, "buy": 0, "hold": 0, "watch": 0, "neutral": 0}

t0 = time.time()
for i, symbol in enumerate(symbols):
    try:
        score, breakdown = scorer.calculate_total_score(symbol)
        if score == 0 and not breakdown:
            stats["skipped"] += 1
            continue

        if score >= SIGNAL_THRESHOLDS.get("strong_signal", 85):
            signal_type, prediction, timeline = "STRONG_BUY", "15-25% gain potential", "7-21 days"
            stats["strong_buy"] += 1
        elif score >= SIGNAL_THRESHOLDS.get("buy_signal", 75):
            signal_type, prediction, timeline = "BUY", "5-15% gain potential", "14-30 days"
            stats["buy"] += 1
        elif score >= SIGNAL_THRESHOLDS.get("hold_signal", 50):
            signal_type, prediction, timeline = "HOLD", "Hold position", "30-90 days"
            stats["hold"] += 1
        elif score >= SIGNAL_THRESHOLDS.get("watch_signal", 30):
            signal_type, prediction, timeline = "WATCH", "Monitor for entry", "Watch closely"
            stats["watch"] += 1
        else:
            signal_type, prediction, timeline = "NEUTRAL", "No clear signal", "N/A"
            stats["neutral"] += 1

        signal_model.upsert_daily_score(
            symbol=symbol,
            score=round(score, 2),
            signal_type=signal_type,
            breakdown=breakdown,
            prediction=prediction,
            timeline=timeline,
        )
        stats["scored"] += 1

    except Exception as e:
        stats["errors"] += 1

    # Progress every 100 symbols
    if (i + 1) % 100 == 0:
        elapsed = time.time() - t0
        rate = (i + 1) / elapsed
        eta = (total - i - 1) / rate
        print(f"  Progress: {i+1}/{total}  scored={stats['scored']}  errors={stats['errors']}  ETA={eta:.0f}s")

elapsed = time.time() - t0
print(f"\nDone in {elapsed:.1f}s — {stats}")

cnt = db.fetch_one("SELECT COUNT(*) AS cnt FROM signal_history")
print(f"signal_history total rows: {cnt['cnt']}")

# Show top BUY signals
print("\nTop 20 BUY/STRONG_BUY signals:")
buys = signal_model.get_buy_candidates(min_score=75, days=1)
import json
for b in buys[:20]:
    t = json.loads(b['triggers'] or '{}')
    comp = {k: round(float(v), 1) for k, v in t.items()
            if k in ('insider', 'financial', 'fii', 'governance', 'filing', 'total') and v}
    print(f"  {b['symbol']:15s}  score={b['signal_score']:.1f}  type={b['signal_type']:10s}  {comp}")
