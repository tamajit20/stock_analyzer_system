"""
File Sync Engine
Detects file changes, tracks positions for incremental processing
"""

import hashlib
from pathlib import Path
from typing import Dict, List, Tuple, Optional
from datetime import datetime, timedelta, timezone
import logging

_IST = timezone(timedelta(hours=5, minutes=30))
def _now_ist(): return datetime.now(_IST).replace(tzinfo=None)

from database.models import DatabaseConnection, FileManifestModel

logger = logging.getLogger(__name__)


class FileFingerprinter:
    """Calculate and compare file fingerprints"""

    @staticmethod
    def calculate_md5(file_path: Path, chunk_size: int = 8192) -> str:
        """Calculate MD5 hash of file"""
        try:
            md5 = hashlib.md5()
            with open(file_path, "rb") as f:
                for chunk in iter(lambda: f.read(chunk_size), b""):
                    md5.update(chunk)
            return md5.hexdigest()
        except Exception as e:
            logger.error(f"Error calculating MD5 for {file_path}: {e}")
            return None

    @staticmethod
    def calculate_quick_hash(file_path: Path) -> str:
        """Quick hash based on size and first/last bytes"""
        try:
            stat = file_path.stat()
            size = stat.st_size
            mtime = stat.st_mtime

            # Hash size + mtime for quick detection
            hash_input = f"{size}:{mtime}".encode()
            return hashlib.md5(hash_input).hexdigest()
        except Exception as e:
            logger.error(f"Error calculating quick hash for {file_path}: {e}")
            return None


class FileScanner:
    """Scan folders for files and detect changes"""

    def __init__(self, db: DatabaseConnection):
        self.db = db
        self.manifest_model = FileManifestModel(db)
        self.fingerprinter = FileFingerprinter()

    def scan_folder(self, folder_path: Path, pattern: str = "*") -> List[Path]:
        """Scan folder for files matching pattern"""
        try:
            if not folder_path.exists():
                logger.warning(f"Folder does not exist: {folder_path}")
                return []

            files = list(folder_path.glob(pattern))
            logger.debug(f"Found {len(files)} files in {folder_path}")
            return files
        except Exception as e:
            logger.error(f"Error scanning folder {folder_path}: {e}")
            return []

    def detect_file_changes(self, file_path: Path) -> Tuple[str, Optional[Dict]]:
        """
        Detect if file is NEW, UPDATED, or UNCHANGED
        Returns: (status, manifest_entry)
        """
        try:
            # Calculate current fingerprint
            current_hash = self.fingerprinter.calculate_md5(file_path)
            current_size = file_path.stat().st_size
            file_name = file_path.name

            # Check database
            manifest = self.manifest_model.get_by_path(str(file_path))

            if not manifest:
                # NEW file
                status = "NEW"
                logger.info(f"NEW file detected: {file_name}")
            else:
                # Compare hash
                if manifest["md5_hash"] == current_hash:
                    status = "UNCHANGED"
                    logger.debug(f"UNCHANGED file: {file_name}")
                else:
                    status = "UPDATED"
                    logger.info(f"UPDATED file detected: {file_name}")

            # Return status and manifest entry
            return status, manifest or {}
        except Exception as e:
            logger.error(f"Error detecting changes for {file_path}: {e}")
            return "ERROR", {}

    def update_manifest(
        self, file_path: Path, status: str, record_count: int = 0, new_records: int = 0
    ) -> int:
        """Update file manifest with current scan info"""
        try:
            current_hash = self.fingerprinter.calculate_md5(file_path)
            current_size = file_path.stat().st_size

            manifest_id = self.manifest_model.add_or_update(
                file_path=str(file_path),
                file_name=file_path.name,
                file_size=current_size,
                md5_hash=current_hash,
                status=status,
                record_count=record_count,
            )
            logger.debug(f"Manifest updated for: {file_path.name}")
            return manifest_id
        except Exception as e:
            logger.error(f"Error updating manifest for {file_path}: {e}")
            return None


class IncrementalFileReader:
    """Read only new content from growing files"""

    def __init__(self, db: DatabaseConnection):
        self.db = db
        self.manifest_model = FileManifestModel(db)

    def get_new_lines(self, file_path: Path) -> Tuple[List[str], int]:
        """
        Get only new lines from file since last read
        Returns: (new_lines, current_position)
        """
        try:
            manifest = self.manifest_model.get_by_path(str(file_path))
            last_position = manifest.get("last_position", 0) if manifest else 0

            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                # Seek to last position
                if last_position > 0:
                    f.seek(last_position)

                # Read new lines
                new_lines = f.readlines()
                current_position = f.tell()

            logger.debug(f"Read {len(new_lines)} new lines from {file_path.name}")
            return new_lines, current_position
        except Exception as e:
            logger.error(f"Error reading incremental changes from {file_path}: {e}")
            return [], 0

    def update_position(self, file_path: Path, position: int):
        """Update last read position for file"""
        try:
            self.manifest_model.update_position(str(file_path), position)
            logger.debug(f"Position updated for {file_path.name}: {position}")
        except Exception as e:
            logger.error(f"Error updating position for {file_path}: {e}")


class FileSyncEngine:
    """Main file sync orchestrator"""

    def __init__(self, db: DatabaseConnection):
        self.db = db
        self.scanner = FileScanner(db)
        self.reader = IncrementalFileReader(db)

    def sync_files(self, sync_folders: List[Dict]) -> Dict:
        """
        Scan all folders and detect changes
        Returns: Summary of sync results
        """
        results = {
            "new_files": [],
            "updated_files": [],
            "unchanged_files": [],
            "total_records_extracted": 0,
            "start_time": _now_ist(),
        }

        try:
            for folder_config in sync_folders:
                if not folder_config.get("enabled", True):
                    continue

                folder_path = Path(folder_config["path"])
                pattern = folder_config.get("pattern", "*")

                logger.info(f"Syncing folder: {folder_config['name']}")

                # Scan folder
                files = self.scanner.scan_folder(folder_path, pattern)

                for file_path in files:
                    # Detect changes
                    status, manifest = self.scanner.detect_file_changes(file_path)

                    if status == "NEW":
                        results["new_files"].append(
                            {
                                "path": str(file_path),
                                "name": file_path.name,
                                "size": file_path.stat().st_size,
                            }
                        )
                    elif status == "UPDATED":
                        results["updated_files"].append(
                            {
                                "path": str(file_path),
                                "name": file_path.name,
                                "size": file_path.stat().st_size,
                            }
                        )
                    elif status == "UNCHANGED":
                        results["unchanged_files"].append(file_path.name)

            results["end_time"] = _now_ist()
            results["duration_seconds"] = (
                results["end_time"] - results["start_time"]
            ).total_seconds()

            logger.info(
                f"Sync complete: {len(results['new_files'])} new, "
                f"{len(results['updated_files'])} updated, "
                f"{len(results['unchanged_files'])} unchanged"
            )
            return results
        except Exception as e:
            logger.error(f"Error during file sync: {e}")
            raise

    def get_files_to_process(self, sync_folders: List[Dict]) -> List[Dict]:
        """Get list of NEW and UPDATED files to process"""
        results = self.sync_files(sync_folders)
        files_to_process = results["new_files"] + results["updated_files"]
        return files_to_process

    def get_new_content_incremental(self, file_path: Path) -> Tuple[List[str], int]:
        """Get only new lines from file"""
        return self.reader.get_new_lines(file_path)

    def update_file_position(self, file_path: Path, position: int):
        """Update position marker for incremental file"""
        self.reader.update_position(file_path, position)


class FileSyncStats:
    """Statistics about file sync operations"""

    def __init__(self, db: DatabaseConnection):
        self.db = db
        self.manifest_model = FileManifestModel(db)

    def get_sync_statistics(self) -> Dict:
        """Get overall sync statistics"""
        manifests = self.manifest_model.get_all()

        stats = {
            "total_files_tracked": len(manifests),
            "files_by_status": {},
            "total_records": 0,
            "last_sync_time": None,
        }

        for manifest in manifests:
            status = manifest["processing_status"]
            stats["files_by_status"][status] = stats["files_by_status"].get(status, 0) + 1
            stats["total_records"] += manifest["record_count"] or 0

            if manifest["last_sync_time"]:
                manifest_time = datetime.fromisoformat(manifest["last_sync_time"])
                if not stats["last_sync_time"] or manifest_time > stats["last_sync_time"]:
                    stats["last_sync_time"] = manifest_time

        return stats
