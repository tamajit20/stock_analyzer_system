# ============================================================
# Stock Analyzer System — Docker Image
# Base: Python 3.11 on Debian 12 (Bookworm)
# Includes: Microsoft ODBC Driver 18 for SQL Server
# ============================================================
FROM python:3.11-slim-bookworm

# ── System dependencies + Microsoft ODBC Driver 18 ───────────
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        curl \
        gnupg2 \
        apt-transport-https \
        ca-certificates \
        gcc \
        # Tesseract OCR — for image-based PDF financial filings
        tesseract-ocr \
        tesseract-ocr-eng \
        # Image rendering support for pdfplumber OCR page export
        libpoppler-cpp-dev \
    && curl -fsSL https://packages.microsoft.com/keys/microsoft.asc \
        | gpg --dearmor -o /usr/share/keyrings/microsoft-prod.gpg \
    && echo "deb [arch=amd64 signed-by=/usr/share/keyrings/microsoft-prod.gpg] \
        https://packages.microsoft.com/debian/12/prod bookworm main" \
        > /etc/apt/sources.list.d/mssql-release.list \
    && apt-get update \
    && ACCEPT_EULA=Y apt-get install -y --no-install-recommends \
        msodbcsql18 \
        unixodbc-dev \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# ── Python dependencies ───────────────────────────────────────
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# ── Application code ──────────────────────────────────────────
COPY . .

# Ensure runtime directories exist (volumes will overlay these)
RUN mkdir -p /app/logs /app/archive /data/files

# ── Default: run the main analyzer process ───────────────────
# dashboard_server.py uses:  command: ["python", "-u", "dashboard_server.py"]
CMD ["python", "-u", "main.py"]
