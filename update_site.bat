@echo off
rem Sync every followed account from Riot, then rebuild netlify_site\.
cd /d "%~dp0"
.venv\Scripts\python.exe export_site.py --sync
pause
