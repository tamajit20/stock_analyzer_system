"""
NSE Symbol Lookup
Maps company names from RSS feeds to NSE trading symbols
using the NSE equity master list (EQUITY_L.csv)
"""

import csv
import re
import logging
from pathlib import Path
from typing import Optional, Dict
from difflib import SequenceMatcher

logger = logging.getLogger(__name__)

# Path to NSE equity list CSV
DATA_DIR = Path(__file__).parent / "data"
NSE_CSV_PATH = DATA_DIR / "nse_equity_list.csv"
BSE_CSV_PATH = DATA_DIR / "bse_equity_list.csv"  # optional BSE list


class SymbolLookup:
    """Lookup NSE trading symbols from company names"""

    def __init__(self, csv_path: Path = NSE_CSV_PATH):
        self._exact: Dict[str, str] = {}       # normalized name -> symbol
        self._partial: Dict[str, str] = {}      # shorter form -> symbol
        self._isin_to_symbol: Dict[str, str] = {}  # ISIN -> NSE symbol
        self._scripcode_to_symbol: Dict[str, str] = {}  # BSE scripcode -> NSE symbol
        self._symbol_to_name: Dict[str, str] = {}  # symbol -> official company name
        self._loaded = False
        self._csv_path = csv_path
        self._load()
        self._load_bse_mapping()

    def _load(self):
        if not self._csv_path.exists():
            logger.warning(f"NSE equity list not found: {self._csv_path}")
            return

        try:
            with open(self._csv_path, "r", encoding="utf-8", errors="replace") as f:
                reader = csv.reader(f)
                headers = next(reader, None)
                for row in reader:
                    if len(row) >= 2:
                        symbol = row[0].strip()
                        name = row[1].strip()
                        if symbol and name:
                            norm = self._normalize(name)
                            self._exact[norm] = symbol
                            self._symbol_to_name[symbol] = name  # store official name
                            # Also index shorter forms
                            short = self._shorten(norm)
                            if short and short != norm:
                                self._partial[short] = symbol
                            # Index by ISIN for BSE cross-reference
                            if len(row) >= 7:
                                isin = row[6].strip().upper()
                                if isin and isin.startswith('INE'):
                                    self._isin_to_symbol[isin] = symbol

            self._loaded = True
            logger.info(f"Symbol lookup loaded: {len(self._exact)} companies, {len(self._isin_to_symbol)} ISINs from NSE master")
        except Exception as e:
            logger.error(f"Error loading NSE equity list: {e}")

    def _load_bse_mapping(self):
        """Load BSE scripcode -> NSE symbol mapping via ISIN cross-reference.
        Uses bse_equity_list.csv if available (columns: Scrip Code, ISIN No, ...).
        """
        if not BSE_CSV_PATH.exists():
            logger.debug("BSE equity list not found, scripcode lookup disabled")
            return
        try:
            with open(BSE_CSV_PATH, "r", encoding="utf-8", errors="replace") as f:
                reader = csv.reader(f)
                headers = [h.strip().lower() for h in next(reader, [])]
                sc_idx = next((i for i, h in enumerate(headers) if 'scrip' in h and 'code' in h), None)
                isin_idx = next((i for i, h in enumerate(headers) if 'isin' in h), None)
                if sc_idx is None or isin_idx is None:
                    logger.warning("BSE CSV missing 'Scrip Code' or 'ISIN' column")
                    return
                count = 0
                for row in reader:
                    if len(row) > max(sc_idx, isin_idx):
                        sc = row[sc_idx].strip()
                        isin = row[isin_idx].strip().upper()
                        if sc and isin and isin in self._isin_to_symbol:
                            self._scripcode_to_symbol[sc] = self._isin_to_symbol[isin]
                            count += 1
            logger.info(f"BSE scripcode mapping loaded: {count} cross-references")
        except Exception as e:
            logger.warning(f"Error loading BSE mapping: {e}")

    def lookup_by_scripcode(self, scripcode: str) -> Optional[str]:
        """Look up NSE symbol by BSE scripcode."""
        return self._scripcode_to_symbol.get(scripcode.strip())

    def get_company_name(self, symbol: str) -> Optional[str]:
        """Get the official company name for a symbol from the NSE master list."""
        return self._symbol_to_name.get(symbol.strip().upper())

    @staticmethod
    def _normalize(name: str) -> str:
        """Normalize a company name for matching"""
        name = name.upper().strip()
        # Remove BSE-style suffixes: "(976640) - EX Date : ..."
        name = re.sub(r'\s*\(\d+\).*$', '', name)
        # Remove "- Ex-Date: ..." or "- EX Date : ..."
        name = re.sub(r'\s*-\s*EX[\s-]*DATE\s*:.*$', '', name, flags=re.IGNORECASE)
        # Remove BSE trailing markers: -$, -N, -B, -BE etc.
        name = re.sub(r'\s*-\s*[$NBE]{1,3}$', '', name)
        # Remove common corporate suffixes (order matters — do inner first)
        for suffix in [
            r'\s+PRIVATE\s+LIMITED$',
            r'\s+PVT\.?\s+LTD\.?$',
            r'\s+LIMITED$',
            r'\s+LTD\.?$',
            r'\s+CORPORATION$',
            r'\s+CORP\.?$',
            r'\s+INC\.?$',
            r'\s+COMPANY$',
            r'\s+CO\.?$',
        ]:
            name = re.sub(suffix, '', name)
        # Remove extra whitespace
        name = re.sub(r'\s+', ' ', name).strip()
        return name

    @staticmethod
    def _shorten(name: str) -> str:
        """Create shorter form by removing common words"""
        words_to_remove = {'INDIA', 'INDUSTRIES', 'INTERNATIONAL', 'ENTERPRISES',
                           'TECHNOLOGIES', 'SOLUTIONS', 'SERVICES', 'FINANCE',
                           'FINANCIAL', 'HOUSING', 'ENERGY', 'POWER', 'INFRA',
                           'INFRASTRUCTURE', 'PHARMA', 'PHARMACEUTICAL'}
        words = name.split()
        shortened = [w for w in words if w not in words_to_remove]
        return ' '.join(shortened) if shortened else name

    def lookup(self, title: str, fuzzy: bool = False) -> Optional[str]:
        """Look up NSE symbol for a company name/RSS title.
        
        Args:
            title: Company name or RSS title to match
            fuzzy: If True, use fuzzy matching for partial matches (slower)
        
        Returns the NSE trading symbol or None if not found.
        """
        if not self._loaded:
            return None

        norm = self._normalize(title)
        if not norm:
            return None

        # 1. Exact normalized match
        if norm in self._exact:
            return self._exact[norm]

        # 2. Check if any NSE name starts with our normalized title
        for nse_name, symbol in self._exact.items():
            if nse_name.startswith(norm) or norm.startswith(nse_name):
                return symbol

        # 3. Try shortened form
        short = self._shorten(norm)
        if short in self._partial:
            return self._partial[short]

        # 4. Fuzzy matching (only if requested, as it's slower)
        if fuzzy and len(norm) >= 4:
            best_match = None
            best_ratio = 0.65  # Minimum similarity threshold
            for nse_name, symbol in self._exact.items():
                ratio = SequenceMatcher(None, norm, nse_name).ratio()
                if ratio > best_ratio:
                    best_ratio = ratio
                    best_match = symbol
            if best_match:
                logger.debug(f"Fuzzy match '{title}' -> {best_match} (ratio: {best_ratio:.2f})")
                return best_match

        return None

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    @property
    def count(self) -> int:
        return len(self._exact)


# Module-level singleton
_instance: Optional[SymbolLookup] = None


def get_symbol_lookup() -> SymbolLookup:
    """Get the singleton SymbolLookup instance"""
    global _instance
    if _instance is None:
        _instance = SymbolLookup()
    return _instance
