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
from datetime import datetime, timedelta
from typing import Tuple


# Filing classification rules: (category, score, keywords_in_description, keywords_in_link)
FILING_RULES = [
    # Very High Value (80-100) — Direct investment impact
    ("Insider Trading - Buy", 95, ["insider buy"], []),
    ("Buyback", 85, ["buy-back", "buyback", "purpose:buy back"], []),
    ("Stock Split/Bonus", 85, ["face value split", "sub-division", "purpose:bonus"], []),
    ("IPO Filing", 80, ["filled adv for its ipo", "filled prosp for its ipo", "ipo"], []),

    # High Value (60-79) — Strong investment signals
    ("Financial Results", 75, ["period end date", "quarter ending", "financial result", "period ended"], ["financialresult"]),
    ("Order Win", 75, ["order worth", "bagging/receiving order", "intimation of receipt of order"], []),
    ("Promoter Pledge - Release", 70, ["release of pledge", "pledge released", "pledge revoked"], []),
    ("Dividend", 70, ["dividend", "purpose:dividend"], []),
    ("Shareholding Change", 65, ["financial year", "submission type"], ["shareholding"]),

    # Negative signals — selling or pledging is bad
    ("Insider Trading - Sell", 15, ["insider sell"], []),
    ("Promoter Pledge", 30, ["encumbered", "promoter pledge", "name of promoter", "name of the promoter"], []),

    # Medium Value (40-59) — Notable corporate activity
    ("Board Meeting", 55, ["board meeting", "meeting date"], ["boardmeeting", "pibm"]),
    ("Credit Rating", 55, ["credit rating"], []),
    ("Analyst/Investor Meet", 50, ["analyst", "investor", "conference call", "earnings conference", "schedule of meet"], []),
    ("Annual Report", 50, ["as on date"], ["annual_report"]),
    ("Rumour Verification", 50, ["rumour verification"], []),
    ("Product Recall", 50, ["product recall"], []),

    # Low-Medium Value (30-49) — Corporate updates
    ("Director Change", 40, ["director", "retirement of director", "appointment", "resignation"], []),
    ("Subsidiary Update", 35, ["subsidiary", "dissolution", "wholly owned"], []),
    ("Corporate Governance", 35, ["corporate governance"], ["corporate_governance"]),
    ("Voting Results", 35, ["voting", "postal ballot", "resolution"], ["voting"]),
    ("New Store/Expansion", 35, ["opening of a new", "expansion", "new retail"], []),
    ("Land/Property", 35, ["sale of land", "completion of sale"], []),
    ("Newspaper Publication", 30, ["newspaper", "publication", "public announcement", "corrigendum"], []),

    # Low Value (10-29) — Routine/Compliance
    ("Regulatory Certificate", 20, ["reg.", "certificate", "reg 74"], []),
    ("Debt Interest Payment", 15, ["payment of interest", "debt/others"], []),
    ("Debt Instrument Disclosure", 15, ["cp-ni-disclosure", "disclosure document"], []),
    ("General Update", 15, ["as per attachment", "corporate announcement", "general update"], []),
    ("Type of Security", 15, ["type of security"], []),
    ("BRSR/Sustainability", 15, ["original submission date"], ["brsr"]),
]


def _classify_sast(combined: str, link_lower: str, content_lower: str) -> Tuple[str, int]:
    """
    Sub-classify SAST/Takeover filings by direction.
    
    SAST filings can be positive (acquisition/open offer) or negative
    (disposal/selling). When filing_content is available (from downloaded
    PDF/XML), we can detect direction from the actual document text.
    """
    # Use downloaded content for precise detection if available
    full_text = combined + " " + content_lower
    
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
            return "SAST - Acquisition", 80
    
    # --- Description-based detection (from RSS feed) ---
    positive_kw = ["open offer", "mandatory offer", "acquisition of",
                   "purchased", "increase in shareholding", "buy"]
    for kw in positive_kw:
        if kw in combined:
            return "SAST - Acquisition", 80

    negative_kw = ["disposal", "dilution", "offload", "reduce",
                   "decrease in shareholding", "sold", "divestment"]
    for kw in negative_kw:
        if kw in combined:
            return "SAST - Disposal", 15

    # Ambiguous — just acquirer name, no buy/sell signal
    return "SAST/Takeover", 45


def _analyze_credit_rating(content_lower: str, base_score: int) -> Tuple[str, int]:
    """Detect upgrade/downgrade/reaffirmation and outlook from credit rating content."""
    if 'upgrade' in content_lower or 'upgraded' in content_lower:
        return "Credit Rating - Upgrade", 80
    if 'downgrade' in content_lower or 'downgraded' in content_lower:
        return "Credit Rating - Downgrade", 25
    if 'default' in content_lower and 'rating' in content_lower:
        return "Credit Rating - Default", 15

    has_reaffirm = 'reaffirm' in content_lower
    if has_reaffirm:
        if 'negative' in content_lower and 'outlook' in content_lower:
            return "Credit Rating - Negative Outlook", 40
        if 'positive' in content_lower and 'outlook' in content_lower:
            return "Credit Rating - Positive Outlook", 70
        if 'watch' in content_lower or 'under review' in content_lower:
            return "Credit Rating - Under Watch", 50
        return "Credit Rating - Reaffirmed", 58

    if 'withdrawn' in content_lower and 'rating' in content_lower:
        return "Credit Rating - Withdrawn", 35
    return "Credit Rating", base_score


def _analyze_board_meeting(content_lower: str, base_score: int) -> Tuple[str, int]:
    """Detect high-impact agenda items in board meeting content."""
    boost_keywords = {
        'fund raising': 10, 'buyback': 15, 'buy-back': 15, 'buy back': 15,
        'dividend': 10, 'bonus': 10, 'split': 10, 'preferential issue': 10,
        'financial result': 5, 'acquisition': 10, 'merger': 10,
        'rights issue': 10, 'qip': 10,
    }
    best_boost = 0
    for kw, boost in boost_keywords.items():
        if kw in content_lower:
            best_boost = max(best_boost, boost)

    if best_boost >= 10:
        return "Board Meeting - Key Agenda", min(base_score + best_boost, 80)
    if best_boost > 0:
        return "Board Meeting", min(base_score + best_boost, 65)
    return "Board Meeting", base_score


def _analyze_buyback(content_lower: str, base_score: int) -> Tuple[str, int]:
    """Check if buyback is actively executing (shares bought that day)."""
    match = re.search(r'total\s*\(a\)\s*(\d[\d,]*)', content_lower)
    if match:
        bought_today = int(match.group(1).replace(',', ''))
        if bought_today > 0:
            return "Buyback - Active", 90
    return "Buyback", base_score


def _analyze_order_win(content_lower: str, base_score: int) -> Tuple[str, int]:
    """Extract order value and adjust score based on size."""
    patterns = [
        r'(?:rs\.?|₹|inr)\s*([\d,.]+)\s*(crore|cr|lakh|lac)',
        r'order\s+(?:of|worth|value).*?(?:rs\.?|₹|inr)\s*([\d,.]+)\s*(crore|cr|lakh|lac)',
    ]
    for pattern in patterns:
        match = re.search(pattern, content_lower)
        if match:
            try:
                value = float(match.group(1).replace(',', ''))
                unit = match.group(2).lower()
                if unit in ('lakh', 'lac'):
                    value = value / 100
                if value >= 100:
                    return "Order Win - Large", 90
                elif value >= 10:
                    return "Order Win", 80
                else:
                    return "Order Win - Small", 65
            except ValueError:
                pass
    return "Order Win", base_score


def _analyze_promoter_pledge(content_lower: str, base_score: int) -> Tuple[str, int]:
    """Detect pledge creation vs release vs non-disposal undertaking."""
    if 'release' in content_lower and ('encumbrance' in content_lower or 'pledge' in content_lower):
        return "Promoter Pledge - Release", 70

    if 'non-disposal undertaking' in content_lower or 'non disposal undertaking' in content_lower:
        return "Promoter Pledge - NDU", 40

    if 'creation' in content_lower:
        pct_match = re.search(r'(\d+\.?\d*)\s*%', content_lower)
        if pct_match:
            pct = float(pct_match.group(1))
            if pct > 50:
                return "Promoter Pledge - High", 20
        return "Promoter Pledge - Created", 25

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
        return "Financial Results - Loss/Decline", 55
    if pos_score > neg_score:
        return "Financial Results - Profit/Growth", 85
    return "Financial Results", base_score


def _analyze_dividend(content_lower: str, base_score: int) -> Tuple[str, int]:
    """Detect dividend type and amount."""
    if 'interim dividend' in content_lower:
        return "Dividend - Interim", 72
    if 'final dividend' in content_lower:
        return "Dividend - Final", 72
    if 'special dividend' in content_lower:
        return "Dividend - Special", 78
    match = re.search(r'(?:dividend|per share).*?(?:rs\.?|₹)\s*([\d,.]+)', content_lower)
    if match:
        return "Dividend - Declared", 75
    return "Dividend", base_score


def _analyze_director_change(content_lower: str, base_score: int) -> Tuple[str, int]:
    """Detect resignation vs appointment of directors."""
    if 'open offer' in content_lower:
        return "Director Change - Open Offer", 60
    if 'resignation' in content_lower:
        if 'independent director' in content_lower or 'chairman' in content_lower:
            return "Director Change - Key Resignation", 50
        return "Director Change - Resignation", 42
    if 'appointment' in content_lower:
        return "Director Change - Appointment", 42
    return "Director Change", base_score


def _analyze_rumour(content_lower: str, base_score: int) -> Tuple[str, int]:
    """Detect rumour confirmation vs denial."""
    deny_kw = ['deny', 'denied', 'no truth', 'baseless', 'untrue', 'incorrect',
               'not correct', 'no merit', 'factually incorrect']
    confirm_kw = ['confirm', 'affirm', 'true', 'accurate']

    if any(kw in content_lower for kw in deny_kw):
        return "Rumour - Denied", 45
    if any(kw in content_lower for kw in confirm_kw):
        return "Rumour - Confirmed", 60
    return "Rumour Verification", base_score


def _adjust_by_content(category: str, score: int, content_lower: str) -> Tuple[str, int]:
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
        "Dividend": _analyze_dividend,
        "Director Change": _analyze_director_change,
        "Rumour Verification": _analyze_rumour,
    }
    analyzer = analyzers.get(category)
    if analyzer:
        return analyzer(content_lower, score)
    return category, score


def classify_filing(title: str, description: str, link: str, content: str = '') -> Tuple[str, int]:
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
    
    # SAST/Takeover — handle separately with sub-classification
    if "acquirer" in combined or "sast" in link_lower:
        return _classify_sast(combined, link_lower, content_lower)
    
    # Use content to enhance matching for standard categories
    search_text = combined + " " + content_lower if content_lower else combined
    
    for category, score, desc_keywords, link_keywords in FILING_RULES:
        # Check description/content keywords
        for kw in desc_keywords:
            if kw in search_text:
                return _adjust_by_content(category, score, content_lower)
        # Check link keywords
        for kw in link_keywords:
            if kw in link_lower:
                return _adjust_by_content(category, score, content_lower)
    
    # Unclassified — check if there's any meaningful content
    if desc_lower.strip() and len(desc_lower.strip()) > 10:
        return "Other Corporate", 25
    
    return "Unclassified", 10


def _time_decay(filing_date_str: str, now: datetime = None) -> float:
    """
    Calculate a decay multiplier (0.0 to 1.0) based on filing age.
    
    Decay tiers:
      0-3 months:  1.0  (full value — fresh and actionable)
      3-6 months:  0.75
      6-12 months: 0.5
      1-2 years:   0.25
      2+ years:    0.05 (nearly worthless)
    """
    if not filing_date_str:
        return 0.5  # unknown date — moderate penalty
    now = now or datetime.now()
    try:
        # Handle various date formats
        for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                filing_dt = datetime.strptime(str(filing_date_str)[:26], fmt)
                break
            except ValueError:
                continue
        else:
            return 0.5
        
        age_days = (now - filing_dt).days
        if age_days < 0:
            return 1.0
        if age_days <= 90:
            return 1.0
        if age_days <= 180:
            return 0.75
        if age_days <= 365:
            return 0.5
        if age_days <= 730:
            return 0.25
        return 0.05
    except Exception:
        return 0.5


def calculate_stock_rating(entries: list) -> dict:
    """
    Calculate an overall stock rating based on all its filings.
    
    Each filing's score is multiplied by a time decay factor so old
    filings (like a 2023 buyback viewed in 2026) get nearly zeroed out.
    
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
            'top_scores': [],
        }
    
    now = datetime.now()
    scored_entries = []
    categories = {}
    high_value_count = 0
    
    for entry in entries:
        cat, raw_score = classify_filing(
            entry.get('title', ''),
            entry.get('description', ''),
            entry.get('link', ''),
            entry.get('filing_content', '')
        )
        decay = _time_decay(entry.get('fetch_timestamp', ''), now)
        effective_score = round(raw_score * decay, 1)
        
        scored_entries.append(effective_score)
        categories[cat] = categories.get(cat, 0) + 1
        if effective_score >= 60:
            high_value_count += 1
    
    # Rating formula:
    # 1. Weighted average of top effective scores (top 5)
    sorted_scores = sorted(scored_entries, reverse=True)
    top_n = min(5, len(sorted_scores))
    weights = [3, 2.5, 2, 1.5, 1][:top_n]
    weighted_sum = sum(s * w for s, w in zip(sorted_scores[:top_n], weights))
    weighted_avg = weighted_sum / sum(weights[:top_n])
    
    # 2. Diversity bonus: distinct high-value categories (effective score >= 60)
    high_cats = set()
    for entry in entries:
        cat, raw_score = classify_filing(
            entry.get('title', ''),
            entry.get('description', ''),
            entry.get('link', ''),
            entry.get('filing_content', '')
        )
        decay = _time_decay(entry.get('fetch_timestamp', ''), now)
        if raw_score * decay >= 60:
            high_cats.add(cat)
    diversity_bonus = min(len(high_cats) * 3, 15)
    
    # 3. Volume bonus: only count recent filings (< 1 year old)
    recent_count = sum(
        1 for e in entries
        if _time_decay(e.get('fetch_timestamp', ''), now) >= 0.5
    )
    volume_bonus = min(recent_count * 0.5, 10)
    
    # Final rating (capped at 100)
    rating_score = min(round(weighted_avg + diversity_bonus + volume_bonus, 1), 100)
    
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
    
    # Activity level (based on recent filings only)
    if recent_count >= 15:
        activity_level = "Very Active"
    elif recent_count >= 8:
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
        'top_scores': sorted_scores[:top_n],
    }
