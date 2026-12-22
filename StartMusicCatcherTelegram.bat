@echo off
cd /d "%~dp0"
set "MUSICCATCHER_TELEGRAM_ENABLED=true"
set "MUSICCATCHER_LOCAL_SAVE=true"
echo Starting MusicCatcher - Telegram mode
echo Keep the existing Telegram Web profile signed in.
echo Open http://localhost:8765
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8765 --no-access-log
pause
