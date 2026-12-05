@echo off
rem MA Desk: fetch data, then recompute judgments, backtests and past records (site/data)
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
python -m engine.fetch
if errorlevel 1 echo [warn] some data could not be fetched - previous data is used
python -m engine.build
