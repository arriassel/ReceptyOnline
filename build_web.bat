@echo off
rem Rebuild index.html (the light single-file version) after changing recipes.
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
python build_web.py %*
pause
