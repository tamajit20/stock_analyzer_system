"""
RSS Feed Parser
Extract financial data from RSS XML feeds
"""

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Optional
from datetime import datetime, timedelta, timezone
import re
import logging

# IST = UTC+5:30
_IST = timezone(timedelta(hours=5, minutes=30))
_UTC = timezone.utc

def _to_ist_naive(dt: datetime, fmt: str) -> datetime:
    """Convert parsed datetime to naive IST.
    - If dt is aware (has tzinfo from %z), convert to IST then strip tz.
    - If fmt ends with 'GMT' or 'Z', treat as UTC and convert.
    - Otherwise assume the source is already IST (e.g. BSE feeds).
    """
    if dt.tzinfo is not None:
        # Aware datetime — convert to IST and strip
        return dt.astimezone(_IST).replace(tzinfo=None)
    if 'GMT' in fmt or fmt.endswith('Z'):
        # Naive but format implies UTC
        return dt.replace(tzinfo=_UTC).astimezone(_IST).replace(tzinfo=None)
    # Naive, no UTC hint — assume IST already (BSE/NSE local times)
    return dt

logger = logging.getLogger(__name__)

# Lazy-loaded symbol lookup
_symbol_lookup = None

def _get_lookup():
    global _symbol_lookup
    if _symbol_lookup is None:
        try:
            from symbol_lookup import get_symbol_lookup
            _symbol_lookup = get_symbol_lookup()
        except Exception as e:
            logger.warning(f"Symbol lookup unavailable: {e}")
            _symbol_lookup = False  # sentinel to avoid retrying
    return _symbol_lookup if _symbol_lookup else None


class RSSParser:
    """Parse RSS feeds for financial data"""

    def __init__(self):
        self.namespaces = {
            "atom": "http://www.w3.org/2005/Atom",
            "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
        }

    def parse_file(self, file_path: Path) -> List[Dict]:
        """Parse RSS file and extract entries"""
        try:
            tree = ET.parse(file_path)
            root = tree.getroot()

            entries = []

            # Try different RSS formats
            # Note: ElementTree expands namespaces, so rdf:RDF becomes {http://...}RDF
            if root.tag.endswith("}RDF") or root.tag == "RDF":
                entries = self._parse_rdf_feed(root)
            elif root.tag.endswith("rss"):
                entries = self._parse_rss_feed(root)
            elif root.tag.endswith("feed"):
                entries = self._parse_atom_feed(root)

            logger.info(f"Parsed {len(entries)} entries from {file_path.name}")
            return entries
        except Exception as e:
            logger.error(f"Error parsing RSS file {file_path}: {e}")
            return []

    def _parse_rdf_feed(self, root: ET.Element) -> List[Dict]:
        """Parse RDF/RSS 1.0 format"""
        entries = []

        for item in root.findall(".//rdf:Description", self.namespaces):
            entry = self._extract_rdf_item_data(item)
            if entry:
                entries.append(entry)

        return entries

    def _parse_rss_feed(self, root: ET.Element) -> List[Dict]:
        """Parse RSS 2.0 format"""
        entries = []

        for item in root.findall(".//item"):
            entry = self._extract_rss_item_data(item)
            if entry:
                entries.append(entry)

        return entries

    def _parse_atom_feed(self, root: ET.Element) -> List[Dict]:
        """Parse Atom format"""
        entries = []

        for entry in root.findall("atom:entry", self.namespaces):
            data = self._extract_atom_entry_data(entry)
            if data:
                entries.append(data)

        return entries

    def _extract_rdf_item_data(self, item: ET.Element) -> Optional[Dict]:
        """Extract data from RDF item"""
        try:
            title = item.findtext("http://purl.org/rss/1.0/title", "")
            link = item.findtext("http://purl.org/rss/1.0/link", "")
            description = item.findtext("http://purl.org/rss/1.0/description", "")
            pub_date_str = item.findtext("http://purl.org/rss/1.0/date", "")

            if not title:
                return None

            pub_date = self._parse_date(pub_date_str) if pub_date_str else datetime.now(_IST).replace(tzinfo=None)

            return {
                "title": title.strip(),
                "link": link.strip(),
                "description": description.strip(),
                "pub_date": pub_date,
                "symbol": self._extract_symbol(title),
            }
        except Exception as e:
            logger.debug(f"Error extracting RDF item: {e}")
            return None

    def _extract_rss_item_data(self, item: ET.Element) -> Optional[Dict]:
        """Extract data from RSS 2.0 item"""
        try:
            title = item.findtext("title", "").strip()
            link = item.findtext("link", "").strip()
            description = item.findtext("description", "").strip()
            pub_date_str = item.findtext("pubDate", "")
            scripcode = item.findtext("scripcode", "").strip()  # BSE scripcode

            if not title:
                return None

            pub_date = self._parse_date(pub_date_str) if pub_date_str else datetime.now(_IST).replace(tzinfo=None)
            # 1. BSE scripcode tag (most reliable for BSE feeds that include it)
            # 2. Numeric code in title: "Company Name (502761)" — present in all BSE feeds
            # 3. NSE URL-embedded symbol (reliable for NSE annual report feeds)
            # 4. Name-based lookup (fallback)
            symbol = None
            lookup = _get_lookup()
            if scripcode and lookup:
                symbol = lookup.lookup_by_scripcode(scripcode)
            if not symbol:
                # Many BSE feeds omit <scripcode> but include it in title: "Name (NUMERIC)"
                code_in_title = re.search(r'\((\d{5,9})\)', title)
                if code_in_title and lookup:
                    symbol = lookup.lookup_by_scripcode(code_in_title.group(1))
            if not symbol and link:
                # NSE annual report URLs embed the symbol: .../AR_29247_RAIN_2025... or .../SME_AR_29247_SYMBOL_2025...
                url_match = re.search(r'/(?:SME_)?AR_\d+_([A-Z0-9]+)_', link)
                if url_match:
                    symbol = url_match.group(1)
            if not symbol:
                symbol = self._extract_symbol(title)

            return {
                "title": title,
                "link": link,
                "description": description,
                "pub_date": pub_date,
                "symbol": symbol,
            }
        except Exception as e:
            logger.debug(f"Error extracting RSS item: {e}")
            return None

    def _extract_atom_entry_data(self, entry: ET.Element) -> Optional[Dict]:
        """Extract data from Atom entry"""
        try:
            title = entry.findtext("atom:title", "", self.namespaces).strip()
            link_elem = entry.find("atom:link", self.namespaces)
            link = link_elem.get("href", "") if link_elem is not None else ""
            description = entry.findtext("atom:summary", "", self.namespaces).strip()
            pub_date_str = entry.findtext("atom:published", "", self.namespaces)

            if not title:
                return None

            pub_date = self._parse_date(pub_date_str) if pub_date_str else datetime.now(_IST).replace(tzinfo=None)

            return {
                "title": title,
                "link": link,
                "description": description,
                "pub_date": pub_date,
                "symbol": self._extract_symbol(title),
            }
        except Exception as e:
            logger.debug(f"Error extracting Atom entry: {e}")
            return None

    @staticmethod
    def _extract_symbol(text: str) -> Optional[str]:
        """Extract stock symbol from text using NSE master list lookup"""
        if not text:
            return None

        # 1. Try NSE equity master lookup (most reliable)
        lookup = _get_lookup()
        if lookup:
            symbol = lookup.lookup(text)
            if symbol:
                return symbol

        # 2. Fallback: regex patterns for [SYMBOL] or (SYMBOL)
        # Exclude known exchange/market abbreviations that are not ticker symbols
        _NOT_SYMBOLS = {"BSE", "NSE", "MCX", "NCDEX", "NFO", "CDS", "ETF", "SME", "IPO"}
        patterns = [r"\[([A-Z]{2,15})\]", r"\(([A-Z]{2,15})\)"]
        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                symbol = match.group(1).strip()
                if 2 <= len(symbol) <= 15 and symbol not in _NOT_SYMBOLS:
                    return symbol

        return None

    @staticmethod
    def _parse_date(date_str: str) -> Optional[datetime]:
        """Parse date string (multiple formats supported).
        Always returns a naive datetime in IST."""
        if not date_str:
            return None

        # Common date formats
        formats = [
            "%a, %d %b %Y %H:%M:%S %z",     # RFC 2822 with timezone
            "%a, %d %b %Y %H:%M:%S GMT",     # RFC 2822 GMT
            "%Y-%m-%dT%H:%M:%SZ",            # ISO 8601 UTC
            "%Y-%m-%dT%H:%M:%S%z",           # ISO 8601 with tz
            "%d-%b-%Y %H:%M:%S",             # BSE format: 18-Apr-2026 14:42:51
            "%d %b %Y %H:%M:%S",             # 18 Apr 2026 14:42:51
            "%Y-%m-%d %H:%M:%S",             # 2026-04-18 14:42:51
            "%d-%m-%Y",                       # 18-04-2026
            "%Y-%m-%d",                       # 2026-04-18
        ]

        for fmt in formats:
            try:
                dt = datetime.strptime(date_str.strip(), fmt)
                return _to_ist_naive(dt, fmt)
            except ValueError:
                continue

        logger.debug(f"Could not parse date: {date_str}")
        return datetime.now(_IST).replace(tzinfo=None)


class DataExtractor:
    """Extract structured financial data from RSS description"""

    @staticmethod
    def extract_financial_data(description: str) -> Dict:
        """Extract financial metrics from description"""
        data = {}

        # Pattern: key|value pairs
        pairs = description.split("|")
        for pair in pairs:
            if ":" in pair:
                key, value = pair.split(":", 1)
                key = key.strip().lower()
                value = value.strip()

                # Parse numeric values
                try:
                    if "cr" in key or "lakh" in key:
                        # Remove units and convert to float
                        numeric_val = float(re.search(r"[\d.]+", value).group())
                        if "cr" in key:
                            numeric_val *= 10000000  # Convert crores to units
                        elif "lakh" in key:
                            numeric_val *= 100000  # Convert lakhs to units

                        # Map to database fields
                        if "revenue" in key:
                            data["revenue_crores"] = numeric_val / 10000000
                        elif "profit" in key:
                            data["profit_crores"] = numeric_val / 10000000
                        elif "eps" in key:
                            data["eps"] = numeric_val
                    elif "%" in key:
                        numeric_val = float(re.search(r"[\d.]+", value).group())
                        if "margin" in key:
                            data["margin"] = numeric_val
                        elif "roe" in key:
                            data["roe"] = numeric_val
                except (ValueError, AttributeError):
                    pass

        return data

    @staticmethod
    def extract_insider_data(description: str) -> Dict:
        """Extract insider trading data"""
        data = {
            "insider_buys": 0,
            "insider_sells": 0,
            "insider_buy_quantity": 0,
            "insider_sell_quantity": 0,
        }

        description_lower = description.lower()

        # Simple pattern matching
        if "buy" in description_lower:
            data["insider_buys"] = 1
            # Try to extract quantity
            match = re.search(r"([\d,]+)\s*shares", description_lower)
            if match:
                data["insider_buy_quantity"] = int(match.group(1).replace(",", ""))

        if "sell" in description_lower:
            data["insider_sells"] = 1
            # Try to extract quantity
            match = re.search(r"([\d,]+)\s*shares", description_lower)
            if match:
                data["insider_sell_quantity"] = int(match.group(1).replace(",", ""))

        return data

    @staticmethod
    def extract_corporate_action_data(description: str) -> Dict:
        """Extract corporate action data"""
        data = {
            "corporate_action": None,
            "dividend_announced": None,
        }

        description_lower = description.lower()

        if "dividend" in description_lower:
            data["corporate_action"] = "DIVIDEND"
            # Try to extract dividend per-share amount using context-aware patterns.
            # Avoid matching unrelated Rs. figures (face value, fees, etc.) by requiring
            # dividend-amount context (per share, per equity, dividend of/@ Rs.).
            div_patterns = [
                r'dividend\s+(?:of\s+|@\s*|at\s+)?(?:rs\.?|₹)\s*([\d,.]+)\s*(?:per|/)',
                r'(?:rs\.?|₹)\s*([\d,.]+)\s+per\s+(?:equity\s+)?share',
                r'(?:rs\.?|₹)\s*([\d,.]+)\s+(?:per\s+equity|each)',
                r'(?:rs\.?|₹)\s*([\d,.]+)\s*/-\s*per',
            ]
            for div_pattern in div_patterns:
                div_match = re.search(div_pattern, description_lower)
                if div_match:
                    try:
                        data["dividend_announced"] = float(div_match.group(1).replace(',', ''))
                    except ValueError:
                        pass
                    break

        elif "bonus" in description_lower:
            data["corporate_action"] = "BONUS"
            match = re.search(r"([\d]+):([\d]+)", description_lower)
            if match:
                data["ratio"] = f"{match.group(1)}:{match.group(2)}"

        elif "split" in description_lower:
            data["corporate_action"] = "SPLIT"
            match = re.search(r"([\d]+):([\d]+)", description_lower)
            if match:
                data["ratio"] = f"{match.group(1)}:{match.group(2)}"

        elif "fii" in description_lower or "dii" in description_lower:
            data["corporate_action"] = "HOLDING_CHANGE"
            # Try to extract percentages
            match = re.search(r"([\d.]+)%", description_lower)
            if match:
                data["holding_percent"] = float(match.group(1))

        return data
