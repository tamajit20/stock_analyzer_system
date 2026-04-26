# Stock Analyzer System — Setup Guide

This guide covers two installation paths:

- **[Option A — Local Windows](#option-a--local-windows-setup)**: Run directly with Python + SQL Server (development / testing)
- **[Option B — Docker on Windows](#option-b--docker-on-windows)**: Run in containers (production / portable)

---

## Prerequisites (both options)

| Requirement | Version | Notes |
|---|---|---|
| Python | 3.9 or higher | 3.11 recommended |
| SQL Server Express | 2019 or 2022 | [Download](https://www.microsoft.com/en-us/sql-server/sql-server-downloads) |
| SSMS | any recent | [Download](https://learn.microsoft.com/en-us/sql/ssms/download-sql-server-management-studio-ssms) |
| Tesseract OCR | 5.x | Windows: [UB-Mannheim installer](https://github.com/UB-Mannheim/tesseract/wiki) |

---

## Option A — Local Windows Setup

### 1. Install SQL Server Express

1. Download and install **SQL Server 2022 Express** (or 2019).
2. During setup, choose **Named Instance**: `SQLEXPRESS`
3. After install, open **SQL Server Configuration Manager**:
   - `SQL Server Network Configuration` → `Protocols for SQLEXPRESS` → **TCP/IP** → Enable
   - `SQL Server Services` → **SQL Server Browser** → Start (set to Automatic)
4. Open **SSMS**, connect to `.\SQLEXPRESS` using Windows Authentication.
5. Right-click the server → **Properties** → **Security**:
   - Set to **"SQL Server and Windows Authentication mode"**
6. Restart SQL Server service after this change.

### 2. Create the Database

In SSMS (or `sqlcmd`), run:

```sql
CREATE DATABASE StockAnalyzerDB;
```

Then apply the schema:

```bat
sqlcmd -S ".\SQLEXPRESS" -E -d StockAnalyzerDB -i database\sqlserver_schema.sql
```

### 3. Set Up Python Environment

```bat
cd D:\Share\StockAnalyzer\stock_analyzer_system

python -m venv venv
venv\Scripts\activate

pip install -r requirements.txt
```

### 4. Install ODBC Driver for SQL Server

Download and install **Microsoft ODBC Driver 18 for SQL Server**:
https://learn.microsoft.com/en-us/sql/connect/odbc/download-odbc-driver-for-sql-server

### 5. Install Tesseract OCR (optional — for image-based PDFs)

1. Download `tesseract-ocr-w64-setup-*.exe` from:
   https://github.com/UB-Mannheim/tesseract/wiki
2. Run the installer. Accept the default path: `C:\Program Files\Tesseract-OCR\`
3. Include **English language data** (selected by default).

> If not installed, the system still works for all text-based PDFs. A visible warning appears in the logs at startup reminding you to install it.

> **Docker users**: Tesseract is installed automatically inside the container via `apt-get` — no manual step needed.

### 6. Configure the Connection

Open `config.py` and verify these match your setup:

```python
# config.py — these are the effective defaults for local Windows
# DB connection is read from environment or falls back to Windows auth on .\SQLEXPRESS
```

For local runs, the system uses **Windows Authentication** automatically — no password needed.

To override, set environment variables before running:

```bat
set DB_SERVER=.\SQLEXPRESS
set DB_NAME=StockAnalyzerDB
set DB_USER=sa
set DB_PASSWORD=YourPassword
```

### 7. Configure Data Paths

Edit `config.py` (or set the environment variable) to point at your XML feed files folder:

```python
DATA_SOURCE_ROOT = Path(os.environ.get("DATA_SOURCE_ROOT", "D:/Share/StockAnalyzer/Files"))
```

The expected folder structure inside `DATA_SOURCE_ROOT`:

```
Files/
  BSE/
  NSE/
  RSSFeeds/
    BSE/
    NSE/
    PIB/
  RPT_1637801_.../    ← XBRL files (optional)
```

### 8. Run the System

**Start the analyzer (RSS pipeline + scoring):**

```bat
run_stock_analyzer.bat
```

Or directly:

```bat
venv\Scripts\activate
python main.py
```

**Start the dashboard** (separate terminal):

```bat
venv\Scripts\activate
python dashboard_server.py
```

Dashboard URL: http://localhost:5050

---

## Option B — Docker on Windows

Docker mode runs both services (analyzer + dashboard) as containers. SQL Server still runs on the Windows host; Docker connects to it via `host.docker.internal`.

### 1. Install Docker Desktop

Download from: https://www.docker.com/products/docker-desktop/

Enable **WSL 2 backend** during setup (recommended).

### 2. Prepare SQL Server on the Host

SQL Server runs on Windows (not in Docker). Configure it to accept TCP/IP connections:

1. **SQL Server Configuration Manager**:
   - `Protocols for SQLEXPRESS` → `TCP/IP` → **Enable**
   - `SQL Server Browser` → **Start** (set to Automatic)

2. **SSMS** → Server Properties → Security:
   - **"SQL Server and Windows Authentication mode"**

3. **Create a SQL login** (Windows auth is not available from inside containers):

```sql
-- In SSMS:
CREATE LOGIN stockapp WITH PASSWORD = 'Kolkata@1';
CREATE DATABASE StockAnalyzerDBProd;
ALTER DATABASE StockAnalyzerDBProd SET RECOVERY SIMPLE;
```

4. Grant access:

```sql
USE StockAnalyzerDBProd;
CREATE USER stockapp FOR LOGIN stockapp;
ALTER ROLE db_owner ADD MEMBER stockapp;
```

5. Apply the schema:

```bat
sqlcmd -S ".\SQLEXPRESS" -E -d StockAnalyzerDBProd -i database\sqlserver_schema.sql
```

6. **Windows Firewall** → allow inbound TCP port **1433**.

### 3. Prepare Host Folders

Docker mounts these host folders into the containers:

| Host path | Purpose |
|---|---|
| `d:\Share\StockerAnalyzerProd\Files` | BSE/NSE XML feed files (read-only) |
| `d:\Share\StockerAnalyzerProd\archive` | Processed file archive (read-write) |
| `d:\Share\StockerAnalyzerProd\logs` | Application logs (read-write) |

Create them if they don't exist:

```bat
mkdir "d:\Share\StockerAnalyzerProd\Files"
mkdir "d:\Share\StockerAnalyzerProd\archive"
mkdir "d:\Share\StockerAnalyzerProd\logs"
```

> If your files are in a different location, update the `volumes:` paths in `docker-compose.yml` and update `DATA_FILES_PATH` in `.env.docker`.

### 4. Configure `.env.docker`

Open `.env.docker` and fill in your values:

```ini
# SQL login credentials (must be a SQL auth login, not Windows auth)
DB_USER=stockapp
DB_PASSWORD=Kolkata@1
DB_NAME=StockAnalyzerDBProd

# Path to feed files on your Windows machine (forward slashes)
DATA_FILES_PATH=d:/Share/StockerAnalyzerProd/Files
```

> Note: `.env.docker` contains your database password. Do not commit it to a public repository.

### 5. Build and Start

```bat
deploy.bat
```

Or manually:

```bat
docker compose --env-file .env.docker up -d --build
```

### 6. Verify

```bat
docker ps
```

You should see two containers running:

```
stock_analyzer    Up X minutes
stock_dashboard   Up X minutes
```

Dashboard: http://localhost:5051

View logs:

```bat
docker compose --env-file .env.docker logs -f
```

Or for a single service:

```bat
docker logs stock_analyzer --tail 100 -f
docker logs stock_dashboard --tail 100 -f
```

### 7. Stop

```bat
stop.bat
```

Or:

```bat
docker compose --env-file .env.docker down
```

---

## Useful Commands (Quick Reference)

### Local

| Action | Command |
|---|---|
| Start analyzer | `python main.py` |
| Start dashboard | `python dashboard_server.py` |
| Backfill financial results | `python _backfill_financial_results.py` |
| Run full scoring manually | `python _run_full_scoring.py` |
| Check buy signals | `python _buy_check.py` |
| Sync BSE symbols | `python _sync_bse_symbols.py` |
| Sync NSE symbols | `python _sync_nse_symbols.py` |

### Docker

| Action | Command |
|---|---|
| Start all | `deploy.bat` |
| Stop all | `stop.bat` |
| Rebuild dashboard only | VS Code task: `Rebuild Dashboard Container` |
| View logs (all) | `docker compose --env-file .env.docker logs -f` |
| View analyzer logs | `docker logs stock_analyzer --tail 100` |
| View dashboard logs | `docker logs stock_dashboard --tail 100` |
| Shell into analyzer | `docker exec -it stock_analyzer bash` |

---

## Configuration Reference

Key settings in `config.py`:

| Setting | Default | What it controls |
|---|---|---|
| `DATA_SOURCE_ROOT` | `d:/Share/StockAnalyzer/Files` | Root path for XML feed files |
| `RSS_FEEDS_DIR` | `DATA_SOURCE_ROOT/RSSFeeds` | Where downloaded RSS XML files are stored |
| `SYNC_FOLDERS` | BSE/NSE/PIB/XBRL | Which folders are watched |
| `PARSER_ENGINE` | `modular` | `legacy` or `modular` parser |
| `LOG_DIR` | `./logs` | Log output directory |
| `ARCHIVE_DIR` | `./archive` | Archive directory |

Scheduler settings (in `config.py`, `SCHEDULER_CONFIG` section):

| Setting | Default | What it controls |
|---|---|---|
| `sync_interval_minutes` | `5` | How often RSS feeds are downloaded |
| `archive_time` | `"01:00"` | When daily archive pipeline runs |
| `archive_weekly_day` | `"Sunday"` | Day for weekly archive |

---

## Troubleshooting

### "Cannot connect to SQL Server"

- Confirm TCP/IP is enabled in SQL Server Configuration Manager
- Confirm SQL Server Browser service is running
- For Docker: confirm Windows Firewall allows inbound TCP 1433
- For Docker: confirm `DB_USER` / `DB_PASSWORD` in `.env.docker` match a valid SQL login

### "Tesseract not found" warning in logs

This is non-fatal. Install Tesseract from https://github.com/UB-Mannheim/tesseract/wiki to the default path (`C:\Program Files\Tesseract-OCR\`). Text-based PDFs work without it.

### "Docker Desktop not found" in deploy.bat

Install Docker Desktop from https://www.docker.com/products/docker-desktop/ and start it before running `deploy.bat`.

### Schema errors on first run

Run the schema script manually:

```bat
# Local
sqlcmd -S ".\SQLEXPRESS" -E -d StockAnalyzerDB -i database\sqlserver_schema.sql

# Docker/prod DB
sqlcmd -S ".\SQLEXPRESS" -E -d StockAnalyzerDBProd -i database\sqlserver_schema.sql
```

### Dashboard shows no data

1. Confirm the analyzer (`main.py` / `stock_analyzer` container) has completed at least one sync cycle.
2. Check logs for parse or DB connection errors.
3. Confirm `DB_NAME` is the same in both the analyzer and dashboard configurations.

---

## Directory Structure

```
stock_analyzer_system/
├── main.py                     ← Analyzer entry point
├── dashboard_server.py         ← Flask dashboard entry point
├── config.py                   ← All settings (paths, DB, schedules)
├── requirements.txt            ← Python dependencies
├── Dockerfile                  ← Docker image definition
├── docker-compose.yml          ← Service definitions
├── .env.docker                 ← Docker credentials/paths (edit before deploying)
├── deploy.bat                  ← One-click Docker start
├── stop.bat                    ← One-click Docker stop
├── run_stock_analyzer.bat      ← One-click local start
├── database/
│   ├── sqlserver_schema.sql    ← Run once to create all tables
│   ├── models_sqlserver.py     ← SQL Server ORM
│   └── models.py               ← Model layer
├── parsers/                    ← RSS + financial results parsers
├── sync_engine/                ← File sync, deduplication, archiving
├── analysis/signal_scorer.py   ← 5-factor signal scoring
├── filing_downloader.py        ← PDF/XBRL content extraction + OCR
├── filing_scorer.py            ← Filing classification (50+ rules)
├── dashboard/                  ← Flask templates + static assets
├── alerts/alert_manager.py     ← Alert routing
├── scheduler/scheduler.py      ← Job scheduler
├── logs/                       ← Runtime logs (local)
└── archive/                    ← Processed file archive (local)
```
