"""
Sync BSE-only symbols into company_master.
BSE companies that also trade on NSE are already handled by _sync_nse_symbols.py.
This script adds the remaining BSE-only companies using their scrip_code as the symbol.

Usage:
    .\\venv\\Scripts\\python.exe _sync_bse_symbols.py
"""
import csv
from pathlib import Path
from database.models_sqlserver import SQLServerConnection, CompanyModel

BSE_CSV = Path(__file__).parent / "data" / "bse_equity_list.csv"
NSE_CSV = Path(__file__).parent / "data" / "nse_equity_list.csv"


def load_nse_isins() -> set:
    """Return set of ISINs from NSE equity list (already in company_master)."""
    isins = set()
    with open(NSE_CSV, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            isin = (row.get(" ISIN NUMBER") or "").strip()
            if isin:
                isins.add(isin)
    return isins


def main():
    nse_isins = load_nse_isins()
    print(f"NSE ISINs already loaded: {len(nse_isins)}")

    db = SQLServerConnection()
    db.connect()
    model = CompanyModel(db)

    before = model.count_total()
    print(f"company_master before: {before} rows")

    ok = 0
    skipped_nse = 0
    skipped_inactive = 0
    skipped_no_code = 0

    with open(BSE_CSV, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))

    print(f"BSE equity list: {len(rows)} entries — finding BSE-only...")

    for row in rows:
        scrip_code = (row.get("scrip_code") or "").strip()
        scrip_name = (row.get("scrip_name") or "").strip()
        isin = (row.get("isin_number") or "").strip()
        status = (row.get("status") or "").strip().lower()

        if not scrip_code:
            skipped_no_code += 1
            continue

        # Skip if this ISIN is already covered by an NSE symbol
        if isin and isin in nse_isins:
            skipped_nse += 1
            continue

        # Skip delisted / inactive
        if status and status not in ("active", ""):
            skipped_inactive += 1
            continue

        # Use scrip_code string as the symbol for BSE-only companies
        symbol = scrip_code

        bse_code = None
        try:
            bse_code = int(scrip_code)
        except ValueError:
            pass

        model.add_or_update(
            symbol=symbol,
            company_name=scrip_name or None,
            exchange="BSE",
            isin=isin or None,
            bse_code=bse_code,
        )
        ok += 1

    after = model.count_total()
    db.close()

    print(f"\n=== BSE sync complete ===")
    print(f"  Inserted/updated : {ok}")
    print(f"  Skipped (NSE dup): {skipped_nse}")
    print(f"  Skipped (inactive): {skipped_inactive}")
    print(f"  Skipped (no code): {skipped_no_code}")
    print(f"  Before: {before} rows")
    print(f"  After : {after} rows")
    print(f"  New   : {after - before}")


if __name__ == "__main__":
    main()
