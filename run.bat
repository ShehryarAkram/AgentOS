@echo off
echo ⚡ AgentOS v4 — Windows Setup
if not exist venv (
    python -m venv venv
)
call venv\Scripts\activate.bat
pip install -q -r requirements.txt
if not exist workspace mkdir workspace
if not exist data mkdir data
if not exist memory mkdir memory
echo.
echo 🚀 Starting AgentOS at http://localhost:5000
echo    Open your browser to that address
echo.
python app.py
pause
