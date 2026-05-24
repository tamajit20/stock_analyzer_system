"""CSV generation for export endpoints."""

import csv
import io
from typing import Iterable, List, Sequence


def rows_to_csv(rows: Sequence[dict], columns: Sequence[str]) -> str:
    """Serialize dict rows to CSV text with proper quoting."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(columns), extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({col: row.get(col, "") or "" for col in columns})
    return buf.getvalue()
