"""
URL File Downloader
Downloads files from remote URLs and saves them locally for processing
"""

import requests
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from datetime import datetime, timedelta, timezone
import logging

_IST = timezone(timedelta(hours=5, minutes=30))
def _now_ist(): return datetime.now(_IST).replace(tzinfo=None)
import hashlib
import os

from database.models import DatabaseConnection, FileManifestModel

logger = logging.getLogger(__name__)


class URLDownloader:
    """Handle downloading files from remote URLs"""

    def __init__(self, db: DatabaseConnection, download_dir: Path = None):
        """
        Initialize URL downloader

        Args:
            db: Database connection
            download_dir: Directory to save downloaded files (default: ./downloads)
        """
        self.db = db
        self.manifest_model = FileManifestModel(db)
        self.download_dir = download_dir or Path("./downloads")
        self.download_dir.mkdir(exist_ok=True)
        
        # Session for connection pooling
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "StockAnalyzer/1.0 (+http://localhost)"
        })
        
        logger.info(f"URL Downloader initialized. Download dir: {self.download_dir}")

    def download_file(self, url: str, filename: str = None, timeout: int = 30) -> Tuple[bool, Optional[Path], str]:
        """
        Download file from URL

        Args:
            url: URL to download from
            filename: Optional filename (uses URL filename if not provided)
            timeout: Download timeout in seconds

        Returns:
            (success: bool, file_path: Path or None, message: str)
        """
        try:
            logger.info(f"Downloading: {url}")

            # Get filename from URL if not provided
            if not filename:
                filename = url.split("/")[-1].split("?")[0]
                if not filename or "." not in filename:
                    filename = f"download_{_now_ist().strftime('%Y%m%d_%H%M%S')}.xml"

            file_path = self.download_dir / filename

            # Download file
            response = self.session.get(url, timeout=timeout, stream=True)
            response.raise_for_status()

            # Check if file already exists and compare size
            if file_path.exists():
                existing_size = file_path.stat().st_size
                remote_size = int(response.headers.get("content-length", 0))
                
                if existing_size == remote_size:
                    logger.debug(f"File already exists with same size: {filename}")
                    return True, file_path, "File already exists (size match)"

            # Write file
            total_size = 0
            with open(file_path, "wb") as f:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
                        total_size += len(chunk)

            logger.info(f"Downloaded: {filename} ({total_size} bytes)")
            return True, file_path, f"Downloaded successfully ({total_size} bytes)"

        except requests.exceptions.Timeout:
            msg = f"Download timeout: {url}"
            logger.error(msg)
            return False, None, msg
        except requests.exceptions.ConnectionError:
            msg = f"Connection error: {url}"
            logger.error(msg)
            return False, None, msg
        except requests.exceptions.HTTPError as e:
            msg = f"HTTP error {e.response.status_code}: {url}"
            logger.error(msg)
            return False, None, msg
        except Exception as e:
            msg = f"Download error: {str(e)}"
            logger.error(msg)
            return False, None, msg

    def download_multiple(self, urls: List[Dict], timeout: int = 30) -> Dict:
        """
        Download multiple files from URLs

        Args:
            urls: List of dicts with 'url' and optional 'filename' keys
            timeout: Download timeout

        Returns:
            Dict with download statistics
        """
        logger.info(f"Starting batch download of {len(urls)} URLs")
        
        stats = {
            "total": len(urls),
            "successful": 0,
            "failed": 0,
            "skipped": 0,
            "files": [],
            "errors": []
        }

        for url_config in urls:
            url = url_config.get("url") if isinstance(url_config, dict) else url_config
            filename = url_config.get("filename") if isinstance(url_config, dict) else None

            if not url:
                stats["skipped"] += 1
                continue

            success, file_path, message = self.download_file(url, filename, timeout)

            if success:
                stats["successful"] += 1
                stats["files"].append({
                    "url": url,
                    "path": str(file_path),
                    "message": message
                })
            else:
                stats["failed"] += 1
                stats["errors"].append({
                    "url": url,
                    "error": message
                })

        logger.info(f"Batch download complete: {stats['successful']} OK, {stats['failed']} failed")
        return stats

    def calculate_file_hash(self, file_path: Path) -> str:
        """Calculate MD5 hash of downloaded file"""
        try:
            md5 = hashlib.md5()
            with open(file_path, "rb") as f:
                for chunk in iter(lambda: f.read(8192), b""):
                    md5.update(chunk)
            return md5.hexdigest()
        except Exception as e:
            logger.error(f"Error calculating hash: {e}")
            return None

    def get_download_status(self, filename: str) -> Optional[Dict]:
        """Get status of downloaded file"""
        file_path = self.download_dir / filename
        
        if not file_path.exists():
            return None

        return {
            "filename": filename,
            "path": str(file_path),
            "size": file_path.stat().st_size,
            "downloaded_at": datetime.fromtimestamp(file_path.stat().st_mtime),
            "hash": self.calculate_file_hash(file_path)
        }

    def cleanup_old_downloads(self, days: int = 7):
        """
        Delete downloaded files older than N days

        Args:
            days: Delete files older than this many days
        """
        try:
            current_time = _now_ist().timestamp()
            cutoff_time = current_time - (days * 86400)
            deleted_count = 0

            for file_path in self.download_dir.iterdir():
                if file_path.is_file():
                    if file_path.stat().st_mtime < cutoff_time:
                        file_path.unlink()
                        deleted_count += 1
                        logger.debug(f"Deleted old download: {file_path.name}")

            logger.info(f"Cleanup: Deleted {deleted_count} files older than {days} days")
            return deleted_count

        except Exception as e:
            logger.error(f"Cleanup error: {e}")
            return 0

    def close(self):
        """Close HTTP session"""
        self.session.close()
        logger.debug("URL Downloader session closed")


class URLDownloadScheduler:
    """Schedule periodic URL downloads"""

    def __init__(self, downloader: URLDownloader, urls: List[Dict], interval_minutes: int = 5):
        """
        Initialize URL download scheduler

        Args:
            downloader: URLDownloader instance
            urls: List of URLs to download
            interval_minutes: Download interval in minutes
        """
        self.downloader = downloader
        self.urls = urls
        self.interval_minutes = interval_minutes
        self.scheduler = None
        self.download_count = 0

        logger.info(f"URL Download Scheduler initialized: {len(urls)} URLs, {interval_minutes}-min interval")

    def schedule_downloads(self, scheduler):
        """
        Schedule downloads in APScheduler

        Args:
            scheduler: APScheduler BackgroundScheduler instance
        """
        try:
            from apscheduler.triggers.interval import IntervalTrigger
            
            scheduler.add_job(
                self.run_download_cycle,
                trigger=IntervalTrigger(minutes=self.interval_minutes),
                id="url_downloads",
                name="Periodic URL Downloads",
                replace_existing=True
            )
            
            logger.info(f"URL downloads scheduled every {self.interval_minutes} minutes")
        except Exception as e:
            logger.error(f"Failed to schedule downloads: {e}")

    def run_download_cycle(self) -> Dict:
        """Run one download cycle"""
        try:
            logger.info(f"=== Starting download cycle #{self.download_count + 1} ===")
            
            # Download all URLs
            stats = self.downloader.download_multiple(self.urls)
            
            self.download_count += 1
            stats["cycle_number"] = self.download_count
            stats["timestamp"] = _now_ist().isoformat()
            
            logger.info(f"Download cycle complete: {stats['successful']} successful, {stats['failed']} failed")
            return stats

        except Exception as e:
            logger.error(f"Download cycle failed: {e}")
            return {"cycle_number": self.download_count, "error": str(e)}

    def get_status(self) -> Dict:
        """Get scheduler status"""
        return {
            "download_cycles": self.download_count,
            "interval_minutes": self.interval_minutes,
            "url_count": len(self.urls),
            "download_dir": str(self.downloader.download_dir)
        }


class URLListManager:
    """Manage list of URLs to download"""

    def __init__(self, config_file: Path = None):
        """
        Initialize URL list manager

        Args:
            config_file: Optional YAML/JSON config file with URL list
        """
        self.urls = []
        self.config_file = config_file

        if config_file and config_file.exists():
            self.load_from_file(config_file)
        
        logger.info(f"URL List Manager initialized with {len(self.urls)} URLs")

    def add_url(self, url: str, name: str = None, filename: str = None):
        """
        Add URL to download list

        Args:
            url: URL to download
            name: Optional name/description
            filename: Optional custom filename
        """
        url_config = {
            "url": url,
            "name": name or url,
            "filename": filename,
            "added_at": _now_ist().isoformat()
        }
        self.urls.append(url_config)
        logger.debug(f"Added URL: {name or url}")

    def add_urls_bulk(self, urls: List[str]):
        """Add multiple URLs at once"""
        for url in urls:
            self.add_url(url)
        logger.info(f"Added {len(urls)} URLs in bulk")

    def remove_url(self, url: str):
        """Remove URL from list"""
        self.urls = [u for u in self.urls if u["url"] != url]
        logger.debug(f"Removed URL: {url}")

    def get_urls(self) -> List[Dict]:
        """Get all URLs"""
        return self.urls

    def save_to_file(self, filepath: Path):
        """Save URL list to file"""
        try:
            import json
            with open(filepath, "w") as f:
                json.dump(self.urls, f, indent=2, default=str)
            logger.info(f"Saved {len(self.urls)} URLs to {filepath}")
        except Exception as e:
            logger.error(f"Error saving URL list: {e}")

    def load_from_file(self, filepath: Path):
        """Load URL list from file"""
        try:
            import json
            with open(filepath, "r") as f:
                self.urls = json.load(f)
            logger.info(f"Loaded {len(self.urls)} URLs from {filepath}")
        except Exception as e:
            logger.error(f"Error loading URL list: {e}")
            self.urls = []

    def get_status(self) -> Dict:
        """Get URL list status"""
        return {
            "total_urls": len(self.urls),
            "urls": self.urls
        }
