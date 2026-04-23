"""
Sync all NSE equity list symbols into company_master.
Also cross-references BSE equity list by ISIN to populate bse_code.

Usage:
    .\\venv\\Scripts\\python.exe _sync_nse_symbols.py
"""
import csv
from pathlib import Path
from database.models_sqlserver import SQLServerConnection, CompanyModel

NSE_CSV = Path(__file__).parent / "data" / "nse_equity_list.csv"
BSE_CSV = Path(__file__).parent / "data" / "bse_equity_list.csv"


def load_bse_by_isin() -> dict:
    """Return {isin: bse_scrip_code} from BSE equity list."""
    mapping = {}
    with open(BSE_CSV, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            isin = (row.get("isin_number") or "").strip()
            code = (row.get("scrip_code") or "").strip()
            if isin and code:
                try:
                    mapping[isin] = int(code)
                except ValueError:
                    pass
    return mapping


def main():
    bse_by_isin = load_bse_by_isin()
    print(f"Loaded {len(bse_by_isin)} BSE ISIN->scrip_code mappings")

    db = SQLServerConnection()
    db.connect()
    model = CompanyModel(db)

    before = model.count_total()
    print(f"company_master before: {before} rows")

    ok = 0
    skipped = 0

    with open(NSE_CSV, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))

    print(f"NSE equity list: {len(rows)} symbols — syncing...")

    for row in rows:
        symbol = (row.get("SYMBOL") or "").strip()
        name = (row.get("NAME OF COMPANY") or "").strip()
        isin = (row.get(" ISIN NUMBER") or "").strip()
        face_value_str = (row.get(" FACE VALUE") or "").strip()

        if not symbol:
            skipped += 1
            continue

        face_value = None
        if face_value_str:
            try:
                face_value = float(face_value_str)
            except ValueError:
                pass

        bse_code = bse_by_isin.get(isin)

        model.add_or_update(
            symbol=symbol,
            company_name=name or None,
            exchange="NSE",
            isin=isin or None,
            bse_code=bse_code,
            face_value=face_value,
        )
        ok += 1

    after = model.count_total()
    db.close()

    print(f"\n=== Sync complete ===")
    print(f"  Processed : {ok}")
    print(f"  Skipped   : {skipped}")
    print(f"  Before    : {before} rows")
    print(f"  After     : {after} rows")
    print(f"  New added : {after - before}")


if __name__ == "__main__":
    main()
