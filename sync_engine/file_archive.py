"""
File Archive Manager
Moves processed files to archive folder and manages file lifecycle
"""

import shutil
from pathlib import Path
from typing import Dict, List, Tuple, Optional
from datetime import datetime, timedelta, timezone
import logging

_IST = timezone(timedelta(hours=5, minutes=30))
def _now_ist(): return datetime.now(_IST).replace(tzinfo=None)

from database.models import DatabaseConnection, FileManifestModel

logger = logging.getLogger(__name__)


class FileArchiveManager:
    """Manage archiving of processed files"""

    def __init__(self, db: DatabaseConnection, archive_dir: Path):
        """
        Initialize archive manager

        Args:
            db: Database connection
            archive_dir: Directory where processed files will be moved
        """
        self.db = db
        self.manifest_model = FileManifestModel(db)
        self.archive_dir = Path(archive_dir)
        self.archive_dir.mkdir(exist_ok=True)
        
        # Create subdirectories for organization
        self.archive_by_date_dir = self.archive_dir / "by_date"
        self.archive_by_type_dir = self.archive_dir / "by_type"
        self.archive_failed_dir = self.archive_dir / "failed"
        
        for dir_path in [self.archive_by_date_dir, self.archive_by_type_dir, self.archive_failed_dir]:
            dir_path.mkdir(exist_ok=True)
        
        logger.info(f"Archive Manager initialized. Archive dir: {archive_dir}")

    def archive_file(self, file_path: Path, file_type: str = "unknown", 
                    status: str = "PROCESSED") -> Tuple[bool, Optional[Path], str]:
        """
        Move processed file to archive folder

        Args:
            file_path: Path to file to archive
            file_type: Type of file (RSS, XBRL, CSV, etc.)
            status: Processing status (PROCESSED, FAILED, DUPLICATE)

        Returns:
            (success: bool, archive_path: Path or None, message: str)
        """
        try:
            if not file_path.exists():
                msg = f"File not found: {file_path}"
                logger.warning(msg)
                return False, None, msg

            # Determine archive subdirectory
            # Use the source folder name (NSE, BSE, PIB, etc.) as a subfolder
            source_folder = file_path.parent.name  # e.g. "NSE", "BSE", "PIB"
            if status == "FAILED":
                archive_subdir = self.archive_failed_dir / source_folder
            else:
                # Archive by date: YYYY/MM/DD/<source_folder>
                today = _now_ist()
                archive_subdir = (
                    self.archive_by_date_dir /
                    today.strftime("%Y") /
                    today.strftime("%m") /
                    today.strftime("%d") /
                    source_folder
                )
            
            archive_subdir.mkdir(parents=True, exist_ok=True)

            # Add timestamp to filename to avoid conflicts
            timestamp = _now_ist().strftime("%H%M%S")
            file_stem = file_path.stem
            file_suffix = file_path.suffix
            archive_filename = f"{file_stem}_{timestamp}{file_suffix}"
            
            archive_path = archive_subdir / archive_filename

            # Copy file (keep original in source folder for RSS Feed Reader)
            shutil.copy2(str(file_path), str(archive_path))
            
            # Update database
            self.manifest_model.add_or_update(
                file_path=str(archive_path),
                file_name=archive_filename,
                file_size=archive_path.stat().st_size,
                md5_hash=self._calculate_md5(archive_path),
                status="ARCHIVED",
            )
            
            logger.info(f"Archived: {file_path.name} -> {archive_path.relative_to(self.archive_dir)}")
            return True, archive_path, f"Archived successfully to {archive_path}"

        except Exception as e:
            msg = f"Error archiving file: {str(e)}"
            logger.error(msg)
            return False, None, msg

    def archive_batch(self, file_paths: List[Path], file_type: str = "unknown") -> Dict:
        """
        Archive multiple files

        Args:
            file_paths: List of file paths to archive
            file_type: Type of files

        Returns:
            Dict with archive statistics
        """
        stats = {
            "total": len(file_paths),
            "successful": 0,
            "failed": 0,
            "archived_paths": [],
            "errors": []
        }

        for file_path in file_paths:
            try:
                success, archive_path, message = self.archive_file(file_path, file_type)
                if success:
                    stats["successful"] += 1
                    stats["archived_paths"].append({
                        "original": str(file_path),
                        "archived": str(archive_path),
                        "message": message
                    })
                else:
                    stats["failed"] += 1
                    stats["errors"].append({
                        "file": str(file_path),
                        "error": message
                    })
            except Exception as e:
                stats["failed"] += 1
                stats["errors"].append({
                    "file": str(file_path),
                    "error": str(e)
                })

        logger.info(f"Batch archive: {stats['successful']} successful, {stats['failed']} failed")
        return stats

    def cleanup_old_archives(self, days: int = 365) -> int:
        """
        Delete archived files older than N days

        Args:
            days: Delete files older than this many days

        Returns:
            Number of files deleted
        """
        try:
            current_time = _now_ist()
            cutoff_time = current_time - timedelta(days=days)
            deleted_count = 0

            for file_path in self.archive_by_date_dir.rglob("*"):
                if file_path.is_file():
                    file_mtime = datetime.fromtimestamp(file_path.stat().st_mtime)
                    if file_mtime < cutoff_time:
                        file_path.unlink()
                        deleted_count += 1
                        logger.debug(f"Deleted old archive: {file_path.name}")

            # Clean up empty directories
            for dir_path in self.archive_by_date_dir.rglob("*"):
                if dir_path.is_dir() and not list(dir_path.iterdir()):
                    dir_path.rmdir()

            logger.info(f"Cleanup: Deleted {deleted_count} archives older than {days} days")
            return deleted_count

        except Exception as e:
            logger.error(f"Cleanup error: {e}")
            return 0

    def get_archive_stats(self) -> Dict:
        """Get archive statistics"""
        try:
            total_size = 0
            file_count = 0
            
            for file_path in self.archive_dir.rglob("*"):
                if file_path.is_file():
                    file_count += 1
                    total_size += file_path.stat().st_size

            return {
                "archive_dir": str(self.archive_dir),
                "total_files": file_count,
                "total_size_mb": round(total_size / (1024 * 1024), 2),
                "by_date_dir": str(self.archive_by_date_dir),
                "by_type_dir": str(self.archive_by_type_dir),
                "failed_dir": str(self.archive_failed_dir),
            }
        except Exception as e:
            logger.error(f"Error getting archive stats: {e}")
            return {}

    def restore_from_archive(self, archive_file_path: Path, restore_dir: Path) -> Tuple[bool, Optional[Path], str]:
        """
        Restore file from archive to original location

        Args:
            archive_file_path: Path to archived file
            restore_dir: Directory to restore file to (original source folder)

        Returns:
            (success: bool, restored_path: Path or None, message: str)
        """
        try:
            if not archive_file_path.exists():
                msg = f"Archive file not found: {archive_file_path}"
                logger.warning(msg)
                return False, None, msg

            restore_dir = Path(restore_dir)
            restore_dir.mkdir(parents=True, exist_ok=True)

            # Remove timestamp suffix to get original filename
            original_filename = archive_file_path.stem.rsplit("_", 1)[0] + archive_file_path.suffix
            restored_path = restore_dir / original_filename

            # Restore file
            shutil.copy(str(archive_file_path), str(restored_path))

            logger.info(f"Restored: {archive_file_path.name} -> {restored_path}")
            return True, restored_path, f"Restored successfully to {restored_path}"

        except Exception as e:
            msg = f"Error restoring file: {str(e)}"
            logger.error(msg)
            return False, None, msg

    def list_archived_files(self, days: int = 7) -> List[Dict]:
        """
        List recently archived files

        Args:
            days: Show files from last N days

        Returns:
            List of archived files with metadata
        """
        try:
            cutoff_time = _now_ist() - timedelta(days=days)
            archived_files = []

            for file_path in self.archive_by_date_dir.rglob("*"):
                if file_path.is_file():
                    file_mtime = datetime.fromtimestamp(file_path.stat().st_mtime)
                    if file_mtime >= cutoff_time:
                        archived_files.append({
                            "path": str(file_path),
                            "name": file_path.name,
                            "size": file_path.stat().st_size,
                            "archived_at": file_mtime.isoformat(),
                            "relative_path": file_path.relative_to(self.archive_by_date_dir)
                        })

            return sorted(archived_files, key=lambda x: x["archived_at"], reverse=True)

        except Exception as e:
            logger.error(f"Error listing archived files: {e}")
            return []

    def _calculate_md5(self, file_path: Path) -> str:
        """Calculate MD5 hash of file"""
        try:
            import hashlib
            md5 = hashlib.md5()
            with open(file_path, "rb") as f:
                for chunk in iter(lambda: f.read(8192), b""):
                    md5.update(chunk)
            return md5.hexdigest()
        except Exception as e:
            logger.error(f"Error calculating hash: {e}")
            return None


class ArchiveScheduler:
    """Schedule archive operations"""

    def __init__(self, archive_manager: FileArchiveManager):
        """
        Initialize archive scheduler

        Args:
            archive_manager: FileArchiveManager instance
        """
        self.archive_manager = archive_manager
        logger.info("Archive Scheduler initialized")

    def schedule_cleanup(self, scheduler, days: int = 365):
        """
        Schedule cleanup of old archives

        Args:
            scheduler: APScheduler BackgroundScheduler instance
            days: Delete archives older than this many days
        """
        try:
            from apscheduler.triggers.cron import CronTrigger
            
            scheduler.add_job(
                self.archive_manager.cleanup_old_archives,
                trigger=CronTrigger(hour=2, minute=0),  # 2 AM daily
                args=[days],
                id="archive_cleanup",
                name="Cleanup Old Archives",
                replace_existing=True
            )
            
            logger.info(f"Archive cleanup scheduled: Delete files older than {days} days")
        except Exception as e:
            logger.error(f"Failed to schedule archive cleanup: {e}")

    def get_status(self) -> Dict:
        """Get archive status"""
        return {
            "archive_stats": self.archive_manager.get_archive_stats(),
            "recent_archives": self.archive_manager.list_archived_files(days=7)
        }
