from typing import Callable, Dict
from config import PARSER_ENGINE

# Modular parser registry
_PARSER_REGISTRY: Dict[str, Callable[[bytes, str], str]] = {}

def register_parser(file_ext: str, parser_func: Callable[[bytes, str], str]):
    """Register a parser for a file extension (e.g., '.xml')."""
    _PARSER_REGISTRY[file_ext.lower()] = parser_func

def modular_extract_filing_content(url: str) -> str:
    """Download a filing URL and extract its text content using modular registry."""
    if not url:
        return ''
    lower_url = url.lower()
    # Skip generic BSE/NSE nav pages — no downloadable content (same as legacy path)
    if 'corporates_act.html' in lower_url or 'corporate-filings-actions' in lower_url:
        return ''
    # Skip BSE Insider Trading navigation page (HTML, no filing content)
    if 'insider_trading_new.aspx' in lower_url:
        return ''
    data = _download(url)
    if not data:
        return ''
    # IFIndAs financial results HTML — return structured text summary
    if 'ifindas.html' in lower_url:
        return _extract_ifindas_html(data, url)
    # BSE Voting Results HTML — extract text, do not log as unknown
    if '_vt.html' in lower_url or '/vtduplicateuploaddocument/' in lower_url:
        return _extract_vt_html(data, url)
    # Try registry by file extension
    for ext, parser in _PARSER_REGISTRY.items():
        if lower_url.endswith(ext):
            try:
                return parser(data, url)
            except Exception as e:
                logger.warning(f"Modular parser failed for {url}: {e}")
                _log_file_issue(url, ext, 'modular_parser_error', str(e), '')
                return ''
    # Fallback: try to extract all text and log schema
    try:
        text = data.decode('utf-8', errors='replace')
        logger.warning(f"Unknown file type for {url}. Sample: {text[:200].replace(chr(10), ' ')}")
        _log_file_issue(url, 'unknown', 'unknown_file_type', f'Unknown file type', text[:200])
        return text[:MAX_TEXT_LENGTH]
    except Exception as e:
        logger.warning(f"Unknown file type and failed to decode for {url}: {e}")
        _log_file_issue(url, 'unknown', 'decode_error', str(e), '')
        return ''

"""
Filing Content Downloader & Extractor
Downloads linked files (ZIP, XML, PDF) from NSE/BSE and extracts text content
for deeper analysis in the scoring system.

Supported formats:
  .xml  — XBRL filings: extracts structured key-value pairs
  .zip  — Extracts inner files (PDF/XML), then parses them
  .pdf  — Extracts text using pdfplumber
  .html — Skips (BSE generic pages, no useful content)
"""

import io
import logging
import re
import ssl
import time
import urllib.error
import urllib.request
import zipfile
import xml.etree.ElementTree as ET
from typing import Optional
from config import DOWNLOAD_RETRY

logger = logging.getLogger(__name__)

# Reusable SSL context (NSE sometimes has cert issues)
_SSL_CTX = ssl.create_default_context()
_SSL_CTX.check_hostname = False
_SSL_CTX.verify_mode = ssl.CERT_NONE

_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
}

# Max file size to download (10 MB — skip huge annual reports)
MAX_DOWNLOAD_BYTES = 15 * 1024 * 1024
# Max text to store per filing
MAX_TEXT_LENGTH = 10000
# Download timeout from config
TIMEOUT = DOWNLOAD_RETRY["filing_timeout"]


def _download(url: str) -> Optional[bytes]:
    """Download a URL with retry + exponential backoff. Returns raw bytes or None."""
    max_retries = DOWNLOAD_RETRY["max_retries"]
    backoff_base = DOWNLOAD_RETRY["backoff_base"]
    backoff_factor = DOWNLOAD_RETRY["backoff_factor"]
    backoff_max = DOWNLOAD_RETRY["backoff_max"]
    retry_on_status = DOWNLOAD_RETRY["retry_on_status"]

    last_error = None
    for attempt in range(1, max_retries + 2):  # 1 initial + max_retries
        try:
            req = urllib.request.Request(url, headers=_HEADERS)
            resp = urllib.request.urlopen(req, context=_SSL_CTX, timeout=TIMEOUT)
            # Check content length if available
            cl = resp.headers.get('Content-Length')
            if cl and int(cl) > MAX_DOWNLOAD_BYTES:
                logger.info("Skipping %s — too large (%s bytes)", url, cl)
                return None
            data = resp.read(MAX_DOWNLOAD_BYTES + 1)
            if len(data) > MAX_DOWNLOAD_BYTES:
                logger.info("Skipping %s — exceeded max size", url)
                return None
            if attempt > 1:
                logger.info("Download succeeded on attempt %d: %s", attempt, url)
            return data
        except urllib.error.HTTPError as e:
            last_error = e
            if e.code not in retry_on_status:
                logger.warning("Download failed (HTTP %d, not retryable): %s", e.code, url)
                return None
            logger.warning("Download HTTP %d (attempt %d/%d): %s",
                           e.code, attempt, max_retries + 1, url)
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last_error = e
            logger.warning("Download error (attempt %d/%d): %s — %s",
                           attempt, max_retries + 1, url, e)
        except Exception as e:
            last_error = e
            logger.warning("Download unexpected error (attempt %d/%d): %s — %s",
                           attempt, max_retries + 1, url, e)

        # Don't sleep after the last attempt
        if attempt <= max_retries:
            delay = min(backoff_base * (backoff_factor ** (attempt - 1)), backoff_max)
            logger.debug("Retrying in %.1fs...", delay)
            time.sleep(delay)

    logger.warning("Download failed after %d attempts: %s — %s",
                   max_retries + 1, url, last_error)
    return None


def _extract_xml_text(xml_bytes: bytes) -> str:
    """
    Extract key-value text from XBRL XML.
    Returns a flat string of 'FieldName: value' lines.
    """
    try:
        text = xml_bytes.decode('utf-8', errors='replace')
        root = ET.fromstring(text)
    except ET.ParseError:
        # Not valid XML — return raw text (truncated)
        return text[:MAX_TEXT_LENGTH]
    
    lines = []
    seen = set()
    for elem in root.iter():
        tag = elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag
        val = (elem.text or '').strip()
        if val and len(val) < 500:
            key = "%s: %s" % (tag, val)
            if key not in seen:
                seen.add(key)
                lines.append(key)
    
    return '\n'.join(lines)[:MAX_TEXT_LENGTH]


def _extract_pdf_text(pdf_bytes: bytes) -> str:
    """Extract text from PDF using pdfplumber (synchronous, Windows-compatible)."""
    try:
        import pdfplumber
        
        # Open PDF from bytes
        pdf = pdfplumber.open(io.BytesIO(pdf_bytes))
        pages_text = []
        
        # Extract text from first 10 pages (covers most quarterly/annual filings)
        try:
            for page_num, page in enumerate(pdf.pages[:10]):
                try:
                    text = page.extract_text() or ''
                    if len(text.strip()) < 50:
                        # Possibly an image-only page — try OCR if available
                        ocr_text = _ocr_page_text(page)
                        if ocr_text.strip():
                            text = ocr_text
                            logger.debug(f"OCR used for PDF page {page_num} ({len(ocr_text)} chars)")
                    if text and len(text.strip()) > 10:
                        pages_text.append(text)
                except Exception as page_err:
                    logger.debug(f"Failed to extract page {page_num}: {page_err}")
                    continue
        finally:
            pdf.close()
        
        result = '\n'.join(pages_text)[:MAX_TEXT_LENGTH]
        if result:
            logger.debug(f"PDF extraction successful: {len(result)} chars from {len(pages_text)} pages")
        return result
        
    except ImportError:
        logger.warning("pdfplumber not installed — cannot extract PDF text")
        return ''
    except Exception as e:
        logger.warning(f"PDF extraction failed: {e}")
        return ''


def _extract_from_zip(zip_bytes: bytes) -> str:
    """Extract text from files inside a ZIP archive.

    Also populates _last_pdf_bytes with the largest PDF found in the ZIP so that
    parse_pdf_financial_data() can run table-aware extraction without re-downloading.
    """
    try:
        zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile:
        return ''

    texts = []
    # Track largest PDF for structured financial parsing cache
    _best_pdf: Optional[bytes] = None
    _best_pdf_size = 0

    for name in zf.namelist():
        try:
            inner = zf.read(name)
        except Exception:
            continue

        lower_name = name.lower()
        if lower_name.endswith('.xml'):
            texts.append(_extract_xml_text(inner))
        elif lower_name.endswith('.pdf'):
            texts.append(_extract_pdf_text(inner))
            # Cache the largest PDF for structured parsing
            if len(inner) > _best_pdf_size:
                _best_pdf = inner
                _best_pdf_size = len(inner)
        elif lower_name.endswith('.zip'):
            # Nested ZIP — one level deep only
            texts.append(_extract_from_zip(inner))
        elif lower_name.endswith(('.htm', '.html')):
            # Strip HTML tags, keep text
            html_text = inner.decode('utf-8', errors='replace')
            clean = re.sub(r'<[^>]+>', ' ', html_text)
            clean = re.sub(r'\s+', ' ', clean).strip()
            texts.append(clean[:MAX_TEXT_LENGTH])

    # Expose the best PDF bytes so parse_pdf_financial_data can use them
    if _best_pdf is not None:
        _last_pdf_bytes['url'] = '__zip_inner__'
        _last_pdf_bytes['data'] = _best_pdf

    return '\n'.join(t for t in texts if t)[:MAX_TEXT_LENGTH]


def extract_filing_content(url: str) -> str:
    """
    Download a filing URL and extract its text content.
    
    Returns extracted text string (up to MAX_TEXT_LENGTH chars),
    or empty string if download/extraction fails or URL is not useful.
    """
    if PARSER_ENGINE == 'modular':
        return modular_extract_filing_content(url)
    # Legacy logic
    if not url:
        return ''
    lower_url = url.lower()
    # Skip generic BSE/NSE pages — no downloadable content
    if 'corporates_act.html' in lower_url or 'corporate-filings-actions' in lower_url:
        return ''
    # Skip BSE Insider Trading navigation page (HTML, no filing content)
    if 'insider_trading_new.aspx' in lower_url:
        return ''
    data = _download(url)
    if not data:
        return ''
    # IFIndAs financial results HTML
    if 'ifindas.html' in lower_url:
        return _extract_ifindas_html(data, url)
    # BSE Voting Results HTML — extract text, do not log as unknown
    if '_vt.html' in lower_url or '/vtduplicateuploaddocument/' in lower_url:
        return _extract_vt_html(data, url)
    # Known types
    if lower_url.endswith('.xml'):
        return _extract_xml_text(data)
    elif lower_url.endswith('.zip'):
        return _extract_from_zip(data)
    elif lower_url.endswith('.pdf'):
        _last_pdf_bytes['url'] = url
        _last_pdf_bytes['data'] = data
        return _extract_pdf_text(data)
    # Fallback: try to extract all text and log schema
    try:
        text = data.decode('utf-8', errors='replace')
        # Log unknown file type and a sample
        logger.warning(f"Unknown file type for {url}. Sample: {text[:200].replace(chr(10), ' ')}")
        _log_file_issue(url, 'unknown', 'unknown_file_type', f'Unknown file type', text[:200])
        return text[:MAX_TEXT_LENGTH]
    except Exception as e:
        logger.warning(f"Unknown file type and failed to decode for {url}: {e}")
        _log_file_issue(url, 'unknown', 'decode_error', str(e), '')
        return ''

# Register default parsers for modular engine
def _default_xml_parser(data: bytes, url: str) -> str:
    return _extract_xml_text(data)

def _default_pdf_parser(data: bytes, url: str) -> str:
    _last_pdf_bytes['url'] = url
    _last_pdf_bytes['data'] = data
    return _extract_pdf_text(data)

def _default_zip_parser(data: bytes, url: str) -> str:
    return _extract_from_zip(data)

register_parser('.xml', _default_xml_parser)
register_parser('.pdf', _default_pdf_parser)
register_parser('.zip', _default_zip_parser)


def parse_insider_trading_xbrl(url: str) -> Optional[dict]:
    """
    Parse an NSE insider trading XBRL XML file and extract structured fields.
    Returns dict with insider trading metrics, or None if not an insider trading filing
    or if parsing fails.

    Fields extracted:
      - transaction_type: Buy / Sell / Pledge / etc.
      - quantity: number of securities
      - value: value of securities (INR)
      - category_of_person: Promoters / KMP / Employees / etc.
      - name_of_person: name of the insider
      - mode: Market Purchase / Preferential Offer / ESOP / etc.
    """
    if not url:
        return None

    # Only attempt for NSE insider trading XBRL links
    lower_url = url.lower()
    if '/xbrl/it_' not in lower_url and 'insider_trading' not in lower_url:
        return None

    if not lower_url.endswith('.xml'):
        return None

    data = _download(url)
    if not data:
        return None

    try:
        text = data.decode('utf-8', errors='replace')
        root = ET.fromstring(text)
    except ET.ParseError:
        return None

    # Build a tag->value map (strip namespace prefixes)
    fields = {}
    for elem in root.iter():
        tag = elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag
        val = (elem.text or '').strip()
        if val:
            fields[tag] = val

    # Must have transaction type to be useful
    tx_type = fields.get('SecuritiesAcquiredOrDisposedTransactionType', '')
    if not tx_type:
        return None

    quantity = 0
    try:
        quantity = int(fields.get('SecuritiesAcquiredOrDisposedNumberOfSecurity', 0))
    except (ValueError, TypeError):
        pass

    value = 0
    try:
        value = float(fields.get('SecuritiesAcquiredOrDisposedValueOfSecurity', 0))
    except (ValueError, TypeError):
        pass

    category = fields.get('CategoryOfPerson', '')
    person = fields.get('NameOfThePerson', '')
    mode = fields.get('ModeOfAcquisitionOrDisposal', '')

    result = {
        'transaction_type': tx_type,
        'quantity': quantity,
        'value': value,
        'category_of_person': category,
        'name_of_person': person,
        'mode': mode,
    }

    # Map to database columns
    tx_lower = tx_type.lower()
    if tx_lower == 'buy':
        result['insider_buys'] = 1
        result['insider_sells'] = 0
        result['insider_buy_quantity'] = quantity
        result['insider_sell_quantity'] = 0
        result['insider_buy_value'] = value
        result['insider_sell_value'] = 0
        # CEO/Chairman/MD/Promoter buys get BULLISH_CEO for the +10pt bonus in signal_scorer
        cat_lower = category.lower()
        is_key_person = any(kw in cat_lower for kw in [
            'managing director', 'chief executive', 'ceo', 'cmd', 'chairman',
            'chairperson', 'whole time', 'whole-time', 'executive director', 'promoter',
        ])
        result['insider_sentiment'] = 'BULLISH_CEO' if is_key_person else 'BULLISH'
    elif tx_lower == 'sell':
        result['insider_buys'] = 0
        result['insider_sells'] = 1
        result['insider_buy_quantity'] = 0
        result['insider_sell_quantity'] = quantity
        result['insider_buy_value'] = 0
        result['insider_sell_value'] = value
        result['insider_sentiment'] = 'BEARISH'
    else:
        # Pledge, Pledge Revocation, etc. — not a direct buy/sell
        result['insider_buys'] = 0
        result['insider_sells'] = 0
        result['insider_buy_quantity'] = 0
        result['insider_sell_quantity'] = 0
        result['insider_buy_value'] = 0
        result['insider_sell_value'] = 0
        result['insider_sentiment'] = tx_type.upper()

    return result


def _parse_xbrl_fields(xml_bytes: bytes) -> dict:
    """Parse XBRL XML bytes into a tag->value dict (last value wins for repeated tags)."""
    try:
        root = ET.fromstring(xml_bytes.decode('utf-8', errors='replace'))
    except ET.ParseError:
        return {}
    fields = {}
    for elem in root.iter():
        tag = elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag
        val = (elem.text or '').strip()
        ctx = elem.attrib.get('contextRef', '')
        if val:
            # Store with context for disambiguation
            fields[(tag, ctx)] = val
            # Also store without context (last value wins)
            fields[tag] = val
    return fields


def parse_shareholding_xbrl(url: str) -> Optional[dict]:
    """
    Parse NSE/BSE Shareholding Pattern (SHP) XBRL to extract:
      - promoter_holding_percent
      - fii_holding_percent (Foreign Portfolio Investors)
      - dii_holding_percent (derived: public institutional - FII)
    Returns dict with DB column values, or None if not a SHP filing.
    """
    if not url:
        return None
    lower_url = url.lower()
    if '/xbrl/shp_' not in lower_url:
        return None
    if not lower_url.endswith('.xml'):
        return None

    data = _download(url)
    if not data:
        return None

    try:
        root = ET.fromstring(data.decode('utf-8', errors='replace'))
    except ET.ParseError:
        return None

    # Collect ShareholdingAsAPercentageOfTotalNumberOfShares by context
    pct_by_ctx = {}
    for elem in root.iter():
        tag = elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag
        val = (elem.text or '').strip()
        ctx = elem.attrib.get('contextRef', '')
        if tag == 'ShareholdingAsAPercentageOfTotalNumberOfShares' and val and ctx:
            try:
                pct_by_ctx[ctx] = float(val)
            except ValueError:
                pass

    if not pct_by_ctx:
        return None

    # Map context names to our fields.
    # BSE/NSE XBRL SHP context names vary by filing vintage:
    #   Old format:  ..._PromoterandPromoterGroup_CONTEXTI
    #   New format:  I_20240331_PromoterAndPromoterGroupMember  (no CONTEXTI)
    # We drop the strict _contexti requirement and instead PREFER instant
    # contexts (I_ prefix or _i_ infix) over duration contexts.
    promoter_pct = None
    fii_pct = None
    dii_pct = None
    public_pct = None

    def _is_instant(ctx_lower: str) -> bool:
        return (ctx_lower.startswith('i_') or ctx_lower.startswith('i-')
                or '_i_' in ctx_lower or '_inst' in ctx_lower
                or '_contexti' in ctx_lower)

    for ctx, pct in pct_by_ctx.items():
        ctx_lower = ctx.lower()
        instant = _is_instant(ctx_lower)

        if 'promoterandpromotergroup' in ctx_lower:
            # The XBRL has both the aggregate context and sub-category contexts
            # (Trusts, Relatives) that also contain 'promoterandpromotergroup'.
            # Prefer the exact aggregate context patterns; use any match as fallback.
            #   Old BSE/NSE: ShareholdingOfPromoterAndPromoterGroup_ContextI
            #   New NSE:     I_<date>_PromoterAndPromoterGroupMember
            is_aggregate = ('shareholdingofpromoterandpromotergroup' in ctx_lower
                            or ctx_lower.endswith('_promoterandpromotergroup_contexti')
                            or ctx_lower.endswith('_promoterandpromotergroupmember'))
            candidate = pct * 100  # Values are stored as decimals: 0.4741 -> 47.41%
            if is_aggregate:
                # Always take the exact aggregate match (overwrite any fallback)
                promoter_pct = candidate
            elif promoter_pct is None:
                # No aggregate context found yet — store as tentative fallback
                promoter_pct = candidate

        elif ('foreignportfolioinvestor' in ctx_lower
              or 'foreigninstitutional' in ctx_lower
              or 'institutionsforeign' in ctx_lower):
            if fii_pct is None or instant:
                fii_pct = pct * 100

        elif ('domesticinstitutionalinvestor' in ctx_lower
              or 'institutionsdomestic' in ctx_lower
              or 'dii' == ctx_lower.split('_')[-1]):
            # Direct DII context (not always present)
            if dii_pct is None or instant:
                dii_pct = pct * 100

        elif 'publicshareholding' in ctx_lower:
            if public_pct is None or instant:
                public_pct = pct * 100

    # Find symbol
    symbol = None
    for elem in root.iter():
        tag = elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag
        val = (elem.text or '').strip()
        if tag == 'NSESymbol' and val and val != 'NOTLISTED':
            symbol = val
            break

    result = {}
    if promoter_pct is not None:
        result['promoter_holding_percent'] = round(promoter_pct, 2)
    if fii_pct is not None:
        result['fii_holding_percent'] = round(fii_pct, 2)

    # DII: use direct DII context when present, otherwise derive from
    # public_pct - fii_pct (works when publicshareholding = institutional non-promoter)
    if dii_pct is not None:
        result['dii_holding_percent'] = round(dii_pct, 2)
    elif public_pct is not None and fii_pct is not None:
        dii_approx = public_pct - fii_pct
        if 0 <= dii_approx <= 100:
            result['dii_holding_percent'] = round(dii_approx, 2)

    if not result:
        return None

    result['_symbol'] = symbol  # For cross-reference if needed
    return result


def parse_related_party_xbrl(url: str) -> Optional[dict]:
    """
    Parse NSE Related Party Transaction (RPT) XBRL to extract:
      - related_party_transactions: total amount during reporting period
    Returns dict with DB column values, or None if not an RPT filing.
    """
    if not url:
        return None
    lower_url = url.lower()
    if '/xbrl/rpt_' not in lower_url:
        return None
    if not lower_url.endswith('.xml'):
        return None

    data = _download(url)
    if not data:
        return None

    try:
        root = ET.fromstring(data.decode('utf-8', errors='replace'))
    except ET.ParseError:
        return None

    # Sum all transaction amounts during the reporting period
    total_rpt = 0
    for elem in root.iter():
        tag = elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag
        val = (elem.text or '').strip()
        if tag == 'AmountOfRelatedPartyTransactionDuringTheReportingPeriod' and val:
            try:
                total_rpt += abs(float(val))
            except ValueError:
                pass

    if total_rpt == 0:
        return None

    return {
        'related_party_transactions': round(total_rpt, 2),
    }


def parse_brsr_xbrl(url: str) -> Optional[dict]:
    """
    Parse NSE BRSR (Business Responsibility & Sustainability Report) XBRL to extract
    a governance score proxy based on complaints, grievance mechanisms, and training coverage.
    Returns dict with DB column values, or None if not a BRSR filing.
    """
    if not url:
        return None
    lower_url = url.lower()
    # Matches: /xbrl/BRSR_...xml and /xbrl/COMPANY_BRSR_WebXMLFile...xml
    if '/xbrl/brsr_' not in lower_url and '_brsr_' not in lower_url:
        return None
    if not lower_url.endswith('.xml'):
        return None

    data = _download(url)
    if not data:
        return None

    try:
        root = ET.fromstring(data.decode('utf-8', errors='replace'))
    except ET.ParseError:
        return None

    # Collect governance-relevant metrics
    grievance_yes = 0
    grievance_total = 0
    total_complaints = 0
    total_pending = 0
    has_policy_count = 0
    policy_total = 0
    violations = 0

    for elem in root.iter():
        tag = elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag
        val = (elem.text or '').strip()

        if tag == 'GrievanceRedressalMechanismInPlace':
            grievance_total += 1
            if val.lower() == 'yes':
                grievance_yes += 1

        if tag == 'NumberOfComplaintsFiledFromStakeHolderGroupDuringTheYear':
            try:
                total_complaints += int(float(val))
            except ValueError:
                pass

        if tag == 'NumberOfComplaintsPendingFromStakeHolderGroupResolutionAtTheEndOfYear':
            try:
                total_pending += int(float(val))
            except ValueError:
                pass

        if 'Policy' in tag and 'Whether' in tag:
            policy_total += 1
            if val.lower() in ('yes', 'true'):
                has_policy_count += 1

        if any(kw in tag.lower() for kw in ['penalty', 'fine', 'violation']):
            try:
                v = float(val)
                if v > 0:
                    violations += 1
            except ValueError:
                pass

    # Compute a BRSR score (0-100) based on available data
    score = 50  # Base score for filing the BRSR itself

    # Grievance coverage bonus (up to +20)
    if grievance_total > 0:
        score += int((grievance_yes / grievance_total) * 20)

    # Low pending complaints bonus (up to +15)
    if total_complaints > 0:
        resolution_rate = 1 - (total_pending / max(total_complaints, 1))
        score += int(resolution_rate * 15)
    elif grievance_total > 0:
        score += 15  # No complaints at all

    # Policy coverage bonus (up to +10)
    if policy_total > 0:
        score += int((has_policy_count / policy_total) * 10)

    # Violations penalty (-5 per violation, max -20)
    score -= min(20, violations * 5)

    score = max(0, min(100, score))

    result = {'brsr_score': score}

    # Count violations for governance
    if violations > 0:
        result['regulatory_violations'] = violations

    return result


def _download_and_parse_xbrl(url: str) -> Optional[ET.Element]:
    """Download URL and parse as XML. Returns root element or None."""
    data = _download(url)
    if not data:
        return None
    try:
        return ET.fromstring(data.decode('utf-8', errors='replace'))
    except ET.ParseError:
        return None


def _get_xbrl_tag_values(root: ET.Element) -> dict:
    """Extract a tag->value dict from XBRL root (last value wins for repeated tags)."""
    fields = {}
    for elem in root.iter():
        tag = elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag
        val = (elem.text or '').strip()
        if val:
            fields[tag] = val
    return fields


def parse_voting_results_xbrl(url: str) -> Optional[dict]:
    """
    Parse Voting Results (RESULT_VOTING) XBRL.
    Extracts: resolution pass/fail rates, meeting type, promoter participation.
    Maps to: governance_score (proxy based on shareholder approval rates).
    """
    if not url:
        return None
    if '/xbrl/result_voting_' not in url.lower():
        return None
    if not url.lower().endswith('.xml'):
        return None

    root = _download_and_parse_xbrl(url)
    if root is None:
        return None

    resolutions_passed = 0
    resolutions_total = 0
    total_favour_pct = 0

    for elem in root.iter():
        tag = elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag
        val = (elem.text or '').strip()

        if tag == 'WhetherResolutionIsPassed':
            resolutions_total += 1
            if val.lower() == 'true':
                resolutions_passed += 1

        if tag == 'PercentageOfVotesInFavourOnVotesPolled' and val:
            try:
                total_favour_pct += float(val)
            except ValueError:
                pass

    if resolutions_total == 0:
        return None

    # Governance score: high pass rate + high approval = good governance
    pass_rate = resolutions_passed / resolutions_total
    avg_favour = total_favour_pct / resolutions_total if resolutions_total else 0

    score = int(pass_rate * 50 + min(avg_favour, 100) * 0.5)
    score = max(0, min(100, score))

    return {'governance_score': score}


def parse_investor_complaints_xbrl(url: str) -> Optional[dict]:
    """
    Parse Investor Complaints (INVESTOR / INVESTOR_DEBT) XBRL.
    Extracts: complaints received, pending, disposed.
    Maps to: governance_score (proxy — fewer pending = better governance).
    """
    if not url:
        return None
    lower = url.lower()
    if '/xbrl/investor_' not in lower and '/xbrl/investor_debt_' not in lower:
        return None
    if not lower.endswith('.xml'):
        return None

    root = _download_and_parse_xbrl(url)
    if root is None:
        return None

    fields = _get_xbrl_tag_values(root)

    received = 0
    pending = 0
    try:
        received = int(float(fields.get('NoOfInvestorComplaintsReceivedDuringThePeriod', 0)))
    except (ValueError, TypeError):
        pass
    try:
        pending = int(float(fields.get('NoOfInvestorComplaintsDuringThePeriod', 0)))
    except (ValueError, TypeError):
        pass

    # Score: 0 complaints = 100, high pending = lower score
    if received == 0 and pending == 0:
        score = 85  # Clean record
    elif pending == 0:
        score = 75  # Had complaints but all resolved
    else:
        # Penalty for unresolved complaints
        score = max(20, 75 - pending * 5)

    return {'governance_score': score}


def parse_board_meeting_xbrl(url: str) -> Optional[dict]:
    """
    Parse Board Meeting Prior Intimation (PIBM) XBRL.
    Extracts: agenda items (fund raising, dividends, financial results).
    Maps to: corporate_action, dividend_announced.
    """
    if not url:
        return None
    lower = url.lower()
    if 'prior_intimation' not in lower and '/xbrl/pibm_' not in lower:
        return None
    if not lower.endswith('.xml'):
        return None

    root = _download_and_parse_xbrl(url)
    if root is None:
        return None

    fields = _get_xbrl_tag_values(root)

    result = {}

    # Collect all agenda items
    agendas = []
    for elem in root.iter():
        tag = elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag
        val = (elem.text or '').strip()
        if tag.startswith('Agenda') and val:
            agendas.append(val.lower())

    if not agendas:
        return None

    # Map agendas to corporate actions
    actions = []
    for agenda in agendas:
        if 'dividend' in agenda:
            result['dividend_announced'] = -1
            actions.append('Dividend')
        if 'fund raising' in agenda or 'fund-raising' in agenda:
            actions.append('Fund Raising')
        if 'financial result' in agenda or 'quarterly result' in agenda:
            actions.append('Financial Results')
        if 'buyback' in agenda:
            actions.append('Buyback')
        if 'bonus' in agenda or 'split' in agenda:
            actions.append('Bonus/Split')
        if 'merger' in agenda or 'amalgamation' in agenda:
            actions.append('Merger/Amalgamation')

    if actions:
        result['corporate_action'] = '; '.join(sorted(set(actions)))

    return result if result else None


def parse_change_in_management_xbrl(url: str) -> Optional[dict]:
    """
    Parse Change in Management (CIM) XBRL.
    Extracts: director/KMP appointment/resignation details.
    Maps to: governance_score (proxy — key resignations lower score).
    """
    if not url:
        return None
    lower = url.lower()
    # Matches: /xbrl/CIM_...xml, /xbrl/CIMG_...CIM_WebXMLFile...xml
    if '/xbrl/cim_' not in lower and '/xbrl/cimg_' not in lower:
        return None
    if not lower.endswith('.xml'):
        return None

    root = _download_and_parse_xbrl(url)
    if root is None:
        return None

    appointments = 0
    resignations = 0
    removals = 0

    for elem in root.iter():
        tag = elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag
        val = (elem.text or '').strip().lower()

        # Original CIM schema uses ReasonOfChange
        if tag == 'ReasonOfChange':
            if 'appointment' in val:
                appointments += 1
            elif 'resignation' in val:
                resignations += 1
            elif 'removal' in val or 'cessation' in val:
                removals += 1

        # Newer CIMG schema uses CategoryForChange / CategoryOfCessation
        if tag == 'CategoryForChange':
            if 'appointment' in val:
                appointments += 1
            elif 'resignation' in val:
                resignations += 1
            elif 'removal' in val or 'cessation' in val:
                removals += 1
        if tag == 'CategoryOfCessation':
            if 'resignation' in val:
                resignations += 1
            elif 'removal' in val or 'death' in val or 'cessation' in val:
                removals += 1

    if appointments == 0 and resignations == 0 and removals == 0:
        # Check if this is an affirmation / disclosure filing with no actual changes
        # (e.g. annual affirmation that no disqualification exists).
        # Return a neutral score so it's not logged as unknown_schema.
        for elem in root.iter():
            tag = elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag
            if 'Affirmation' in tag or 'Disclosure' in tag:
                return {'governance_score': 65}  # neutral — no adverse change detected
        return None

    # Appointments are neutral/positive, resignations/removals are concerning
    score = 60  # Base
    score += appointments * 5   # Slight positive
    score -= resignations * 10  # Concerning
    score -= removals * 15      # More concerning
    score = max(0, min(100, score))

    return {'governance_score': score}


def parse_secretarial_compliance_xbrl(url: str) -> Optional[dict]:
    """
    Parse Secretarial Compliance Report (SCR) / Annual Secretarial Compliance
    Report (ASCR) XBRL.  Both use the same ``in-capmkt`` XBRL taxonomy from BSE/NSE.

    Extracts per-regulation compliance, auditor observations, SEBI enforcement
    actions, board-evaluation status, RPT approval, insider-trading compliance,
    director disqualification, and more.

    Maps to: regulatory_violations, governance_score.
    """
    if not url:
        return None
    lower_url = url.lower()
    # Accept SCR and ASCR XBRL URLs from NSE
    if '/xbrl/scr_' not in lower_url and '/xbrl/ascr_' not in lower_url:
        return None
    if not lower_url.endswith('.xml'):
        return None

    root = _download_and_parse_xbrl(url)
    if root is None:
        return None

    # ------- collect tag→value (simple) and (tag, contextRef)→value ---------
    fields = {}          # tag → last value (simple)
    fields_ctx = {}      # (tag, contextRef) → value
    for elem in root.iter():
        tag = elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag
        val = (elem.text or '').strip()
        ctx = elem.attrib.get('contextRef', '')
        if val:
            fields[tag] = val
            if ctx:
                fields_ctx[(tag, ctx)] = val

    # ------- helper to read a boolean field ---------------------------------
    def _bool(tag: str, default: str = 'false') -> bool:
        val = fields.get(tag, default).lower()
        # 'na' means "not applicable" — treat as neutral (same as default)
        if val == 'na':
            val = default.lower()
        return val in ('true', 'yes')

    # =================== 1. Core flags ======================================
    has_observations = _bool(
        'WhetherAnyObservationsReportedByTheSecretarialAuditor')
    action_taken = _bool(
        'AnyActionStakenAgainstTheListedEntityItsPromotersDirectorsItsMaterialSubsidiariesEitherBySEBIOrByStockExchangesIncludingUnderTheStandardOperatingProceduresIssuedBySEBIThroughVariousCirculars')
    proper_records = _bool(
        'WhetherTheListedEntityHasMaintainedProperRecordsUnderTheProvisionsOfTheAboveRegulationsAndCircularsGuidelinesIssuedThereunderInSofarAsItAppearsFromMyOurExaminationOfThoseRecords',
        default='true')
    prev_observations = _bool('IsthereAnyObservationMadeInThePreviousReport')

    # =================== 2. Per-regulation compliance =======================
    # Contexts OneExpenses1I..7I map to 7 SEBI regulations.
    # If ApplicabilityDuringThePeriodUnderReview=true AND Observation=true,
    # the company has a compliance observation for that regulation.
    regulation_observations = 0
    applicable_regulations = 0
    for i in range(1, 20):  # generous range; most have 7 + dynamic entries
        ctx_id = f'OneExpenses{i}I'
        applicable = fields_ctx.get(
            ('ApplicabilityDuringThePeriodUnderReview', ctx_id), 'false'
        ).lower() in ('true', 'yes')
        observation = fields_ctx.get(
            ('Observation', ctx_id), 'false'
        ).lower() in ('true', 'yes')
        if applicable:
            applicable_regulations += 1
            if observation:
                regulation_observations += 1
    # Also check dynamic "DYN" contexts (other regulations)
    for (tag, ctx), val in fields_ctx.items():
        if tag == 'Observation' and 'DYN' in ctx:
            if val.lower() in ('true', 'yes'):
                regulation_observations += 1
        if tag == 'ApplicabilityDuringThePeriodUnderReview' and 'DYN' in ctx:
            if val.lower() in ('true', 'yes'):
                applicable_regulations += 1

    # =================== 3. Governance affirmations =========================
    policies_adopted = _bool(
        'WhetherAllApplicablePoliciesUnderSEBIRegulationsAreAdoptedWithTheApprovalOfBoardOfDirectorsOfTheListedEntities',
        default='yes')
    policies_conformity = _bool(
        'WhetherAllThePoliciesAreInConformityWithSEBIRegulationsAndHasBeenReviewedAndTimelyUpdated',
        default='yes')
    secretarial_standards = _bool(
        'WhetherTheCompliancesOfTheListedEntityAreInAccordanceWithTheApplicableSecretarialStandards',
        default='yes')
    functional_website = _bool(
        'WhetherTheListedEntityIsMaintainingAFunctionalWebsite',
        default='yes')
    timely_disclosures = _bool(
        'WhetherTimelyDisseminationOfTheDocumentsOrInformationUnderASeparateSectionOnTheWebsite',
        default='yes')
    reg30_disclosures = _bool(
        'WhetherTheListedEntityHasProvidedAllTheRequiredDisclosureUnderREG30AlongWithScheduleIIIOfSEBILODRWithinTheTimeLimitsPrescribed',
        default='yes')
    board_evaluation = _bool(
        'WhetherTheListedEntityHasConductedPerformanceEvaluationOfTheBoardIndependentDirectorsAndTheCommitteesAtStartOfEveryFinancialYear',
        default='yes')
    rpt_approval = _bool(
        'WhetherTheListedEntityHasObtainedPriorApprovalOfAuditCommitteeForAllRelatedPartyTransactions',
        default='yes')
    insider_compliance = _bool(
        'WhetherTheListedEntityIsInComplianceWithSubRegulations5And6OfRegulations3UnderSEBIProhibitionOfInsiderTradingRegulations2015',
        default='yes')
    director_disqualified = _bool(
        'WhetherTheDirectorOfTheCompanyDisqualifiedUnderSection164OfCompaniesAct2013',
        default='yes')
    records_preservation = _bool(
        'WhetherTheListedEntityIsPreservingAndMaintainingRecordsAndDisposalOfRecordsAsPerSEBILODRRegulations',
        default='yes')
    weblinks_governance = _bool(
        'WhetherWeblinksProvidedInAnnualCorporateGovernanceReportsUnderSubRegulation2OfRegulation27',
        default='yes')
    material_subsidiaries = _bool(
        'WhetherIdentifiedMaterialSubsidiariesAndRequirementsWithRespectToDisclosureOfMaterialAndOtherSubsidiaries',
        default='yes')
    auditor_resignation = _bool(
        'WhetherResignationOfStatutoryAuditorsHaveCompliedWithMasterCircularOrProvisionsOfLODRByTheListedEntityOrItsMaterialSubsidiaries',
        default='yes')
    sebi_actions_disclosed = _bool(
        'WhetherActionsTakenBySEBIOrStockExchanges',
        default='yes')

    # =================== 4. Enforcement actions =============================
    # Count ProvisionOfTheRegulationAndCirculars entries (show-cause notices,
    # fines, orders, etc.)
    enforcement_count = 0
    for (tag, ctx), val in fields_ctx.items():
        if tag == 'TypeOfAction' and val.strip():
            enforcement_count += 1

    # =================== 5. Compute governance score ========================
    score = 80  # Base for filing the report

    # --- Core red flags ---
    if not proper_records:
        score -= 20
    if has_observations:
        score -= 12
    if action_taken:
        score -= 20
    if prev_observations:
        score -= 5   # Recurring issues from previous year

    # --- Per-regulation observations (each is a distinct compliance failure) ---
    score -= regulation_observations * 5  # Up to -35 for 7 regulations

    # --- Governance affirmations (each No is a yellow flag) ---
    if not policies_adopted:
        score -= 5
    if not policies_conformity:
        score -= 5
    if not secretarial_standards:
        score -= 5
    if not functional_website:
        score -= 3
    if not timely_disclosures:
        score -= 5
    if not reg30_disclosures:
        score -= 5
    if not board_evaluation:
        score -= 5
    if not rpt_approval:
        score -= 8  # RPT without audit committee approval is a serious flag
    if not insider_compliance:
        score -= 10  # Insider trading non-compliance is very serious
    if not director_disqualified:
        # Field name is misleading — "Yes" means directors ARE compliant
        # (not disqualified).  Treat "No" as a red flag.
        score -= 8
    if not records_preservation:
        score -= 3
    if not weblinks_governance:
        score -= 3  # Missing weblinks in corporate governance report (Reg 27)
    if not material_subsidiaries:
        score -= 4  # Material subsidiaries not identified/disclosed
    if not auditor_resignation:
        score -= 5  # Auditor resignation not compliant with LODR
    if not sebi_actions_disclosed:
        score -= 4  # Non-disclosure of SEBI/exchange actions

    # --- Compliance ratio bonus (applicable regs with no observations) ---
    if applicable_regulations > 0 and regulation_observations == 0:
        score += 10  # Clean across all applicable regulations

    # --- Enforcement actions penalty ---
    score -= enforcement_count * 8

    # =================== 6. Count violations ================================
    violations = 0
    if has_observations:
        violations += 1
    if action_taken:
        violations += 1
    if not proper_records:
        violations += 1
    violations += regulation_observations
    violations += enforcement_count

    result = {}
    if violations > 0:
        result['regulatory_violations'] = violations
    result['governance_score'] = max(0, min(100, score))
    return result


def parse_statement_of_deviation_xbrl(url: str) -> Optional[dict]:
    """
    Parse Statement of Deviation (SOD) XBRL.
    Extracts: whether there's deviation in use of funds raised.
    Maps to: governance_score (deviation = red flag).
    """
    if not url:
        return None
    if '/xbrl/sod_' not in url.lower():
        return None
    if not url.lower().endswith('.xml'):
        return None

    root = _download_and_parse_xbrl(url)
    if root is None:
        return None

    fields = _get_xbrl_tag_values(root)

    has_deviation = fields.get(
        'IsThereADeviationOrVariationInUseOfFundsRaised', 'false'
    ).lower() in ('true', 'yes')

    result = {}
    if has_deviation:
        result['governance_score'] = 40  # Red flag
        result['regulatory_violations'] = 1
    else:
        result['governance_score'] = 80  # Clean — no deviation

    return result


def parse_award_order_xbrl(url: str) -> Optional[dict]:
    """
    Parse Award/Order Bagging (ANN_AWARD_BAGGING) XBRL.
    Extracts: order amount, counterparty.
    Maps to: corporate_action.
    """
    if not url:
        return None
    if '/xbrl/ann_award_bagging_' not in url.lower():
        return None
    if not url.lower().endswith('.xml'):
        return None

    root = _download_and_parse_xbrl(url)
    if root is None:
        return None

    fields = _get_xbrl_tag_values(root)

    amount = fields.get('AmountOfTheOrdersOrContracts', '')
    awarding_entity = fields.get('NameOfTheEntityAwardingTheOrdersOrContracts', '')

    if not amount and not awarding_entity:
        return None

    action_parts = ['Order Win']
    if amount:
        try:
            amt_val = float(amount)
            if amt_val >= 10000000:  # ≥ 1 Cr
                action_parts.append('Rs %.0f Cr' % (amt_val / 10000000))
        except ValueError:
            pass
    if awarding_entity:
        action_parts.append('from %s' % awarding_entity[:50])

    return {'corporate_action': ' '.join(action_parts)}


def parse_capital_alteration_xbrl(url: str) -> Optional[dict]:
    """
    Parse Alteration of Capital / Fund Raising XBRL.
    Extracts: type of event (allotment, ESOP, preferential issue, etc.).
    Maps to: corporate_action.
    """
    if not url:
        return None
    if '/xbrl/alteration_of_capital' not in url.lower():
        return None
    if not url.lower().endswith('.xml'):
        return None

    root = _download_and_parse_xbrl(url)
    if root is None:
        return None

    fields = _get_xbrl_tag_values(root)

    event_type = fields.get('TypeOfEvent', '')
    issuance_type = fields.get('TypeOfIssuanceForAllotmentOfSecurities', '')

    if not event_type and not issuance_type:
        return None

    action = event_type or issuance_type
    return {'corporate_action': action}


def parse_reg30_restructuring_xbrl(url: str) -> Optional[dict]:
    """
    Parse Regulation 30 Restructuring/M&A XBRL (REG30_Restructuring_WebXMLFile).
    Covers: acquisitions, incorporations, follow-up updates.
    Maps to: corporate_action.
    """
    if not url:
        return None
    lower = url.lower()
    if 'reg30_restructuring' not in lower and 'regulation_30_restructuring' not in lower:
        return None
    if not lower.endswith('.xml'):
        return None

    root = _download_and_parse_xbrl(url)
    if root is None:
        return None

    fields = _get_xbrl_tag_values(root)

    # Determine event sub-type from filename / fields
    action_parts = []

    # Acquisition event
    acq_amount = fields.get('AmountOfCashConsiderationForAcquisitionEvent', '')
    acq_bg = fields.get('BriefBackgroundAboutTheEntityAcquiredInTermsOfProductsLineOfBusinessAcquired', '')
    if acq_amount or acq_bg:
        action_parts.append('Acquisition')
        if acq_amount:
            try:
                amt = float(acq_amount)
                if amt >= 10_000_000:
                    action_parts.append('Rs %.0f Cr' % (amt / 10_000_000))
            except ValueError:
                pass

    # Incorporation event
    inc_amount = fields.get('AmountOfCashConsiderationForIncorporation', '')
    inc_bg = fields.get('BriefBackgroundAboutTheEntityIncorporatedInTermsOfProductsOrLineOfBusiness', '')
    if inc_amount or inc_bg:
        action_parts.append('Subsidiary Incorporation')

    # Follow-up update
    update_type = fields.get('TypeOfUpdateToInitialAnnouncement', '')
    other_updates = fields.get('OtherUpdates', '')
    if update_type or other_updates:
        action_parts.append('Restructuring Update')
        if update_type:
            action_parts.append(update_type)

    if not action_parts:
        # Generic REG30 restructuring
        action_parts.append('Restructuring/M&A')

    return {'corporate_action': '; '.join(dict.fromkeys(action_parts))}


def parse_shareholders_meeting_xbrl(url: str) -> Optional[dict]:
    """
    Parse Notice of Shareholders' Meeting XBRL (AGM/EGM).
    Extracts: meeting type, agenda items (dividend, bonus, split, M&A).
    Maps to: corporate_action, dividend_announced.
    """
    if not url:
        return None
    lower = url.lower()
    if 'notice_of_shareholders_meeting' not in lower and 'notice_of_shareholder' not in lower:
        return None
    if not lower.endswith('.xml'):
        return None

    root = _download_and_parse_xbrl(url)
    if root is None:
        return None

    fields = _get_xbrl_tag_values(root)

    result = {}
    actions = []

    # Meeting type
    meeting_type = fields.get('TypeOfMeeting', '').lower()
    if meeting_type:
        actions.append('AGM' if 'annual' in meeting_type else 'EGM')

    # Scan all agenda/purpose/resolution text
    agenda_text = []
    for elem in root.iter():
        tag = elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag
        val = (elem.text or '').strip().lower()
        if val and any(kw in tag.lower() for kw in ('agenda', 'purpose', 'resolution', 'business')):
            agenda_text.append(val)

    full_text = ' '.join(agenda_text)
    if 'dividend' in full_text:
        result['dividend_announced'] = -1
        actions.append('Dividend')
    if 'bonus' in full_text:
        actions.append('Bonus')
    if 'split' in full_text:
        actions.append('Split')
    if 'buyback' in full_text:
        actions.append('Buyback')
    if 'merger' in full_text or 'amalgamation' in full_text:
        actions.append('Merger/Amalgamation')
    if 'preferential' in full_text or 'fund raising' in full_text:
        actions.append('Fund Raising')

    if actions:
        result['corporate_action'] = '; '.join(sorted(set(actions)))

    return result if result else None


def parse_outcome_xbrl(url: str) -> Optional[dict]:
    """
    Parse Board Meeting Outcome (OUTCOME_) XBRL from NSE.
    Extracts: dividend type/rate, bonus ratio, fund-raising type, EPS if present.
    Maps to: corporate_action, dividend_announced.
    """
    if not url:
        return None
    lower = url.lower()
    # Match standard OUTCOME_ prefix OR BM_*_OUTCOME_WebXMLFile_* format (same schema)
    if '/xbrl/outcome_' not in lower and '_outcome_webxmlfile_' not in lower:
        return None
    if not lower.endswith('.xml'):
        return None

    root = _download_and_parse_xbrl(url)
    if root is None:
        return None

    fields = _get_xbrl_tag_values(root)

    result = {}
    actions = []

    # ── Dividend detection ────────────────────────────────────────────────
    for i in range(1, 6):  # Up to 5 events per filing
        prefix = 'First' if i == 1 else ('Second' if i == 2 else ('Third' if i == 3 else
                 ('Fourth' if i == 4 else 'Fifth')))
        event_key = f'{prefix}EventOfBoardMeeting'
        event = fields.get(event_key, '').lower()
        if 'dividend' in event:
            result['dividend_announced'] = -1  # presence flag; updated to actual rate below if found
            # Determine interim vs final
            div_type = ''
            for t in ('Interim', 'Final', 'Special'):
                if fields.get(f'{prefix}TypeOfDividend', '').lower() == t.lower():
                    div_type = t
                    break
            div_rate = fields.get(f'RateOf{div_type}DividendRecommendedPerEquityShare',
                                   fields.get('RateOfInterimDividendDeclaredPerEquityShare',
                                   fields.get('RateOfFinalDividendRecommendedPerEquityShare', '')))
            label = f'{div_type} Dividend' if div_type else 'Dividend'
            if div_rate:
                label += f' @Rs{div_rate}'
                try:
                    result['dividend_announced'] = float(div_rate)
                except (ValueError, TypeError):
                    # div_rate is a text description (e.g. "Re. 0.57 per Equity Share...")
                    # Try to extract the numeric amount using regex
                    _m = re.search(r'(?:rs\.?|re\.?|₹)\s*([\d,.]+)\s*(?:per|/)', div_rate.lower())
                    if _m:
                        try:
                            result['dividend_announced'] = float(_m.group(1).replace(',', ''))
                        except (ValueError, TypeError):
                            pass  # keep -1 as fallback flag
            actions.append(label)
        elif 'bonus' in event:
            ratio = fields.get('BonusRatio', fields.get('RatioOfBonusShares', ''))
            actions.append(f'Bonus Shares {ratio}'.strip())
        elif 'split' in event or 'stock split' in event:
            actions.append('Stock Split')
        elif 'buyback' in event:
            actions.append('Buyback')
        elif 'fund raising' in event or 'fundraising' in event:
            actions.append('Fund Raising')
        elif 'financial result' in event or 'results' in event:
            actions.append('Financial Results')
        elif 'merger' in event or 'amalgamation' in event:
            actions.append('Merger/Amalgamation')
        elif 'acquisition' in event:
            actions.append('Acquisition')

    # Also check for BonusRatio directly (some filings only have BonusRatio tag)
    if 'BonusRatio' in fields and not any('Bonus' in a for a in actions):
        actions.append(f'Bonus Shares {fields["BonusRatio"]}'.strip())

    if not actions:
        return None

    result['corporate_action'] = '; '.join(dict.fromkeys(actions))  # order-preserving dedupe
    return result


def parse_ann_agreement_xbrl(url: str) -> Optional[dict]:
    """
    Parse Material Agreement (ANN_AGREEMENT_) XBRL from NSE.
    Extracts: agreement type, counterparty, material impact.
    Maps to: corporate_action.
    """
    if not url:
        return None
    lower = url.lower()
    if '/xbrl/ann_agreement_' not in lower:
        return None
    if not lower.endswith('.xml'):
        return None

    root = _download_and_parse_xbrl(url)
    if root is None:
        return None

    fields = _get_xbrl_tag_values(root)

    agreement_type = fields.get('TypeOfAgreement', '')
    other_type = fields.get('DetailsOfOtherTypeOfAnnouncement', '')
    stage = fields.get('StageOfAgreement', '')

    label = other_type or agreement_type or 'Material Agreement'
    if stage and 'execution' in stage.lower():
        label = f'Agreement Executed: {label}'
    else:
        label = f'Agreement: {label}'

    return {'corporate_action': label[:100]}


def parse_xbrl_structured_data(url: str) -> Optional[dict]:
    """
    Unified dispatcher: attempts to parse structured data from any known XBRL type.
    Returns dict with DB column key-value pairs, or None if URL is not a recognized type.

    Supported types:
      IT_       → Insider Trading (buys/sells/quantity/sentiment)
      SHP_      → Shareholding Pattern (promoter/FII/DII %)
      RPT_      → Related Party Transactions (total amount)
      BRSR_     → Business Responsibility & Sustainability (brsr_score)
      RESULT_VOTING_ → Voting Results (governance_score)
      INVESTOR_ → Investor Complaints (governance_score)
      PIBM_ / PRIOR_INTIMATION → Board Meetings (corporate_action, dividend)
      CIM_ / CIMG_ → Change in Management (governance_score)
      SCR_ / ASCR_ → Secretarial Compliance (regulatory_violations, governance_score)
      SOD_      → Statement of Deviation (governance_score, regulatory_violations)
      ANN_AWARD_BAGGING_ → Order Wins (corporate_action)
      ALTERATION_OF_CAPITAL_ → Capital Changes (corporate_action)
      OUTCOME_   → Board Meeting Outcomes (corporate_action, dividend_announced)
      ANN_AGREEMENT_ → Material Agreements (corporate_action)
      NOTICE_OF_SHAREHOLDERS_MEETINGS → Shareholder Meetings (corporate_action)
    """
    if not url:
        return None

    lower_url = url.lower()
    # Only XML files can contain XBRL structured data — skip PDFs, ZIPs, HTML pages
    if not lower_url.endswith('.xml'):
        return None

    # Early-skip: known schema types with no actionable structured data.
    # Avoids downloading + logging as unknown_schema every cycle.
    _SKIP_PATTERNS = (
        # BSE NBFC / Life Insurance financial XMLs (very company-specific schemas,
        # not worth parsing here; IFIndAs HTML is the preferred source for BSE financials)
        '/xbrlfiles/ifnbfc',
        '/xbrlfiles/ifli',
        # Trading window closure — purely informational, no price-moving signal
        'xml_closure_trading_window',
        # BSE XBRL voting duplicate uploads — no structured data beyond raw text
        '/vtduplicateuploaddocument/',
    )
    for pat in _SKIP_PATTERNS:
        if pat in lower_url:
            return None

    # Try each parser — they check URL pattern internally and return None if no match
    parsers = [
        parse_insider_trading_xbrl,
        parse_shareholding_xbrl,
        parse_related_party_xbrl,
        parse_brsr_xbrl,
        parse_voting_results_xbrl,
        parse_investor_complaints_xbrl,
        parse_board_meeting_xbrl,
        parse_change_in_management_xbrl,
        parse_secretarial_compliance_xbrl,
        parse_statement_of_deviation_xbrl,
        parse_award_order_xbrl,
        parse_capital_alteration_xbrl,
        parse_reg30_restructuring_xbrl,
        parse_shareholders_meeting_xbrl,
        parse_outcome_xbrl,
        parse_ann_agreement_xbrl,
    ]

    for parser in parsers:
        try:
            result = parser(url)
            if result:
                return result
        except Exception as e:
            logger.warning("Parser %s failed for %s: %s", parser.__name__, url, e)

    # Fallback: try to extract all tag names and text for XML, or log file type
    data = _download(url)
    if not data:
        _log_file_issue(url, 'unknown', 'download_failed', 'Download failed', '')
        return None
    try:
        text = data.decode('utf-8', errors='replace')
        import xml.etree.ElementTree as ET
        try:
            root = ET.fromstring(text)
            tags = set(elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag for elem in root.iter())
            tag_list = sorted(tags)
            logger.warning(f"Unknown XBRL/XML schema for {url}. Tags: {tag_list}")
            # Log the file issue with tag names in the message for dashboard visibility
            _log_file_issue(
                url,
                'xml',
                'unknown_schema',
                'Unknown XML schema. Tag names: ' + ', '.join(tag_list),
                text[:200]
            )
            # Return all tag text as a dict for later review
            all_text = { (elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag): (elem.text or '').strip() for elem in root.iter() if (elem.text or '').strip() }
            return {"_raw_text": text[:MAX_TEXT_LENGTH], "_all_tags": tag_list, "_all_text": all_text}
        except ET.ParseError:
            # Check if it's a PDF (binary magic bytes %PDF)
            if data[:4] == b'%PDF':
                pdf_text = _extract_pdf_text(data)
                if pdf_text:
                    logger.info(f"Extracted PDF text ({len(pdf_text)} chars) from {url}")
                    return {"_raw_text": pdf_text}
            logger.warning(f"Unknown file type (not XML) for {url}. Sample: {text[:200].replace(chr(10), ' ')}")
            _log_file_issue(url, 'unknown', 'not_xml', 'Not XML', text[:200])
            return {"_raw_text": text[:MAX_TEXT_LENGTH]}
    except Exception as e:
        logger.warning(f"Unknown file type and failed to decode for {url}: {e}")
        _log_file_issue(url, 'unknown', 'decode_error', str(e), '')
        return None

# ---------------------------------------------------------------------------
# PDF Financial Data Parser — generic structured extraction from filing PDFs
# ---------------------------------------------------------------------------

def _warn_tesseract_missing() -> None:
    """Log a clear warning at startup if the Tesseract OCR binary is not found.
    Called once at module import so the operator sees it early rather than
    only when an image-only PDF is first encountered."""
    import os
    _candidates = [
        r'C:\Program Files\Tesseract-OCR\tesseract.exe',
        r'C:\Program Files (x86)\Tesseract-OCR\tesseract.exe',
    ]
    # Also check PATH
    import shutil
    on_path = shutil.which('tesseract')
    if on_path or any(os.path.isfile(p) for p in _candidates):
        return  # Tesseract is available — no warning needed
    logger.warning(
        "\n"
        "  ╔══════════════════════════════════════════════════════════════╗\n"
        "  ║  OPTIONAL: Tesseract OCR binary not found                   ║\n"
        "  ║  Image-only PDF filings will not be parsed (text PDFs OK).  ║\n"
        "  ║                                                              ║\n"
        "  ║  To enable OCR for image-based PDFs:                        ║\n"
        "  ║  1. Download: https://github.com/UB-Mannheim/tesseract/wiki ║\n"
        "  ║     (file: tesseract-ocr-w64-setup-*.exe)                   ║\n"
        "  ║  2. Install to default path — no further config needed.     ║\n"
        "  ╚══════════════════════════════════════════════════════════════╝"
    )


_warn_tesseract_missing()

_PDF_NUM_PAT = re.compile(r'\([\d,]+\.?\d*\)|-[\d,]+\.?\d*|[\d,]+\.?\d+|[\d]+')
# Single-entry cache: stores the raw PDF bytes from the most recent extract_filing_content()
# so parse_pdf_financial_data() can run table extraction without re-downloading.
_last_pdf_bytes: dict = {'url': None, 'data': None}


def _detect_monetary_unit(text: str) -> float:
    """Return a multiplier that converts the filing's declared unit to Crores.
    Searches the first ~800 chars (header) and last ~200 chars (footer)."""
    zone = (text[:800] + ' ' + text[-200:]).lower()
    if re.search(r'(?:in\s+)?(?:rs\.?\s*in\s*)?crore', zone):
        return 1.0
    if re.search(r'(?:in\s+)?(?:rs\.?\s*in\s*)?lakh', zone):
        return 0.01           # 1 lakh = 0.01 crore
    if re.search(r'(?:in\s+)?(?:rs\.?\s*in\s*)?thousand', zone):
        return 0.0001         # 1 thousand = 0.0001 crore
    if re.search(r'(?:in\s+)?(?:rs\.?\s*in\s*)?million', zone):
        return 0.1            # 1 million ≈ 0.1 crore
    return 1.0                # default: assume crores


def _pdf_parse_number(s: str) -> Optional[float]:
    """Parse a number string, handling commas and parentheses for negatives."""
    s = s.strip()
    if not s:
        return None
    negative = s.startswith('(') and s.endswith(')')
    clean = s.strip('()').replace(',', '')
    try:
        v = float(clean)
        return -v if negative else v
    except ValueError:
        return None


def _pdf_find_metric(text: str, label_patterns: list, is_eps: bool = False) -> Optional[float]:
    """Find a financial metric by label in linearised PDF text.

    Searches each line for any of *label_patterns* and returns the first
    plausible number found after the label on the same line, or on the next
    1-2 lines (handles PDFs where numbers wrap to the next line).
    Returns the raw numeric value (before unit conversion), or None.
    """
    lines = text.split('\n')
    for i, line in enumerate(lines):
        for pattern in label_patterns:
            m = re.search(pattern, line, re.IGNORECASE)
            if m:
                # Numbers on the same line after the label
                after = line[m.end():]
                for n in _PDF_NUM_PAT.findall(after):
                    val = _pdf_parse_number(n)
                    if val is not None:
                        if is_eps and abs(val) > 100_000:   # sanity: EPS won't be >1 lakh
                            continue
                        return val
                # Numbers on the next 1-2 lines (common in table PDFs)
                for j in range(i + 1, min(i + 3, len(lines))):
                    for n in _PDF_NUM_PAT.findall(lines[j]):
                        val = _pdf_parse_number(n)
                        if val is not None:
                            if is_eps and abs(val) > 100_000:
                                continue
                            return val
    return None


def _pdf_extract_period_end(text: str):
    """Try to extract the period-end date from PDF text (first 1000 chars).
    Returns a datetime.date or None."""
    from datetime import datetime as _datetime
    search_zone = text[:1000]
    patterns = [
        r'(?:quarter|year|period|half.?year)\s+ended\s+(\d{1,2}[\/\-\.]\d{1,2}[\/\-\.]\d{4})',
        r'(?:quarter|year|period|half.?year)\s+ended\s+(\w+\s+\d{1,2},?\s+\d{4})',
        r'(?:as\s+at|as\s+of|for\s+the\s+(?:year|quarter|period)\s+ending)\s+(\d{1,2}[\/\-\.]\d{1,2}[\/\-\.]\d{4})',
    ]
    date_formats = [
        '%d/%m/%Y', '%d-%m-%Y', '%d.%m.%Y',
        '%B %d %Y', '%B %d, %Y', '%b %d %Y', '%b %d, %Y',
        '%d %B %Y', '%d %b %Y',
    ]
    for pattern in patterns:
        m = re.search(pattern, search_zone, re.IGNORECASE)
        if m:
            date_str = m.group(1).strip().replace(',', '')
            for fmt in date_formats:
                try:
                    return _datetime.strptime(date_str, fmt).date()
                except ValueError:
                    continue
    return None


def _ocr_page_text(page) -> str:
    """OCR a pdfplumber page that has no extractable text.
    Requires pytesseract Python package + Tesseract binary. Returns '' if unavailable."""
    try:
        import pytesseract
        # If Tesseract isn't on PATH, point pytesseract at the default Windows install location
        import os
        _tess_default = r'C:\Program Files\Tesseract-OCR\tesseract.exe'
        if (not pytesseract.pytesseract.tesseract_cmd or
                pytesseract.pytesseract.tesseract_cmd == 'tesseract') and \
                os.path.isfile(_tess_default):
            pytesseract.pytesseract.tesseract_cmd = _tess_default
        img = page.to_image(resolution=200).original
        return pytesseract.image_to_string(img, config='--psm 6')
    except ImportError:
        logger.debug("pytesseract not installed — OCR unavailable for image PDF pages")
        return ''
    except Exception as e:
        err_str = str(e).lower()
        if 'tesseract' in err_str and ('not found' in err_str or 'not installed' in err_str):
            logger.warning(
                "Tesseract OCR binary not found — install Tesseract OCR to enable "
                "image-based PDF parsing (https://github.com/UB-Mannheim/tesseract/wiki)"
            )
        else:
            logger.debug(f"OCR error on PDF page: {e}")
        return ''


_PDF_COL_DATE_RE = re.compile(r'\d{1,2}[\/\-\.]\d{1,2}[\/\-\.]\d{4}')
_PDF_COL_YTD_RE  = re.compile(
    r'(?:nine|six|9|6)\s*months|half.?year|\bytd\b|year\s+to\s+date', re.IGNORECASE
)


def _pdf_identify_columns(table: list) -> tuple:
    """Identify (label_col, current_col, ytd_col) from a table's first 5 rows.

    Looks for date strings (DD/MM/YYYY) and YTD keywords in cell text.
    Returns (0, 1, None) as fallback when no date headers are found.
    ytd_col is None when no YTD/9-month column is detected."""
    for row in table[:5]:
        if not row:
            continue
        date_cols = []
        ytd_col = None
        for i, cell in enumerate(row):
            c = str(cell or '').strip()
            if _PDF_COL_DATE_RE.search(c):
                date_cols.append(i)
            if _PDF_COL_YTD_RE.search(c):
                ytd_col = i
        if date_cols:
            current_col = date_cols[0]  # leftmost date = most recent period (BSE convention)
            return (0, current_col, ytd_col)
    return (0, 1, None)


# Ordered list: (row-label regex, db_field_name, is_per_share)
# is_per_share=True → no unit_factor applied (EPS / face value are already per-share figures)
_PDF_LABEL_MAP = [
    (r'revenue\s+from\s+operations',                              'revenue_operations',         False),
    (r'net\s+(?:sales|revenue)\b',                                'revenue_operations',         False),
    (r'income\s+from\s+operations',                               'revenue_operations',         False),
    (r'total\s+income\s+from\s+operations',                       'revenue_operations',         False),
    (r'\bother\s+income\b',                                       'other_income',               False),
    (r'^total\s+(?:revenue|income)\b',                            'total_income',               False),
    (r'employee\s+(?:cost|benefit|expense)',                       'employee_cost',              False),
    (r'\bfinance\s+costs?\b',                                     'finance_costs',              False),
    (r'depreciation\s+(?:and|&)\s+amort',                         'depreciation',               False),
    (r'^\s*depreciation\s*$',                                     'depreciation',               False),
    (r'other\s+expenses?',                                        'other_expenses',             False),
    (r'total\s+expenses?',                                        'total_expenses',             False),
    (r'profit\s+before\s+exceptional',                            'profit_before_exceptional',  False),
    (r'exceptional\s+(?:items?|expense)',                         'exceptional_items',          False),
    (r'profit\s+before\s+tax',                                    'profit_before_tax',          False),
    (r'\bpbt\b',                                                  'profit_before_tax',          False),
    (r'current\s+tax',                                            'current_tax',                False),
    (r'deferred\s+tax',                                           'deferred_tax',               False),
    (r'profit\s+(?:after\s+tax|for\s+the)',                       'net_profit',                 False),
    (r'\bnet\s+profit\b',                                         'net_profit',                 False),
    (r'\bpat\b',                                                  'net_profit',                 False),
    (r'other\s+comprehensive\s+income',                           'other_comprehensive_income', False),
    (r'total\s+comprehensive\s+income',                           'total_comprehensive_income', False),
    (r'basic.*earnings.*per.*share|eps.*basic|basic\s+eps',       'eps_basic',                  True),
    (r'diluted.*earnings.*per.*share|eps.*diluted|diluted\s+eps', 'eps_diluted',                True),
    (r'equity\s+share\s+capital',                                 'equity_share_capital',       False),
    (r'paid.?up\s+(?:equity\s+)?capital',                         'equity_share_capital',       False),
    (r'\bface\s+value\b',                                         'face_value',                 True),
    (r'total\s+assets',                                           'total_assets',               False),
    (r'\bother\s+equity\b',                                       'other_equity',               False),
    (r'total\s+(?:shareholders?|equity)',                         'total_equity',               False),
    (r'long.?term\s+borrowings?|non.current.*borrowings?',        'borrowings_non_current',     False),
    (r'short.?term\s+borrowings?|current.*borrowings?',           'borrowings_current',         False),
    (r'\btotal\s+borrowings?\b',                                  'total_borrowings',           False),
]


def _extract_pdf_structured(pdf_bytes: bytes, unit_factor: float) -> dict:
    """Extract financial data from PDF tables using pdfplumber.extract_tables().

    Processes up to 5 pages. For each table found, identifies which column is
    the current reporting period (leftmost date column per BSE convention) and
    maps row labels to DB field names using _PDF_LABEL_MAP.

    Returns {db_field_name: numeric_value} in crores (or raw for per-share fields).
    Returns {} when no tables or no matching rows are found.
    """
    result: dict = {}
    try:
        import pdfplumber
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            for page_num, page in enumerate(pdf.pages[:10]):
                try:
                    tables = page.extract_tables() or []
                except Exception as te:
                    logger.debug(f"Table extraction error on page {page_num}: {te}")
                    continue
                for table in tables:
                    if not table or len(table) < 3:
                        continue
                    label_col, current_col, _ytd_col = _pdf_identify_columns(table)
                    for row in table:
                        if not row or label_col >= len(row):
                            continue
                        label = str(row[label_col] or '').strip()
                        if not label or len(label) < 3:
                            continue
                        for pattern, field_name, is_per_share in _PDF_LABEL_MAP:
                            if field_name in result:
                                continue  # already captured from an earlier table/page
                            if re.search(pattern, label, re.IGNORECASE):
                                if current_col < len(row) and row[current_col]:
                                    val = _pdf_parse_number(str(row[current_col]))
                                    if val is not None:
                                        result[field_name] = (
                                            round(val, 2) if is_per_share
                                            else round(val * unit_factor, 2)
                                        )
                                break
    except Exception as e:
        logger.debug(f"PDF structured extraction failed: {e}")
    if result:
        logger.debug(f"PDF table extraction: {len(result)} fields — {list(result.keys())}")
    return result


# ── Shareholding pattern extraction from PDF text ────────────────────────────

# Common label patterns seen in BSE/NSE SHP PDFs
_SHP_PROMOTER_PAT = re.compile(
    r'(?:promoter(?:s)?\s+(?:and\s+)?(?:promoter\s+)?group|total\s+promoter)'
    r'.{0,80}?(\d{1,2}(?:\.\d{1,4})?)\s*%',
    re.IGNORECASE | re.DOTALL,
)
_SHP_FII_PAT = re.compile(
    r'(?:foreign\s+(?:portfolio\s+)?investor|fii|fpi)'
    r'.{0,80}?(\d{1,2}(?:\.\d{1,4})?)\s*%',
    re.IGNORECASE | re.DOTALL,
)
_SHP_DII_PAT = re.compile(
    r'(?:domestic\s+institutional|dii|mutual\s+fund)'
    r'.{0,80}?(\d{1,2}(?:\.\d{1,4})?)\s*%',
    re.IGNORECASE | re.DOTALL,
)
# Pattern for a table-row format: "Promoter & Promoter Group ... 47.41"
_SHP_TABLE_PAT = re.compile(
    r'(?P<label>promoter(?:s)?(?:\s+(?:and|&)\s+promoter\s+group)?|'
    r'total\s+promoter|foreign\s+portfolio\s+investor|'
    r'foreign\s+institutional\s+investor|'
    r'domestic\s+institutional\s+investor|mutual\s+funds?)\b'
    r'.*?(?P<pct>\d{1,2}\.\d{1,4})',
    re.IGNORECASE | re.DOTALL,
)


def parse_shareholding_pdf(url: str, pdf_text: str = '') -> Optional[dict]:
    """
    Extract promoter/FII/DII shareholding percentages from a PDF filing.

    Tries both:
      - Table-row regex on linearised text (handles most SHP PDFs)
      - Inline percentage patterns (e.g. "Promoter 47.41%")

    Returns {promoter_holding_percent, fii_holding_percent, dii_holding_percent}
    or None when no shareholding data is detected.
    Only trusted when at least promoter_pct can be extracted, as it's the most
    consistently formatted field.
    """
    if not pdf_text:
        return None

    # Quick relevance check — avoid expensive regex on non-SHP PDFs
    low = pdf_text.lower()
    if 'promoter' not in low and 'shareholding' not in low:
        return None

    promoter_pct = None
    fii_pct = None
    dii_pct = None

    # ── Strategy 1: table-row scan (label ... number) ────────────────────
    for m in _SHP_TABLE_PAT.finditer(pdf_text):
        label = m.group('label').lower()
        try:
            val = float(m.group('pct'))
        except ValueError:
            continue
        if val < 0 or val > 100:
            continue
        if 'promoter' in label and promoter_pct is None:
            promoter_pct = round(val, 2)
        elif ('foreign portfolio' in label or 'foreign institutional' in label) and fii_pct is None:
            fii_pct = round(val, 2)
        elif ('domestic institutional' in label or 'mutual fund' in label) and dii_pct is None:
            dii_pct = round(val, 2)

    # ── Strategy 2: inline percentage regex ────────────────────────────────
    if promoter_pct is None:
        m = _SHP_PROMOTER_PAT.search(pdf_text)
        if m:
            try:
                val = float(m.group(1))
                if 0 <= val <= 100:
                    promoter_pct = round(val, 2)
            except ValueError:
                pass

    if fii_pct is None:
        m = _SHP_FII_PAT.search(pdf_text)
        if m:
            try:
                val = float(m.group(1))
                if 0 <= val <= 100:
                    fii_pct = round(val, 2)
            except ValueError:
                pass

    if dii_pct is None:
        m = _SHP_DII_PAT.search(pdf_text)
        if m:
            try:
                val = float(m.group(1))
                if 0 <= val <= 100:
                    dii_pct = round(val, 2)
            except ValueError:
                pass

    # Require promoter_pct as minimum signal — FII/DII alone can be coincidental matches
    if promoter_pct is None:
        return None

    result: dict = {'promoter_holding_percent': promoter_pct}
    if fii_pct is not None:
        result['fii_holding_percent'] = fii_pct
    if dii_pct is not None:
        result['dii_holding_percent'] = dii_pct
    logger.debug("SHP PDF: promoter=%.2f fii=%s dii=%s url=%s",
                 promoter_pct, fii_pct, dii_pct, url)
    return result


def parse_pdf_financial_data(url: str, pdf_text: str = '') -> Optional[dict]:
    """Extract structured financial data from a PDF filing.

    Strategy:
      1. Table-aware extraction via pdfplumber.extract_tables() preserves column
         boundaries so multi-column quarterly tables are parsed correctly.
      2. Regex fallback on linearised text covers any fields not found in tables.
      3. OCR is attempted automatically in _extract_pdf_text for image-only pages.

    Uses *pdf_text* if already extracted; gets raw bytes from the module-level
    _last_pdf_bytes cache (populated by extract_filing_content) to avoid re-downloading.

    Returns None when no financial metrics can be extracted.
    """
    # ── Get bytes from cache (set by extract_filing_content for the same URL) ──
    pdf_bytes: Optional[bytes] = None
    if _last_pdf_bytes.get('url') == url and _last_pdf_bytes.get('data'):
        pdf_bytes = _last_pdf_bytes['data']

    # ── Get linearised text ────────────────────────────────────────────────
    text = pdf_text
    if not text:
        if not url or not url.lower().endswith('.pdf'):
            return None
        if pdf_bytes is None:
            pdf_bytes = _download(url)
        if not pdf_bytes:
            return None
        text = _extract_pdf_text(pdf_bytes)

    if not text or len(text.strip()) < 30:
        return None

    # ── Detect monetary unit ────────────────────────────────────────────────
    unit_factor = _detect_monetary_unit(text)
    zone_lower = (text[:800] + text[-200:]).lower()
    if re.search(r'crore', zone_lower):
        unit_str = 'crores'
    elif re.search(r'lakh', zone_lower):
        unit_str = 'lakhs'
    elif re.search(r'thousand', zone_lower):
        unit_str = 'thousands'
    elif re.search(r'million', zone_lower):
        unit_str = 'millions'
    else:
        unit_str = 'crores'

    # ── Step 1: Table-aware extraction ─────────────────────────────────────
    # Tries pdfplumber extract_tables() — preserves column boundaries so we
    # grab the correct "current quarter" column rather than the first number.
    result: dict = {}
    if pdf_bytes:
        result = _extract_pdf_structured(pdf_bytes, unit_factor)

    # ── Step 2: Regex fallback for fields not found in tables ───────────────
    if 'revenue_operations' not in result:
        rev_raw = _pdf_find_metric(text, [
            r'revenue\s+from\s+operations',
            r'net\s+(?:sales|revenue)\s*[/|]?\s*(?:revenue\s+from\s+operations)?',
            r'total\s+income\s+from\s+operations',
            r'revenue\s+from\s+contracts?\s+with\s+customers',
            r'net\s+turnover',
            r'\bturnover\b',
        ])
        if rev_raw is not None:
            result['revenue_operations'] = round(rev_raw * unit_factor, 2)

    if 'net_profit' not in result:
        pat_raw = _pdf_find_metric(text, [
            r'profit\s*/?\s*\(?loss\)?\s+(?:for\s+the\s+(?:period|quarter|year)|after\s+(?:exceptional|tax))',
            r'net\s+profit\s*/?\s*\(?(?:loss)?\)?(?:\s+for\s+the\s+(?:period|quarter|year))?',
            r'profit\s+after\s+(?:tax|exceptional\s+items?)',
            r'profit\s+for\s+the\s+(?:period|quarter|year)',
            r'\bpat\b\s*[:\-]',
        ])
        if pat_raw is not None:
            result['net_profit'] = round(pat_raw * unit_factor, 2)

    if 'profit_before_tax' not in result:
        pbt_raw = _pdf_find_metric(text, [
            r'profit\s*/?\s*\(?loss\)?\s+before\s+(?:exceptional\s+items?\s+and\s+)?tax',
            r'profit\s+before\s+tax',
            r'\bpbt\b\s*[:\-]',
        ])
        if pbt_raw is not None:
            result['profit_before_tax'] = round(pbt_raw * unit_factor, 2)

    if 'eps_basic' not in result:
        eps_raw = _pdf_find_metric(text, [
            r'(?:basic\s+)?eps\s*[-–\(:\s]',
            r'earnings?\s+per\s+(?:equity\s+)?share\s*[-–\(:\s]?\s*(?:basic)?',
            r'basic\s+earnings?\s+per\s+(?:equity\s+)?share',
        ], is_eps=True)
        if eps_raw is not None:
            result['eps_basic'] = round(eps_raw, 2)

    # ── Period metadata ──────────────────────────────────────────────────────
    period_end = _pdf_extract_period_end(text)
    if period_end:
        result['period_end'] = period_end
        try:
            from parsers.financial_results_parser import _quarter_and_fy
            quarter, fy = _quarter_and_fy(period_end)
            result['quarter'] = quarter
            result['fiscal_year'] = fy
        except Exception:
            pass

    # Standalone/consolidated detection from PDF header text
    hdr_lower = text[:500].lower()
    if re.search(r'\bstandalone\b', hdr_lower):
        result['is_standalone'] = True
    elif re.search(r'\bconsolidated\b', hdr_lower):
        result['is_standalone'] = False

    result['reporting_unit'] = unit_str
    if url:
        result['source_url'] = url

    # ── Build _snapshot_data (raw_5min_snapshots column names) ──────────────
    snap: dict = {}
    if 'revenue_operations' in result:
        snap['revenue_crores'] = result['revenue_operations']
    if 'net_profit' in result:
        snap['profit_crores'] = result['net_profit']
    if 'eps_basic' in result:
        snap['eps'] = result['eps_basic']

    if not snap:
        return None   # nothing useful extracted

    result['_snapshot_data'] = snap

    # ── Build _text_summary ──────────────────────────────────────────────────
    lines_out = []
    for field, label in [
        ('revenue_operations',        'Revenue from operations'),
        ('other_income',              'Other income'),
        ('total_income',              'Total income'),
        ('total_expenses',            'Total expenses'),
        ('profit_before_exceptional', 'Profit before exceptional items'),
        ('exceptional_items',         'Exceptional items'),
        ('profit_before_tax',         'Profit before tax'),
        ('net_profit',                'Net profit'),
    ]:
        if field in result:
            v = result[field]
            lines_out.append(f"{label}: {v} Cr")
    if 'eps_basic' in result:
        lines_out.append(f"EPS (basic): {result['eps_basic']}")
    if 'eps_diluted' in result:
        lines_out.append(f"EPS (diluted): {result['eps_diluted']}")
    if 'equity_share_capital' in result:
        lines_out.append(f"Equity capital: {result['equity_share_capital']} Cr")
    if period_end:
        lines_out.append(f"Period ended: {period_end.strftime('%d %b %Y')}")
    lines_out.append(f"(source: PDF filing, unit: {unit_str})")
    result['_text_summary'] = '\n'.join(lines_out)

    return result


# ---------------------------------------------------------------------------
# IFIndAs HTML — Integrated Finance Ind AS filing (BSE quarterly/annual results)
# ---------------------------------------------------------------------------

def _extract_vt_html(html_bytes: bytes, url: str) -> str:
    """Extract plain text from a BSE Voting Results (_VT.html) page.
    Strips XBRL/HTML tags and returns clean text for scoring."""
    try:
        raw = html_bytes.decode('utf-8', errors='replace')
        clean = re.sub(r'<[^>]+>', ' ', raw)
        clean = re.sub(r'\s+', ' ', clean).strip()
        return clean[:MAX_TEXT_LENGTH]
    except Exception as e:
        logger.warning("VT HTML extraction failed for %s: %s", url, e)
        return ''


def _extract_ifindas_html(html_bytes: bytes, url: str) -> str:
    """Extract a plain-text financial summary from an IFIndAs HTML page.
    Called by modular_extract_filing_content so the text ends up in filing_content."""
    try:
        from parsers.financial_results_parser import parse_financial_results_html
        parsed = parse_financial_results_html(html_bytes, url)
        summary = parsed.get('_text_summary', '')
        return summary[:MAX_TEXT_LENGTH] if summary else ''
    except Exception as e:
        logger.warning("IFIndAs HTML extraction failed for %s: %s", url, e)
        # Graceful fallback: strip tags and return raw text
        try:
            import re as _re
            raw = html_bytes.decode('utf-8', errors='replace')
            clean = _re.sub(r'<[^>]+>', ' ', raw)
            clean = _re.sub(r'\s+', ' ', clean).strip()
            return clean[:MAX_TEXT_LENGTH]
        except Exception:
            return ''


def parse_ifindas_structured(url: str) -> Optional[dict]:
    """
    Download and parse an IFIndAs HTML financial results page.

    Returns a dict with:
      - Full financial data fields (revenue_operations, net_profit, etc.)
      - _snapshot_data : dict of raw_5min_snapshots-compatible column names
      - _text_summary  : plain-text summary for filing_content
    Returns None if the URL is not an IFIndAs page or download fails.
    """
    if not url or 'ifindas.html' not in url.lower():
        return None
    data = _download(url)
    if not data:
        return None
    try:
        from parsers.financial_results_parser import parse_financial_results_html
        parsed = parse_financial_results_html(data, url)
        return parsed if parsed else None
    except Exception as e:
        logger.warning("parse_ifindas_structured failed for %s: %s", url, e)
        return None


# ---------------------------------------------------------------------------
# File Issue Logging (to database)
# ---------------------------------------------------------------------------
from database.models_sqlserver import SQLServerConnection, FileIssueModel
_file_issue_db = None
_logged_issues_cache: set = set()  # (url, issue_type) — cleared each sync cycle by main.py

def _log_file_issue(url, file_type, issue_type, message, sample):
    global _file_issue_db
    # Deduplicate within the same process session — avoids re-logging the same
    # parse/schema issue on every sync cycle. download_failed is always logged
    # so every 404 occurrence is recorded.
    if issue_type != 'download_failed':
        cache_key = (url, issue_type)
        if cache_key in _logged_issues_cache:
            return
        _logged_issues_cache.add(cache_key)

    if _file_issue_db is None:
        try:
            db = SQLServerConnection()
            db.connect()
            _file_issue_db = FileIssueModel(db)
        except Exception as e:
            logger.error(f"Failed to init FileIssueModel: {e}")
            return
    try:
        _file_issue_db.log_issue(url, file_type, issue_type, message, sample)
    except Exception as e:
        logger.error(f"Failed to log file issue to DB: {e}")
