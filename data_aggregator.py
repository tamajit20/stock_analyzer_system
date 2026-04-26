"""
Data Aggregation Pipeline
Rolls up raw_5min_snapshots → daily → weekly → quarterly → annual archives.
Correlates RSS filings, insider trading, price data, and financial metrics by symbol.
"""

import logging
from datetime import datetime, date, timedelta
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class DataAggregator:
    """Aggregates raw snapshot data into tiered archive tables."""

    def __init__(self, db):
        """
        Args:
            db: SQLServerConnection (or DatabaseConnection shim) with execute/fetch_all/commit.
        """
        self.db = db

    # ========================================================================
    # DAILY AGGREGATION  (raw_5min_snapshots → archive_daily)
    # Runs at 1 AM, aggregates previous day
    # ========================================================================
    def aggregate_daily(self, target_date: date = None) -> Dict:
        """
        Aggregate raw snapshots for a single day into archive_daily.
        Produces one row per symbol per day.

        Args:
            target_date: The date to aggregate (default: yesterday).
        Returns:
            Dict with counts: inserted, skipped, errors.
        """
        if target_date is None:
            target_date = date.today() - timedelta(days=1)

        stats = {"date": str(target_date), "inserted": 0, "skipped": 0, "errors": 0}
        logger.info(f"Daily aggregation for {target_date}...")

        try:
            # Get all symbols that have data on that day
            sql_symbols = """
                SELECT DISTINCT symbol FROM raw_5min_snapshots
                WHERE CAST(fetch_timestamp AS DATE) = ?
            """
            rows = self.db.fetch_all(sql_symbols, (target_date,))
            symbols = [r["symbol"] for r in rows]

            if not symbols:
                logger.info(f"  No data for {target_date}")
                return stats

            for symbol in symbols:
                try:
                    # Check if already aggregated
                    existing = self.db.fetch_one(
                        "SELECT 1 FROM archive_daily WHERE symbol = ? AND date = ?",
                        (symbol, target_date),
                    )
                    if existing:
                        stats["skipped"] += 1
                        continue

                    # Aggregate metrics for this symbol on this day
                    agg = self.db.fetch_one(
                        """
                        SELECT
                            COUNT(*)                             AS snapshot_count,
                            AVG(revenue_crores)                  AS avg_revenue,
                            AVG(profit_crores)                   AS avg_profit,
                            AVG(eps)                             AS avg_eps,
                            SUM(ISNULL(insider_buys, 0))         AS insider_buy_count,
                            SUM(ISNULL(insider_sells, 0))        AS insider_sell_count,
                            SUM(ISNULL(insider_buys, 0))
                              + SUM(ISNULL(insider_sells, 0))    AS insider_activity,
                            SUM(ISNULL(insider_buy_value, 0))    AS insider_buy_value_total,
                            SUM(ISNULL(insider_sell_value, 0))   AS insider_sell_value_total,
                            MAX(fii_holding_percent)             AS fii_holdings,
                            MAX(corporate_action)                AS corporate_action,
                            MAX(dividend_ex_date)                AS dividend_ex_date
                        FROM raw_5min_snapshots
                        WHERE symbol = ? AND CAST(fetch_timestamp AS DATE) = ?
                        """,
                        (symbol, target_date),
                    )

                    # Calculate daily FII change (compare to previous day)
                    prev_fii = self.db.fetch_one(
                        """
                        SELECT TOP 1 fii_holdings FROM archive_daily
                        WHERE symbol = ? AND date < ?
                        ORDER BY date DESC
                        """,
                        (symbol, target_date),
                    )
                    fii_change = None
                    if prev_fii and prev_fii["fii_holdings"] and agg["fii_holdings"]:
                        fii_change = float(agg["fii_holdings"]) - float(prev_fii["fii_holdings"])

                    # Get filing stats for the day
                    filing_agg = self.db.fetch_one(
                        """
                        SELECT
                            COUNT(*)                             AS filing_count,
                            MAX(filing_score)                    AS max_filing_score,
                            AVG(CAST(filing_score AS FLOAT))     AS avg_filing_score,
                            MAX(filing_category)                 AS top_filing_category
                        FROM raw_5min_snapshots
                        WHERE symbol = ? AND CAST(fetch_timestamp AS DATE) = ?
                          AND filing_category IS NOT NULL
                        """,
                        (symbol, target_date),
                    )

                    self.db.execute(
                        """
                        INSERT INTO archive_daily (
                            symbol, date,
                            avg_revenue, avg_profit, avg_eps,
                            insider_activity, insider_buy_count, insider_sell_count,
                            insider_buy_value_total, insider_sell_value_total,
                            fii_holdings, fii_change_daily,
                            corporate_action, dividend_ex_date,
                            filing_count, max_filing_score, avg_filing_score, top_filing_category
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            symbol, target_date,
                            agg["avg_revenue"], agg["avg_profit"], agg["avg_eps"],
                            agg["insider_activity"], agg["insider_buy_count"], agg["insider_sell_count"],
                            agg["insider_buy_value_total"], agg["insider_sell_value_total"],
                            agg["fii_holdings"], fii_change,
                            agg["corporate_action"], agg["dividend_ex_date"],
                            filing_agg["filing_count"] if filing_agg else 0,
                            filing_agg["max_filing_score"] if filing_agg else None,
                            filing_agg["avg_filing_score"] if filing_agg else None,
                            filing_agg["top_filing_category"] if filing_agg else None,
                        ),
                    )
                    stats["inserted"] += 1

                except Exception as e:
                    logger.error(f"  Error aggregating daily {symbol}/{target_date}: {e}")
                    stats["errors"] += 1

            self.db.commit()
            logger.info(
                f"  Daily: inserted={stats['inserted']}, skipped={stats['skipped']}, errors={stats['errors']}"
            )
        except Exception as e:
            logger.error(f"Daily aggregation failed: {e}")
            self.db.rollback()

        return stats

    def backfill_daily(self, days_back: int = 90) -> Dict:
        """Backfill daily aggregates for the last N days."""
        total = {"inserted": 0, "skipped": 0, "errors": 0}
        for i in range(days_back, 0, -1):
            d = date.today() - timedelta(days=i)
            s = self.aggregate_daily(d)
            total["inserted"] += s["inserted"]
            total["skipped"] += s["skipped"]
            total["errors"] += s["errors"]
        logger.info(f"Daily backfill complete: {total}")
        return total

    # ========================================================================
    # WEEKLY AGGREGATION  (archive_daily → archive_weekly)
    # Runs on Sundays at 2 AM, aggregates previous week (Mon–Sun)
    # ========================================================================
    def aggregate_weekly(self, week_end: date = None) -> Dict:
        """
        Aggregate daily data for a single week into archive_weekly.
        Week is Mon–Sun. Produces one row per symbol per week.

        Args:
            week_end: Sunday that ends the week (default: last Sunday).
        """
        if week_end is None:
            today = date.today()
            # Find last Sunday
            days_since_sunday = today.weekday() + 1  # Mon=0 → 1, Sun=6 → 7
            if days_since_sunday == 7:
                days_since_sunday = 0
            week_end = today - timedelta(days=days_since_sunday)

        week_start = week_end - timedelta(days=6)
        stats = {"week": f"{week_start} to {week_end}", "inserted": 0, "skipped": 0, "errors": 0}
        logger.info(f"Weekly aggregation for {week_start} to {week_end}...")

        try:
            symbols_rows = self.db.fetch_all(
                "SELECT DISTINCT symbol FROM archive_daily WHERE date BETWEEN ? AND ?",
                (week_start, week_end),
            )
            symbols = [r["symbol"] for r in symbols_rows]

            for symbol in symbols:
                try:
                    existing = self.db.fetch_one(
                        "SELECT 1 FROM archive_weekly WHERE symbol = ? AND week_end = ?",
                        (symbol, week_end),
                    )
                    if existing:
                        stats["skipped"] += 1
                        continue

                    agg = self.db.fetch_one(
                        """
                        SELECT
                            AVG(avg_revenue)                     AS revenue_avg,
                            AVG(avg_profit)                      AS profit_avg,
                            SUM(ISNULL(insider_buy_count, 0))    AS insider_buys_week,
                            SUM(ISNULL(insider_sell_count, 0))   AS insider_sells_week,
                            AVG(fii_holdings)                    AS fii_avg,
                            SUM(fii_change_daily)                AS fii_change_percent,
                            SUM(ISNULL(filing_count, 0))         AS filing_count_week,
                            MAX(max_filing_score)                AS max_filing_score_week,
                            AVG(avg_filing_score)                AS avg_filing_score_week
                        FROM archive_daily
                        WHERE symbol = ? AND date BETWEEN ? AND ?
                        """,
                        (symbol, week_start, week_end),
                    )

                    # Determine trends
                    revenue_trend = self._compute_trend(symbol, "avg_revenue", "archive_daily",
                                                        week_start, week_end)
                    profit_trend = self._compute_trend(symbol, "avg_profit", "archive_daily",
                                                       week_start, week_end)
                    insider_momentum = "BUY-HEAVY" if (agg["insider_buys_week"] or 0) > (agg["insider_sells_week"] or 0) * 2 \
                        else "SELL-HEAVY" if (agg["insider_sells_week"] or 0) > (agg["insider_buys_week"] or 0) * 2 \
                        else "BALANCED"
                    fii_trend = "ACCUMULATING" if (agg["fii_change_percent"] or 0) > 0.5 \
                        else "EXITING" if (agg["fii_change_percent"] or 0) < -0.5 \
                        else "STABLE"

                    self.db.execute(
                        """
                        INSERT INTO archive_weekly (
                            symbol, week_start, week_end,
                            revenue_avg, revenue_trend, profit_avg, profit_trend,
                            insider_buys_week, insider_sells_week, insider_momentum,
                            fii_change_percent, fii_trend,
                            filing_count_week, max_filing_score_week, avg_filing_score_week
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            symbol, week_start, week_end,
                            agg["revenue_avg"], revenue_trend,
                            agg["profit_avg"], profit_trend,
                            agg["insider_buys_week"], agg["insider_sells_week"], insider_momentum,
                            agg["fii_change_percent"], fii_trend,
                            agg["filing_count_week"], agg["max_filing_score_week"],
                            agg["avg_filing_score_week"],
                        ),
                    )
                    stats["inserted"] += 1

                except Exception as e:
                    logger.error(f"  Error aggregating weekly {symbol}/{week_end}: {e}")
                    stats["errors"] += 1

            self.db.commit()
            logger.info(
                f"  Weekly: inserted={stats['inserted']}, skipped={stats['skipped']}, errors={stats['errors']}"
            )
        except Exception as e:
            logger.error(f"Weekly aggregation failed: {e}")
            self.db.rollback()

        return stats

    # ========================================================================
    # QUARTERLY AGGREGATION  (archive_weekly → archive_quarterly)
    # Runs on 1st of Jan/Apr/Jul/Oct, aggregates previous quarter
    # ========================================================================
    def aggregate_quarterly(self, fiscal_year: int = None, quarter: str = None) -> Dict:
        """
        Aggregate weekly data for one quarter into archive_quarterly.
        Indian fiscal year: Q1=Apr-Jun, Q2=Jul-Sep, Q3=Oct-Dec, Q4=Jan-Mar.

        Args:
            fiscal_year: e.g. 2026 means FY 2025-26.
            quarter: 'Q1','Q2','Q3','Q4'. Default: previous quarter.
        """
        if fiscal_year is None or quarter is None:
            fiscal_year, quarter = self._previous_quarter()

        q_start, q_end = self._quarter_dates(fiscal_year, quarter)
        stats = {"period": f"FY{fiscal_year} {quarter}", "inserted": 0, "skipped": 0, "errors": 0}
        logger.info(f"Quarterly aggregation for FY{fiscal_year} {quarter} ({q_start} to {q_end})...")

        try:
            symbols_rows = self.db.fetch_all(
                "SELECT DISTINCT symbol FROM archive_weekly WHERE week_end BETWEEN ? AND ?",
                (q_start, q_end),
            )
            symbols = [r["symbol"] for r in symbols_rows]

            for symbol in symbols:
                try:
                    existing = self.db.fetch_one(
                        "SELECT 1 FROM archive_quarterly WHERE symbol = ? AND fiscal_year = ? AND quarter = ?",
                        (symbol, fiscal_year, quarter),
                    )
                    if existing:
                        stats["skipped"] += 1
                        continue

                    agg = self.db.fetch_one(
                        """
                        SELECT
                            AVG(revenue_avg)                  AS revenue,
                            AVG(profit_avg)                   AS profit,
                            SUM(ISNULL(insider_buys_week, 0)) AS total_insider_buys,
                            SUM(ISNULL(insider_sells_week,0)) AS total_insider_sells,
                            AVG(fii_change_percent)           AS avg_fii_change,
                            SUM(ISNULL(filing_count_week, 0)) AS filing_count_qtr,
                            MAX(max_filing_score_week)        AS max_filing_score_qtr,
                            AVG(avg_filing_score_week)        AS avg_filing_score_qtr
                        FROM archive_weekly
                        WHERE symbol = ? AND week_end BETWEEN ? AND ?
                        """,
                        (symbol, q_start, q_end),
                    )

                    # Get previous quarter for growth calculation
                    prev_fy, prev_q = self._previous_quarter_of(fiscal_year, quarter)
                    prev = self.db.fetch_one(
                        "SELECT revenue, profit FROM archive_quarterly WHERE symbol = ? AND fiscal_year = ? AND quarter = ?",
                        (symbol, prev_fy, prev_q),
                    )
                    # Same quarter previous year for YoY
                    yoy = self.db.fetch_one(
                        "SELECT revenue, profit FROM archive_quarterly WHERE symbol = ? AND fiscal_year = ? AND quarter = ?",
                        (symbol, fiscal_year - 1, quarter),
                    )

                    rev_growth_qoq = self._pct_change(prev["revenue"] if prev else None, agg["revenue"])
                    rev_growth_yoy = self._pct_change(yoy["revenue"] if yoy else None, agg["revenue"])
                    pft_growth_qoq = self._pct_change(prev["profit"] if prev else None, agg["profit"])
                    pft_growth_yoy = self._pct_change(yoy["profit"] if yoy else None, agg["profit"])

                    insider_sentiment = "BUY-HEAVY" if (agg["total_insider_buys"] or 0) > (agg["total_insider_sells"] or 0) * 1.5 \
                        else "SELL-HEAVY" if (agg["total_insider_sells"] or 0) > (agg["total_insider_buys"] or 0) * 1.5 \
                        else "NEUTRAL"
                    fii_entry_exit = "ENTRY" if (agg["avg_fii_change"] or 0) > 0.3 \
                        else "EXIT" if (agg["avg_fii_change"] or 0) < -0.3 \
                        else "HOLD"

                    self.db.execute(
                        """
                        INSERT INTO archive_quarterly (
                            symbol, fiscal_year, quarter, quarter_start, quarter_end,
                            revenue, revenue_growth_qoq, revenue_growth_yoy,
                            profit, profit_growth_qoq, profit_growth_yoy,
                            insider_sentiment, fii_entry_exit,
                            filing_count_qtr, max_filing_score_qtr, avg_filing_score_qtr
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            symbol, fiscal_year, quarter, q_start, q_end,
                            agg["revenue"], rev_growth_qoq, rev_growth_yoy,
                            agg["profit"], pft_growth_qoq, pft_growth_yoy,
                            insider_sentiment, fii_entry_exit,
                            agg["filing_count_qtr"], agg["max_filing_score_qtr"],
                            agg["avg_filing_score_qtr"],
                        ),
                    )
                    stats["inserted"] += 1

                except Exception as e:
                    logger.error(f"  Error aggregating quarterly {symbol}/{quarter}: {e}")
                    stats["errors"] += 1

            self.db.commit()
            logger.info(f"  Quarterly: {stats}")
        except Exception as e:
            logger.error(f"Quarterly aggregation failed: {e}")
            self.db.rollback()

        return stats

    # ========================================================================
    # ANNUAL AGGREGATION  (archive_quarterly → archive_annual)
    # Runs on April 1st, aggregates previous fiscal year
    # ========================================================================
    def aggregate_annual(self, fiscal_year: int = None) -> Dict:
        """
        Aggregate quarterly data for a fiscal year into archive_annual.
        Indian FY: April to March. FY2026 = Apr 2025 – Mar 2026.

        Args:
            fiscal_year: e.g. 2026. Default: previous fiscal year.
        """
        if fiscal_year is None:
            today = date.today()
            fiscal_year = today.year if today.month >= 4 else today.year - 1
            fiscal_year -= 1  # aggregate the *completed* fiscal year

        stats = {"fiscal_year": fiscal_year, "inserted": 0, "skipped": 0, "errors": 0}
        logger.info(f"Annual aggregation for FY{fiscal_year}...")

        try:
            symbols_rows = self.db.fetch_all(
                "SELECT DISTINCT symbol FROM archive_quarterly WHERE fiscal_year = ?",
                (fiscal_year,),
            )
            symbols = [r["symbol"] for r in symbols_rows]

            for symbol in symbols:
                try:
                    existing = self.db.fetch_one(
                        "SELECT 1 FROM archive_annual WHERE symbol = ? AND fiscal_year = ?",
                        (symbol, fiscal_year),
                    )
                    if existing:
                        stats["skipped"] += 1
                        continue

                    agg = self.db.fetch_one(
                        """
                        SELECT
                            SUM(revenue)   AS revenue,
                            SUM(profit)    AS profit,
                            AVG(eps)       AS eps
                        FROM archive_quarterly
                        WHERE symbol = ? AND fiscal_year = ?
                        """,
                        (symbol, fiscal_year),
                    )

                    # 3-year CAGR
                    rev_3yr_ago = self.db.fetch_one(
                        "SELECT SUM(revenue) AS revenue FROM archive_quarterly WHERE symbol = ? AND fiscal_year = ?",
                        (symbol, fiscal_year - 3),
                    )
                    pft_3yr_ago = self.db.fetch_one(
                        "SELECT SUM(profit) AS profit FROM archive_quarterly WHERE symbol = ? AND fiscal_year = ?",
                        (symbol, fiscal_year - 3),
                    )
                    rev_cagr = self._cagr(
                        rev_3yr_ago["revenue"] if rev_3yr_ago else None,
                        agg["revenue"], 3,
                    )
                    pft_cagr = self._cagr(
                        pft_3yr_ago["profit"] if pft_3yr_ago else None,
                        agg["profit"], 3,
                    )

                    # Get company info
                    co = self.db.fetch_one(
                        "SELECT sector, industry, market_cap_crores FROM company_master WHERE symbol = ?",
                        (symbol,),
                    )

                    self.db.execute(
                        """
                        INSERT INTO archive_annual (
                            symbol, fiscal_year,
                            revenue, revenue_cagr_3yr, profit, profit_cagr_3yr, eps,
                            sector, industry, market_cap_crores
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            symbol, fiscal_year,
                            agg["revenue"], rev_cagr,
                            agg["profit"], pft_cagr, agg["eps"],
                            co["sector"] if co else None,
                            co["industry"] if co else None,
                            co["market_cap_crores"] if co else None,
                        ),
                    )
                    stats["inserted"] += 1

                except Exception as e:
                    logger.error(f"  Error aggregating annual {symbol}/FY{fiscal_year}: {e}")
                    stats["errors"] += 1

            self.db.commit()
            logger.info(f"  Annual: {stats}")
        except Exception as e:
            logger.error(f"Annual aggregation failed: {e}")
            self.db.rollback()

        return stats

    # ========================================================================
    # RETENTION / CLEANUP
    # ========================================================================
    def cleanup_old_data(self, raw_days: int = 7, daily_days: int = 90, weekly_days: int = 180):
        """Enforce retention policies. Quarterly/annual are kept forever."""
        logger.info("Running retention cleanup...")
        deleted = {}

        try:
            cur = self.db.execute(
                "DELETE FROM raw_5min_snapshots WHERE fetch_timestamp < DATEADD(DAY, ?, SYSDATETIME())",
                (-raw_days,),
            )
            deleted["raw_snapshots"] = cur.rowcount

            cur = self.db.execute(
                "DELETE FROM archive_daily WHERE date < DATEADD(DAY, ?, CAST(SYSDATETIME() AS DATE))",
                (-daily_days,),
            )
            deleted["archive_daily"] = cur.rowcount

            cur = self.db.execute(
                "DELETE FROM archive_weekly WHERE week_end < DATEADD(DAY, ?, CAST(SYSDATETIME() AS DATE))",
                (-weekly_days,),
            )
            deleted["archive_weekly"] = cur.rowcount

            # Clean up past events from upcoming_events (separate table with its own lifecycle)
            from database.models_sqlserver import UpcomingEventsModel
            evt_model = UpcomingEventsModel(self.db)
            deleted["upcoming_events"] = evt_model.cleanup_past_events()

            self.db.commit()
            logger.info(f"  Retention cleanup: {deleted}")
        except Exception as e:
            logger.error(f"Retention cleanup failed: {e}")
            self.db.rollback()

        return deleted

    # ========================================================================
    # CORRELATION QUERIES — cross-table analysis by symbol
    # ========================================================================
    def get_stock_timeline(self, symbol: str) -> Dict:
        """
        Get a full correlated timeline for a stock across all tiers.
        This is the main correlation query — joins all archive tables by symbol.
        """
        result = {"symbol": symbol}

        # Latest raw filings (last 7 days)
        result["recent_filings"] = self.db.fetch_all(
            """
            SELECT TOP 20 title, description, filing_category, filing_score,
                   filing_content, fetch_timestamp, data_source
            FROM raw_5min_snapshots
            WHERE symbol = ?
            ORDER BY fetch_timestamp DESC
            """,
            (symbol,),
        )

        # Daily trend (last 90 days)
        result["daily_trend"] = self.db.fetch_all(
            """
            SELECT date, avg_revenue, avg_profit,
                   insider_buy_count, insider_sell_count,
                   fii_holdings, fii_change_daily,
                   filing_count, max_filing_score, top_filing_category
            FROM archive_daily
            WHERE symbol = ?
            ORDER BY date DESC
            """,
            (symbol,),
        )

        # Weekly trend (last 6 months)
        result["weekly_trend"] = self.db.fetch_all(
            """
            SELECT week_start, week_end,
                   revenue_avg, revenue_trend, profit_avg, profit_trend,
                   insider_buys_week, insider_sells_week, insider_momentum,
                   fii_change_percent, fii_trend,
                   filing_count_week, max_filing_score_week
            FROM archive_weekly
            WHERE symbol = ?
            ORDER BY week_end DESC
            """,
            (symbol,),
        )

        # Quarterly history (forever)
        result["quarterly_history"] = self.db.fetch_all(
            """
            SELECT fiscal_year, quarter, quarter_start, quarter_end,
                   revenue, revenue_growth_qoq, revenue_growth_yoy,
                   profit, profit_growth_qoq, profit_growth_yoy,
                   insider_sentiment, fii_entry_exit,
                   filing_count_qtr, max_filing_score_qtr
            FROM archive_quarterly
            WHERE symbol = ?
            ORDER BY fiscal_year DESC, quarter DESC
            """,
            (symbol,),
        )

        # Annual (forever)
        result["annual_history"] = self.db.fetch_all(
            """
            SELECT fiscal_year, revenue, revenue_cagr_3yr,
                   profit, profit_cagr_3yr, eps,
                   sector, industry, market_cap_crores
            FROM archive_annual
            WHERE symbol = ?
            ORDER BY fiscal_year DESC
            """,
            (symbol,),
        )

        return result

    def get_cross_stock_comparison(self, symbols: List[str], period: str = "weekly") -> List[Dict]:
        """Compare multiple stocks across the same time period."""
        if period == "daily":
            sql = """
                SELECT symbol, date,
                       avg_revenue, avg_profit,
                       insider_buy_count, insider_sell_count,
                       fii_holdings, filing_count, max_filing_score
                FROM archive_daily
                WHERE symbol IN ({placeholders})
                ORDER BY date DESC, symbol
            """
        else:
            sql = """
                SELECT symbol, week_start, week_end,
                       revenue_avg, profit_avg,
                       insider_buys_week, insider_sells_week, insider_momentum,
                       fii_change_percent, fii_trend,
                       filing_count_week, max_filing_score_week
                FROM archive_weekly
                WHERE symbol IN ({placeholders})
                ORDER BY week_end DESC, symbol
            """

        placeholders = ",".join(["?"] * len(symbols))
        sql = sql.replace("{placeholders}", placeholders)
        return self.db.fetch_all(sql, tuple(symbols))

    # ========================================================================
    # HELPERS
    # ========================================================================
    def _compute_trend(self, symbol: str, column: str, table: str,
                       period_start: date, period_end: date) -> str:
        """Compute UP/DOWN/FLAT trend for a metric over a period."""
        rows = self.db.fetch_all(
            f"SELECT [{column}] AS val FROM [{table}] WHERE symbol = ? AND date BETWEEN ? AND ? ORDER BY date",
            (symbol, period_start, period_end),
        )
        values = [float(r["val"]) for r in rows if r["val"] is not None]
        if len(values) < 2:
            return "INSUFFICIENT_DATA"
        first_half = sum(values[: len(values) // 2]) / max(len(values) // 2, 1)
        second_half = sum(values[len(values) // 2 :]) / max(len(values) - len(values) // 2, 1)
        if first_half == 0:
            return "FLAT"
        pct = (second_half - first_half) / abs(first_half) * 100
        if pct > 5:
            return "UP"
        elif pct < -5:
            return "DOWN"
        return "FLAT"

    @staticmethod
    def _pct_change(old_val, new_val) -> Optional[float]:
        """Percentage change, safe for None/zero."""
        if old_val is None or new_val is None:
            return None
        old_f, new_f = float(old_val), float(new_val)
        if old_f == 0:
            return None
        return round((new_f - old_f) / abs(old_f) * 100, 2)

    @staticmethod
    def _cagr(start_val, end_val, years: int) -> Optional[float]:
        """Compound Annual Growth Rate."""
        if start_val is None or end_val is None or years <= 0:
            return None
        s, e = float(start_val), float(end_val)
        if s <= 0 or e <= 0:
            return None
        return round(((e / s) ** (1 / years) - 1) * 100, 2)

    @staticmethod
    def _previous_quarter() -> Tuple[int, str]:
        """Get the previous quarter (Indian FY: Q1=Apr-Jun, Q2=Jul-Sep, Q3=Oct-Dec, Q4=Jan-Mar)."""
        today = date.today()
        m = today.month
        if m in (1, 2, 3):
            return today.year, "Q3"       # previous is Oct-Dec of same calendar year → FY = calendar year
        elif m in (4, 5, 6):
            return today.year, "Q4"       # previous is Jan-Mar → still FY = calendar year
        elif m in (7, 8, 9):
            return today.year + 1, "Q1"   # previous is Apr-Jun → FY advances by 1 (FY next year)
        else:
            return today.year + 1, "Q2"   # previous is Jul-Sep → FY next year

    @staticmethod
    def _previous_quarter_of(fy: int, q: str) -> Tuple[int, str]:
        """Quarter before (fy, q)."""
        seq = {"Q1": ("Q4", 0), "Q2": ("Q1", 0), "Q3": ("Q2", 0), "Q4": ("Q3", -1)}
        prev_q, fy_offset = seq[q]
        return fy + fy_offset, prev_q

    @staticmethod
    def _quarter_dates(fy: int, q: str) -> Tuple[date, date]:
        """
        Get start/end dates for a quarter in Indian fiscal year.
        FY2026 Q1 = Apr 2025 – Jun 2025
        FY2026 Q2 = Jul 2025 – Sep 2025
        FY2026 Q3 = Oct 2025 – Dec 2025
        FY2026 Q4 = Jan 2026 – Mar 2026
        """
        base_year = fy - 1  # FY2026 starts in calendar 2025
        if q == "Q1":
            return date(base_year, 4, 1), date(base_year, 6, 30)
        elif q == "Q2":
            return date(base_year, 7, 1), date(base_year, 9, 30)
        elif q == "Q3":
            return date(base_year, 10, 1), date(base_year, 12, 31)
        else:  # Q4
            return date(fy, 1, 1), date(fy, 3, 31)
