"""
Filing Value Scorer
Classifies RSS filings by type and assigns value scores based on
how meaningful each filing is for investment decisions.

Score range: 0-100
- 80-100: Very High value (insider trading, SAST/takeover, corporate actions with direct price impact)
- 60-79:  High value (financial results, order wins, dividend, shareholding changes)
- 40-59:  Medium value (board meetings, credit ratings, analyst meets, annual reports)
- 20-39:  Low value (routine compliance, debt interest payments, certificates)
- 0-19:   Noise (unclassifiable, empty descriptions)
"""

import re
from datetime import datetime, timedelta, timezone
from typing import Tuple, Dict, List, Optional

_IST = timezone(timedelta(hours=5, minutes=30))
def _now_ist(): return datetime.now(_IST).replace(tzinfo=None)

from utils.helpers import business_days_between as _business_days_between

from config import (
    FILING_RULES_CONFIG,
    SAST_VALUE_TIERS,
    ACQUISITION_SCORES,
    BOARD_MEETING_BOOSTS,
    BOARD_MEETING_KEY_AGENDA_CAP,
    BOARD_MEETING_STANDARD_CAP,
    BUYBACK_SCORES,
    ORDER_WIN_SCORES,
    PLEDGE_SCORES,
    DIVIDEND_SCORES,
    CREDIT_RATING_SCORES,
    FINANCIAL_RESULTS_SCORES,
    DIRECTOR_CHANGE_SCORES,
    RUMOUR_SCORES,
    FALLBACK_SCORES,
    TIME_DECAY_TIERS,
    TIME_DECAY_FLOOR,
    TIME_DECAY_UNKNOWN,
    RATING_FORMULA,
)


# Filing classification rules — loaded from config for easy tuning
FILING_RULES = FILING_RULES_CONFIG


def _classify_sast(combined: str, link_lower: str, content_lower: str) -> Tuple[str, int]:
    """
    Sub-classify SAST/Takeover filings by direction and value.
    
    SAST filings can be positive (acquisition/open offer) or negative
    (disposal/selling). When filing_content is available (from downloaded
    PDF/XML), we can detect direction and transaction value.
    """
    # Use downloaded content for precise detection if available
    full_text = combined + " " + content_lower
    
    # --- Extract transaction value (in crores) ---
    sast_value_cr = _extract_amount_crores(full_text)
    
    # --- Content-based detection (from downloaded PDFs) ---
    if content_lower:
        # Negative: shares sold / stake decreased (negative numbers in SAST PDFs)
        sell_patterns = [
            "shares sold", "shares carrying voting rights acquired/sold",
            "decrease in shareholding", "disposal of",
            "sold (acquirer", "shares sold (acquirer",
        ]
        buy_patterns = [
            "shares acquired", "shares carrying voting rights acquired",
            "increase in shareholding", "acquisition of shares",
            "shares purchased", "shares bought",
        ]
        
        sell_score = sum(1 for kw in sell_patterns if kw in content_lower)
        buy_score = sum(1 for kw in buy_patterns if kw in content_lower)
        
        # Check for negative numbers like (145,400) which indicate sales
        negative_numbers = re.findall(r'\([\d,]+\)\s*\([\d.]+%\)', content_lower)
        if negative_numbers:
            sell_score += 2
        
        if sell_score > buy_score:
            return "SAST - Disposal", 15
        elif buy_score > sell_score:
            base = _sast_value_score(sast_value_cr, is_buy=True)
            return "SAST - Acquisition", base
    
    # --- Description-based detection (from RSS feed) ---
    positive_kw = ["open offer", "mandatory offer", "acquisition of",
                   "purchased", "increase in shareholding", "buy"]
    for kw in positive_kw:
        if kw in combined:
            base = _sast_value_score(sast_value_cr, is_buy=True)
            return "SAST - Acquisition", base

    negative_kw = ["disposal", "dilution", "offload", "reduce",
                   "decrease in shareholding", "sold", "divestment"]
    for kw in negative_kw:
        if kw in combined:
            return "SAST - Disposal", 15

    # Ambiguous — just acquirer name, no buy/sell signal
    return "SAST/Takeover", 45


def _extract_amount_crores(text: str) -> float:
    """
    Extract monetary amount from text and normalise to crores.
    Handles: ₹500 crore, Rs. 1,200 Cr, INR 50 lakh, 2500000000 (raw rupees in XBRL)
    Returns amount in crores, or 0 if not found.
    """
    patterns = [
        # "Rs 500 crore" / "₹1,200 Cr" / "INR 50 crore"
        r'(?:rs\.?|₹|inr)\s*([\d,.]+)\s*(crore|cr)',
        # "Rs 50 lakh"
        r'(?:rs\.?|₹|inr)\s*([\d,.]+)\s*(lakh|lac)',
        # "worth Rs 500" (assume crores if > 100)
        r'(?:worth|value|amount|consideration).*?(?:rs\.?|₹|inr)\s*([\d,.]+)',
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            try:
                value = float(match.group(1).replace(',', ''))
                groups = match.groups()
                if len(groups) >= 2:
                    unit = groups[1].lower()
                    if unit in ('lakh', 'lac'):
                        return value / 100  # lakh → crores
                    return value  # already in crores
                # No unit — if large number, likely rupees
                if value > 10_00_00_000:  # > 10 Cr in rupees
                    return value / 1_00_00_000
                return value
            except ValueError:
                pass
    return 0


def _sast_value_score(value_cr: float, is_buy: bool) -> int:
    """Score SAST transaction by value in crores."""
    if not is_buy:
        return SAST_VALUE_TIERS["disposal"]
    if value_cr >= 1000:
        return SAST_VALUE_TIERS["above_1000cr"]
    elif value_cr >= 100:
        return SAST_VALUE_TIERS["100_to_1000cr"]
    elif value_cr >= 10:
        return SAST_VALUE_TIERS["10_to_100cr"]
    return SAST_VALUE_TIERS["default"]


def _analyze_credit_rating(content_lower: str, base_score: int) -> Tuple[str, int]:
    """Detect upgrade/downgrade/reaffirmation and outlook from credit rating content."""
    if 'upgrade' in content_lower or 'upgraded' in content_lower:
        return "Credit Rating - Upgrade", CREDIT_RATING_SCORES["upgrade"]
    if 'downgrade' in content_lower or 'downgraded' in content_lower:
        return "Credit Rating - Downgrade", CREDIT_RATING_SCORES["downgrade"]
    if 'default' in content_lower and 'rating' in content_lower:
        return "Credit Rating - Default", CREDIT_RATING_SCORES["default"]

    has_reaffirm = 'reaffirm' in content_lower
    if has_reaffirm:
        if 'negative' in content_lower and 'outlook' in content_lower:
            return "Credit Rating - Negative Outlook", CREDIT_RATING_SCORES["negative_outlook"]
        if 'positive' in content_lower and 'outlook' in content_lower:
            return "Credit Rating - Positive Outlook", CREDIT_RATING_SCORES["positive_outlook"]
        if 'watch' in content_lower or 'under review' in content_lower:
            return "Credit Rating - Under Watch", CREDIT_RATING_SCORES["under_watch"]
        return "Credit Rating - Reaffirmed", CREDIT_RATING_SCORES["reaffirmed"]

    if 'withdrawn' in content_lower and 'rating' in content_lower:
        return "Credit Rating - Withdrawn", CREDIT_RATING_SCORES["withdrawn"]
    return "Credit Rating", base_score


def _analyze_board_meeting(content_lower: str, base_score: int) -> Tuple[str, int]:
    """Detect high-impact agenda items in board meeting content."""
    best_boost = 0
    for kw, boost in BOARD_MEETING_BOOSTS.items():
        if kw in content_lower:
            best_boost = max(best_boost, boost)

    if best_boost >= 10:
        return "Board Meeting - Key Agenda", min(base_score + best_boost, BOARD_MEETING_KEY_AGENDA_CAP)
    if best_boost > 0:
        return "Board Meeting", min(base_score + best_boost, BOARD_MEETING_STANDARD_CAP)
    return "Board Meeting", base_score


def _analyze_buyback(content_lower: str, base_score: int) -> Tuple[str, int]:
    """Check if buyback is actively executing and factor in buyback size."""
    # Detect active buying
    active = False
    match = re.search(r'total\s*\(a\)\s*(\d[\d,]*)', content_lower)
    if match:
        bought_today = int(match.group(1).replace(',', ''))
        if bought_today > 0:
            active = True

    # Extract buyback size
    buyback_cr = _extract_amount_crores(content_lower)

    if active:
        if buyback_cr >= 1000:
            return "Buyback - Active Large", BUYBACK_SCORES["active_large"]
        elif buyback_cr >= 100:
            return "Buyback - Active", BUYBACK_SCORES["active_mid"]
        return "Buyback - Active", BUYBACK_SCORES["active_default"]
    else:
        if buyback_cr >= 1000:
            return "Buyback - Large", BUYBACK_SCORES["passive_large"]
        elif buyback_cr >= 100:
            return "Buyback - Mid", BUYBACK_SCORES["passive_mid"]
        return "Buyback", base_score


def _analyze_order_win(content_lower: str, base_score: int) -> Tuple[str, int]:
    """Extract order value and adjust score based on size."""
    value_cr = _extract_amount_crores(content_lower)

    if value_cr >= 1000:
        return "Order Win - Very Large", ORDER_WIN_SCORES["above_1000cr"]
    elif value_cr >= 100:
        return "Order Win - Large", ORDER_WIN_SCORES["100_to_1000cr"]
    elif value_cr >= 10:
        return "Order Win", ORDER_WIN_SCORES["10_to_100cr"]
    elif value_cr >= 1:
        return "Order Win - Small", ORDER_WIN_SCORES["1_to_10cr"]
    elif value_cr > 0:
        return "Order Win - Minor", ORDER_WIN_SCORES["below_1cr"]
    return "Order Win", base_score


def _analyze_promoter_pledge(content_lower: str, base_score: int) -> Tuple[str, int]:
    """Detect pledge creation vs release vs NDU, with percentage-based severity."""
    if 'release' in content_lower and ('encumbrance' in content_lower or 'pledge' in content_lower):
        # Pledge release — positive. Larger release = more positive.
        pct_match = re.search(r'(\d+\.?\d*)\s*%', content_lower)
        if pct_match:
            pct = float(pct_match.group(1))
            if pct >= 20:
                return "Promoter Pledge - Major Release", PLEDGE_SCORES["release_major"]
            elif pct >= 5:
                return "Promoter Pledge - Release", PLEDGE_SCORES["release_standard"]
        return "Promoter Pledge - Release", PLEDGE_SCORES["release_default"]

    if 'non-disposal undertaking' in content_lower or 'non disposal undertaking' in content_lower:
        return "Promoter Pledge - NDU", PLEDGE_SCORES["ndu"]

    if 'creation' in content_lower or 'encumbered' in content_lower:
        pct_match = re.search(r'(\d+\.?\d*)\s*%', content_lower)
        if pct_match:
            pct = float(pct_match.group(1))
            if pct > 50:
                return "Promoter Pledge - Very High", PLEDGE_SCORES["creation_very_high"]
            elif pct > 20:
                return "Promoter Pledge - High", PLEDGE_SCORES["creation_high"]
            elif pct > 5:
                return "Promoter Pledge - Moderate", PLEDGE_SCORES["creation_moderate"]
        return "Promoter Pledge - Created", PLEDGE_SCORES["creation_default"]

    return "Promoter Pledge", base_score


def _analyze_financial_results(content_lower: str, base_score: int) -> Tuple[str, int]:
    """Detect profit/loss and growth/decline signals in financial results."""
    positive = ['profit after tax', 'profit for the period', 'growth', 'increase in revenue',
                'record revenue', 'strong performance', 'profit before tax']
    negative = ['loss after tax', 'loss for the period', 'decline', 'decrease in revenue',
                'net loss', 'writeoff', 'write-off', 'impairment', 'loss before tax']

    pos_score = sum(1 for kw in positive if kw in content_lower)
    neg_score = sum(1 for kw in negative if kw in content_lower)

    if neg_score > pos_score:
        return "Financial Results - Loss/Decline", FINANCIAL_RESULTS_SCORES["loss_decline"]
    if pos_score > neg_score:
        return "Financial Results - Profit/Growth", FINANCIAL_RESULTS_SCORES["profit_growth"]
    return "Financial Results", base_score


def _analyze_dividend(content_lower: str, base_score: int, face_value: float = None) -> Tuple[str, int]:
    """Detect dividend type and amount — higher dividends relative to face value get better scores."""
    # Extract dividend per share amount
    div_per_share = 0
    div_patterns = [
        r'(?:dividend|per share|per equity share).*?(?:rs\.?|₹)\s*([\d,.]+)',
        r'(?:rs\.?|₹)\s*([\d,.]+)\s*(?:per share|per equity)',
        r'(\d+\.?\d*)\s*%.*?(?:face value|fv).*?(?:rs\.?|₹)\s*([\d,.]+)',
    ]
    for pattern in div_patterns:
        match = re.search(pattern, content_lower)
        if match:
            try:
                # Last group is the amount
                div_per_share = float(match.group(match.lastindex).replace(',', ''))
                break
            except (ValueError, IndexError):
                pass

    # Determine dividend type
    div_type = "Dividend"
    if 'special dividend' in content_lower:
        div_type = "Dividend - Special"
        base_score = DIVIDEND_SCORES["special_base"]
    elif 'interim dividend' in content_lower:
        div_type = "Dividend - Interim"
        base_score = DIVIDEND_SCORES["interim_base"]
    elif 'final dividend' in content_lower:
        div_type = "Dividend - Final"
        base_score = DIVIDEND_SCORES["final_base"]

    cap = DIVIDEND_SCORES["cap"]

    # Prefer % of face value tiers when face value is known — more comparable across stocks
    if div_per_share > 0 and face_value and face_value > 0:
        div_pct = (div_per_share / face_value) * 100
        label = f"{div_type} (₹{div_per_share:.0f}/sh, {div_pct:.0f}% of ₹{face_value:.0f} FV)"
        if div_pct >= 500:
            return label, min(base_score + DIVIDEND_SCORES["pct_above_500"], cap)
        elif div_pct >= 200:
            return label, min(base_score + DIVIDEND_SCORES["pct_200_to_500"], cap)
        elif div_pct >= 50:
            return label, min(base_score + DIVIDEND_SCORES["pct_50_to_200"], cap)
        else:
            return label, min(base_score + DIVIDEND_SCORES["pct_below_50"], cap)

    # Fall back to flat ₹/share tiers when face value is unavailable
    if div_per_share >= 50:
        return f"{div_type} (₹{div_per_share:.0f}/sh)", min(base_score + DIVIDEND_SCORES["per_share_above_50"], cap)
    elif div_per_share >= 20:
        return f"{div_type} (₹{div_per_share:.0f}/sh)", min(base_score + DIVIDEND_SCORES["per_share_20_to_50"], cap)
    elif div_per_share >= 5:
        return f"{div_type} (₹{div_per_share:.0f}/sh)", min(base_score + DIVIDEND_SCORES["per_share_5_to_20"], cap)
    elif div_per_share > 0:
        return f"{div_type} (₹{div_per_share:.1f}/sh)", base_score

    return div_type, base_score


def _analyze_director_change(content_lower: str, base_score: int) -> Tuple[str, int]:
    """Detect resignation vs appointment of directors."""
    if re.search(r'\bopen\s+offer\b', content_lower):
        return "Director Change - Open Offer", DIRECTOR_CHANGE_SCORES["open_offer"]
    if 'resignation' in content_lower or 'resigned' in content_lower:
        _key_roles = ('independent director', 'chairman', 'ceo', 'chief executive',
                      'managing director', 'md ', 'cfo', 'chief financial')
        if any(role in content_lower for role in _key_roles):
            return "Director Change - Key Resignation", DIRECTOR_CHANGE_SCORES["key_resignation"]
        return "Director Change - Resignation", DIRECTOR_CHANGE_SCORES["resignation"]
    if 'appointment' in content_lower or 'appointed' in content_lower:
        return "Director Change - Appointment", DIRECTOR_CHANGE_SCORES["appointment"]
    return "Director Change", base_score


def _analyze_rumour(content_lower: str, base_score: int) -> Tuple[str, int]:
    """Detect rumour confirmation vs denial."""
    deny_kw = ['deny', 'denied', 'no truth', 'baseless', 'untrue', 'incorrect',
               'not correct', 'no merit', 'factually incorrect']
    confirm_kw = ['confirm', 'affirm', 'true', 'accurate']

    if any(kw in content_lower for kw in deny_kw):
        return "Rumour - Denied", RUMOUR_SCORES["denied"]
    if any(kw in content_lower for kw in confirm_kw):
        return "Rumour - Confirmed", RUMOUR_SCORES["confirmed"]
    return "Rumour Verification", base_score


def _analyze_voting_result(content_lower: str, base_score: int) -> Tuple[str, int]:
    """Detect failed resolutions in voting result filings."""
    search_str = 'resolution is pass or not'
    idx = 0
    while True:
        pos = content_lower.find(search_str, idx)
        if pos == -1:
            break
        snippet = content_lower[pos + len(search_str):pos + len(search_str) + 40]
        if re.search(r'\bno\b', snippet):
            return "Voting Results - Resolution Failed", 65
        idx = pos + 1
    return "Voting Results", base_score


def _analyze_insider_trading(content_lower: str, base_score: int) -> Tuple[str, int]:
    """Refine Insider Trading category from XBRL content when available."""
    if 'transactiontype' in content_lower:
        # XBRL present — check value of SecuritiesAcquiredOrDisposedTransactionType
        if '>buy<' in content_lower or 'transactiontype>buy' in content_lower:
            return "Insider Trading - Buy", 95
        if '>sell<' in content_lower or 'transactiontype>sell' in content_lower:
            return "Insider Trading - Sell", 15
    return "Insider Trading", base_score


def _analyze_acquisition(content_lower: str, base_score: int) -> Tuple[str, int]:
    """Refine Acquisition / M&A category and score from downloaded filing content.

    Priority: amount-based tiers first, then sub-type fallback.
    An international/overseas expansion applies a +5 bonus (capped at 90).
    """
    amount_cr = _extract_amount_crores(content_lower)

    is_jv    = any(kw in content_lower for kw in ("joint venture", "jv agreement"))
    is_stake = any(kw in content_lower for kw in ("acquisition of stake", "acquire equity",
                                                   "strategic investment", "strategic stake"))
    is_intl  = any(kw in content_lower for kw in ("international", "overseas", "foreign",
                                                   "global", "abroad"))

    # Score by deal size first
    if amount_cr >= 500:
        cat, score = "Acquisition / M&A - Large", ACQUISITION_SCORES["large"]
    elif amount_cr >= 100:
        cat, score = "Acquisition / M&A - Mid", ACQUISITION_SCORES["mid"]
    elif amount_cr >= 10:
        cat, score = "Acquisition / M&A - Small", ACQUISITION_SCORES["small"]
    elif is_stake:
        cat, score = "Acquisition / M&A - Stake", ACQUISITION_SCORES["stake"]
    elif is_jv:
        cat, score = "Acquisition / M&A - JV", ACQUISITION_SCORES["jv"]
    else:
        cat, score = "Acquisition / M&A - New Co", ACQUISITION_SCORES["new_co"]

    if is_intl:
        score = min(score + ACQUISITION_SCORES["intl_bonus"], 90)

    return cat, score


def _adjust_by_content(category: str, score: int, content_lower: str, face_value: float = None) -> Tuple[str, int]:
    """
    Adjust category and/or score based on actual filing content.
    Dispatches to category-specific analyzers for deep content analysis.
    """
    if not content_lower:
        return category, score

    analyzers = {
        "Credit Rating": _analyze_credit_rating,
        "Board Meeting": _analyze_board_meeting,
        "Buyback": _analyze_buyback,
        "Order Win": _analyze_order_win,
        "Promoter Pledge": _analyze_promoter_pledge,
        "Financial Results": _analyze_financial_results,
        "Dividend": lambda c, s: _analyze_dividend(c, s, face_value),
        "Director Change": _analyze_director_change,
        "Rumour Verification": _analyze_rumour,
        "Insider Trading": _analyze_insider_trading,
        "Voting Results": _analyze_voting_result,
        "Acquisition / M&A": _analyze_acquisition,
    }
    analyzer = analyzers.get(category)
    if analyzer:
        return analyzer(content_lower, score)
    return category, score


def classify_filing(title: str, description: str, link: str, content: str = '', face_value: float = None) -> Tuple[str, int]:
    """
    Classify a filing and return (category, score).
    
    Uses description text primarily, with link URL as secondary signal.
    When content (from downloaded file) is available, uses it for deeper
    analysis — adjusting scores based on sentiment, amounts, and signals
    found inside the actual filing documents.
    """
    desc_lower = (description or "").lower()
    link_lower = (link or "").lower()
    title_lower = (title or "").lower()
    content_lower = (content or "").lower()
    
    # Combine text for matching
    combined = f"{desc_lower} {title_lower}"
    
    # SAST/Takeover — handle separately with sub-classification.
    # Also catch "acquisition of equity shares" style disclosures which are promoter
    # own-share purchases (SAST), NOT acquisitions of another company.
    # Guard: "acquisition of shares in" (with trailing " in ") IS an M&A phrase —
    # it means acquiring shares IN another company, so exclude it from SAST routing.
    _is_sast = "acquirer" in combined or "sast" in link_lower
    if not _is_sast:
        if "acquisition of equity" in combined:
            _is_sast = True
        elif "acquisition of shares" in combined and "acquisition of shares in" not in combined:
            _is_sast = True
        # "Acquisition of 50,000 equity shares" — number between "of" and "shares"
        elif re.search(r'acquisition of [\d,. ]+(?:equity\s+)?shares\b', combined):
            _is_sast = True
    if _is_sast:
        return _classify_sast(combined, link_lower, content_lower)
    
    # Initial category matching uses title+description+link ONLY.
    # Content is intentionally excluded here to prevent incidental keyword
    # hits inside downloaded PDFs/XMLs from overriding the correct category
    # (e.g. an InsiderTrade XML containing "financial result" text should not
    # be classified as Financial Results).  Content is used only inside the
    # _adjust_by_content sub-analysers once the category is confirmed.
    for category, score, desc_keywords, link_keywords in FILING_RULES:
        # Check description/title keywords
        for kw in desc_keywords:
            if kw in combined:
                # Director Change: sub-classify using title+description (combined) since
                # content (downloaded file) is absent for most feed entries processed here.
                # Without this, resignation/appointment detection never fires on live feeds.
                if category == "Director Change":
                    return _analyze_director_change(combined + " " + content_lower, score)
                return _adjust_by_content(category, score, content_lower, face_value)
        # Check link keywords
        for kw in link_keywords:
            if kw in link_lower:
                if category == "Director Change":
                    return _analyze_director_change(combined + " " + content_lower, score)
                return _adjust_by_content(category, score, content_lower, face_value)
    
    # Unclassified — check if there's any meaningful content
    if desc_lower.strip() and len(desc_lower.strip()) > 10:
        return "Other Corporate", FALLBACK_SCORES["other_corporate"]
    
    return "Unclassified", FALLBACK_SCORES["unclassified"]


def _base_category(cat: str) -> str:
    """Normalise to base category for dedup.

    BSE and NSE often classify the same event at different detail levels:
      'Dividend - Final (₹24/sh)' and 'Dividend' are the same event.
    Split on ' - ' and return just the first part so both map to 'Dividend'.
    """
    return cat.split(' - ', 1)[0].strip() if ' - ' in cat else cat


def _time_decay(filing_date_str, now: datetime = None) -> float:
    """
    Calculate a decay multiplier (0.0 to 1.0) based on filing age.
    Tiers are defined in config.TIME_DECAY_TIERS.
    Accepts a datetime object or a date string.
    """
    if not filing_date_str:
        return TIME_DECAY_UNKNOWN
    now = now or _now_ist()
    try:
        if isinstance(filing_date_str, datetime):
            filing_dt = filing_date_str.replace(tzinfo=None) if filing_date_str.tzinfo else filing_date_str
        else:
            # Handle various date formats
            for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
                try:
                    filing_dt = datetime.strptime(str(filing_date_str)[:26], fmt)
                    break
                except ValueError:
                    continue
            else:
                return TIME_DECAY_UNKNOWN
        
        age_days = _business_days_between(filing_dt, now)
        if age_days < 0:
            return 1.0
        for max_days, multiplier in TIME_DECAY_TIERS:
            if age_days <= max_days:
                return multiplier
        return TIME_DECAY_FLOOR
    except Exception:
        return TIME_DECAY_UNKNOWN


def _calculate_financial_health_bonus(
        financial_data: Optional[Dict],
        financial_history: Optional[List[Dict]]) -> float:
    """
    Compute a financial health adjustment for the Top Stocks rating,
    sourced from the financial_results table.

    Scoring uses both absolute AND relative metrics so small-caps with
    excellent margins / ROE are rewarded alongside large-caps:

      Profitability (absolute) : −10 to +8
      Revenue scale (absolute) : 0 to +4
      Net margin %  (relative) : −2 to +3   ← NEW: rewards efficient small-caps
      ROE %         (relative) : 0 to +4    ← NEW: return on equity
      Operating margin %       : 0 to +3
      Debt-to-equity           : −3 to +2
      QoQ profit growth %      : 0 to +3
      Governance penalties     : −10 max
    """
    if not financial_data:
        return 0.0

    def _f(key): return float(financial_data.get(key) or 0)

    profit_cr  = _f('net_profit')
    revenue_cr = _f('revenue_operations')
    op_margin  = _f('operating_margin')
    net_margin = _f('net_margin')
    d2e        = _f('debt_to_equity')
    total_eq   = _f('total_equity')
    # Annualised profit: use stored ROE/YTD first, then period-aware factor
    ann_factor = float(financial_data.get('annualization_factor') or 4.0)
    profit_ytd = _f('net_profit_ytd') or (profit_cr * ann_factor)

    bonus = 0.0

    # ── Absolute profitability (size signal) ─────────────────────────────────
    if profit_cr < 0:
        bonus -= 10
    elif profit_cr >= 1000:
        bonus += 8
    elif profit_cr >= 100:
        bonus += 6
    elif profit_cr >= 10:
        bonus += 3
    # < 10 Cr positive: +0

    # ── Revenue scale (size signal) ──────────────────────────────────────────
    if revenue_cr >= 10000:
        bonus += 4
    elif revenue_cr >= 1000:
        bonus += 3
    elif revenue_cr >= 100:
        bonus += 1

    # ── Net margin % (relative — rewards efficient small-caps) ───────────────
    if net_margin >= 20:
        bonus += 3
    elif net_margin >= 10:
        bonus += 2
    elif net_margin >= 5:
        bonus += 1
    elif net_margin < 0:
        bonus -= 2   # additional nudge on top of the absolute loss penalty

    # ── ROE % (stored annualised value — uses actual period_months factor) ─────────
    # Use the pre-computed roe field when available; compute as fallback.
    roe = float(financial_data.get('roe') or 0)
    if not roe and total_eq > 0:
        roe = profit_ytd / total_eq * 100
    if roe >= 25:
        bonus += 4
    elif roe >= 15:
        bonus += 3
    elif roe >= 10:
        bonus += 2
    elif roe >= 5:
        bonus += 1
    elif roe < 0:
        bonus -= 2

    # ── Operating margin % ───────────────────────────────────────────────────
    if op_margin >= 25:
        bonus += 3
    elif op_margin >= 20:
        bonus += 2
    elif op_margin >= 15:
        bonus += 1

    # ── Debt-to-equity ───────────────────────────────────────────────────────
    if d2e and d2e < 0.5:
        bonus += 2
    elif d2e and d2e > 2.0:
        bonus -= 3
    # ── Liquidity (current ratio) ──────────────────────────────────────────
    current_ratio = float(financial_data.get('current_ratio') or 0)
    if current_ratio >= 2.0:
        bonus += 2
    elif current_ratio >= 1.5:
        bonus += 1
    elif 0 < current_ratio < 1.0:
        bonus -= 3   # significant liquidity risk

    # ── Interest coverage (EBITDA / finance costs) ──────────────────────────
    interest_cov = float(financial_data.get('interest_coverage') or 0)
    if interest_cov >= 5:
        bonus += 2
    elif interest_cov >= 2:
        bonus += 1
    elif 0 < interest_cov < 1:
        bonus -= 4   # cannot service debt from operations

    # ── EBITDA margin % ──────────────────────────────────────────────────
    ebitda_margin = float(financial_data.get('ebitda_margin') or 0)
    if ebitda_margin >= 25:
        bonus += 2
    elif ebitda_margin >= 15:
        bonus += 1

    # ── Free cash flow quality ─────────────────────────────────────────────
    fcf = float(financial_data.get('free_cash_flow') or 0)
    if fcf > 0:
        bonus += 2   # cash generative — quality signal
    elif fcf < 0 and profit_cr > 0:
        bonus -= 1   # profitable but cash-consuming (working capital strain?)
    # ── QoQ profit growth % ──────────────────────────────────────────────────
    if financial_history and len(financial_history) >= 2:
        cur_p  = float(financial_history[0].get('net_profit') or 0)
        prev_p = float(financial_history[1].get('net_profit') or 0)
        if cur_p and prev_p and prev_p != 0:
            growth = (cur_p - prev_p) / abs(prev_p) * 100
            if growth >= 20:
                bonus += 3
            elif growth >= 10:
                bonus += 2
            elif growth >= 5:
                bonus += 1

    max_bonus   = RATING_FORMULA.get("financial_health_bonus_max", 20)
    max_penalty = RATING_FORMULA.get("financial_health_penalty_max", -10)

    # ── Governance penalties ──────────────────────────────────────────────────
    audit_op = (financial_data.get('audit_opinion') or '').lower()
    if audit_op and ('qualified' in audit_op or 'adverse' in audit_op
                     or 'disclaimer' in audit_op):
        bonus -= 8

    co_type = (financial_data.get('type_of_company') or '').lower()
    if 'sme' in co_type:
        bonus -= 2

    return max(max_penalty, min(max_bonus, bonus))


def calculate_stock_rating(entries: list, face_value: float = None,
                           financial_data: Optional[Dict] = None,
                           financial_history: Optional[List[Dict]] = None,
                           eod_volume_data: Optional[List[Dict]] = None) -> dict:
    """
    Calculate an overall stock rating based on all its filings.
    
    Each filing's score is multiplied by a time decay factor so old
    filings (like a 2023 buyback viewed in 2026) get nearly zeroed out.

    Optional ``financial_data`` (latest quarterly result) and
    ``financial_history`` (last N quarters) from the financial_results
    table add a financial health bonus/penalty of up to ±15 pts so that
    the Top Stocks tab reflects actual business fundamentals.

    Optional ``eod_volume_data`` (list of dicts with 'volume' key, newest
    first) adds a volume trend bonus of up to +5 pts when the 5-day average
    trading volume is significantly above the prior 20-day baseline.
    
    Returns dict with rating_score, breakdown components, etc.
    """
    if not entries:
        return {
            'rating_score': 0,
            'rating_label': 'No Data',
            'filing_count': 0,
            'high_value_count': 0,
            'category_breakdown': {},
            'top_category': 'None',
            'activity_level': 'None',
            'weighted_avg': 0,
            'diversity_bonus': 0,
            'volume_bonus': 0,
            'financial_health_bonus': 0,
            'eod_vol_trend_bonus': 0,
            'top_scores': [],
        }
    
    now = _now_ist()
    categories = {}
    high_value_count = 0
    hv_threshold = RATING_FORMULA["high_value_threshold"]

    # De-duplicate: BSE and NSE both file the same corporate event, so the
    # same Dividend / Financial Result often appears 2-4 times.
    #
    # Two bugs prevented by this approach:
    #   1. DUPLICATE POINTS — high_value_count was incremented for every raw
    #      entry, so BSE + NSE copies both counted, inflating the metric.
    #   2. STALE RE-SURFACING — keeping the highest effective_score per category
    #      meant a Day-2 duplicate (fresh decay) would beat the Day-1 original,
    #      making old news appear relevant for an extra day.
    #
    # Fix: track max RAW score and OLDEST (minimum) decay separately.
    # Effective score = best_raw × oldest_decay — this way a late-arriving
    # duplicate never resets the freshness clock.
    cat_raw: dict = {}    # base_category → max raw filing score
    cat_decay: dict = {}  # base_category → min (oldest) decay weight

    for entry in entries:
        cat, raw_score = classify_filing(
            entry.get('title', ''),
            entry.get('description', ''),
            entry.get('link', ''),
            entry.get('filing_content', ''),
            face_value,
        )
        decay = _time_decay(entry.get('pub_date') or entry.get('fetch_timestamp', ''), now)
        base = _base_category(cat)

        categories[cat] = categories.get(cat, 0) + 1  # kept for display breakdown

        # Best raw score for this category (highest confidence classification wins)
        if base not in cat_raw or raw_score > cat_raw[base]:
            cat_raw[base] = raw_score
        # Oldest decay for this category — prevents stale duplicates resetting freshness
        if base not in cat_decay or decay < cat_decay[base]:
            cat_decay[base] = decay

    # Build deduped effective scores: best raw × oldest decay per category
    best_per_cat: dict = {b: round(cat_raw[b] * cat_decay[b], 1) for b in cat_raw}

    # high_value_count: count only distinct deduped categories (no BSE+NSE inflation)
    high_value_count = sum(1 for s in best_per_cat.values() if s >= hv_threshold)

    # Use de-duped scores for rating calculation
    scored_entries = sorted(best_per_cat.values(), reverse=True)

    # Rating formula:
    # 1. Weighted average of top de-duped scores (one per category)
    top_n = min(RATING_FORMULA["top_n"], len(scored_entries))
    weights = RATING_FORMULA["weights"][:top_n]
    weighted_sum = sum(s * w for s, w in zip(scored_entries[:top_n], weights))
    weighted_avg = weighted_sum / sum(weights[:top_n]) if weights else 0

    # 2. Diversity bonus: distinct high-value categories (from deduped set, no re-classify loop)
    high_cats = {b for b, s in best_per_cat.items() if s >= hv_threshold}
    diversity_bonus = min(
        len(high_cats) * RATING_FORMULA["diversity_bonus_per_category"],
        RATING_FORMULA["diversity_bonus_max"],
    )

    # 3. Volume bonus: distinct categories whose OLDEST occurrence is still fresh.
    #    Using the oldest decay per category ensures a late-arriving duplicate
    #    doesn't make a stale event qualify as "recent activity".
    recent_threshold = RATING_FORMULA["recent_decay_threshold"]
    recent_cats = {b for b, d in cat_decay.items() if d >= recent_threshold}
    recent_count = len(recent_cats)
    volume_bonus = min(
        recent_count * RATING_FORMULA["volume_bonus_per_filing"],
        RATING_FORMULA["volume_bonus_max"],
    )
    
    # Financial health bonus — use latest quarterly result if supplied
    financial_health_bonus = _calculate_financial_health_bonus(
        financial_data, financial_history
    )

    # EOD trading volume trend bonus — sustained accumulation signal
    # Compares 5-day avg volume vs prior 20-day baseline (newest first)
    eod_vol_trend_bonus = 0.0
    if eod_volume_data and len(eod_volume_data) >= 8:
        _vols = [r.get("volume") or 0 for r in eod_volume_data if r.get("volume")]
        _vols5   = [v for v in _vols[:5]   if v]
        _prior   = [v for v in _vols[5:25] if v]
        if len(_vols5) >= 3 and len(_prior) >= 5:
            _avg5  = sum(_vols5)  / len(_vols5)
            _avgp  = sum(_prior)  / len(_prior)
            if _avgp > 0:
                _tr = _avg5 / _avgp
                _bonus_max     = RATING_FORMULA["eod_vol_trend_bonus_max"]
                _penalty_max   = RATING_FORMULA["eod_vol_trend_penalty_max"]
                if _tr >= 2.0:
                    eod_vol_trend_bonus = _bonus_max           # strong sustained accumulation
                elif _tr >= 1.5:
                    eod_vol_trend_bonus = _bonus_max * 0.6     # moderate trend
                elif _tr >= 1.2:
                    eod_vol_trend_bonus = _bonus_max * 0.3     # mild trend
                elif _tr <= 0.5:
                    eod_vol_trend_bonus = _penalty_max         # drying-up / distribution

    # Final rating (capped at 100)
    rating_score = min(round(
        weighted_avg + diversity_bonus + volume_bonus + financial_health_bonus + eod_vol_trend_bonus,
        1), 100)
    
    # Rating label
    if rating_score >= 80:
        rating_label = "Very High"
    elif rating_score >= 60:
        rating_label = "High"
    elif rating_score >= 40:
        rating_label = "Medium"
    elif rating_score >= 20:
        rating_label = "Low"
    else:
        rating_label = "Very Low"
    
    # Activity level (based on distinct recent categories)
    if recent_count >= 8:
        activity_level = "Very Active"
    elif recent_count >= 5:
        activity_level = "Active"
    elif recent_count >= 3:
        activity_level = "Moderate"
    else:
        activity_level = "Low"
    
    # Top category
    top_category = max(categories, key=categories.get) if categories else "None"
    
    return {
        'rating_score': rating_score,
        'rating_label': rating_label,
        'filing_count': len(entries),
        'high_value_count': high_value_count,
        'category_breakdown': categories,
        'top_category': top_category,
        'activity_level': activity_level,
        'weighted_avg': round(weighted_avg, 1),
        'diversity_bonus': round(diversity_bonus, 1),
        'volume_bonus': round(volume_bonus, 1),
        'financial_health_bonus': round(financial_health_bonus, 1),
        'eod_vol_trend_bonus': round(eod_vol_trend_bonus, 1),
        'top_scores': scored_entries[:top_n],
    }
