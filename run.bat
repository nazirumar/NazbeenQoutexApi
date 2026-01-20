@echo off
chcp 65001 >nul
REM Set UTF-8 encoding for Windows console

REM Change to your project directory
cd /d "D:\Crypto\NazbeenQoutexApi"

REM Set Python encoding
set PYTHONIOENCODING=utf-8

REM Activate virtual environment if you use one
call .D:\Crypto\Qbot\.venv\Scripts\activate.bat

REM Start the API
python -m uvicorn main:app --host 0.0.0.0 --port 8000 --log-level info

pause