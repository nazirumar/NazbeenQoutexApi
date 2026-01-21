@echo off
REM ================================
REM Buffalo Pro Bot Launcher (FIXED)
REM NSSM + UTF-8 + Auto Restart
REM ================================

SETLOCAL ENABLEDELAYEDEXPANSION

REM --- Force UTF-8 (CRITICAL FIX) ---
chcp 65001 >nul
SET PYTHONUTF8=1

REM --- Paths ---
SET SCRIPT_DIR=%~dp0
SET PYTHON_EXE=D:\Crypto\Qbot\.venv\Scripts\python.exe
SET BOT_SCRIPT=%SCRIPT_DIR%buffalo_runner.py
SET LOG_DIR=%SCRIPT_DIR%logs

REM --- Date-safe log name (Windows-safe) ---
for /f "tokens=2 delims==" %%I in ('wmic os get localdatetime /value') do set DT=%%I
SET LOG_FILE=%LOG_DIR%\bot_%DT:~0,8%_%DT:~8,6%.log

REM --- Ensure log directory exists ---
if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"

:START
echo ========================================== >> "%LOG_FILE%"
echo [%DATE% %TIME%] Starting Buffalo Pro Bot >> "%LOG_FILE%"
echo ========================================== >> "%LOG_FILE%"

"%PYTHON_EXE%" "%BOT_SCRIPT%" >> "%LOG_FILE%" 2>&1

echo [%DATE% %TIME%] Bot stopped or crashed >> "%LOG_FILE%"
echo [%DATE% %TIME%] Restarting in 10 seconds... >> "%LOG_FILE%"
timeout /t 10 /nobreak >nul
goto START
