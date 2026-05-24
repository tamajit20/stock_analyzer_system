"""
Alert System
Send notifications for buy signals via multiple channels
"""

from typing import Dict, List, Optional
from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path

_IST = timezone(timedelta(hours=5, minutes=30))
def _now_ist(): return datetime.now(_IST).replace(tzinfo=None)

logger = logging.getLogger(__name__)


class AlertManager:
    """Main alert orchestrator"""

    def __init__(self, config: Dict, db_connection):
        self.config = config
        self.db = db_connection
        self.email_handler = EmailAlertHandler(config)
        self.dashboard_handler = DashboardAlertHandler(config)
        self.sms_handler = SMSAlertHandler(config)

    def send_alert(
        self,
        symbol: str,
        score: float,
        signal_type: str,
        explanation: str,
        signal_id: int = None,
    ) -> Dict:
        """
        Send alert via enabled channels
        Returns: status dict with results per channel
        """
        if not self.config.get("enabled_channels"):
            return {"symbol": symbol, "channels_sent": [], "skipped": "alerts_disabled"}
        results = {
            "symbol": symbol,
            "score": score,
            "signal_type": signal_type,
            "channels_sent": [],
            "channels_failed": [],
            "timestamp": _now_ist(),
        }

        enabled_channels = self.config.get("enabled_channels", [])

        # Dashboard alert
        if "dashboard" in enabled_channels:
            try:
                self.dashboard_handler.send(symbol, score, signal_type, explanation)
                results["channels_sent"].append("dashboard")
                logger.info(f"Dashboard alert sent for {symbol}")
            except Exception as e:
                logger.error(f"Dashboard alert failed: {e}")
                results["channels_failed"].append("dashboard")

        # Email alert
        if "email" in enabled_channels and self.config.get("email", {}).get("enabled"):
            try:
                self.email_handler.send(symbol, score, signal_type, explanation)
                results["channels_sent"].append("email")
                logger.info(f"Email alert sent for {symbol}")
            except Exception as e:
                logger.error(f"Email alert failed: {e}")
                results["channels_failed"].append("email")

        # SMS alert (only for strong signals)
        if (
            "sms" in enabled_channels
            and self.config.get("sms", {}).get("enabled")
            and score > 85
        ):
            try:
                self.sms_handler.send(symbol, score, signal_type)
                results["channels_sent"].append("sms")
                logger.info(f"SMS alert sent for {symbol}")
            except Exception as e:
                logger.error(f"SMS alert failed: {e}")
                results["channels_failed"].append("sms")

        return results


class DashboardAlertHandler:
    """Handle dashboard notifications"""

    def __init__(self, config: Dict):
        self.config = config
        self.alerts_file = Path("logs") / "alerts_dashboard.txt"

    def send(self, symbol: str, score: float, signal_type: str, explanation: str):
        """Send dashboard alert"""
        alert_message = f"""
{'='*60}
🔔 ALERT: {signal_type}
{'='*60}
Stock: {symbol}
Score: {score:.0f}/100
Time: {_now_ist().strftime('%Y-%m-%d %H:%M:%S')}

{explanation}
{'='*60}
"""
        # Log to dashboard file
        try:
            with open(self.alerts_file, "a") as f:
                f.write(alert_message)
            logger.debug(f"Dashboard alert logged to {self.alerts_file}")
        except Exception as e:
            logger.warning(f"Could not write to dashboard file: {e}")

        # Print to console
        print(alert_message)


class EmailAlertHandler:
    """Handle email notifications"""

    def __init__(self, config: Dict):
        self.config = config
        self.enabled = config.get("email", {}).get("enabled", False)
        self.recipients = config.get("email", {}).get("recipients", [])

    def send(self, symbol: str, score: float, signal_type: str, explanation: str):
        """Send email alert"""
        if not self.enabled or not self.recipients:
            logger.warning("Email alerts not configured")
            return

        subject = f"🔔 STOCK ALERT: {signal_type} - {symbol} ({score:.0f}/100)"

        body = f"""
Stock Analyzer System Alert
{'='*50}

SIGNAL TYPE: {signal_type}
STOCK: {symbol}
SCORE: {score:.0f}/100
TIME: {_now_ist().strftime('%Y-%m-%d %H:%M:%S')}

DETAILS:
{explanation}

{'='*50}
Stock Analyzer System v1.0
        """

        # For now, just log the email (implement SMTP later if needed)
        logger.info(f"Email alert prepared: {subject}")
        logger.info(f"Recipients: {', '.join(self.recipients)}")
        logger.info(f"Body:\n{body}")

        # TODO: Implement actual SMTP sending when email credentials available
        # For now, save to file
        email_file = Path("logs") / f"email_alerts_{_now_ist().strftime('%Y%m%d')}.txt"
        try:
            with open(email_file, "a") as f:
                f.write(f"\n\nTo: {', '.join(self.recipients)}\nSubject: {subject}\n\n{body}\n")
            logger.info(f"Email logged to {email_file}")
        except Exception as e:
            logger.warning(f"Could not log email: {e}")


class SMSAlertHandler:
    """Handle SMS notifications"""

    def __init__(self, config: Dict):
        self.config = config
        self.enabled = config.get("sms", {}).get("enabled", False)
        self.recipient = config.get("sms", {}).get("recipient")
        self.provider = config.get("sms", {}).get("provider", "twilio")

    def send(self, symbol: str, score: float, signal_type: str):
        """Send SMS alert"""
        if not self.enabled or not self.recipient:
            logger.warning("SMS alerts not configured")
            return

        message = f"📱 STOCK ALERT: {symbol} - {signal_type} (Score {score:.0f}/100)"

        logger.info(f"SMS alert prepared to {self.recipient}: {message}")

        # TODO: Implement actual SMS sending (Twilio, AWS SNS, etc.)
        # For now, just log
        sms_file = Path("logs") / f"sms_alerts_{_now_ist().strftime('%Y%m%d')}.txt"
        try:
            with open(sms_file, "a") as f:
                f.write(f"\n{_now_ist().isoformat()} -> {self.recipient}: {message}\n")
            logger.info(f"SMS logged to {sms_file}")
        except Exception as e:
            logger.warning(f"Could not log SMS: {e}")


class AlertFilter:
    """Filter alerts to prevent spam"""

    def __init__(self, config: Dict):
        self.config = config
        self.daily_alerts = []
        self.max_per_day = config.get("max_alerts_per_day", 10)
        self.min_per_day = config.get("min_alerts_per_day", 1)

    def should_send_alert(self, symbol: str) -> bool:
        """Determine if alert should be sent"""
        # Check if already alerted today for this stock
        today = _now_ist().date()
        daily_symbols = [
            a["symbol"] for a in self.daily_alerts if a["date"] == today
        ]

        if symbol in daily_symbols:
            logger.debug(f"Alert already sent today for {symbol}, skipping")
            return False

        # Check daily limit
        daily_count = len([a for a in self.daily_alerts if a["date"] == today])
        if daily_count >= self.max_per_day:
            logger.warning(f"Daily alert limit reached ({self.max_per_day})")
            return False

        return True

    def record_alert(self, symbol: str):
        """Record that alert was sent"""
        self.daily_alerts.append({
            "symbol": symbol,
            "date": _now_ist().date(),
            "time": _now_ist(),
        })

    def get_stats(self) -> Dict:
        """Get alert statistics"""
        today = _now_ist().date()
        today_alerts = [a for a in self.daily_alerts if a["date"] == today]
        return {
            "alerts_today": len(today_alerts),
            "unique_stocks": len(set(a["symbol"] for a in today_alerts)),
            "capacity_remaining": self.max_per_day - len(today_alerts),
        }


class AlertLogger:
    """Log all alerts for auditing & accuracy tracking"""

    def __init__(self, db_connection):
        self.db = db_connection

    def log_alert(
        self,
        symbol: str,
        signal_id: int,
        alert_type: str,
        score: float,
        channel: str,
        status: str = "SENT",
    ):
        """Log alert to database"""
        try:
            from database.models import AlertModel

            alert_model = AlertModel(self.db)
            alert_model.add_alert(
                symbol=symbol,
                signal_id=signal_id,
                alert_type=alert_type,
                score=score,
                channel=channel,
                status=status,
            )
            logger.debug(f"Alert logged: {symbol} via {channel}")
        except Exception as e:
            logger.error(f"Error logging alert: {e}")

    def get_alert_statistics(self, days: int = 7) -> Dict:
        """Get alert statistics"""
        try:
            from database.models import AlertModel

            alert_model = AlertModel(self.db)
            return alert_model.get_today_alerts()
        except Exception as e:
            logger.error(f"Error getting alert statistics: {e}")
            return {}
