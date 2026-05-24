@echo off
setlocal enabledelayedexpansion
title Stock Analyzer - Deploy
cd /d "%~dp0"

echo.
echo  ============================================================
echo    Stock Analyzer System - Docker Deployment
echo  ============================================================
echo.

:: Verify .env.docker exists
if not exist ".env.docker" (
    echo  [ERROR] .env.docker not found.
    echo          Fill in your settings in .env.docker before deploying.
    pause & exit /b 1
)

:: Check if Docker is already running
docker info >nul 2>&1
if not errorlevel 1 goto docker_ready

echo  [*] Docker Desktop is not running - starting it now...

set "DOCKER_EXE="
if exist "C:\Program Files\Docker\Docker\Docker Desktop.exe" (
    set "DOCKER_EXE=C:\Program Files\Docker\Docker\Docker Desktop.exe"
)
if "!DOCKER_EXE!"=="" (
    if exist "%LOCALAPPDATA%\Docker\Docker Desktop.exe" (
        set "DOCKER_EXE=%LOCALAPPDATA%\Docker\Docker Desktop.exe"
    )
)

if "!DOCKER_EXE!"=="" (
    echo  [ERROR] Docker Desktop not found. Install it from:
    echo          https://www.docker.com/products/docker-desktop/
    pause & exit /b 1
)

start "" "!DOCKER_EXE!"
echo  [*] Waiting for Docker daemon (up to 90 s)...

set /a _waited=0
:wait_docker
    timeout /t 5 /nobreak >nul
    set /a _waited+=5
    docker info >nul 2>&1
    if not errorlevel 1 goto docker_ready
    if !_waited! geq 90 (
        echo  [ERROR] Docker did not start within 90 seconds.
        echo          Start Docker Desktop manually and re-run deploy.bat.
        pause & exit /b 1
    )
goto wait_docker

:docker_ready
echo  [+] Docker is ready.
echo.

:: Build images and start all three services
echo  [*] Building images and starting services...
echo      (First run downloads ~2 GB - takes a few minutes.)
echo.

docker compose --env-file .env.docker up -d --build

if errorlevel 1 (
    echo.
    echo  [ERROR] Deployment failed. Check the output above for details.
    echo          Common fixes:
    echo            - Make sure DATA_FILES_PATH in .env.docker is correct
    echo            - Make sure port 1433 and 5050 are not in use
    echo            - Run:  docker compose --env-file .env.docker logs
    pause & exit /b 1
)

:: Wait briefly for SQL Server to initialise
echo.
echo  [*] Waiting 15 s for SQL Server to finish initialising...
timeout /t 15 /nobreak >nul

:: Done
echo.
echo  ============================================================
echo    All services are running!
echo  ============================================================
echo.
echo    Dashboard  :  http://localhost:5050
echo    SQL Server :  localhost:1433  (login: sa / see .env.docker)
echo.
echo    Sync cycle runs every 45 min automatically.
echo.
echo    Useful commands:
echo      View live logs  --  docker compose logs -f
echo      Stop everything --  double-click stop.bat
echo      Restart         --  double-click deploy.bat again
echo.
echo    Change schedules  :  edit config.py  ^>  SCHEDULER_CONFIG section
echo    Change passwords  :  edit .env.docker, then re-run deploy.bat
echo.
start "" "http://localhost:5050"
pause

