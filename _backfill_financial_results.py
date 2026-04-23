"""
Backfill financial_results from archived XML files.

The reporting_unit upsert bug caused all IFIndAs financial result pages
to fail silently. This script re-parses archived XML feeds, finds IFIndAs
URLs, looks up the NSE symbol via BSE scrip code, and upserts into
financial_results.

Usage:
    .\venv\Scripts\python.exe _backfill_financial_results.py
"""
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from symbol_lookup import get_symbol_lookup
from filing_downloader import parse_ifindas_structured
from database.models_sqlserver import SQLServerConnection, FinancialResultsModel

ARCHIVE_DIR = Path(__file__).parent / "archive" / "by_date"

def extract_bse_code_from_url(url: str) -> str | None:
    """Extract BSE scrip code from IFIndAs URL filename.
    E.g. Integrated_Finance_Ind_As_514402_1742026215755_IFIndAs.html -> '514402'
    """
    m = re.search(r'Integrated_Finance_Ind_As_(\d+)_', url, re.IGNORECASE)
    return m.group(1) if m else None


def collect_ifindas_urls() -> list[tuple[str, str]]:
    """Return list of (bse_code, url) from all archived XML files (deduplicated)."""
    seen_urls: set[str] = set()
    results: list[tuple[str, str]] = []

    for xml_file in sorted(ARCHIVE_DIR.rglob("*.xml")):
        try:
            content = xml_file.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        if "ifindas" not in content.lower():
            continue

        try:
            root = ET.fromstring(content)
        except ET.ParseError:
            continue

        for item in root.iter("item"):
            link_el = item.find("link")
            if link_el is None or not link_el.text:
                continue
            url = link_el.text.strip()
            if "ifindas.html" not in url.lower():
                continue
            if url in seen_urls:
                continue
            seen_urls.add(url)
            bse_code = extract_bse_code_from_url(url)
            if bse_code:
                results.append((bse_code, url))

    return results


def main():
    lu = get_symbol_lookup()
    db = SQLServerConnection()
    db.connect()
    fin_model = FinancialResultsModel(db)

    # Check existing symbols in financial_results
    existing = db.fetch_all("SELECT DISTINCT symbol FROM financial_results")
    already_done = {r["symbol"] for r in existing}
    print(f"Already in financial_results: {already_done or '(none)'}")

    pairs = collect_ifindas_urls()
    print(f"\nFound {len(pairs)} unique IFIndAs URLs across archived XML files")

    ok = 0
    skipped_no_symbol = 0
    skipped_parse_fail = 0
    skipped_upsert_fail = 0

    for bse_code, url in pairs:
        symbol = lu.lookup_by_scripcode(bse_code) if lu else None
        if not symbol:
            print(f"  [SKIP no-symbol] BSE {bse_code}: {url[-60:]}")
            skipped_no_symbol += 1
            continue

        print(f"  [{symbol}] BSE {bse_code} -> parsing ...", end=" ", flush=True)
        try:
            data = parse_ifindas_structured(url)
        except Exception as e:
            print(f"PARSE ERROR: {e}")
            skipped_parse_fail += 1
            continue

        if not data:
            print("no data returned")
            skipped_parse_fail += 1
            continue

        try:
            result = fin_model.upsert(symbol, data)
            if result:
                print(f"OK  (period_end={data.get('period_end')}, net_profit={data.get('net_profit')})")
                ok += 1
            else:
                print("upsert returned False")
                skipped_upsert_fail += 1
        except Exception as e:
            print(f"UPSERT ERROR: {e}")
            skipped_upsert_fail += 1

    print(f"\n=== Backfill complete ===")
    print(f"  Upserted OK:       {ok}")
    print(f"  No NSE symbol:     {skipped_no_symbol}")
    print(f"  Parse failed:      {skipped_parse_fail}")
    print(f"  Upsert failed:     {skipped_upsert_fail}")

    final = db.fetch_one("SELECT COUNT(*) AS cnt FROM financial_results")
    print(f"  financial_results rows now: {final['cnt']}")


if __name__ == "__main__":
    main()
