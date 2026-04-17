"""
De-duplication Engine
Prevents duplicate records in the database
"""

from typing import Dict, List, Any, Optional
from datetime import datetime
import hashlib
import logging

logger = logging.getLogger(__name__)


class DuplicateDetector:
    """Detect duplicate records"""

    def __init__(self, db_connection):
        self.db = db_connection
        self.in_memory_cache = set()

    def clear_cache(self):
        """Clear in-memory cache (usually at end of sync cycle)"""
        self.db_cache = set()
        logger.debug("In-memory duplicate cache cleared")

    def _generate_record_key(self, record_type: str, data: Dict) -> str:
        """Generate unique key for record"""
        if record_type == "RSS":
            # For RSS: title + pub_date
            key_data = f"{data.get('title', '')}||{data.get('pub_date', '')}"
        elif record_type == "XBRL":
            # For XBRL: symbol + period + metric
            key_data = f"{data.get('symbol', '')}||{data.get('period', '')}||{data.get('metric_type', '')}"
        elif record_type == "SNAPSHOT":
            # For snapshots: symbol + timestamp
            key_data = f"{data.get('symbol', '')}||{data.get('timestamp', '')}"
        else:
            # Generic: use all values
            key_data = str(sorted(data.items()))

        # Hash the key
        return hashlib.md5(key_data.encode()).hexdigest()

    def check_in_memory(self, record_type: str, data: Dict) -> bool:
        """Check if record exists in in-memory cache"""
        key = self._generate_record_key(record_type, data)
        if key in self.in_memory_cache:
            logger.debug(f"Duplicate detected in-memory (cache): {key[:8]}...")
            return True
        else:
            self.in_memory_cache.add(key)
            return False

    def check_database(self, record_type: str, data: Dict, db_model) -> bool:
        """Check if record exists in database"""
        try:
            if record_type == "RSS":
                sql = """
                    SELECT COUNT(*) as count FROM raw_rss_entries 
                    WHERE title = ? AND pub_date = ?
                """
                params = (data.get("title"), data.get("pub_date"))

            elif record_type == "SNAPSHOT":
                sql = """
                    SELECT COUNT(*) as count FROM raw_5min_snapshots 
                    WHERE symbol = ? AND fetch_timestamp = ?
                """
                params = (data.get("symbol"), data.get("timestamp"))

            else:
                # Generic fallback
                return False

            cursor = db_model.db.execute(sql, params)
            result = cursor.fetchone()
            count = result["count"] if result else 0

            if count > 0:
                logger.debug(f"Duplicate detected in database: {data}")
                return True

            return False
        except Exception as e:
            logger.warning(f"Error checking database for duplicates: {e}")
            return False


class DeduplicationEngine:
    """Main de-duplication orchestrator"""

    def __init__(self, db_connection):
        self.db = db_connection
        self.detector = DuplicateDetector(db_connection)

    def filter_duplicates(self, records: List[Dict], record_type: str, db_model) -> List[Dict]:
        """
        Filter out duplicate records
        Returns: List of unique records only
        """
        unique_records = []

        for record in records:
            # Check in-memory cache first (faster)
            if self.detector.check_in_memory(record_type, record):
                logger.debug(f"Skipping duplicate: {record}")
                continue

            # Check database (slower)
            if self.detector.check_database(record_type, record, db_model):
                logger.debug(f"Skipping duplicate: {record}")
                continue

            # Record is unique
            unique_records.append(record)

        logger.info(f"De-duplication: {len(records)} records -> {len(unique_records)} unique")
        return unique_records

    def deduplicate_rss_entries(self, entries: List[Dict]) -> List[Dict]:
        """Deduplicate RSS feed entries"""
        from database.models import FileManifestModel

        db_model = FileManifestModel(self.db)
        return self.filter_duplicates(entries, "RSS", db_model)

    def deduplicate_snapshots(self, snapshots: List[Dict]) -> List[Dict]:
        """Deduplicate snapshots"""
        from database.models import SnapshotModel

        db_model = SnapshotModel(self.db)
        return self.filter_duplicates(snapshots, "SNAPSHOT", db_model)

    def clear_session_cache(self):
        """Clear in-memory cache (call at end of sync cycle)"""
        self.detector.clear_cache()
        logger.info("De-duplication cache cleared")


class DuplicationStats:
    """Track de-duplication statistics"""

    def __init__(self):
        self.total_records_processed = 0
        self.total_duplicates_found = 0
        self.duplicates_by_source = {}

    def record_duplicate(self, source: str):
        """Record that a duplicate was found"""
        self.total_duplicates_found += 1
        self.duplicates_by_source[source] = self.duplicates_by_source.get(source, 0) + 1

    def record_processed(self, count: int):
        """Record records processed"""
        self.total_records_processed += count

    def get_summary(self) -> Dict:
        """Get de-duplication summary"""
        return {
            "total_processed": self.total_records_processed,
            "total_duplicates": self.total_duplicates_found,
            "duplicates_by_source": self.duplicates_by_source,
            "unique_records": self.total_records_processed - self.total_duplicates_found,
            "duplicate_percentage": (
                (self.total_duplicates_found / self.total_records_processed * 100)
                if self.total_records_processed > 0
                else 0
            ),
        }

    def __str__(self) -> str:
        summary = self.get_summary()
        return (
            f"De-duplication Stats:\n"
            f"  Total Processed: {summary['total_processed']}\n"
            f"  Duplicates Found: {summary['total_duplicates']} "
            f"({summary['duplicate_percentage']:.1f}%)\n"
            f"  Unique Records: {summary['unique_records']}\n"
            f"  By Source: {summary['duplicates_by_source']}"
        )
