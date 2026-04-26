"""One-time migration: add event_date, event_time, event_end_time to raw_5min_snapshots."""
from database.models_sqlserver import SQLServerConnection

db = SQLServerConnection()
db.connect()

migrations = [
    (
        "event_date DATE NULL",
        "IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS "
        "WHERE TABLE_NAME='raw_5min_snapshots' AND COLUMN_NAME='event_date') "
        "ALTER TABLE raw_5min_snapshots ADD event_date DATE NULL"
    ),
    (
        "event_time NVARCHAR(20) NULL",
        "IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS "
        "WHERE TABLE_NAME='raw_5min_snapshots' AND COLUMN_NAME='event_time') "
        "ALTER TABLE raw_5min_snapshots ADD event_time NVARCHAR(20) NULL"
    ),
    (
        "event_end_time NVARCHAR(20) NULL",
        "IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS "
        "WHERE TABLE_NAME='raw_5min_snapshots' AND COLUMN_NAME='event_end_time') "
        "ALTER TABLE raw_5min_snapshots ADD event_end_time NVARCHAR(20) NULL"
    ),
]

for label, sql in migrations:
    try:
        db.execute(sql)
        db.commit()
        print(f"OK: {label}")
    except Exception as e:
        print(f"FAILED: {label} — {e}")

db.close()
print("Migration complete.")
