@ECHO OFF
REM Stock Analyzer Launcher Batch Script
REM Runs Stock Analyzer in production mode

CD /D "D:\Share\StockAnalyzer\stock_analyzer_system"

REM Activate virtual environment
CALL venv\Scripts\activate.bat

REM Run the application
python main.py

PAUSE
