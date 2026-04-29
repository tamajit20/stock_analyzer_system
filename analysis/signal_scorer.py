"""
Signal Scoring Engine
Calculate 0-100 buy signal score based on multiple factors.
Uses both real-time snapshots (raw_5min_snapshots) and historical archives
(archive_daily, archive_weekly) for 60+ day correlation.
"""

from typing import Dict, List, Optional, Tuple
from datetime import datetime, timedelta, timezone

_IST = timezone(timedelta(hours=5, minutes=30))
def _now_ist(): return datetime.now(_IST).replace(tzinfo=None)

from utils.helpers import business_days_between as _business_days_between

from database.models import (
    DatabaseConnection,
    CompanyModel,
    SnapshotModel,
    ArchiveModel,
    FinancialResultsModel,
    EodPricesModel,
)
from config import (
    SCORING_WEIGHTS,
    COMPONENT_MAX_RAW,
    INSIDER_SCORING,
    FINANCIAL_SCORING,
    FII_SCORING,
    SHAREHOLDING_SCORING,
    GOVERNANCE_SCORING,
    PRICE_MOMENTUM_SCORING,
    TIMELINE_WEIGHTS,
    TIMELINE_THRESHOLDS,
    SIGNAL_SCORER_PARAMS,
    DATA_WINDOWS,
    ORDER_WIN_SCORES,
    SIGNAL_THRESHOLDS,
    PLEDGE_SCORES,
    CREDIT_RATING_SCORES,
)
import logging

logger = logging.getLogger(__name__)


class SignalScorer:
    """Calculate signal scores for stocks using real-time + historical data"""

    def __init__(self, db: DatabaseConnection):
        self.db = db
        self.snapshot_model = SnapshotModel(db)
        self.archive_model = ArchiveModel(db)
        self.company_model = CompanyModel(db)
        self.fin_results_model = FinancialResultsModel(db)
        self.eod_model = EodPricesModel(db)

    def calculate_total_score(self, symbol: str) -> Tuple[float, Dict]:
        """
        Calculate 0-100 score for a stock.
        Combines real-time snapshots with 60-day archive history.
        Returns: (score, score_breakdown)
        """
        try:
            # Get recent data — 14-day pub_date window so M&A and other
            # significant filings stay in scope for their full relevance period.
            recent_snapshots = self.snapshot_model.get_recent(symbol, hours=336)

            if not recent_snapshots:
                logger.warning(f"No recent data for {symbol}")
                return 0, {}

            # Assign pub_date decay weight to each snapshot (exponential, half-life=90 trading days).
            # RSS feeds sometimes re-surface old articles (e.g. a 2023 Buyback) with a
            # fresh fetch_timestamp. Scoring components that use _decay_weight will
            # automatically down-weight stale content — old data fades toward 0 instead
            # of being cut off sharply.
            # Weekends are excluded from the age count — a filing should not decay
            # over Saturday/Sunday since markets are closed on those days.
            _now_ts = _now_ist()
            for _s in recent_snapshots:
                _raw_d = _s.get("pub_date") or _s.get("fetch_timestamp")
                if _raw_d is not None:
                    if not isinstance(_raw_d, datetime):
                        _raw_d = datetime.strptime(str(_raw_d)[:19], "%Y-%m-%d %H:%M:%S")
                    _age = max(0, _business_days_between(_raw_d, _now_ts))
                    _s["_decay_weight"] = 2.0 ** (-_age / 90.0)
                else:
                    _s["_decay_weight"] = 1.0

            # Get historical data — use the full retention window so no
            # stored data is wasted (90 days daily, 26 weeks weekly).
            daily_history = self._safe_fetch_archive(
                self.archive_model.get_daily_history, symbol, days=90
            )
            weekly_history = self._safe_fetch_archive(
                self.archive_model.get_weekly_history, symbol, weeks=26
            )

            # Calculate component scores (real-time) — each wrapped so one
            # failure doesn't zero the entire score.
            component_methods = {
                "insider": self._calculate_insider_score,
                "financial": lambda snaps: self._calculate_financial_score(snaps, symbol),
                "fii": self._calculate_fii_score,
                "shareholding": lambda snaps: self._calculate_shareholding_score(symbol),
                "governance": lambda snaps: self._calculate_governance_score(snaps, symbol),
                "filing": self._calculate_filing_score,
                "price_momentum": lambda snaps: self._calculate_price_score(symbol),
            }
            scores = {}
            errors = []  # track component failures/warnings for dashboard
            for name, method in component_methods.items():
                try:
                    scores[name] = method(recent_snapshots)
                    if scores[name] == 0:
                        errors.append({
                            "component": name,
                            "severity": "warning",
                            "reason": f"No {name} data found in recent snapshots",
                        })
                except Exception as e:
                    logger.warning(f"Component {name} failed for {symbol}: {e}")
                    scores[name] = 0
                    errors.append({
                        "component": name,
                        "severity": "error",
                        "reason": str(e),
                    })

            # Calculate historical adjustment from archive data
            historical = self._calculate_historical_adjustment(
                symbol, daily_history, weekly_history
            )
            scores["historical"] = historical

            # Normalize each component to 0-100 using its theoretical max,
            # then apply weights.  Weights are divided by their sum (not
            # hard-coded 100) so disabling a component (weight=0) auto-
            # redistributes the freed budget to the remaining components.
            total_weight = sum(
                SCORING_WEIGHTS.get(k, 0) for k in scores if k != "historical"
            ) or 1  # avoid division by zero
            total_score = 0
            for k in scores:
                if k == "historical":
                    continue
                raw = scores[k]
                max_raw = COMPONENT_MAX_RAW.get(k, 100)
                normalized = min(100, (raw / max_raw) * 100) if max_raw > 0 else 0
                scores[k] = round(normalized, 2)  # store normalized for breakdown
                total_score += normalized * SCORING_WEIGHTS.get(k, 0) / total_weight

            # Blend historical adjustment (up to ±N points from config)
            hist_max = SIGNAL_SCORER_PARAMS["historical_adj_max"]
            total_score += max(-hist_max, min(hist_max, historical.get("net_adjustment", 0)))

            # Apply cross-timeline weighting
            final_score = self._apply_timeline_weighting(total_score, symbol, daily_history)

            final_score = max(0, min(100, final_score))

            # ── No-catalyst cap ─────────────────────────────────────────────
            # If all three dynamic/change signals are absent (insider buys,
            # FII movement, promoter/DII shift), the stock may still be a
            # quality company but there is NO near-term buy catalyst.  Cap
            # the score so that pure fundamentals alone cannot reach
            # STRONG_BUY.  A real catalyst (any of the three) lifts the cap.
            #
            # Exception: if the company published a genuinely strong earnings
            # quarter (financial normalized >= threshold AND filing >= threshold),
            # raise the cap to no_catalyst_earnings_cap (52) — allowing BUY.
            # STRONG_BUY (58+) still requires an active dynamic catalyst.
            _no_catalyst = (
                scores.get("insider", 0) == 0
                and scores.get("fii", 0) == 0
                and scores.get("shareholding", 0) == 0
            )
            # ── Pre-compute event-type exceptions ────────────────────────────
            _ma_fil_min = SIGNAL_SCORER_PARAMS["no_catalyst_ma_exception_filing_min"]
            _snap = recent_snapshots

            def _cat(s): return (s.get("filing_category") or "").lower()
            def _fscore(s): return float(s.get("filing_score") or 0)

            # Full company M&A: ALL sub-types (New Co, JV, stake, large) — excludes SAST only.
            # Score not checked — any M&A category filing surfaces for manual review.
            _ma_full_exception = any(
                ("acquisition" in _cat(s) or "m&a" in _cat(s))
                and "sast" not in _cat(s)
                for s in _snap
            )
            # Stake acquisition (minority stake in another company)
            _ma_stake_exception = any(
                "stake" in _cat(s)
                for s in _snap
            )
            # Combined M&A (used for cap logic)
            _ma_exception = _ma_full_exception or _ma_stake_exception
            # Best M&A filing info for booster display (highest score, SAST excluded)
            _best_ma_category = next(
                (s.get("filing_category") or "Acquisition / M&A" for s in _snap
                 if ("acquisition" in _cat(s) or "m&a" in _cat(s))
                     and "sast" not in _cat(s)),
                "Acquisition / M&A"
            )
            _best_ma_filing_score = max(
                (_fscore(s) for s in _snap
                 if ("acquisition" in _cat(s) or "m&a" in _cat(s))
                     and "sast" not in _cat(s)),
                default=0
            )
            # Buyback exception (active/large buyback signals management confidence)
            _buyback_fil_min = SIGNAL_SCORER_PARAMS["no_catalyst_buyback_exception_filing_min"]
            _buyback_exception = any(
                "buyback" in _cat(s) and _fscore(s) >= _buyback_fil_min
                for s in _snap
            )
            _best_buyback_score = max(
                (_fscore(s) for s in _snap
                 if "buyback" in _cat(s) and _fscore(s) >= _buyback_fil_min),
                default=0
            )
            _best_buyback_category = next(
                (s.get("filing_category") or "Buyback" for s in _snap
                 if "buyback" in _cat(s) and _fscore(s) >= _buyback_fil_min),
                "Buyback"
            )
            # Order win exception (tiered by order value encoded in filing score)
            _order_large_threshold = SIGNAL_SCORER_PARAMS["no_catalyst_order_large_threshold"]
            _order_fil_min = SIGNAL_SCORER_PARAMS["no_catalyst_order_exception_filing_min"]
            _best_order_score = max(
                (_fscore(s) for s in _snap if "order win" in _cat(s)),
                default=0
            )
            _order_large_exception = _best_order_score >= _order_large_threshold  # >=100 Cr
            _order_mid_exception = (_best_order_score >= _order_fil_min
                                    and not _order_large_exception)               # 10-100 Cr
            _best_order_category = next(
                (s.get("filing_category") or "Order Win" for s in _snap
                 if "order win" in _cat(s) and _fscore(s) == _best_order_score and _best_order_score > 0),
                "Order Win"
            )
            # SAST Acquisition exception (large outside-buyer stake purchases)
            # Only "SAST - Acquisition" qualifies — Disposal (15) and generic (45) excluded by threshold.
            _sast_large_min = SIGNAL_SCORER_PARAMS["sast_large_exception_score_min"]   # 88 → >=100 Cr
            _sast_mid_min   = SIGNAL_SCORER_PARAMS["sast_mid_exception_score_min"]     # 80 → >=10 Cr
            _best_sast_score = max(
                (_fscore(s) for s in _snap if "sast - acquisition" in _cat(s)),
                default=0
            )
            _sast_large_exception = _best_sast_score >= _sast_large_min
            _sast_mid_exception   = (_best_sast_score >= _sast_mid_min
                                     and not _sast_large_exception)
            _best_sast_category = next(
                (s.get("filing_category") or "SAST - Acquisition" for s in _snap
                 if "sast - acquisition" in _cat(s) and _fscore(s) == _best_sast_score and _best_sast_score > 0),
                "SAST - Acquisition"
            )
            # Open Offer exception (treated like full M&A for cap lift)
            _open_offer_exception = any(
                "director change - open offer" in _cat(s)
                for s in _snap
            )
            _best_open_offer_category = next(
                (s.get("filing_category") or "Director Change - Open Offer" for s in _snap
                 if "director change - open offer" in _cat(s)),
                "Open Offer"
            )
            # Promoter Pledge Release (positive: debt paid down, promoter confidence restored)
            # Pledge Creation categories excluded by checking "release" keyword only.
            _pledge_release_major = any(
                "promoter pledge" in _cat(s) and "major release" in _cat(s)
                for s in _snap
            )
            _pledge_release_standard = any(
                "promoter pledge" in _cat(s) and "release" in _cat(s)
                and "major" not in _cat(s)
                for s in _snap
            )
            _pledge_release_exception = _pledge_release_major or _pledge_release_standard
            _best_pledge_score = max(
                (_fscore(s) for s in _snap
                 if "promoter pledge" in _cat(s) and "release" in _cat(s)),
                default=0
            )
            _best_pledge_category = next(
                (s.get("filing_category") or "Promoter Pledge - Release" for s in _snap
                 if "promoter pledge" in _cat(s) and "release" in _cat(s)
                    and _fscore(s) == _best_pledge_score and _best_pledge_score > 0),
                "Promoter Pledge - Release"
            )
            # Credit Rating exceptions
            _credit_upgrade_exception = any(
                "credit rating - upgrade" in _cat(s) or "credit rating - positive outlook" in _cat(s)
                for s in _snap
            )
            _best_credit_upgrade_score = max(
                (_fscore(s) for s in _snap
                 if "credit rating - upgrade" in _cat(s) or "credit rating - positive outlook" in _cat(s)),
                default=0
            )
            _best_credit_upgrade_category = next(
                (s.get("filing_category") or "Credit Rating - Upgrade" for s in _snap
                 if ("credit rating - upgrade" in _cat(s) or "credit rating - positive outlook" in _cat(s))
                    and _fscore(s) == _best_credit_upgrade_score and _best_credit_upgrade_score > 0),
                "Credit Rating - Upgrade"
            )
            _credit_downgrade_exception = any(
                "credit rating - downgrade" in _cat(s) or "credit rating - default" in _cat(s)
                for s in _snap
            )
            _credit_negative_outlook = any(
                "credit rating - negative outlook" in _cat(s) or "credit rating - under watch" in _cat(s)
                for s in _snap
            )
            _best_credit_downgrade_category = next(
                (s.get("filing_category") or "Credit Rating - Downgrade" for s in _snap
                 if "credit rating - downgrade" in _cat(s) or "credit rating - default" in _cat(s)
                    or "credit rating - negative outlook" in _cat(s)),
                "Credit Rating - Downgrade"
            )
            # ─────────────────────────────────────────────────────────────────
            _earnings_exception = False
            _catalyst_floor_applied = False
            _ma_floor_applied = False
            _ma_stake_floor_applied = False
            _buyback_floor_applied = False
            _order_floor_applied = False
            _sast_floor_applied = False
            _pledge_floor_applied = False
            _credit_penalty_applied = False

            # ── Credit rating penalty (applied before cap, soft deduction) ────
            # Downgrade/default reduces score but does not hard-cap —
            # strong insider or FII signals during a downgrade remain valid.
            if _credit_downgrade_exception:
                _penalty = SIGNAL_SCORER_PARAMS["credit_default_score_penalty"] \
                    if any("credit rating - default" in _cat(s) for s in _snap) \
                    else SIGNAL_SCORER_PARAMS["credit_downgrade_score_penalty"]
                logger.info(
                    f"Credit downgrade penalty for {symbol}: "
                    f"{final_score:.1f} → {max(0, final_score - _penalty):.1f} (-{_penalty})"
                )
                final_score = max(0.0, final_score - _penalty)
                _credit_penalty_applied = True
            # ─────────────────────────────────────────────────────────────────

            if _no_catalyst:
                _fin_norm = scores.get("financial", 0)
                _fil_norm = scores.get("filing", 0)
                _fin_min = SIGNAL_SCORER_PARAMS["no_catalyst_earnings_exception_fin_min"]
                _fil_min = SIGNAL_SCORER_PARAMS["no_catalyst_earnings_exception_fil_min"]
                _earnings_exception = (_fin_norm >= _fin_min and _fil_norm >= _fil_min)
                # Determine the highest applicable no-catalyst cap
                if _earnings_exception:
                    _cap = SIGNAL_SCORER_PARAMS["no_catalyst_earnings_cap"]
                    _reason = f"earnings exception (fin={_fin_norm:.0f}>={_fin_min}, fil={_fil_norm:.0f}>={_fil_min})"
                elif _ma_full_exception or _open_offer_exception:
                    _cap = SIGNAL_SCORER_PARAMS["no_catalyst_ma_cap"]
                    _reason = f"M&A/open-offer exception (best filing={_best_ma_filing_score:.0f}>={_ma_fil_min})"
                elif _order_large_exception:
                    _cap = SIGNAL_SCORER_PARAMS["no_catalyst_order_large_cap"]
                    _reason = f"large order win exception (best order={_best_order_score:.0f}>={_order_large_threshold})"
                elif _buyback_exception or _ma_stake_exception:
                    _cap = SIGNAL_SCORER_PARAMS["no_catalyst_buyback_cap"]
                    _reason = "buyback/stake exception"
                else:
                    _cap = SIGNAL_SCORER_PARAMS["no_catalyst_score_cap"]
                    _reason = "no catalyst, no strong earnings, no M&A"
                if final_score > _cap:
                    logger.info(
                        f"No-catalyst cap applied for {symbol}: "
                        f"{final_score:.1f} → {_cap} [{_reason}]"
                    )
                    final_score = float(_cap)
            # ────────────────────────────────────────────────────────────────

            # ── Catalyst floor (generic) ──────────────────────────────────────
            # Any filing >= catalyst_filing_threshold guarantees at least WATCH score.
            _best_filing_raw = max(
                (_fscore(s) for s in _snap),
                default=0
            )
            _catalyst_threshold = SIGNAL_SCORER_PARAMS["catalyst_filing_threshold"]
            _catalyst_floor = SIGNAL_SCORER_PARAMS["catalyst_score_floor"]
            _best_filing_category = next(
                (s.get("filing_category") or "" for s in _snap
                 if _fscore(s) == _best_filing_raw and _best_filing_raw > 0),
                ""
            )
            if _best_filing_raw >= _catalyst_threshold and final_score < _catalyst_floor:
                logger.info(
                    f"Catalyst floor applied for {symbol}: "
                    f"{final_score:.1f} → {_catalyst_floor} (best filing={_best_filing_raw:.0f})"
                )
                final_score = float(_catalyst_floor)
                _catalyst_floor_applied = True
            # ────────────────────────────────────────────────────────────────

            # ── Event-specific floors ────────────────────────────────────────
            # Applied regardless of no_catalyst condition — the event itself is
            # the catalyst. Each floor guarantees a minimum total score.

            # Full M&A floor (BUY level) — real external deal, not SAST/NewCo
            _ma_floor = SIGNAL_SCORER_PARAMS["no_catalyst_ma_floor"]
            if _ma_full_exception and final_score < _ma_floor:
                logger.info(
                    f"M&A floor applied for {symbol}: "
                    f"{final_score:.1f} → {_ma_floor} (best M&A={_best_ma_filing_score:.0f})"
                )
                final_score = float(_ma_floor)
                _ma_floor_applied = True

            # Stake M&A floor (approaching BUY) — minority stake, lower confidence
            _ma_stake_floor = SIGNAL_SCORER_PARAMS["no_catalyst_ma_stake_floor"]
            if _ma_stake_exception and not _ma_floor_applied and final_score < _ma_stake_floor:
                logger.info(
                    f"Stake M&A floor applied for {symbol}: "
                    f"{final_score:.1f} → {_ma_stake_floor}"
                )
                final_score = float(_ma_stake_floor)
                _ma_stake_floor_applied = True

            # Buyback floor (low boost — management confidence signal)
            _buyback_floor = SIGNAL_SCORER_PARAMS["no_catalyst_buyback_floor"]
            if _buyback_exception and final_score < _buyback_floor:
                logger.info(
                    f"Buyback floor applied for {symbol}: "
                    f"{final_score:.1f} → {_buyback_floor} (best buyback={_best_buyback_score:.0f})"
                )
                final_score = float(_buyback_floor)
                _buyback_floor_applied = True

            # Order win floor (tiered by order value)
            if _order_large_exception:
                _order_floor = SIGNAL_SCORER_PARAMS["no_catalyst_order_large_floor"]
                if final_score < _order_floor:
                    logger.info(
                        f"Order win (large) floor applied for {symbol}: "
                        f"{final_score:.1f} → {_order_floor} (best order={_best_order_score:.0f})"
                    )
                    final_score = float(_order_floor)
                    _order_floor_applied = True
            elif _order_mid_exception:
                _order_floor = SIGNAL_SCORER_PARAMS["no_catalyst_order_mid_floor"]
                if final_score < _order_floor:
                    logger.info(
                        f"Order win (mid) floor applied for {symbol}: "
                        f"{final_score:.1f} → {_order_floor} (best order={_best_order_score:.0f})"
                    )
                    final_score = float(_order_floor)
                    _order_floor_applied = True
            # ────────────────────────────────────────────────────────────────

            # ── Booster metadata for dashboard highlighting ───────────────────
            # Records which special scoring conditions fired so the dashboard
            # can highlight exactly why this stock appeared at the top.
            _boosters = []
            if _ma_exception:
                _boosters.append({
                    "type": "MA",
                    "label": (_best_ma_category or "Acquisition / M&A")[:50],
                    "score": int(_best_ma_filing_score),
                    "floor": _ma_floor_applied or _ma_stake_floor_applied,
                })
            if _earnings_exception:
                _boosters.append({"type": "earnings", "label": "Strong Earnings"})
            if _buyback_exception:
                _boosters.append({
                    "type": "buyback",
                    "label": (_best_buyback_category or "Buyback")[:50],
                    "score": int(_best_buyback_score),
                    "floor": _buyback_floor_applied,
                })
            if _order_large_exception or _order_mid_exception:
                _boosters.append({
                    "type": "order_win",
                    "label": (_best_order_category or "Order Win")[:50],
                    "score": int(_best_order_score),
                    "floor": _order_floor_applied,
                })
            if _catalyst_floor_applied:
                _boosters.append({
                    "type": "catalyst",
                    "label": (_best_filing_category or "High-value Filing")[:50],
                    "score": int(_best_filing_raw),
                })
            if _sast_large_exception or _sast_mid_exception:
                _boosters.append({
                    "type": "sast_acquisition",
                    "label": (_best_sast_category or "SAST - Acquisition")[:50],
                    "score": int(_best_sast_score),
                    "floor": _sast_floor_applied,
                })
            if _open_offer_exception:
                _boosters.append({
                    "type": "open_offer",
                    "label": (_best_open_offer_category or "Open Offer")[:50],
                })
            if _pledge_release_exception:
                _boosters.append({
                    "type": "pledge_release",
                    "label": (_best_pledge_category or "Promoter Pledge - Release")[:50],
                    "score": int(_best_pledge_score),
                    "floor": _pledge_floor_applied,
                })
            if _credit_upgrade_exception:
                _boosters.append({
                    "type": "credit_upgrade",
                    "label": (_best_credit_upgrade_category or "Credit Rating - Upgrade")[:50],
                    "score": int(_best_credit_upgrade_score),
                })
            if _credit_downgrade_exception or _credit_negative_outlook:
                _boosters.append({
                    "type": "credit_downgrade",
                    "label": (_best_credit_downgrade_category or "Credit Rating - Downgrade")[:50],
                    "penalty": True,
                })
            # ─────────────────────────────────────────────────────────────────

            scores["total"] = round(final_score, 2)
            scores["errors"] = errors
            scores["snapshot_count"] = len(recent_snapshots)
            scores["boosters"] = _boosters
            logger.info(f"Signal score calculated for {symbol}: {final_score}/100 "
                        f"(historical adj: {historical.get('net_adjustment', 0):+.1f})"
                        f"{f' [{len(errors)} issues]' if errors else ''}")

            return final_score, scores
        except Exception as e:
            logger.error(f"Error calculating signal score for {symbol}: {e}")
            return 0, {}

    def _safe_fetch_archive(self, fetch_fn, *args, **kwargs) -> List[Dict]:
        """Fetch archive data gracefully — returns empty list if table is empty or missing."""
        try:
            result = fetch_fn(*args, **kwargs)
            return result if result else []
        except Exception as e:
            logger.debug(f"Archive query returned no data: {e}")
            return []

    def _calculate_insider_score(self, snapshots: List[Dict]) -> float:
        """Calculate insider trading score (0-100) based on count + monetary value."""
        if not snapshots:
            return 0

        total_buys = sum(float(s.get("insider_buys") or 0) for s in snapshots)
        total_sells = sum(float(s.get("insider_sells") or 0) for s in snapshots)

        # --- Count-based base score ---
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

        # Selling penalty (count-based)
        if total_sells > total_buys:
            score += INSIDER_SCORING["heavy_selling_penalty"]

        # --- Value-based bonus/penalty ---
        # Sum buy and sell values across all snapshots
        # XBRL values from SEBI filings are in rupees — always convert to crores
        total_buy_value = sum(float(s.get("insider_buy_value") or 0) for s in snapshots)
        total_sell_value = sum(float(s.get("insider_sell_value") or 0) for s in snapshots)

        buy_value_cr = total_buy_value / 1_00_00_000  # rupees → crores
        sell_value_cr = total_sell_value / 1_00_00_000

        # Buy value bonus
        if buy_value_cr >= 500:
            score += INSIDER_SCORING["value_above_500cr"]
        elif buy_value_cr >= 100:
            score += INSIDER_SCORING["value_100_to_500cr"]
        elif buy_value_cr >= 50:
            score += INSIDER_SCORING["value_50_to_100cr"]
        elif buy_value_cr >= 10:
            score += INSIDER_SCORING["value_10_to_50cr"]
        elif buy_value_cr >= 1:
            score += INSIDER_SCORING["value_1_to_10cr"]
        else:
            score += INSIDER_SCORING["value_below_1cr"]

        # Net sell value penalty (only if selling > buying by value)
        net_sell_cr = sell_value_cr - buy_value_cr
        if net_sell_cr >= 100:
            score += INSIDER_SCORING["sell_value_above_100cr"]
        elif net_sell_cr >= 50:
            score += INSIDER_SCORING["sell_value_50_to_100cr"]
        elif net_sell_cr >= 10:
            score += INSIDER_SCORING["sell_value_10_to_50cr"]

        return max(0, min(100, score))

    def _calculate_financial_score(self, snapshots: List[Dict], symbol: str = None) -> float:
        """
        Calculate financial metrics score (0-100).

        Priority order for data:
          1. financial_results table — most recent standalone quarterly result.
             This is the authoritative structured source parsed from IFIndAs XML.
          2. Raw snapshot fields (revenue_crores, profit_crores …) — fallback
             when financial_results has no row for this symbol.
        """
        if not snapshots:
            return 0

        latest = snapshots[0]
        score = 0

        # ── Resolve financial data ───────────────────────────────────────────
        # Primary: financial_results table (latest standalone quarter).
        fin_db: Optional[Dict] = None
        try:
            fin_db = self.fin_results_model.get_latest(symbol or '') if symbol else None
        except Exception:
            fin_db = None

        if fin_db:
            revenue_cr = float(fin_db.get("revenue_operations") or 0)
            profit_cr  = float(fin_db.get("net_profit") or 0)
            op_margin  = float(fin_db.get("operating_margin") or 0)
            d2e        = float(fin_db.get("debt_to_equity") or 0)
        else:
            # Fallback: snapshot fields (when financial_results has no row for symbol)
            revenue_cr = float(latest.get("revenue_crores") or 0)
            profit_cr  = float(latest.get("profit_crores") or 0)
            op_margin  = float(latest.get("operating_margin") or 0)
            d2e        = float(latest.get("debt_to_equity") or 0)

        # ── QoQ growth from financial_results table ──────────────────────────
        # If we have at least 2 quarters in the table, compute real QoQ growth.
        qoq_revenue_growth = 0.0
        qoq_profit_growth  = 0.0
        try:
            sym_for_lookup = symbol or ''
            history = self.fin_results_model.get_last_n(sym_for_lookup, n=5) if sym_for_lookup else []
            if len(history) >= 2:
                cur_rev  = float(history[0].get("revenue_operations") or 0)
                prev_rev = float(history[1].get("revenue_operations") or 0)
                cur_pft  = float(history[0].get("net_profit") or 0)
                prev_pft = float(history[1].get("net_profit") or 0)
                if cur_rev and prev_rev:
                    qoq_revenue_growth = self._calculate_growth(cur_rev, prev_rev)
                if cur_pft and prev_pft:
                    qoq_profit_growth  = self._calculate_growth(cur_pft, prev_pft)
                # Populate from history if primary resolution yielded 0s
                # (e.g. financial_results row has net_profit=0 due to a loss quarter)
                if not revenue_cr:
                    revenue_cr = float(history[0].get("revenue_operations") or 0)
                if not profit_cr:
                    profit_cr  = float(history[0].get("net_profit") or 0)
                if not op_margin:
                    op_margin  = float(history[0].get("operating_margin") or 0)
                if not d2e:
                    d2e = float(history[0].get("debt_to_equity") or 0)
        except Exception:
            pass

        # Snapshot-based trend (fallback when financial_results table is empty)
        if not qoq_profit_growth and len(snapshots) >= 3:
            sp_cur  = float(latest.get("profit_crores") or 0)
            sp_prev = float(snapshots[-1].get("profit_crores") or 0)
            if sp_cur and sp_prev:
                qoq_profit_growth = self._calculate_growth(sp_cur, sp_prev)
        if not qoq_revenue_growth and len(snapshots) >= 3:
            sr_cur  = float(latest.get("revenue_crores") or 0)
            sr_prev = float(snapshots[-1].get("revenue_crores") or 0)
            if sr_cur and sr_prev:
                qoq_revenue_growth = self._calculate_growth(sr_cur, sr_prev)

        # ── QoQ profit growth ────────────────────────────────────────────────
        if qoq_profit_growth >= 20:
            score += FINANCIAL_SCORING["profit_growth_20pct_plus"]
        elif qoq_profit_growth >= 10:
            score += FINANCIAL_SCORING["profit_growth_10_20pct"]
        elif 5 <= qoq_profit_growth < 10:
            score += FINANCIAL_SCORING["profit_growth_5_10pct"]

        # ── QoQ revenue growth ───────────────────────────────────────────────
        if qoq_revenue_growth >= 15:
            score += FINANCIAL_SCORING["revenue_growth_15pct_plus"]

        # ── Margin ──────────────────────────────────────────────────────────
        if op_margin > 20:
            score += FINANCIAL_SCORING["margin_improvement_200bps"]

        # ── Debt-to-equity ───────────────────────────────────────────────────
        if d2e and d2e < 0.5:
            score += FINANCIAL_SCORING["debt_reduced_bonus"]
        elif d2e and d2e > 1.5:
            score += FINANCIAL_SCORING["debt_increased_penalty"]

        # ── Absolute profit magnitude ────────────────────────────────────────
        if profit_cr < 0:
            score += FINANCIAL_SCORING["profit_negative_penalty"]
        elif profit_cr >= 1000:
            score += FINANCIAL_SCORING["profit_above_1000cr"]
        elif profit_cr >= 100:
            score += FINANCIAL_SCORING["profit_100_to_1000cr"]
        elif profit_cr >= 10:
            score += FINANCIAL_SCORING["profit_10_to_100cr"]
        else:
            score += FINANCIAL_SCORING["profit_below_10cr"]

        # ── Absolute revenue magnitude ───────────────────────────────────────
        if revenue_cr >= 10000:
            score += FINANCIAL_SCORING["revenue_above_10000cr"]
        elif revenue_cr >= 1000:
            score += FINANCIAL_SCORING["revenue_1000_to_10000cr"]
        elif revenue_cr >= 100:
            score += FINANCIAL_SCORING["revenue_100_to_1000cr"]
        else:
            score += FINANCIAL_SCORING["revenue_below_100cr"]

        # ── Net margin % (relative — rewards efficient small-caps equally) ────
        # A small-cap with ₹50 Cr profit on ₹100 Cr revenue (50% margin) should
        # score higher than a large-cap with ₹200 Cr on ₹20,000 Cr (1% margin).
        fin_src_nm = fin_db or (history[0] if 'history' in dir() and history else None)
        net_margin = float((fin_src_nm or {}).get('net_margin') or 0) if fin_src_nm else 0
        if net_margin >= 20:
            score += FINANCIAL_SCORING.get("net_margin_above_20pct", 10)
        elif net_margin >= 10:
            score += FINANCIAL_SCORING.get("net_margin_10_20pct", 6)
        elif net_margin >= 5:
            score += FINANCIAL_SCORING.get("net_margin_5_10pct", 3)
        elif net_margin < 0:
            score += FINANCIAL_SCORING.get("net_margin_negative", -5)

        # ── ROE % (stored annualised value — uses actual period_months factor) ─────
        # Uses the pre-computed roe field (period-aware); computes as fallback.
        if fin_src_nm:
            total_eq   = float(fin_src_nm.get('total_equity') or 0)
            roe        = float(fin_src_nm.get('roe') or 0)
            if not roe and total_eq > 0:
                ann_fac    = float(fin_src_nm.get('annualization_factor') or 4.0)
                profit_ytd = float(fin_src_nm.get('net_profit_ytd') or 0) or (profit_cr * ann_fac)
                roe = profit_ytd / total_eq * 100
            if roe >= 25:
                score += FINANCIAL_SCORING.get("roe_above_25pct", 10)
            elif roe >= 15:
                score += FINANCIAL_SCORING.get("roe_15_25pct", 7)
            elif roe >= 10:
                score += FINANCIAL_SCORING.get("roe_10_15pct", 4)
            elif roe >= 5:
                score += FINANCIAL_SCORING.get("roe_5_10pct", 2)
            elif roe < 0:
                score += FINANCIAL_SCORING.get("roe_negative", -5)

        # ── Liquidity (current ratio) ─────────────────────────────────────────
        if fin_src_nm:
            current_ratio = float(fin_src_nm.get('current_ratio') or 0)
            if current_ratio >= 2.0:
                score += FINANCIAL_SCORING.get("current_ratio_good", 5)
            elif current_ratio >= 1.5:
                score += FINANCIAL_SCORING.get("current_ratio_ok", 3)
            elif 0 < current_ratio < 1.0:
                score += FINANCIAL_SCORING.get("current_ratio_bad", -8)

        # ── Interest coverage (EBITDA / finance costs) ────────────────────────
        if fin_src_nm:
            interest_cov = float(fin_src_nm.get('interest_coverage') or 0)
            if interest_cov >= 5:
                score += FINANCIAL_SCORING.get("interest_coverage_good", 5)
            elif interest_cov >= 2:
                score += FINANCIAL_SCORING.get("interest_coverage_ok", 3)
            elif 0 < interest_cov < 1:
                score += FINANCIAL_SCORING.get("interest_coverage_bad", -10)

        # ── EBITDA margin % ───────────────────────────────────────────────────
        if fin_src_nm:
            ebitda_margin = float(fin_src_nm.get('ebitda_margin') or 0)
            if ebitda_margin >= 25:
                score += FINANCIAL_SCORING.get("ebitda_margin_above_25", 5)
            elif ebitda_margin >= 15:
                score += FINANCIAL_SCORING.get("ebitda_margin_above_15", 3)
            elif ebitda_margin >= 10:
                score += FINANCIAL_SCORING.get("ebitda_margin_above_10", 1)

        # ── Free cash flow quality ────────────────────────────────────────────
        if fin_src_nm:
            fcf = float(fin_src_nm.get('free_cash_flow') or 0)
            if fcf > 0:
                score += FINANCIAL_SCORING.get("positive_fcf_bonus", 5)
            elif fcf < 0:
                score += FINANCIAL_SCORING.get("negative_fcf_penalty", -3)

        # ── Operating cash flow bonus (IFIndAs-sourced only) ─────────────────
        ocf = 0.0
        if fin_db:
            ocf = float(fin_db.get("operating_cashflow") or 0)
        elif history:
            ocf = float(history[0].get("operating_cashflow") or 0) if 'history' in dir() else 0
        if ocf > 0:
            score += FINANCIAL_SCORING.get("positive_ocf_bonus", 5)
        elif ocf < 0:
            score += FINANCIAL_SCORING.get("negative_ocf_penalty", -5)

        # ── Audit opinion quality (from financial_results table) ─────────────
        fin_src = fin_db or (history[0] if 'history' in dir() and history else None)
        if fin_src:
            audit_op = (fin_src.get('audit_opinion') or '').lower()
            if audit_op and ('qualified' in audit_op or 'adverse' in audit_op
                             or 'disclaimer' in audit_op):
                score -= FINANCIAL_SCORING.get("qualified_audit_penalty", 15)

            co_type = (fin_src.get('type_of_company') or '').lower()
            if 'sme' in co_type:
                score -= FINANCIAL_SCORING.get("sme_risk_penalty", 5)

        return max(0, min(100, score))

    def _calculate_shareholding_score(self, symbol: str) -> float:
        """
        Score based on promoter + DII quarter-on-quarter change.
        Fetches the 2 most recent rows that have any shareholding data and
        computes absolute % point changes to determine buy/sell signal strength.
        """
        try:
            rows = self.db.fetch_all("""
                SELECT TOP 2 promoter_pct, dii_pct, period_date
                FROM shareholding_history
                WHERE symbol = ?
                ORDER BY period_date DESC
            """, (symbol,))
        except Exception as e:
            logger.debug(f"Shareholding score query failed for {symbol}: {e}")
            return 0

        if not rows:
            return 0

        latest = rows[0]
        prev   = rows[1] if len(rows) > 1 else None

        promo_raw = latest.get('promoter_pct')
        dii_raw   = latest.get('dii_pct')
        promo = float(promo_raw) if promo_raw is not None else None
        dii   = float(dii_raw)   if dii_raw   is not None else None

        score = 0.0

        # --- Promoter change score ---
        if prev is not None:
            prev_promo_raw = prev.get('promoter_pct')
            prev_dii_raw   = prev.get('dii_pct')

            if promo is not None and prev_promo_raw is not None:
                chg = promo - float(prev_promo_raw)
                if chg >= 2:
                    score += SHAREHOLDING_SCORING["promoter_increase_2pct_plus"]
                elif chg >= 1:
                    score += SHAREHOLDING_SCORING["promoter_increase_1_2pct"]
                elif chg >= 0.5:
                    score += SHAREHOLDING_SCORING["promoter_increase_0_5_1pct"]
                elif chg > 0:
                    score += SHAREHOLDING_SCORING["promoter_increase_0_0_5pct"]
                elif chg == 0:
                    score += SHAREHOLDING_SCORING["promoter_stable"]
                elif chg >= -1:
                    score += SHAREHOLDING_SCORING["promoter_decrease_0_1pct"]
                elif chg >= -2:
                    score += SHAREHOLDING_SCORING["promoter_decrease_1_2pct"]
                else:
                    score += SHAREHOLDING_SCORING["promoter_decrease_2pct_plus"]

            if dii is not None and prev_dii_raw is not None:
                dii_chg = dii - float(prev_dii_raw)
                if dii_chg >= 1:
                    score += SHAREHOLDING_SCORING["dii_increase_1pct_plus"]
                elif dii_chg > 0:
                    score += SHAREHOLDING_SCORING["dii_increase_0_1pct"]
                elif dii_chg == 0:
                    score += SHAREHOLDING_SCORING["dii_stable"]
                else:
                    score += SHAREHOLDING_SCORING["dii_decrease_1pct_plus"]

        # --- Absolute promoter level ---
        if promo is not None:
            if promo >= 70:
                score += SHAREHOLDING_SCORING["promoter_above_70pct"]
            elif promo >= 50:
                score += SHAREHOLDING_SCORING["promoter_50_70pct"]
            elif promo >= 30:
                score += SHAREHOLDING_SCORING["promoter_30_50pct"]
            # below 30% → 0 bonus

        return max(-20, score)   # allow negative (promoter selling is a real penalty)

    def _calculate_fii_score(self, snapshots: List[Dict]) -> float:
        """Calculate FII scoring (0-100) using change direction + absolute holding level."""
        if not snapshots:
            return 0

        latest = snapshots[0]
        fii_current = float(latest.get("fii_holding_percent") or 0)
        fii_prev_raw = snapshots[-1].get("fii_holding_percent") if len(snapshots) > 1 else None
        # Only treat prev as known if it was explicitly stored (not NULL).
        # NULL means data wasn't available yet — don't confuse with a real 0%.
        fii_prev_known = fii_prev_raw is not None
        fii_prev = float(fii_prev_raw) if fii_prev_known else fii_current

        score = 0

        # --- Change-based scoring (existing) ---
        if fii_current == 0 and (not fii_prev_known or fii_prev == 0):
            # No FII data / zero holding — give no points; fii_below_5pct
            # absolute tier will add 0 anyway, so leave score at 0.
            score = 0
        else:
            fii_change = (fii_current - fii_prev) if fii_prev_known else 0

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

            # Re-entry bonus: only if prev was a real 0 (not missing data)
            if fii_prev_known and fii_prev == 0 and fii_current > 0:
                score += FII_SCORING["reentry_bonus"]

        # --- Absolute FII holding level (new) ---
        # Higher FII ownership signals institutional validation
        if fii_current >= 30:
            score += FII_SCORING["fii_above_30pct"]
        elif fii_current >= 20:
            score += FII_SCORING["fii_20_to_30pct"]
        elif fii_current >= 10:
            score += FII_SCORING["fii_10_to_20pct"]
        elif fii_current >= 5:
            score += FII_SCORING["fii_5_to_10pct"]
        else:
            score += FII_SCORING["fii_below_5pct"]

        return max(0, min(100, score))

    def _calculate_governance_score(self, snapshots: List[Dict], symbol: str = None) -> float:
        """Calculate governance & BRSR score (0-100) with tiered dividend % of face value."""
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
            elif gov_score >= 70:  # raised from 60 — CIMG affirmation filings score 65 (neutral)
                score += GOVERNANCE_SCORING.get("governance_mid_bonus", 3)
            elif gov_score < 40:
                score += GOVERNANCE_SCORING.get("governance_low_penalty", -10)

        # --- Tiered RPT scoring (related_party_transactions in rupees from XBRL) ---
        rpt = latest.get("related_party_transactions") or 0
        if rpt:
            rpt_val = float(rpt)
            rpt_cr = rpt_val / 1_00_00_000  # rupees → crores
            if rpt_cr < 10:
                score += GOVERNANCE_SCORING["rpt_below_10cr"]
            elif rpt_cr < 100:
                score += GOVERNANCE_SCORING["rpt_10_to_100cr"]
            elif rpt_cr < 500:
                score += GOVERNANCE_SCORING["rpt_100_to_500cr"]
            else:
                score += GOVERNANCE_SCORING["rpt_above_500cr"]

        # Regulatory violations
        violations = latest.get("regulatory_violations") or 0
        if violations and int(violations) > 0:
            score += GOVERNANCE_SCORING["regulatory_violations_penalty"]

        # --- Dividend scoring as % of face value (de-duped: take MAX across all snapshots) ---
        # BSE and NSE both file the same dividend; take the highest parsed amount to avoid
        # counting it twice. Exclude boolean flag entries (dividend_announced == -1 exactly,
        # set by PIBM/AGM XBRL with no extracted amount) but include genuine sub-₹1 amounts.
        all_div_values = [
            float(s["dividend_announced"])
            for s in snapshots
            if s.get("dividend_announced")
            and float(s["dividend_announced"]) > 0
            and float(s["dividend_announced"]) != -1.0
        ]
        best_dividend = max(all_div_values) if all_div_values else 0

        if best_dividend > 0 and symbol:
            # Fetch face value from company_master
            face_value = None
            try:
                company = self.company_model.get_by_symbol(symbol)
                if company:
                    face_value = company.get("face_value")
                    if face_value:
                        face_value = float(face_value)
            except Exception:
                face_value = None

            if face_value and face_value > 0:
                div_pct = (best_dividend / face_value) * 100  # % of face value
                if div_pct >= 500:
                    score += GOVERNANCE_SCORING["dividend_pct_above_500"]
                elif div_pct >= 200:
                    score += GOVERNANCE_SCORING["dividend_pct_200_to_500"]
                elif div_pct >= 50:
                    score += GOVERNANCE_SCORING["dividend_pct_50_to_200"]
                else:
                    score += GOVERNANCE_SCORING["dividend_pct_below_50"]
            else:
                # face_value unknown — fall back to token score for any declared dividend
                score += GOVERNANCE_SCORING["dividend_pct_below_50"]

        # Corporate action bonus (order wins, fund raising, dividend, etc.)
        # Apply pub_date decay so old corporate actions don't inflate governance score.
        corp_action = latest.get("corporate_action") or ""
        if corp_action:
            action_lower = corp_action.lower()
            _corp_decay = latest.get("_decay_weight", 1.0)
            if "order win" in action_lower:
                # Tiered bonus based on the best order win filing_category across all snapshots.
                # This differentiates a ₹10,000Cr order from a ₹1Cr one.
                best_ow_score = 0
                for _s in snapshots:
                    if "order win" in (_s.get("filing_category") or "").lower():
                        fs = float(_s.get("filing_score") or 0)
                        if fs > best_ow_score:
                            best_ow_score = fs
                if best_ow_score >= ORDER_WIN_SCORES.get("above_1000cr", 95):
                    ow_bonus = 15
                elif best_ow_score >= ORDER_WIN_SCORES.get("100_to_1000cr", 90):
                    ow_bonus = 12
                elif best_ow_score >= ORDER_WIN_SCORES.get("10_to_100cr", 80):
                    ow_bonus = 8
                elif best_ow_score >= ORDER_WIN_SCORES.get("1_to_10cr", 70):
                    ow_bonus = 5
                else:
                    ow_bonus = GOVERNANCE_SCORING.get("positive_corporate_action_bonus", 5)
                score += ow_bonus * _corp_decay
            elif "fund raising" in action_lower or "dividend" in action_lower:
                score += GOVERNANCE_SCORING.get("positive_corporate_action_bonus", 5) * _corp_decay

        return max(0, min(100, score))

    @staticmethod
    def _base_category(cat: str) -> str:
        """Normalise to base category for dedup (split on ' - ')."""
        return cat.split(' - ', 1)[0].strip() if cat and ' - ' in cat else (cat or '')

    def _calculate_filing_score(self, snapshots: List[Dict]) -> float:
        """Calculate filing-based score from classified filings (0-100).
        De-duplicates BSE/NSE copies by keeping only the best score per base category."""
        if not snapshots:
            return 0

        # De-dup: BSE and NSE both file the same corporate event.  Group by
        # base category (e.g. "Dividend - Final (₹24/sh)" → "Dividend").
        # Track max RAW score and OLDEST (minimum) decay weight separately.
        # Using the oldest decay ensures a Day-2 duplicate (e.g. NSE filing
        # the same result a day after BSE) cannot reset the freshness clock —
        # the event is always aged from when it was FIRST seen.
        cat_raw: dict = {}    # base_category → max raw filing score
        cat_decay: dict = {}  # base_category → min (oldest) decay weight

        for s in snapshots:
            raw = s.get("filing_score")
            if not raw or float(raw) <= 0:
                continue
            base = self._base_category(s.get("filing_category", ""))
            raw_f = float(raw)
            decay = s.get("_decay_weight", 1.0)
            if base not in cat_raw or raw_f > cat_raw[base]:
                cat_raw[base] = raw_f
            # Keep oldest (lowest) decay — stale duplicates must not reset freshness
            if base not in cat_decay or decay < cat_decay[base]:
                cat_decay[base] = decay

        filing_scores = [cat_raw[b] * cat_decay[b] for b in cat_raw]
        if not filing_scores:
            return 0

        # Weighted average: best filing score + overall average (weights from config)
        best_score = max(filing_scores)
        avg_score = sum(filing_scores) / len(filing_scores)

        w_best = SIGNAL_SCORER_PARAMS["filing_blend_best_weight"]
        w_avg = SIGNAL_SCORER_PARAMS["filing_blend_avg_weight"]
        score = best_score * w_best + avg_score * w_avg

        return max(0, min(100, score))

    def _apply_timeline_weighting(self, base_score: float, symbol: str,
                                    daily_history: List[Dict] = None) -> float:
        """Apply cross-timeline weighting using both snapshots and archive data."""
        try:
            weighted_score = base_score

            # 7-day context from snapshots (still within raw retention window)
            recent_7day = self.snapshot_model.get_recent(symbol, hours=168)
            if recent_7day:
                week_buys = sum(s.get("insider_buys", 0) or 0 for s in recent_7day)
                if week_buys >= TIMELINE_THRESHOLDS["week_buy_threshold"]:
                    weighted_score += TIMELINE_THRESHOLDS["week_boost"] * TIMELINE_WEIGHTS["7_day"]

            # 30-day and 60-day context from archive_daily
            if daily_history:
                last_30 = [d for d in daily_history
                           if d.get("date") and (_now_ist().date() -
                               (d["date"] if hasattr(d["date"], 'year') else datetime.strptime(str(d["date"]), "%Y-%m-%d").date())).days <= 30]
                # Use all available daily history (up to 90 days)
                last_90 = daily_history

                # 30-day insider momentum from archive
                if last_30:
                    total_buys_30d = sum(int(d.get("insider_buy_count") or 0) for d in last_30)
                    total_sells_30d = sum(int(d.get("insider_sell_count") or 0) for d in last_30)
                    if total_buys_30d > total_sells_30d + TIMELINE_THRESHOLDS["month_net_buy_margin"]:
                        weighted_score += TIMELINE_THRESHOLDS["month_boost"] * TIMELINE_WEIGHTS["30_day"]

                # 90-day FII trend consistency from archive
                if len(last_90) >= 10:
                    fii_changes = [float(d.get("fii_change_daily") or 0) for d in last_90
                                   if d.get("fii_change_daily") is not None]
                    if fii_changes:
                        positive_days = sum(1 for c in fii_changes if c > 0)
                        if positive_days > len(fii_changes) * TIMELINE_THRESHOLDS["fii_positive_day_ratio"]:
                            weighted_score += TIMELINE_THRESHOLDS["fii_60day_boost"] * TIMELINE_WEIGHTS.get("90_day", 0.10)

            return min(100, weighted_score)
        except Exception as e:
            logger.warning(f"Error applying timeline weighting: {e}")
            return base_score

    def _calculate_price_score(self, symbol: str) -> float:
        """
        Calculate price-momentum score from NSE EOD data (raw 0-50).
        Returns 0 gracefully when fewer than 5 days of EOD history exist.

        Signals (max raw = 55):
          52W high proximity  → up to +12  (breakout zone confirmation)
          5-day price return  → up to +12  (momentum) / down to -10
          20-DMA comparison   → up to  +8  (trend filter)
          Volume surge        → up to +10  (single-day accumulation signal)
          Delivery %          → up to  +8  (genuine buying vs intraday noise)
          Volume trend        → up to  +5  (sustained multi-day accumulation)
          52W low proximity   →       -10  (under pressure)
        """
        try:
            rows = self.eod_model.get_recent(symbol, days=60)
            if len(rows) < 5:
                return 0

            latest = rows[0]
            close = latest.get("close_price") or 0
            if not close:
                return 0

            score = 0.0
            pm = PRICE_MOMENTUM_SCORING

            # ── 52-week high/low proximity ────────────────────────────────────
            w52h = latest.get("week52_high")
            w52l = latest.get("week52_low")
            if w52h and w52h > 0:
                pct_from_high = (w52h - close) / w52h * 100
                if pct_from_high <= 3:
                    score += pm["near_52w_high_3pct"]
                elif pct_from_high <= 10:
                    score += pm["near_52w_high_10pct"]
                elif pct_from_high <= 20:
                    score += pm["near_52w_high_20pct"]
            if w52l and w52l > 0:
                pct_from_low = (close - w52l) / w52l * 100
                if pct_from_low <= 5:
                    score += pm["near_52w_low_5pct"]

            # ── 5-day price return ────────────────────────────────────────────
            close_5d = rows[4].get("close_price") or 0
            if close_5d > 0:
                ret_5d = (close - close_5d) / close_5d * 100
                if ret_5d >= 8:
                    score += pm["return_5d_above_8pct"]
                elif ret_5d >= 4:
                    score += pm["return_5d_4_8pct"]
                elif ret_5d >= 2:
                    score += pm["return_5d_2_4pct"]
                elif ret_5d <= -8:
                    score += pm["return_5d_below_neg8"]
                elif ret_5d <= -4:
                    score += pm["return_5d_neg4_neg8"]

            # ── 20-day moving average comparison ─────────────────────────────
            closes_20d = [float(r["close_price"]) for r in rows[:20] if r.get("close_price")]
            if len(closes_20d) >= 10:
                dma20 = sum(closes_20d) / len(closes_20d)
                close_f = float(close)
                if close_f > dma20 * 1.02:
                    score += pm["above_20dma_2pct"]
                elif close_f > dma20:
                    score += pm["above_20dma"]
                elif close_f < dma20 * 0.95:
                    score += pm["below_20dma_5pct"]

            # ── Volume surge (today vs prior 20-day avg) ──────────────────────
            today_vol = latest.get("volume") or 0
            prior_vols = [r["volume"] for r in rows[1:21] if r.get("volume")]
            vol_ratio = 1.0
            if prior_vols and today_vol:
                avg_vol = sum(prior_vols) / len(prior_vols)
                if avg_vol > 0:
                    vol_ratio = today_vol / avg_vol
                    if vol_ratio >= 2.5:
                        score += pm["vol_surge_2_5x"]
                    elif vol_ratio >= 2.0:
                        score += pm["vol_surge_2x"]
                    elif vol_ratio >= 1.5:
                        score += pm["vol_surge_1_5x"]

            # ── Delivery % (genuine buying signal) ───────────────────────────
            deliv_pct = latest.get("delivery_pct")
            if deliv_pct is not None:
                if deliv_pct >= 65 and vol_ratio >= 1.5:
                    score += pm["high_delivery_on_surge"]
                elif deliv_pct >= 50:
                    score += pm["high_delivery"]

            # ── Sustained volume trend (5-day avg vs prior 20-day baseline) ──
            # Confirms persistent accumulation rather than a one-day spike.
            # Uses rows 0-4 (recent 5d) vs rows 5-24 (prior baseline) so
            # there is no overlap with the single-day vol_ratio above.
            vols_5d    = [r.get("volume") or 0 for r in rows[:5]   if r.get("volume")]
            vols_prior = [r.get("volume") or 0 for r in rows[5:25] if r.get("volume")]
            if len(vols_5d) >= 3 and len(vols_prior) >= 5:
                avg_5d    = sum(vols_5d)    / len(vols_5d)
                avg_prior = sum(vols_prior) / len(vols_prior)
                if avg_prior > 0:
                    trend_ratio = avg_5d / avg_prior
                    if trend_ratio >= 2.0:
                        score += pm["vol_trend_2x"]
                    elif trend_ratio >= 1.5:
                        score += pm["vol_trend_1_5x"]

            return max(-15.0, score)

        except Exception as e:
            logger.debug("Price momentum score failed for %s: %s", symbol, e)
            return 0


    # ========================================================================
    # HISTORICAL ADJUSTMENT (archive_daily + archive_weekly)
    # ========================================================================
    def _calculate_historical_adjustment(self, symbol: str,
                                          daily_history: List[Dict],
                                          weekly_history: List[Dict]) -> Dict:
        """
        Calculate a net score adjustment (-15 to +15) based on full archive history
        (up to 90 days daily, 26 weeks weekly).
        Returns dict with component adjustments and net_adjustment.
        """
        adj = {
            "fii_trend_adj": 0.0,
            "insider_trend_adj": 0.0,
            "filing_trend_adj": 0.0,
            "financial_trend_adj": 0.0,
            "net_adjustment": 0.0,
            "archive_days_available": len(daily_history),
            "archive_weeks_available": len(weekly_history),
        }

        if not daily_history:
            return adj

        # --- FII trend adjustment (max ±5) ---
        adj["fii_trend_adj"] = self._fii_trend_adjustment(daily_history)

        # --- Insider trend adjustment (max ±4) ---
        adj["insider_trend_adj"] = self._insider_trend_adjustment(daily_history)

        # --- Filing quality trend adjustment (max ±3) ---
        adj["filing_trend_adj"] = self._filing_trend_adjustment(daily_history)

        # --- Financial trend adjustment (max ±3) ---
        adj["financial_trend_adj"] = self._financial_trend_adjustment(daily_history, weekly_history)

        adj["net_adjustment"] = round(
            adj["fii_trend_adj"] + adj["insider_trend_adj"]
            + adj["filing_trend_adj"] + adj["financial_trend_adj"],
            2
        )
        # Clamp to ± historical_adj_max
        hist_max = SIGNAL_SCORER_PARAMS["historical_adj_max"]
        adj["net_adjustment"] = max(-hist_max, min(hist_max, adj["net_adjustment"]))

        return adj

    def _fii_trend_adjustment(self, daily_history: List[Dict]) -> float:
        """
        FII trend: sustained accumulation over 60 days → positive,
        sustained exit → negative.  Max ±5.
        """
        fii_records = [d for d in daily_history
                       if d.get("fii_holdings") is not None]
        if len(fii_records) < 5:
            return 0.0

        # Compare newest vs oldest FII holdings in the window
        # daily_history is ordered DESC (newest first)
        newest_fii = float(fii_records[0].get("fii_holdings") or 0)
        oldest_fii = float(fii_records[-1].get("fii_holdings") or 0)

        if oldest_fii == 0:
            return 0.0

        pct_change = ((newest_fii - oldest_fii) / oldest_fii) * 100

        # Count consecutive increasing weeks (streak)
        fii_changes = [float(d.get("fii_change_daily") or 0) for d in fii_records
                       if d.get("fii_change_daily") is not None]
        positive_streak = 0
        for c in fii_changes:
            if c > 0:
                positive_streak += 1
            else:
                break

        if pct_change >= 5:
            return 5.0  # Strong accumulation
        elif pct_change >= 2:
            return 3.0
        elif pct_change >= 0.5 and positive_streak >= 5:
            return 2.0  # Consistent mild accumulation
        elif pct_change <= -5:
            return -5.0  # Heavy exit
        elif pct_change <= -2:
            return -3.0
        return 0.0

    def _insider_trend_adjustment(self, daily_history: List[Dict]) -> float:
        """
        Insider trend: sustained buying pattern over 60 days → positive,
        sustained selling → negative.  Factors in both count and monetary value.
        Max ±4.
        """
        total_buys = sum(int(d.get("insider_buy_count") or 0) for d in daily_history)
        total_sells = sum(int(d.get("insider_sell_count") or 0) for d in daily_history)

        # Days with any insider buy activity
        buy_days = sum(1 for d in daily_history if int(d.get("insider_buy_count") or 0) > 0)

        # Aggregate value from archive (already summed per day, in rupees)
        total_buy_value = sum(float(d.get("insider_buy_value_total") or 0) for d in daily_history)
        total_sell_value = sum(float(d.get("insider_sell_value_total") or 0) for d in daily_history)
        buy_val_cr = total_buy_value / 1_00_00_000  # rupees → crores
        sell_val_cr = total_sell_value / 1_00_00_000

        if total_buys == 0 and total_sells == 0:
            return 0.0

        net_count = total_buys - total_sells
        net_value_cr = buy_val_cr - sell_val_cr

        # Score based on count + value together
        adj = 0.0

        # Count component (max ±2)
        if net_count >= 5 and buy_days >= 3:
            adj += 2.0
        elif net_count >= 3 and buy_days >= 2:
            adj += 1.5
        elif net_count >= 1:
            adj += 0.5
        elif net_count <= -5:
            adj -= 2.0
        elif net_count <= -2:
            adj -= 1.0

        # Value component (max ±2)
        if net_value_cr >= 100:
            adj += 2.0
        elif net_value_cr >= 50:
            adj += 1.5
        elif net_value_cr >= 10:
            adj += 1.0
        elif net_value_cr <= -100:
            adj -= 2.0
        elif net_value_cr <= -50:
            adj -= 1.5
        elif net_value_cr <= -10:
            adj -= 1.0

        return max(-4.0, min(4.0, adj))

    def _filing_trend_adjustment(self, daily_history: List[Dict]) -> float:
        """
        Filing trend: consistently high-quality filings over time → positive.
        Max ±3.
        """
        filing_days = [d for d in daily_history
                       if d.get("filing_count") and int(d.get("filing_count") or 0) > 0]

        if len(filing_days) < 3:
            return 0.0

        max_scores = [float(d.get("max_filing_score") or 0) for d in filing_days]
        avg_max = sum(max_scores) / len(max_scores)
        hq_threshold = SIGNAL_SCORER_PARAMS["filing_quality_threshold"]
        high_quality_days = sum(1 for s in max_scores if s >= hq_threshold)

        if avg_max >= 75 and high_quality_days >= 3:
            return 3.0  # Consistently excellent filings
        elif avg_max >= 60 and high_quality_days >= 2:
            return 1.5
        elif avg_max < 30:
            return -1.5  # Mostly noise filings
        return 0.0

    def _financial_trend_adjustment(self, daily_history: List[Dict],
                                     weekly_history: List[Dict]) -> float:
        """
        Financial trend: improving revenue/profit over archive window → positive.
        Max ±3.
        """
        # Use daily records with financial data
        fin_records = [d for d in daily_history
                       if d.get("avg_profit") is not None]

        if len(fin_records) < 5:
            # Fall back to weekly if daily doesn't have enough
            if weekly_history and len(weekly_history) >= 3:
                profits = [float(w.get("profit_avg") or 0) for w in weekly_history
                           if w.get("profit_avg") is not None]
                if len(profits) >= 3 and profits[0] > 0 and profits[-1] > 0:
                    growth = ((profits[0] - profits[-1]) / abs(profits[-1])) * 100
                    if growth >= 15:
                        return 3.0
                    elif growth >= 5:
                        return 1.5
                    elif growth <= -15:
                        return -3.0
            return 0.0

        # Compare recent half vs older half
        mid = len(fin_records) // 2
        recent_avg = sum(float(d.get("avg_profit") or 0) for d in fin_records[:mid]) / max(mid, 1)
        older_avg = sum(float(d.get("avg_profit") or 0) for d in fin_records[mid:]) / max(len(fin_records) - mid, 1)

        if older_avg == 0:
            return 0.0

        growth = ((recent_avg - older_avg) / abs(older_avg)) * 100

        if growth >= 20:
            return 3.0
        elif growth >= 10:
            return 1.5
        elif growth <= -20:
            return -3.0
        elif growth <= -10:
            return -1.5
        return 0.0

    @staticmethod
    def _calculate_growth(current: float, previous: float) -> float:
        """Calculate percentage growth"""
        if previous == 0:
            return 0
        return ((current - previous) / abs(previous)) * 100

    def generate_reasons(self, symbol: str, breakdown: Dict) -> Dict:
        """
        Generate human-readable business reason strings for each scoring component.
        Fetches recent snapshots internally so callers only need symbol + breakdown.
        Returns dict with keys: insider, financial, fii, governance, filing, historical,
        and insider_trades (list of individual trade dicts for display).
        """
        reasons: Dict = {}
        try:
            snapshots = self.snapshot_model.get_recent(symbol, hours=336)
            if not snapshots:
                empty = {k: "No recent data available" for k in
                         ("insider", "financial", "fii", "governance", "filing",
                          "historical", "price_momentum")}
                empty["insider_trades"] = []
                return empty

            latest = snapshots[0]

            # ── Insider ──────────────────────────────────────────────────────
            total_buys = sum(float(s.get("insider_buys") or 0) for s in snapshots)
            total_sells = sum(float(s.get("insider_sells") or 0) for s in snapshots)
            buy_val_cr = sum(float(s.get("insider_buy_value") or 0) for s in snapshots) / 1_00_00_000
            sell_val_cr = sum(float(s.get("insider_sell_value") or 0) for s in snapshots) / 1_00_00_000
            sentiment = (latest.get("insider_sentiment") or "").upper()

            ins_parts = []
            if total_buys > 0:
                v = f" worth \u20b9{buy_val_cr:.1f} Cr" if buy_val_cr >= 0.01 else ""
                ins_parts.append(f"{int(total_buys)} insider buy{'s' if total_buys > 1 else ''}{v}")
            if total_sells > 0:
                v = f" worth \u20b9{sell_val_cr:.1f} Cr" if sell_val_cr >= 0.01 else ""
                ins_parts.append(f"{int(total_sells)} insider sell{'s' if total_sells > 1 else ''}{v}")
            if "CEO" in sentiment or "CHAIRMAN" in sentiment:
                ins_parts.append("CEO / Chairman is buying")
            if not ins_parts:
                ins_parts.append("No insider activity found in recent filings")
            reasons["insider"] = "; ".join(ins_parts)

            # ── Insider trades — per-snapshot detail ─────────────────────────
            # Each snapshot with a buy or sell value becomes one trade row.
            # De-dupe by (title, direction) so BSE+NSE don't double-count.
            seen_trades: set = set()
            insider_trades = []
            for s in snapshots:
                bv = float(s.get("insider_buy_value") or 0)
                sv = float(s.get("insider_sell_value") or 0)
                bq = float(s.get("insider_buy_quantity") or 0)
                sq = float(s.get("insider_sell_quantity") or 0)
                title = (s.get("title") or "").strip()
                desc  = (s.get("description") or "").strip()
                date  = str(s.get("pub_date") or s.get("fetch_timestamp") or "")[:10]
                link  = (s.get("link") or "").strip()
                # Include snapshots that have non-zero buy or sell quantity/value
                for direction, qty, val in [("BUY", bq, bv), ("SELL", sq, sv)]:
                    if qty > 0 or val > 0:
                        key = (direction, title[:60])
                        if key in seen_trades:
                            continue
                        seen_trades.add(key)
                        val_cr = val / 1_00_00_000
                        insider_trades.append({
                            "direction": direction,
                            "qty": int(qty) if qty > 0 else None,
                            "value_cr": round(val_cr, 2) if val_cr >= 0.01 else None,
                            "title": title,
                            "description": desc[:200] if desc else "",
                            "date": date,
                            "link": link,
                        })
            reasons["insider_trades"] = insider_trades

            # ── Financial ────────────────────────────────────────────────────
            # Primary source: financial_results table (structured quarterly XML data).
            # This is always more reliable than snapshot fields which are auxiliary
            # and often empty. Snapshots are only used as fallback when the DB table
            # has no entry for the symbol.
            profit_cr  = 0.0
            revenue_cr = 0.0
            margin     = 0.0
            dte        = 0.0
            try:
                if symbol:
                    fin_db_row = self.fin_results_model.get_latest(symbol)
                    if fin_db_row:
                        profit_cr  = float(fin_db_row.get("net_profit") or 0)
                        revenue_cr = float(fin_db_row.get("revenue_operations") or 0)
                        margin     = float(fin_db_row.get("operating_margin") or 0)
                        dte        = float(fin_db_row.get("debt_to_equity") or 0)
            except Exception:
                pass
            # Fallback: snapshot fields (when financial_results has no row for this symbol)
            if not profit_cr and not revenue_cr:
                profit_cr  = float(latest.get("profit_crores") or 0)
                revenue_cr = float(latest.get("revenue_crores") or 0)
                margin     = margin or float(latest.get("operating_margin") or 0)
                dte        = dte or float(latest.get("debt_to_equity") or 0)

            fin_parts = []
            if profit_cr != 0:
                fin_parts.append(f"Net profit \u20b9{profit_cr:.0f} Cr")
            if revenue_cr != 0:
                fin_parts.append(f"Revenue \u20b9{revenue_cr:.0f} Cr")
            if margin > 0:
                fin_parts.append(f"Operating margin {margin:.1f}%")
            if dte > 0:
                fin_parts.append(f"Debt/Equity ratio {dte:.2f}")
            # ── Growth: prefer financial_results QoQ, fall back to snapshot trend ──
            fin_growth_added = False
            try:
                history = self.fin_results_model.get_last_n(symbol, n=5) if symbol else []
                if len(history) >= 2:
                    cur_pft  = float(history[0].get("net_profit") or 0)
                    prev_pft = float(history[1].get("net_profit") or 0)
                    cur_rev  = float(history[0].get("revenue_operations") or 0)
                    prev_rev = float(history[1].get("revenue_operations") or 0)
                    if cur_pft and prev_pft:
                        g = ((cur_pft - prev_pft) / abs(prev_pft)) * 100
                        arrow = "\u25b2" if g >= 0 else "\u25bc"
                        fin_parts.append(f"Profit {arrow}{abs(g):.0f}% QoQ")
                        fin_growth_added = True
                    if cur_rev and prev_rev:
                        g = ((cur_rev - prev_rev) / abs(prev_rev)) * 100
                        arrow = "\u25b2" if g >= 0 else "\u25bc"
                        fin_parts.append(f"Revenue {arrow}{abs(g):.0f}% QoQ")
                        fin_growth_added = True
            except Exception:
                pass
            if not fin_growth_added and len(snapshots) >= 3:
                prev_profit = float(snapshots[-1].get("profit_crores") or 0)
                if profit_cr != 0 and prev_profit != 0:
                    growth = ((profit_cr - prev_profit) / abs(prev_profit)) * 100
                    arrow = "\u25b2" if growth >= 0 else "\u25bc"
                    fin_parts.append(f"Profit {arrow}{abs(growth):.0f}% vs prior period")
            if not fin_parts:
                fin_parts.append("No financial data in recent snapshots")
            reasons["financial"] = "; ".join(fin_parts)

            # ── FII ──────────────────────────────────────────────────────────
            fii_curr = float(latest.get("fii_holding_percent") or 0)
            fii_prev_raw = snapshots[-1].get("fii_holding_percent") if len(snapshots) > 1 else None
            # Only report change/re-entry if historical value was actually stored (not NULL).
            # NULL means no data existed yet, not that FII held 0%.
            fii_prev_known = fii_prev_raw is not None
            fii_prev = float(fii_prev_raw) if fii_prev_known else fii_curr
            fii_change = (fii_curr - fii_prev) if fii_prev_known else 0

            fii_parts = []
            if fii_curr > 0:
                fii_parts.append(f"FII holds {fii_curr:.1f}% of shares")
            if fii_prev_known and abs(fii_change) >= 0.01:
                direction = "\u25b2 increased" if fii_change > 0 else "\u25bc decreased"
                fii_parts.append(f"Holding {direction} by {abs(fii_change):.2f}% in recent window")
            if fii_prev_known and fii_prev == 0 and fii_curr > 0:
                fii_parts.append("FII re-entry detected (was 0%)")
            if fii_curr == 0 and (not fii_prev_known or fii_prev == 0):
                fii_parts.append("No FII holding data available")
            reasons["fii"] = "; ".join(fii_parts) if fii_parts else "No FII data"

            # ── Governance ───────────────────────────────────────────────────
            brsr = float(latest.get("brsr_score") or 0)
            # De-dupe dividend: take MAX across all snapshots (BSE+NSE both file same dividend)
            all_divs = [float(s["dividend_announced"]) for s in snapshots
                        if s.get("dividend_announced") and float(s["dividend_announced"]) > 0]
            div = max(all_divs) if all_divs else 0
            rpt_cr = float(latest.get("related_party_transactions") or 0) / 1_00_00_000
            violations = int(latest.get("regulatory_violations") or 0)
            corp_action = (latest.get("corporate_action") or "").strip()

            gov_parts = []
            if brsr > 0:
                gov_parts.append(f"BRSR sustainability score {brsr:.0f}/100")
            if div > 0:
                # Show as % of face value if available
                try:
                    company = self.company_model.get_by_symbol(symbol)
                    fv = float(company.get("face_value") or 0) if company else 0
                except Exception:
                    fv = 0
                if fv > 0:
                    div_pct = (div / fv) * 100
                    gov_parts.append(f"Dividend \u20b9{div:.0f}/share ({div_pct:.0f}% of ₹{fv:.0f} face value)")
                else:
                    gov_parts.append(f"Dividend \u20b9{div:.0f}/share announced")
            if rpt_cr >= 0.1:
                gov_parts.append(f"Related-party transactions \u20b9{rpt_cr:.0f} Cr")
            if violations > 0:
                gov_parts.append(f"{violations} regulatory violation(s) on record")
            if corp_action:
                corp_lower = corp_action.lower()
                if "order win" in corp_lower:
                    # Show best order win category + description from filing_category
                    ow_snaps = [
                        (s.get("filing_category") or "",
                         float(s.get("filing_score") or 0),
                         s.get("description") or s.get("title") or "")
                        for s in snapshots
                        if "order win" in (s.get("filing_category") or "").lower()
                    ]
                    if ow_snaps:
                        best_ow = max(ow_snaps, key=lambda x: x[1])
                        ow_cat, ow_score, ow_desc = best_ow
                        ow_desc_short = (ow_desc[:80] + "...") if len(ow_desc) > 80 else ow_desc
                        gov_parts.append(
                            f"Order Win: {ow_cat} (score {ow_score:.0f}/100)"
                            + (f" — {ow_desc_short}" if ow_desc_short else "")
                        )
                    else:
                        gov_parts.append(f"Corporate action: {corp_action[:80]}")
                else:
                    gov_parts.append(f"Corporate action: {corp_action[:80]}")
            if not gov_parts:
                gov_parts.append("No governance data available")
            reasons["governance"] = "; ".join(gov_parts)

            # ── Filing ───────────────────────────────────────────────────────
            # Build a rich filing list; collect order wins separately for popup display.
            filing_snaps = [
                {
                    "category": s.get("filing_category") or "",
                    "score": float(s.get("filing_score") or 0),
                    "description": s.get("description") or s.get("title") or "",
                    "date": str(s.get("pub_date") or s.get("fetch_timestamp") or "")[:10],
                    "link": s.get("link") or "",
                }
                for s in snapshots
                if s.get("filing_score") and float(s.get("filing_score") or 0) > 0
            ]
            # Collect order wins de-duped by category (for popup rendering)
            order_wins: list = []
            _seen_ow_cats: set = set()
            for _fs in sorted(filing_snaps, key=lambda x: -x["score"]):
                if "order win" in _fs["category"].lower() and _fs["category"] not in _seen_ow_cats:
                    _seen_ow_cats.add(_fs["category"])
                    order_wins.append(_fs)
            reasons["order_wins"] = order_wins

            # Collect acquisitions / M&A filings de-duped by category
            acquisitions: list = []
            _seen_acq_cats: set = set()
            for _fs in sorted(filing_snaps, key=lambda x: -x["score"]):
                cat_lower = _fs["category"].lower()
                if ("acquisition" in cat_lower or "m&a" in cat_lower) and _fs["category"] not in _seen_acq_cats:
                    _seen_acq_cats.add(_fs["category"])
                    acquisitions.append(_fs)
            reasons["acquisitions"] = acquisitions

            filing_scores_list = [f["score"] for f in filing_snaps]
            if filing_scores_list:
                best = max(filing_scores_list)
                avg = sum(filing_scores_list) / len(filing_scores_list)
                n = len(filing_scores_list)
                fil_parts = [
                    f"{n} scored filing{'s' if n > 1 else ''}; "
                    f"Best score {best:.0f}/100, Average {avg:.0f}/100"
                ]
                for _ow in order_wins[:3]:
                    fil_parts.append(f"Order Win: {_ow['category']} ({_ow['score']:.0f}/100)")
                for _acq in acquisitions[:3]:
                    fil_parts.append(f"Acquisition: {_acq['category']} ({_acq['score']:.0f}/100)")
                reasons["filing"] = "; ".join(fil_parts)
            else:
                reasons["filing"] = "No significant filings scored in recent data"
                reasons["order_wins"] = []
                reasons["acquisitions"] = []

            # ── Price Momentum ───────────────────────────────────────────────
            try:
                eod_rows = self.eod_model.get_recent(symbol, days=60)
                if eod_rows and len(eod_rows) >= 5:
                    latest_eod = eod_rows[0]
                    close = float(latest_eod.get("close_price") or 0)
                    close_5d = float(eod_rows[4].get("close_price") or 1)
                    ret_5d = (close - close_5d) / close_5d * 100 if close_5d else 0
                    closes_20 = [float(r["close_price"]) for r in eod_rows[:20] if r.get("close_price")]
                    dma20 = sum(closes_20) / len(closes_20) if len(closes_20) >= 10 else None
                    vols = [r.get("volume") or 0 for r in eod_rows]
                    avg_vol = sum(vols[1:21]) / len(vols[1:21]) if vols[1:21] else 0
                    vol_ratio = float(vols[0]) / avg_vol if avg_vol > 0 and vols[0] else 1.0
                    # Sustained volume trend: 5-day avg vs prior baseline
                    vols_5d    = [v for v in vols[:5]   if v]
                    vols_prior = [v for v in vols[5:25] if v]
                    trend_ratio = 0.0
                    if len(vols_5d) >= 3 and len(vols_prior) >= 5:
                        avg_5d_trend  = sum(vols_5d) / len(vols_5d)
                        avg_prior_vol = sum(vols_prior) / len(vols_prior)
                        trend_ratio = avg_5d_trend / avg_prior_vol if avg_prior_vol > 0 else 0.0
                    deliv_pct = latest_eod.get("delivery_pct")
                    trade_date = str(latest_eod.get("trade_date") or "")[:10]
                    pm_parts = [f"Last EOD: {trade_date} | Close ₹{close:.1f}"]
                    if ret_5d >= 2:
                        pm_parts.append(f"5d return: +{ret_5d:.1f}%")
                    elif ret_5d <= -2:
                        pm_parts.append(f"5d return: {ret_5d:.1f}%")
                    if dma20:
                        diff = (close - dma20) / dma20 * 100
                        pm_parts.append(f"vs 20DMA: {diff:+.1f}%")
                    if vol_ratio >= 1.5:
                        pm_parts.append(f"Volume surge {vol_ratio:.1f}x avg (today)")
                    if trend_ratio >= 1.5:
                        pm_parts.append(f"Vol trend {trend_ratio:.1f}x (5d avg vs prior)")
                    if deliv_pct is not None:
                        deliv_val = float(deliv_pct)
                        deliv_hint = " (long-term buying)" if deliv_val >= 50 else " (mostly intraday)"
                        pm_parts.append(f"Delivery {deliv_val:.1f}%{deliv_hint}")
                    reasons["price_momentum"] = "; ".join(pm_parts)
                else:
                    reasons["price_momentum"] = "No EOD price data available yet"
            except Exception:
                reasons["price_momentum"] = "Price data unavailable"

            # ── Historical ───────────────────────────────────────────────────
            historical = breakdown.get("historical", {})
            days = historical.get("archive_days_available", 0)
            if days > 0:
                fii_adj = historical.get("fii_trend_adj", 0)
                ins_adj = historical.get("insider_trend_adj", 0)
                fil_adj = historical.get("filing_trend_adj", 0)
                fin_adj = historical.get("financial_trend_adj", 0)
                net_adj = historical.get("net_adjustment", 0)
                hist_parts = [f"Based on {days}-day archive"]
                if fii_adj > 0:
                    hist_parts.append(f"FII accumulating over 60d ({fii_adj:+.1f} pts)")
                elif fii_adj < 0:
                    hist_parts.append(f"FII exiting over 60d ({fii_adj:+.1f} pts)")
                if ins_adj > 0:
                    hist_parts.append(f"Sustained insider buying ({ins_adj:+.1f} pts)")
                elif ins_adj < 0:
                    hist_parts.append(f"Sustained insider selling ({ins_adj:+.1f} pts)")
                if fil_adj > 0:
                    hist_parts.append(f"Consistently strong filings ({fil_adj:+.1f} pts)")
                elif fil_adj < 0:
                    hist_parts.append(f"Mostly low-quality filings ({fil_adj:+.1f} pts)")
                if fin_adj > 0:
                    hist_parts.append(f"Improving financial trend ({fin_adj:+.1f} pts)")
                elif fin_adj < 0:
                    hist_parts.append(f"Declining financial trend ({fin_adj:+.1f} pts)")
                hist_parts.append(f"Net historical adjustment: {net_adj:+.1f} pts")
                reasons["historical"] = "; ".join(hist_parts)
            else:
                reasons["historical"] = (
                    "No archive data yet — score based on real-time snapshots only"
                )

        except Exception as e:
            logger.warning(f"generate_reasons failed for {symbol}: {e}")
            for k in ("insider", "financial", "fii", "governance", "filing",
                      "historical", "price_momentum"):
                reasons.setdefault(k, "Error generating explanation")
            reasons.setdefault("insider_trades", [])
            reasons.setdefault("order_wins", [])
            reasons.setdefault("acquisitions", [])

        return reasons


class SignalClassifier:
    """Classify signals into BUY, SELL, HOLD"""

    @staticmethod
    def classify_signal(score: float, signal_thresholds: Dict, breakdown: Dict = None) -> Tuple[str, str]:
        """
        Classify score into signal type
        Returns: (signal_type, description)
        
        If no data is available (zero score with no snapshots), returns NO_DATA
        instead of incorrectly classifying as SELL.
        """
        # Check if this is a "no data" situation
        if breakdown is None:
            breakdown = {}
        
        snapshot_count = breakdown.get("snapshot_count", 0)
        has_no_data = score == 0 and snapshot_count == 0
        
        if has_no_data:
            return "NO_DATA", "Insufficient data - no recent activity"
        
        if score > signal_thresholds["strong_signal"]:
            return "BUY_STRONG", "Strong buy signal"
        elif score > signal_thresholds["buy_signal"]:
            return "BUY", "Buy signal detected"
        elif score > signal_thresholds["hold_signal"]:
            return "HOLD", "Hold - neutral signal"
        elif score > signal_thresholds["watch_signal"]:
            return "WATCH", "Watch carefully"
        else:
            return "SELL", "Sell or avoid"


class SignalExplainer:
    """Generate human-readable explanations for signals"""

    @staticmethod
    def explain_signal(symbol: str, score: float, scores_breakdown: Dict) -> str:
        """Generate explanation for signal including historical context"""
        explanation = f"Stock: {symbol} (Score: {score:.0f}/100)\n\n"

        explanation += "Signal Components:\n"
        explanation += f"  • Insider Trading: {scores_breakdown.get('insider', 0):.0f}/100\n"
        explanation += f"  • Financial Metrics: {scores_breakdown.get('financial', 0):.0f}/100\n"
        explanation += f"  • FII Activity: {scores_breakdown.get('fii', 0):.0f}/100\n"
        explanation += f"  • Governance: {scores_breakdown.get('governance', 0):.0f}/100\n"

        # Historical context
        historical = scores_breakdown.get("historical", {})
        if historical and historical.get("archive_days_available", 0) > 0:
            net_adj = historical.get("net_adjustment", 0)
            explanation += f"\nHistorical Adjustment: {net_adj:+.1f} pts ({historical['archive_days_available']}d archive)\n"
            if historical.get("fii_trend_adj", 0) != 0:
                explanation += f"  • FII 60d trend: {historical['fii_trend_adj']:+.1f}\n"
            if historical.get("insider_trend_adj", 0) != 0:
                explanation += f"  • Insider 60d trend: {historical['insider_trend_adj']:+.1f}\n"
            if historical.get("filing_trend_adj", 0) != 0:
                explanation += f"  • Filing quality trend: {historical['filing_trend_adj']:+.1f}\n"
            if historical.get("financial_trend_adj", 0) != 0:
                explanation += f"  • Financial trend: {historical['financial_trend_adj']:+.1f}\n"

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
        if historical.get("net_adjustment", 0) >= 5:
            explanation += "  [+] Strong 60-day historical trend support\n"
        elif historical.get("net_adjustment", 0) <= -5:
            explanation += "  [-] Weak 60-day historical trend\n"

        return explanation
