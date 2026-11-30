@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" monitor_dashboard.py
) else if exist "..\.venv\Scripts\python.exe" (
  "..\.venv\Scripts\python.exe" monitor_dashboard.py
) else (
  where py >nul 2>nul
  if errorlevel 1 (
    python monitor_dashboard.py
  ) else (
    py -3 monitor_dashboard.py
  )
)
pause
