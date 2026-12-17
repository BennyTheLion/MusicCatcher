@echo off
cd /d "%~dp0"

echo Starting MusicCatcher...
echo Open http://localhost:8765 in your browser

".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8765

pause
