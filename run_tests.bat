@echo off
rem Run all ReceptyApp tests. They use a temporary database – your real data is never touched.
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
python -m unittest discover -s tests %*
