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
import urllib.request
import zipfile
import xml.etree.ElementTree as ET
from typing import Optional

logger = logging.getLogger(__name__)

# Reusable SSL context (NSE sometimes has cert issues)
_SSL_CTX = ssl.create_default_context()
_SSL_CTX.check_hostname = False
_SSL_CTX.verify_mode = ssl.CERT_NONE

_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
}

# Max file size to download (10 MB — skip huge annual reports)
MAX_DOWNLOAD_BYTES = 10 * 1024 * 1024
# Max text to store per filing
MAX_TEXT_LENGTH = 5000
# Download timeout in seconds
TIMEOUT = 20


def _download(url: str) -> Optional[bytes]:
    """Download a URL and return raw bytes, or None on failure."""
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
        return data
    except Exception as e:
        logger.warning("Download failed for %s: %s", url, e)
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
    """Extract text from PDF using pdfplumber with overall timeout."""
    import concurrent.futures

    def _do_extract():
        import pdfplumber
        pdf = pdfplumber.open(io.BytesIO(pdf_bytes))
        pages_text = []
        for page in pdf.pages[:5]:
            text = page.extract_text()
            if text:
                pages_text.append(text)
        pdf.close()
        return '\n'.join(pages_text)[:MAX_TEXT_LENGTH]

    try:
        with concurrent.futures.ProcessPoolExecutor(max_workers=1) as ex:
            future = ex.submit(_do_extract)
            return future.result(timeout=30)  # 30s total for entire PDF
    except concurrent.futures.TimeoutError:
        logger.warning("PDF extraction timed out (30s) — skipping")
        return ''
    except ImportError:
        logger.warning("pdfplumber not installed — cannot extract PDF text")
        return ''
    except Exception as e:
        logger.warning("PDF extraction failed: %s", e)
        return ''


def _extract_from_zip(zip_bytes: bytes) -> str:
    """Extract text from files inside a ZIP archive."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile:
        return ''
    
    texts = []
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
        elif lower_name.endswith('.zip'):
            # Nested ZIP — one level deep only
            texts.append(_extract_from_zip(inner))
        elif lower_name.endswith(('.htm', '.html')):
            # Strip HTML tags, keep text
            html_text = inner.decode('utf-8', errors='replace')
            clean = re.sub(r'<[^>]+>', ' ', html_text)
            clean = re.sub(r'\s+', ' ', clean).strip()
            texts.append(clean[:MAX_TEXT_LENGTH])
    
    return '\n'.join(t for t in texts if t)[:MAX_TEXT_LENGTH]


def extract_filing_content(url: str) -> str:
    """
    Download a filing URL and extract its text content.
    
    Returns extracted text string (up to MAX_TEXT_LENGTH chars),
    or empty string if download/extraction fails or URL is not useful.
    """
    if not url:
        return ''
    
    lower_url = url.lower()
    
    # Skip generic BSE/NSE pages — no downloadable content
    if 'corporates_act.html' in lower_url or 'corporate-filings-actions' in lower_url:
        return ''
    
    data = _download(url)
    if not data:
        return ''
    
    if lower_url.endswith('.xml'):
        return _extract_xml_text(data)
    elif lower_url.endswith('.zip'):
        return _extract_from_zip(data)
    elif lower_url.endswith('.pdf'):
        return _extract_pdf_text(data)
    else:
        # Unknown type — try as text
        try:
            return data.decode('utf-8', errors='replace')[:MAX_TEXT_LENGTH]
        except Exception:
            return ''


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
        result['insider_sentiment'] = 'BULLISH'
    elif tx_lower == 'sell':
        result['insider_buys'] = 0
        result['insider_sells'] = 1
        result['insider_buy_quantity'] = 0
        result['insider_sell_quantity'] = quantity
        result['insider_sentiment'] = 'BEARISH'
    else:
        # Pledge, Pledge Revocation, etc. — not a direct buy/sell
        result['insider_buys'] = 0
        result['insider_sells'] = 0
        result['insider_buy_quantity'] = 0
        result['insider_sell_quantity'] = 0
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

    # Map context names to our fields
    promoter_pct = None
    fii_pct = None
    public_pct = None

    for ctx, pct in pct_by_ctx.items():
        ctx_lower = ctx.lower()
        if 'promoterandpromotergroup' in ctx_lower and '_contexti' in ctx_lower:
            promoter_pct = pct * 100  # Convert 0.0468 -> 4.68
        elif ('foreignportfolioinvestor' in ctx_lower or 'institutionsforeign' in ctx_lower) and '_contexti' in ctx_lower:
            if fii_pct is None or 'institutionsforeign' in ctx_lower:
                fii_pct = pct * 100
        elif 'publicshareholding' in ctx_lower and '_contexti' in ctx_lower:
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
    # DII = Public institutional - FII (approximate)
    if public_pct is not None and fii_pct is not None and promoter_pct is not None:
        dii_approx = public_pct - fii_pct
        if dii_approx >= 0:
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
    if '/xbrl/brsr_' not in lower_url:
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
            result['dividend_announced'] = 1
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
    if '/xbrl/cim_' not in url.lower():
        return None
    if not url.lower().endswith('.xml'):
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

        if tag == 'ReasonOfChange':
            if 'appointment' in val:
                appointments += 1
            elif 'resignation' in val:
                resignations += 1
            elif 'removal' in val or 'cessation' in val:
                removals += 1

    if appointments == 0 and resignations == 0 and removals == 0:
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
    Parse Secretarial Compliance Report (SCR) XBRL.
    Extracts: compliance observations, regulatory actions.
    Maps to: regulatory_violations, governance_score.
    """
    if not url:
        return None
    if '/xbrl/scr_' not in url.lower():
        return None
    if not url.lower().endswith('.xml'):
        return None

    root = _download_and_parse_xbrl(url)
    if root is None:
        return None

    fields = _get_xbrl_tag_values(root)

    has_observations = fields.get(
        'WhetherAnyObservationsReportedByTheSecretarialAuditor', 'false'
    ).lower() in ('true', 'yes')

    action_taken = fields.get(
        'AnyActionStakenAgainstTheListedEntityItsPromotersDirectorsItsMaterialSubsidiariesEitherBySEBIOrByStockExchangesIncludingUnderTheStandardOperatingProceduresIssuedBySEBIThroughVariousCirculars',
        'false'
    ).lower() in ('true', 'yes')

    proper_records = fields.get(
        'WhetherTheListedEntityHasMaintainedProperRecordsUnderTheProvisionsOfTheAboveRegulationsAndCircularsGuidelinesIssuedThereunderInSofarAsItAppearsFromMyOurExaminationOfThoseRecords',
        'true'
    ).lower() in ('true', 'yes')

    policies_ok = fields.get(
        'WhetherAllApplicablePoliciesUnderSEBIRegulationsAreAdoptedWithTheApprovalOfBoardOfDirectorsOfTheListedEntities',
        'yes'
    ).lower() in ('true', 'yes')

    result = {}

    violations = 0
    if has_observations:
        violations += 1
    if action_taken:
        violations += 1
    if not proper_records:
        violations += 1

    if violations > 0:
        result['regulatory_violations'] = violations

    # Governance score
    score = 80  # Base for filing the report
    if not proper_records:
        score -= 20
    if has_observations:
        score -= 15
    if action_taken:
        score -= 25
    if not policies_ok:
        score -= 10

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
      CIM_      → Change in Management (governance_score)
      SCR_      → Secretarial Compliance (regulatory_violations, governance_score)
      SOD_      → Statement of Deviation (governance_score, regulatory_violations)
      ANN_AWARD_BAGGING_ → Order Wins (corporate_action)
      ALTERATION_OF_CAPITAL_ → Capital Changes (corporate_action)
    """
    if not url:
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
    ]

    for parser in parsers:
        try:
            result = parser(url)
            if result:
                return result
        except Exception as e:
            logger.warning("Parser %s failed for %s: %s", parser.__name__, url, e)

    return None
