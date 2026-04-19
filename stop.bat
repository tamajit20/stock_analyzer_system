@echo off
title Stock Analyzer — Stop
cd /d "%~dp0"

echo.
echo  Stopping Stock Analyzer services...
echo.

docker compose --env-file .env.docker down

if errorlevel 1 (
    echo.
    echo  [WARNING] Some services may not have stopped cleanly.
    echo            Run  docker ps  to check.
) else (
    echo.
    echo  [+] All services stopped.
    echo      Your data is safe in the 'stock_analyzer_sqlserver_data' Docker volume.
)
echo.
pause
