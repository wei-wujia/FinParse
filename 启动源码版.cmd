@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo 请先按照 README.md 安装 Python 依赖。
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -B -X utf8 run_source.py --demo-accounts
pause
