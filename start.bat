@echo off
rem Start ReceptyApp and open it in the browser (http://localhost:8765). Close this window to stop it.
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
python app.py
pause
