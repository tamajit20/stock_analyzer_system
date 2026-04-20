"""
Download NSE Equity Master List
Downloads the complete list of NSE-listed companies with symbols
"""
import urllib.request
import ssl
import os
import csv
import json

# NSE equity list URL
NSE_EQUITY_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
# NIFTY 500 index list — has Company Name, Industry, Symbol, Series, ISIN Code
NSE_SECTOR_URL = "https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv"

# Output paths
OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "data")
CSV_PATH = os.path.join(OUTPUT_DIR, "nse_equity_list.csv")
SECTOR_CSV_PATH = os.path.join(OUTPUT_DIR, "nse_sector_list.csv")

def download_nse_list():
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    # NSE requires browser-like headers
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.5",
        "Referer": "https://www.nseindia.com/",
    }

    ctx = ssl.create_default_context()

    req = urllib.request.Request(NSE_EQUITY_URL, headers=headers)
    
    try:
        print(f"Downloading from {NSE_EQUITY_URL}...")
        with urllib.request.urlopen(req, context=ctx, timeout=30) as response:
            data = response.read()
            with open(CSV_PATH, "wb") as f:
                f.write(data)
            print(f"Downloaded {len(data)} bytes -> {CSV_PATH}")
            return True
    except Exception as e:
        print(f"Download failed: {e}")
        # Try alternate URL
        alt_url = "https://archives.nseindia.com/content/equities/EQUITY_L.csv"
        req2 = urllib.request.Request(alt_url, headers=headers)
        try:
            print(f"Trying alternate: {alt_url}...")
            with urllib.request.urlopen(req2, context=ctx, timeout=30) as response:
                data = response.read()
                with open(CSV_PATH, "wb") as f:
                    f.write(data)
                print(f"Downloaded {len(data)} bytes -> {CSV_PATH}")
                return True
        except Exception as e2:
            print(f"Alternate also failed: {e2}")
            return False


def download_nse_sector_list():
    """Download NIFTY 500 index CSV which contains Industry (sector) per symbol.
    Columns: Company Name, Industry, Symbol, Series, ISIN Code
    Saves to data/nse_sector_list.csv. Returns True on success."""
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.5",
        "Referer": "https://www.nseindia.com/",
    }

    ctx = ssl.create_default_context()
    req = urllib.request.Request(NSE_SECTOR_URL, headers=headers)

    try:
        print(f"Downloading sector list from {NSE_SECTOR_URL}...")
        with urllib.request.urlopen(req, context=ctx, timeout=30) as response:
            data = response.read()
            with open(SECTOR_CSV_PATH, "wb") as f:
                f.write(data)
            print(f"Downloaded {len(data)} bytes -> {SECTOR_CSV_PATH}")
            return True
    except Exception as e:
        print(f"Sector list download failed: {e}")
        return False

def verify_csv():
    if not os.path.exists(CSV_PATH):
        print("CSV file not found!")
        return

    with open(CSV_PATH, "r", encoding="utf-8", errors="replace") as f:
        reader = csv.reader(f)
        headers = next(reader, None)
        print(f"\nHeaders: {headers}")
        
        count = 0
        for row in reader:
            count += 1
            if count <= 5:
                print(f"  Row {count}: {row[:4]}")
        print(f"\nTotal rows: {count}")

if __name__ == "__main__":
    if download_nse_list():
        verify_csv()
    else:
        print("\nFailed to download. You may need to manually download from:")
        print("  https://www.nseindia.com/market-data/securities-available-for-trading")
        print(f"  Save as: {CSV_PATH}")
