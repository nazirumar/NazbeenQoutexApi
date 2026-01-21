@echo off
set SCRIPT_DIR=%~dp0
cd /d "%SCRIPT_DIR%"
"D:\Crypto\Qbot\.venv\Scripts\python.exe" -m streamlit run dashboard.py --server.port=8501 --server.address=0.0.0.0 --server.headless=true
