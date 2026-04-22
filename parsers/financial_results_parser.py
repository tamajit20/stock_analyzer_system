"""
BSE Integrated Finance Ind AS (IFIndAs) HTML Parser

Parses structured quarterly/annual financial results from:
  https://www.bseindia.com/XBRLFILES/IFIndasDuplicateUploadDocument/
      Integrated_Finance_Ind_As_{BSE_CODE}_{TIMESTAMP}_IFIndAs.html

Extracts:
  - General Info  : scrip code, NSE symbol, audit status, quarter, fiscal year
  - P&L (quarterly + YTD/annual)
  - Balance Sheet : assets, equity, liabilities, borrowings
  - Cash Flow     : operating / investing / financing
  - Derived ratios: operating_margin, net_margin, debt_to_equity

All monetary values are in Crores as reported in the filing.
"""

import re
import logging
from datetime import date, datetime
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
# Utility helpers
# ─────────────────────────────────────────────────────────────────────────────

def _parse_number(text: str) -> Optional[float]:
    """Parse a financial figure string.  Handles commas and parentheses for negatives."""
    if not text:
        return None
    text = text.strip()
    if not text or text in ('-', 'NA', 'N/A', ''):
        return None
    negative = text.startswith('(') and text.endswith(')')
    text = text.strip('()')
    text = text.replace(',', '').replace('\xa0', '')
    try:
        val = float(text)
        return -val if negative else val
    except ValueError:
        return None


def _parse_date_bse(text: str) -> Optional[date]:
    """Parse BSE date strings like '31-03-2026', '01-04-2025', or '2026-03-31'."""
    if not text:
        return None
    text = text.strip()
    for fmt in ('%d-%m-%Y', '%Y-%m-%d', '%d/%m/%Y'):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _bse_code_from_url(url: str) -> Optional[int]:
    """Extract BSE scrip code embedded in the IFIndAs URL."""
    m = re.search(r'Integrated_Finance_Ind_As_(\d+)_', url, re.IGNORECASE)
    return int(m.group(1)) if m else None


def _quarter_and_fy(d: date) -> Tuple[str, int]:
    """Return (quarter, fiscal_year) for Indian financial year (April–March)."""
    m, y = d.month, d.year
    if m in (4, 5, 6):
        return 'Q1', y + 1
    elif m in (7, 8, 9):
        return 'Q2', y + 1
    elif m in (10, 11, 12):
        return 'Q3', y + 1
    else:
        return 'Q4', y  # Jan–Mar → same calendar year = FY end year


def is_ifindas_url(url: str) -> bool:
    """Return True when the URL points to an Integrated Finance Ind AS filing."""
    return bool(url and re.search(r'IFIndAs\.html', url, re.IGNORECASE))


# ─────────────────────────────────────────────────────────────────────────────
# Core parser
# ─────────────────────────────────────────────────────────────────────────────

def parse_financial_results_html(html_bytes: bytes, source_url: str = '') -> Dict:
    """
    Parse an IFIndAs HTML page and return a structured dict.

    Returns an empty dict on failure.
    All monetary values are in Crores (as reported).
    Additional keys:
      _text_summary  – plain-text summary for filing_content field
      _snapshot_data – dict with raw_5min_snapshots-compatible column names
    """
    try:
        from lxml import html as lxml_html
        doc = lxml_html.fromstring(html_bytes)
    except Exception as e:
        logger.error("Failed to parse IFIndAs HTML (%s): %s", source_url, e)
        return {}

    # ── Build a flat lookup: label_lower → [col0_text, col1_text, ...]
    # Strategy: walk the DOM in document order, track the last heading seen,
    # collect every table row (label + value cells) under that heading bucket.
    # When the same heading reappears, merge rather than overwrite.
    sections: Dict[str, Dict[str, List[str]]] = {}
    current_heading = '__top__'
    sections[current_heading] = {}

    def _clean(t: str) -> str:
        return re.sub(r'\s+', ' ', (t or '').strip())

    def _merge_row(section: str, label: str, values: List[str]):
        if not label:
            return
        sec = sections.setdefault(section, {})
        key = _clean(label).lower()
        if key not in sec:
            sec[key] = [_clean(v) for v in values]

    # BSE IFIndAs financial tables use format: row_id | description | val | ytd_val
    # e.g. "(a) | Revenue from operations | 1234 | 5678"
    # Detect these rows by checking if the first cell looks like a row identifier.
    _ROW_ID_RE = re.compile(r'^\(?[A-Za-z0-9]{1,5}\)?\.?$')

    for elem in doc.iter():
        tag = (elem.tag or '').lower() if isinstance(elem.tag, str) else ''
        if tag in ('h1', 'h2', 'h3', 'h4', 'h5', 'b'):
            txt = _clean(elem.text_content()).lower()
            if len(txt) > 3:
                current_heading = txt
        elif tag == 'table':
            for row in elem.findall('.//tr'):
                cells = [_clean(c.text_content()) for c in row.findall('./td')]
                if not cells:
                    cells = [_clean(c.text_content()) for c in row.findall('./th')]
                if len(cells) >= 2:
                    # BSE IFIndAs uses two patterns for data rows:
                    #   a) row_id  | description | val | ytd  (e.g. "(a) | Revenue... | 1234 | 5678")
                    #   b) <empty> | description | val | ytd  (e.g. "" | "Revenue..." | 1234 | 5678)
                    # In both cases use cells[1] as the label, cells[2:] as values.
                    # Otherwise (General Info style) cells[0] is the label.
                    if (len(cells) >= 3 and cells[1]
                            and (not cells[0] or _ROW_ID_RE.match(cells[0]))):
                        _merge_row(current_heading, cells[1], cells[2:])
                    else:
                        _merge_row(current_heading, cells[0], cells[1:])

    # ── Lookup helpers ──────────────────────────────────────────────────────

    def _val(label_kws: List[str], col: int = 0,
             section_kws: List[str] = None) -> Optional[float]:
        for sec_name, sec_data in sections.items():
            if section_kws and not any(kw in sec_name for kw in section_kws):
                continue
            for lbl, vals in sec_data.items():
                if any(kw in lbl for kw in label_kws):
                    raw = vals[col] if col < len(vals) else None
                    n = _parse_number(str(raw)) if raw else None
                    if n is not None:
                        return n
        return None

    def _txt(label_kws: List[str], section_kws: List[str] = None) -> Optional[str]:
        for sec_name, sec_data in sections.items():
            if section_kws and not any(kw in sec_name for kw in section_kws):
                continue
            for lbl, vals in sec_data.items():
                if any(kw in lbl for kw in label_kws):
                    return (vals[0] if vals else '').strip()
        return None

    # ── General Information ─────────────────────────────────────────────────
    GEN = ['general information']
    result: Dict = {
        'bse_code': _bse_code_from_url(source_url),
        'source_url': source_url,
    }

    # ── Detect reporting unit & derive scale factor ─────────────────────────
    # "Level of rounding" in General Information (e.g. "Crores", "Lakhs").
    # Each financial section also starts with "Amount in (Crores)" text but
    # that appears as a <p> element, NOT a table row, so the section dict
    # won't contain it. We search:
    #   1. General Info table: "Level of rounding" label
    #   2. Raw HTML text: first "Amount in (...)" occurrence
    #   3. Default: Crores (most common for BSE-listed companies)
    _SCALE_MAP = {
        'crores': 1.0,  'crore': 1.0,
        'lakhs': 0.01,  'lakh': 0.01,
        'thousands': 1e-4, 'thousand': 1e-4,
        'millions': 0.1,   'million': 0.1,
        'billions': 100.0, 'billion': 100.0,
        'rupees': 1e-7,    'inr': 1e-7,  # individual rupees → extremely rare
    }

    def _detect_reporting_unit() -> str:
        """Return the lower-case unit string from the filing, or 'crores'."""
        # 1. General Information table row
        lor = _txt(['level of rounding'], GEN)
        if lor:
            return lor.strip().lower()
        # 2. Raw HTML scan for "Amount in (X)"
        try:
            raw_text = html_bytes.decode('utf-8', errors='ignore')
            m = re.search(r'[Aa]mount\s+in\s*\(?\s*([\w ]+?)\s*\)?', raw_text)
            if m:
                return m.group(1).strip().lower()
        except Exception:
            pass
        return 'crores'

    _unit = _detect_reporting_unit()
    _scale: float = 1.0
    for _kw, _factor in _SCALE_MAP.items():
        if _kw in _unit:
            _scale = _factor
            break
    if _scale != 1.0:
        logger.info("IFIndAs unit='%s' scale=%.6f — will convert to Crores (%s)",
                    _unit, _scale, source_url)
    result['reporting_unit'] = _unit  # store raw unit for audit trail

    def _valf(label_kws: List[str], col: int = 0,
               section_kws: List[str] = None) -> Optional[float]:
        """Like _val() but scales the returned value to Crores."""
        v = _val(label_kws, col, section_kws)
        if v is None:
            return None
        if _scale != 1.0:
            return round(v * _scale, 4)
        return v

    nse_sym = (_txt(['nse symbol'], GEN) or '').upper()
    if nse_sym and nse_sym not in ('NOTLISTED', ''):
        result['nse_symbol'] = nse_sym

    msei_sym = (_txt(['msei symbol'], GEN) or '').upper()
    if msei_sym and msei_sym not in ('NOTLISTED', ''):
        result['msei_symbol'] = msei_sym

    isin = (_txt(['isin'], GEN) or '').upper()
    if isin:
        result['isin'] = isin

    type_of_co = _txt(['type of company'], GEN)
    if type_of_co:
        result['type_of_company'] = type_of_co          # Main Board / SME / etc.

    class_of_sec = _txt(['class of security'], GEN)
    if class_of_sec:
        result['class_of_security'] = class_of_sec      # Equity / Preference / etc.

    # Presentation currency — critical: if not INR the scale assumption changes
    pres_ccy = (_txt(['description of presentation currency'], GEN) or 'INR').upper()
    result['presentation_currency'] = pres_ccy
    if pres_ccy not in ('INR', ''):
        logger.warning("IFIndAs filing has non-INR currency '%s' — numbers stored as-is (%s)",
                       pres_ccy, source_url)

    # Cash flow statement type — determines section heading to parse
    cf_type_raw = (_txt(['type of cash flow statement'], GEN) or 'indirect').lower()
    result['cash_flow_type'] = cf_type_raw              # "cash flow indirect" / "cash flow direct"

    # Segment info
    seg_rep = _txt(['segment reporting'], GEN)
    if seg_rep:
        result['segment_reporting'] = seg_rep           # Single segment / Multiple segment
    seg_desc = _txt(['description of single segment', 'segment description'], GEN)
    if seg_desc:
        result['segment_description'] = seg_desc        # e.g. COMMERCIAL VEHICLE

    # Audit opinion type
    audit_opinion = _txt(['declaration of unmodified opinion'], GEN)
    if audit_opinion:
        result['audit_opinion'] = audit_opinion

    rt = _txt(['reporting type'], GEN)
    if rt:
        result['reporting_type'] = rt

    rq = _txt(['reporting quarter'], GEN)
    if rq:
        result['reporting_quarter'] = rq

    nature = _txt(['nature of report standalone or consolidated'], GEN)
    result['is_standalone'] = 1 if (nature and 'standalone' in nature.lower()) else 0

    aud = _txt(['whether results are audited or unaudited for the quarter'], GEN) or ''
    result['is_audited'] = 1 if ('audited' in aud.lower() and 'unaudited' not in aud.lower()) else 0

    bm_date = _parse_date_bse(_txt(['date of board meeting when results were approved'], GEN) or '')
    if bm_date:
        result['board_meeting_date'] = bm_date

    fy_end = _parse_date_bse(_txt(['date of end of financial year'], GEN) or '')
    if fy_end:
        result['fiscal_year'] = fy_end.year  # Indian FY ends March → year = that calendar year

    # ── P&L – Financial Results Ind AS ─────────────────────────────────────
    # col 0 = current quarter / 3-months or 6-months
    # col 1 = year-to-date / full year
    FIN = ['financial results']

    period_end = _parse_date_bse(_txt(['date of end of reporting period'], FIN) or '')
    if period_end:
        result['period_end'] = period_end
        q, fy = _quarter_and_fy(period_end)
        result['quarter'] = q
        result.setdefault('fiscal_year', fy)

    period_start = _parse_date_bse(_txt(['date of start of reporting period'], FIN) or '')
    if period_start:
        result['period_start'] = period_start

    # ── Period duration — drives accurate annualisation of ROE, asset turnover ──
    _p_end   = result.get('period_end')
    _p_start = period_start
    if _p_end and _p_start:
        _period_days   = (_p_end - _p_start).days + 1
        _period_months = max(1, round(_period_days / 30.44))
    else:
        _period_months = 3          # default: assume quarterly
    result['period_months']        = _period_months
    result['annualization_factor'] = round(12.0 / _period_months, 4)

    # Quarterly P&L — all monetary values scaled to Crores via _valf()
    result['revenue_operations']       = _valf(['revenue from operations'], 0, FIN)
    result['other_income']             = _valf(['other income'], 0, FIN)
    result['total_income']             = _valf(['total income'], 0, FIN)
    result['materials_cost']           = _valf(['cost of materials consumed'], 0, FIN)
    result['purchases_stock']          = _valf(['purchases of stock-in-trade'], 0, FIN)
    result['inventory_change']         = _valf(['changes in inventories of finished goods'], 0, FIN)
    result['employee_cost']            = _valf(['employee benefit expense'], 0, FIN)
    result['finance_costs']            = _valf(['finance costs'], 0, FIN)
    result['depreciation']             = _valf(['depreciation, depletion and amortisation'], 0, FIN)
    result['other_expenses']           = _valf(['total other expenses', 'total of other expenses'], 0, FIN)
    result['total_expenses']           = _valf(['total expenses'], 0, FIN)
    result['profit_before_exceptional'] = _valf(
        ['total profit before exceptional items and tax',
         'profit before exceptional items'], 0, FIN)
    result['exceptional_items']        = _valf(['exceptional items'], 0, FIN)
    result['profit_before_tax']        = _valf(['total profit before tax'], 0, FIN)
    result['current_tax']              = _valf(['current tax'], 0, FIN)
    result['deferred_tax']             = _valf(['deferred tax'], 0, FIN)
    result['total_tax']                = _valf(['total tax expenses'], 0, FIN)

    result['net_profit'] = (
        _valf(['net profit loss for the period from continuing operations'], 0, FIN)
        or _valf(['total profit (loss) for period'], 0, FIN)
        or _valf(['net profit loss for the period'], 0, FIN)
    )
    result['other_comprehensive_income'] = (
        _valf(['total other comprehensive income'], 0, ['other comprehensive income'])
        or _valf(['other comprehensive income net of taxes'], 0, FIN)
    )
    result['total_comprehensive_income'] = _valf(
        ['total comprehensive income for the period'], 0, FIN)

    # EPS — per-share rupees, NOT scaled (already in individual rupees regardless of rounding unit)
    result['eps_basic'] = (
        _val(['basic earnings (loss) per share from continuing and discontinued'], 0, FIN)
        or _val(['basic earnings (loss) per share from continuing operations'], 0, FIN)
    )
    result['eps_diluted'] = (
        _val(['diluted earnings (loss) per share from continuing and discontinued'], 0, FIN)
        or _val(['diluted earnings (loss) per share from continuing operations'], 0, FIN)
    )

    # Equity capital & face value
    result['equity_share_capital'] = _valf(['paid-up equity share capital'], 0, FIN)
    result['face_value']           = _val(['face value of equity share capital'], 0, FIN)  # ₹ per share, not scaled
    result['reserves']             = _valf(['reserves excluding revaluation reserve'], 1, FIN)  # YTD col

    # YTD / Annual P&L (col 1) — all scaled
    result['revenue_ytd']           = _valf(['revenue from operations'], 1, FIN)
    result['net_profit_ytd'] = (
        _valf(['total profit (loss) for period'], 1, FIN)
        or _valf(['net profit loss for the period from continuing operations'], 1, FIN)
    )
    result['profit_before_tax_ytd'] = _valf(['total profit before tax'], 1, FIN)
    result['eps_basic_annual'] = (   # per-share, not scaled
        _val(['basic earnings (loss) per share from continuing and discontinued'], 1, FIN)
        or _val(['basic earnings (loss) per share from continuing operations'], 1, FIN)
    )

    # YTD / annual breakdowns — additional line items (col 1)
    result['total_income_ytd']     = _valf(['total income'], 1, FIN)
    result['other_income_ytd']     = _valf(['other income'], 1, FIN)
    result['materials_cost_ytd']   = _valf(['cost of materials consumed'], 1, FIN)
    result['employee_cost_ytd']    = _valf(['employee benefit expense'], 1, FIN)
    result['finance_costs_ytd']    = _valf(['finance costs'], 1, FIN)
    result['depreciation_ytd']     = _valf(['depreciation, depletion and amortisation'], 1, FIN)
    result['total_expenses_ytd']   = _valf(['total expenses'], 1, FIN)

    # ── Balance Sheet — all monetary values scaled ─────────────────────────
    BS = ['statement of asset and liabilities', 'statement of assets and liabilities',
          'assets and liabilities']

    result['ppe']                  = _valf(['property, plant and equipment'], 0, BS)
    result['non_current_assets']   = _valf(['total non-current assets'], 0, BS)
    result['inventories']          = _valf(['inventories'], 0, BS)
    result['trade_receivables']    = _valf(['trade receivables, current'], 0, BS)
    result['cash_equivalents']     = _valf(['cash and cash equivalents'], 0, BS)
    result['current_assets']       = _valf(['total current assets'], 0, BS)
    result['total_assets']         = _valf(['total assets'], 0, BS)

    # Equity on balance sheet (fallback source for equity_share_capital)
    bs_eq_cap = _valf(['equity share capital'], 0, BS)
    if bs_eq_cap and not result.get('equity_share_capital'):
        result['equity_share_capital'] = bs_eq_cap
    result['other_equity']         = _valf(['other equity'], 0, BS)
    result['total_equity']         = _valf(['total equity'], 0, BS)

    result['borrowings_non_current'] = _valf(['borrowings, non-current'], 0, BS)
    result['non_current_liabilities'] = _valf(['total non-current liabilities'], 0, BS)
    result['borrowings_current']    = _valf(['borrowings, current'], 0, BS)
    result['current_liabilities']   = _valf(['total current liabilities'], 0, BS)
    result['total_liabilities']     = _valf(['total liabilities'], 0, BS)

    # ── Additional balance sheet line items ───────────────────────────────
    # Non-current asset breakdown
    result['goodwill_intangibles']  = (
        _valf(['goodwill and other intangible assets', 'goodwill'], 0, BS)
        or _valf(['other intangible assets'], 0, BS)
    )
    result['cwip']                  = _valf(
        ['capital work in progress', 'capital work-in-progress'], 0, BS)
    result['investments_nc']        = _valf(
        ['investments, non-current', 'non-current investments'], 0, BS)
    result['loans_nc']              = _valf(['loans, non-current'], 0, BS)
    result['deferred_tax_assets']   = _valf(
        ['deferred tax assets (net)', 'deferred tax assets'], 0, BS)
    result['other_nc_assets']       = _valf(['other non-current assets'], 0, BS)
    # Current asset breakdown
    result['investments_current']   = _valf(
        ['investments, current', 'current investments'], 0, BS)
    result['loans_current']         = _valf(['loans, current'], 0, BS)
    result['other_current_assets']  = _valf(['other current assets'], 0, BS)
    # Equity decomposition
    result['minority_interest']     = (
        _valf(['non controlling interest', 'non-controlling interest'], 0, BS)
        or _valf(['minority interest'], 0, BS)
    )
    # Current liability detail
    result['trade_payables']        = _valf(['trade payables'], 0, BS)
    result['other_current_liab']    = _valf(['other current liabilities'], 0, BS)
    result['provisions_current']    = _valf(['provisions, current'], 0, BS)
    result['provisions_nc']         = _valf(['provisions, non-current'], 0, BS)
    result['lease_liabilities']     = (
        _valf(['lease liabilities, current', 'lease liabilities'], 0, BS)
        or _valf(['lease liabilities, non-current'], 0, BS)
    )

    # ── Cash Flow — all monetary values scaled ──────────────────────────────
    # Section heading varies by reporting method:
    #   Indirect: "cash flow statement indirect"
    #   Direct:   "cash flow statement direct"
    # We use the cash_flow_type extracted from General Information to pick the
    # right heading, with a broad fallback so we still find it either way.
    _cf_type = result.get('cash_flow_type', 'indirect').lower()
    if 'direct' in _cf_type and 'indirect' not in _cf_type:
        CF = ['cash flow statement direct', 'cash flow statement']
    else:
        CF = ['cash flow statement indirect', 'cash flow statement']

    result['operating_cashflow']  = _valf(
        ['net cash flows from (used in) operating activities'], 0, CF)
    result['investing_cashflow']  = _valf(
        ['net cash flows from (used in) investing activities'], 0, CF)
    result['financing_cashflow']  = _valf(
        ['net cash flows from (used in) financing activities'], 0, CF)
    result['net_cash_change']     = _valf(
        ['net increase (decrease) in cash and cash equivalents'], 0, CF)
    result['opening_cash']        = _valf(
        ['cash and cash equivalents at beginning',
         'cash and cash equivalents, beginning of period'], 0, CF)
    result['closing_cash']        = _valf(
        ['cash and cash equivalents at end',
         'cash and cash equivalents, end of period'], 0, CF)
    result['capex']               = _valf(
        ['purchase of property, plant and equipment',
         'acquisition of property, plant',
         'purchase of tangible assets',
         'purchase of fixed assets'], 0, CF)
    # ── Derived ratios ──────────────────────────────────────────────────────
    rev       = result.get('revenue_operations') or 0
    profit    = result.get('net_profit') or 0
    pbt       = result.get('profit_before_tax') or 0
    fin_cost  = result.get('finance_costs') or 0
    dep       = result.get('depreciation') or 0
    total_eq  = result.get('total_equity') or 0

    # EBITDA ≈ PBT + finance costs + depreciation
    ebitda = pbt + fin_cost + dep

    if rev > 0:
        result['operating_margin'] = round((ebitda / rev) * 100, 2)
        result['net_margin']       = round((profit / rev) * 100, 2)

    borrow_nc = result.get('borrowings_non_current') or 0
    borrow_c  = result.get('borrowings_current') or 0
    if borrow_nc or borrow_c:
        result['total_borrowings'] = borrow_nc + borrow_c

    if total_eq > 0 and result.get('total_borrowings') is not None:
        result['debt_to_equity'] = round(result['total_borrowings'] / total_eq, 3)
    # ── Extended derived ratios ───────────────────────────────────────────
    _ann = result.get('annualization_factor', 4.0)

    # EBITDA (store as named field for downstream use)
    if ebitda != 0:
        result['ebitda'] = round(ebitda, 2)
    if rev > 0:
        result['ebitda_margin'] = round((ebitda / rev) * 100, 2)

    # Liquidity
    cur_assets_v  = result.get('current_assets') or 0
    cur_liab_v    = result.get('current_liabilities') or 0
    inventories_v = result.get('inventories') or 0
    if cur_liab_v > 0:
        result['current_ratio'] = round(cur_assets_v / cur_liab_v, 3)
        result['quick_ratio']   = round(
            (cur_assets_v - inventories_v) / cur_liab_v, 3)

    # Working capital
    if cur_assets_v and cur_liab_v:
        result['working_capital'] = round(cur_assets_v - cur_liab_v, 2)

    # Interest coverage = EBITDA / finance costs
    if fin_cost > 0 and ebitda:
        result['interest_coverage'] = round(ebitda / fin_cost, 2)

    # Asset turnover = annualised revenue / total assets
    total_assets_v = result.get('total_assets') or 0
    if total_assets_v > 0 and rev > 0:
        ann_rev = result.get('revenue_ytd') or (rev * _ann)
        result['asset_turnover'] = round(ann_rev / total_assets_v, 3)

    # Free cash flow = operating CF − capex (approximate via investing CF when capex absent)
    ocf_v   = result.get('operating_cashflow') or 0
    capex_v = result.get('capex')
    if ocf_v:
        if capex_v is not None:
            result['free_cash_flow'] = round(ocf_v - abs(capex_v), 2)
        else:
            icf_v = result.get('investing_cashflow') or 0
            result['free_cash_flow'] = round(ocf_v + icf_v, 2)

    # ROE (annualised using period_months-aware factor)
    ann_profit = result.get('net_profit_ytd') or (profit * _ann if profit else None)
    if total_eq > 0 and ann_profit:
        result['roe'] = round(ann_profit / total_eq * 100, 2)
    # ── Text summary (stored in filing_content for filing scorer) ───────────
    unit_label = result.get('reporting_unit', 'crores').title()
    lines = []
    if result.get('revenue_operations'):
        lines.append(f"Revenue from operations: {result['revenue_operations']} Cr")
    if result.get('net_profit') is not None:
        p = result['net_profit']
        lines.append(f"Net profit: {p} Cr")
        lines.append("net loss" if p < 0 else "profit growth")
    if result.get('profit_before_tax') is not None:
        lines.append(f"Profit before tax: {result['profit_before_tax']} Cr")
    if result.get('eps_basic') is not None:
        lines.append(f"Basic EPS: {result['eps_basic']}")
    if result.get('operating_margin') is not None:
        lines.append(f"Operating margin: {result['operating_margin']}%")
    if result.get('net_margin') is not None:
        lines.append(f"Net margin: {result['net_margin']}%")
    if result.get('total_assets'):
        lines.append(f"Total assets: {result['total_assets']} Cr")
    if result.get('operating_cashflow') is not None:
        ocf = result['operating_cashflow']
        lines.append(f"Operating cash flow: {ocf} Cr")
        lines.append("strong cash flow" if ocf > 0 else "negative cash flow")
    if result.get('total_borrowings') is not None:
        lines.append(f"Total borrowings: {result['total_borrowings']} Cr")
    if result.get('debt_to_equity') is not None:
        lines.append(f"Debt to equity: {result['debt_to_equity']}")
    if result.get('revenue_ytd'):
        lines.append(f"Revenue YTD: {result['revenue_ytd']} Cr")
    if result.get('net_profit_ytd') is not None:
        lines.append(f"Net profit YTD: {result['net_profit_ytd']} Cr")
    if result.get('ebitda_margin') is not None:
        lines.append(f"EBITDA margin: {result['ebitda_margin']}%")
    if result.get('current_ratio') is not None:
        lines.append(f"Current ratio: {result['current_ratio']}")
    if result.get('interest_coverage') is not None:
        lines.append(f"Interest coverage: {result['interest_coverage']}x")
    if result.get('roe') is not None:
        lines.append(f"ROE (annualised): {result['roe']}%")
    if result.get('free_cash_flow') is not None:
        fcf_v = result['free_cash_flow']
        lines.append(f"Free cash flow: {fcf_v} Cr")
        lines.append("positive free cash flow" if fcf_v > 0 else "negative free cash flow")
    if result.get('is_audited'):
        lines.append("audited results")
    if result.get('type_of_company'):
        lines.append(f"Company type: {result['type_of_company']}")
        if 'sme' in result['type_of_company'].lower():
            lines.append("sme platform stock")
    if result.get('segment_description'):
        lines.append(f"Business segment: {result['segment_description']}")
    if result.get('audit_opinion'):
        lines.append(f"Audit opinion: {result['audit_opinion']}")
        if 'qualified' in result['audit_opinion'].lower() or 'adverse' in result['audit_opinion'].lower():
            lines.append("qualified audit opinion")
    if result.get('presentation_currency') and result['presentation_currency'] not in ('INR', ''):
        lines.append(f"Reporting currency: {result['presentation_currency']}")
    result['_text_summary'] = '\n'.join(lines)

    # ── Snapshot-compatible dict (raw_5min_snapshots column names) ──────────
    snap: Dict = {}
    if result.get('revenue_operations') is not None:
        snap['revenue_crores'] = result['revenue_operations']
    if result.get('net_profit') is not None:
        snap['profit_crores'] = result['net_profit']
    if result.get('eps_basic') is not None:
        snap['eps'] = result['eps_basic']
    if result.get('operating_margin') is not None:
        snap['operating_margin'] = result['operating_margin']
    if result.get('net_margin') is not None:
        snap['net_margin'] = result['net_margin']
    if result.get('debt_to_equity') is not None:
        snap['debt_to_equity'] = result['debt_to_equity']
    result['_snapshot_data'] = snap

    # Remove None values before returning
    return {k: v for k, v in result.items() if v is not None}
