"""
Signal Scoring Engine
Calculate 0-100 buy signal score based on multiple factors
"""

from typing import Dict, List, Optional, Tuple
from datetime import datetime, timedelta
from database.models import (
    DatabaseConnection,
    SnapshotModel,
)
from config import (
    SCORING_WEIGHTS,
    INSIDER_SCORING,
    FINANCIAL_SCORING,
    FII_SCORING,
    GOVERNANCE_SCORING,
    TIMELINE_WEIGHTS,
    DATA_WINDOWS,
)
import logging

logger = logging.getLogger(__name__)


class SignalScorer:
    """Calculate signal scores for stocks"""

    def __init__(self, db: DatabaseConnection):
        self.db = db
        self.snapshot_model = SnapshotModel(db)

    def calculate_total_score(self, symbol: str) -> Tuple[float, Dict]:
        """
        Calculate 0-100 score for a stock
        Returns: (score, score_breakdown)
        """
        try:
            # Get recent data
            recent_snapshots = self.snapshot_model.get_recent(symbol, hours=48)

            if not recent_snapshots:
                logger.warning(f"No recent data for {symbol}")
                return 0, {}

            # Calculate component scores
            scores = {
                "insider": self._calculate_insider_score(recent_snapshots),
                "financial": self._calculate_financial_score(recent_snapshots),
                "fii": self._calculate_fii_score(recent_snapshots),
                "governance": self._calculate_governance_score(recent_snapshots),
                "filing": self._calculate_filing_score(recent_snapshots),
            }

            # Apply weights and sum
            total_score = sum(
                scores[k] * SCORING_WEIGHTS.get(k, 0) / 100
                for k in scores
            )

            # Apply cross-timeline weighting
            final_score = self._apply_timeline_weighting(total_score, symbol)

            scores["total"] = round(final_score, 2)
            logger.info(f"Signal score calculated for {symbol}: {final_score}/100")

            return final_score, scores
        except Exception as e:
            logger.error(f"Error calculating signal score for {symbol}: {e}")
            return 0, {}

    def _calculate_insider_score(self, snapshots: List[Dict]) -> float:
        """Calculate insider trading score (0-100)"""
        if not snapshots:
            return 0

        total_buys = sum(float(s.get("insider_buys") or 0) for s in snapshots)
        total_sells = sum(float(s.get("insider_sells") or 0) for s in snapshots)

        score = 0

        if total_buys == 0:
            score = INSIDER_SCORING["no_activity"]
        elif total_buys == 1:
            score = INSIDER_SCORING["single_buy"]
        elif total_buys >= 2 and total_buys < 3:
            score = INSIDER_SCORING["multiple_buys"]
        else:
            score = INSIDER_SCORING["different_designations"]

        # CEO/Chairman bonus
        latest = snapshots[0] if snapshots else {}
        if latest.get("insider_sentiment") == "BULLISH_CEO":
            score += INSIDER_SCORING["ceo_chairman_bonus"]

        # Selling penalty
        if total_sells > total_buys:
            score += INSIDER_SCORING["heavy_selling_penalty"]

        return max(0, min(100, score))

    def _calculate_financial_score(self, snapshots: List[Dict]) -> float:
        """Calculate financial metrics score (0-100)"""
        if not snapshots:
            return 0

        latest = snapshots[0]
        score = 0

        # Profit growth (require at least 3 snapshots for trend)
        if len(snapshots) >= 3:
            profit_growth = self._calculate_growth(
                float(latest.get("profit_crores") or 0),
                float(snapshots[-1].get("profit_crores") or 1),
            )

            if 5 <= profit_growth < 10:
                score += FINANCIAL_SCORING["profit_growth_5_10pct"]
            elif 10 <= profit_growth < 20:
                score += FINANCIAL_SCORING["profit_growth_10_20pct"]
            elif profit_growth >= 20:
                score += FINANCIAL_SCORING["profit_growth_20pct_plus"]

        # Operating margins
        operating_margin = float(latest.get("operating_margin") or 0)
        if operating_margin > 20:
            score += FINANCIAL_SCORING["margin_improvement_200bps"]

        # Revenue growth
        if len(snapshots) >= 3:
            revenue_growth = self._calculate_growth(
                float(latest.get("revenue_crores") or 0),
                float(snapshots[-1].get("revenue_crores") or 1),
            )
            if revenue_growth >= 15:
                score += FINANCIAL_SCORING["revenue_growth_15pct_plus"]

        # Debt
        debt_to_equity = float(latest.get("debt_to_equity") or 0)
        if debt_to_equity and debt_to_equity < 0.5:
            score += FINANCIAL_SCORING["debt_reduced_bonus"]
        elif debt_to_equity and debt_to_equity > 1.5:
            score += FINANCIAL_SCORING["debt_increased_penalty"]

        return max(0, min(100, score))

    def _calculate_fii_score(self, snapshots: List[Dict]) -> float:
        """Calculate FII scoring (0-100)"""
        if not snapshots:
            return 0

        latest = snapshots[0]
        fii_current = latest.get("fii_holding_percent") or 0
        fii_prev = (snapshots[-1].get("fii_holding_percent") or 0) if len(snapshots) > 1 else fii_current

        score = 0

        # FII holding changes
        fii_current = float(fii_current)
        fii_prev = float(fii_prev)

        if fii_current == 0 and fii_prev == 0:
            score = FII_SCORING["stable_static"]
        else:
            fii_change = fii_current - fii_prev

            if fii_change < 0:
                score = FII_SCORING["heavy_exit_penalty"]
            elif 0 <= fii_change <= 0.5:
                score = FII_SCORING["stable_static"]
            elif 0.5 < fii_change <= 1:
                score = FII_SCORING["increase_0_5_1pct"]
            elif 1 < fii_change <= 2:
                score = FII_SCORING["increase_1_2pct"]
            else:
                score = FII_SCORING["increase_2pct_plus"]

            # Re-entry bonus (was 0, now positive)
            if fii_prev == 0 and fii_current > 0:
                score += FII_SCORING["reentry_bonus"]

        return max(0, min(100, score))

    def _calculate_governance_score(self, snapshots: List[Dict]) -> float:
        """Calculate governance & BRSR score (0-100)"""
        if not snapshots:
            return 0

        latest = snapshots[0]
        brsr_score = latest.get("brsr_score") or 0

        score = 0

        # BRSR scoring
        if brsr_score:
            brsr_score = float(brsr_score)
            if 60 <= brsr_score < 70:
                score += GOVERNANCE_SCORING["brsr_60_70"]
            elif 70 <= brsr_score < 80:
                score += GOVERNANCE_SCORING["brsr_70_80"]
            elif brsr_score >= 80:
                score += GOVERNANCE_SCORING["brsr_80_plus"]

        # Governance score from XBRL (voting results, investor complaints, etc.)
        gov_score = latest.get("governance_score") or 0
        if gov_score:
            gov_score = float(gov_score)
            if gov_score >= 80:
                score += GOVERNANCE_SCORING.get("governance_high_bonus", 10)
            elif gov_score >= 60:
                score += GOVERNANCE_SCORING.get("governance_mid_bonus", 5)
            elif gov_score < 40:
                score += GOVERNANCE_SCORING.get("governance_low_penalty", -10)

        # Related party transactions
        rpt = latest.get("related_party_transactions") or 0
        if rpt and float(rpt) < 100000:  # Low RPT
            score += GOVERNANCE_SCORING["no_related_party_issues_bonus"]

        # Regulatory violations
        violations = latest.get("regulatory_violations") or 0
        if violations and int(violations) > 0:
            score += GOVERNANCE_SCORING["regulatory_violations_penalty"]

        # Corporate action bonus (order wins, fund raising, etc.)
        corp_action = latest.get("corporate_action") or ""
        if corp_action:
            action_lower = corp_action.lower()
            if "order win" in action_lower or "fund raising" in action_lower:
                score += GOVERNANCE_SCORING.get("positive_corporate_action_bonus", 5)

        return max(0, min(100, score))

    def _calculate_filing_score(self, snapshots: List[Dict]) -> float:
        """Calculate filing-based score from classified filings (0-100).
        Uses only actual filing_score values from RSS data — no artificial inflation."""
        if not snapshots:
            return 0

        # Get all filing scores (skip None/0)
        filing_scores = [
            float(s["filing_score"])
            for s in snapshots
            if s.get("filing_score") and float(s["filing_score"]) > 0
        ]
        if not filing_scores:
            return 0

        # Weighted average: best filing score (60%) + overall average (40%)
        best_score = max(filing_scores)
        avg_score = sum(filing_scores) / len(filing_scores)

        score = best_score * 0.60 + avg_score * 0.40

        return max(0, min(100, score))

    def _apply_timeline_weighting(self, base_score: float, symbol: str) -> float:
        """Apply cross-timeline weighting to score"""
        try:
            # Get data from different time windows
            recent_2day = self.snapshot_model.get_recent(symbol, hours=48)
            recent_7day = self.snapshot_model.get_recent(symbol, hours=168)
            recent_30day = self.snapshot_model.get_recent(symbol, hours=720)

            weighted_score = base_score

            # Apply weights
            if recent_2day:
                recent_score = (
                    sum(s.get("insider_buys", 0) or 0 for s in recent_2day) * 10
                )  # Bonus for recent activity
                weighted_score += recent_score * TIMELINE_WEIGHTS["2_day"]

            return min(100, weighted_score)
        except Exception as e:
            logger.warning(f"Error applying timeline weighting: {e}")
            return base_score

    @staticmethod
    def _calculate_growth(current: float, previous: float) -> float:
        """Calculate percentage growth"""
        if previous == 0:
            return 0
        return ((current - previous) / abs(previous)) * 100


class SignalClassifier:
    """Classify signals into BUY, SELL, HOLD"""

    @staticmethod
    def classify_signal(score: float, signal_thresholds: Dict) -> Tuple[str, str]:
        """
        Classify score into signal type
        Returns: (signal_type, description)
        """
        if score > signal_thresholds.get("strong_signal", 85):
            return "BUY_STRONG", "Strong buy signal"
        elif score > signal_thresholds.get("buy_signal", 75):
            return "BUY", "Buy signal detected"
        elif score > signal_thresholds.get("hold_signal", 50):
            return "HOLD", "Hold - neutral signal"
        elif score > signal_thresholds.get("watch_signal", 30):
            return "WATCH", "Watch carefully"
        else:
            return "SELL", "Sell or avoid"


class SignalExplainer:
    """Generate human-readable explanations for signals"""

    @staticmethod
    def explain_signal(symbol: str, score: float, scores_breakdown: Dict) -> str:
        """Generate explanation for signal"""
        explanation = f"Stock: {symbol} (Score: {score:.0f}/100)\n\n"

        explanation += "Signal Components:\n"
        explanation += f"  • Insider Trading: {scores_breakdown.get('insider', 0):.0f}/100\n"
        explanation += f"  • Financial Metrics: {scores_breakdown.get('financial', 0):.0f}/100\n"
        explanation += f"  • FII Activity: {scores_breakdown.get('fii', 0):.0f}/100\n"
        explanation += f"  • Governance: {scores_breakdown.get('governance', 0):.0f}/100\n"

        # Add interpretation
        explanation += "\nInterpretation:\n"
        if scores_breakdown.get("insider", 0) > 50:
            explanation += "  [+] Insider buying detected\n"
        if scores_breakdown.get("financial", 0) > 50:
            explanation += "  [+] Strong financial metrics\n"
        if scores_breakdown.get("fii", 0) > 50:
            explanation += "  [+] FII showing interest\n"
        if scores_breakdown.get("governance", 0) > 50:
            explanation += "  [+] Good governance score\n"

        return explanation
