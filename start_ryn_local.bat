@echo off
cd /d "%~dp0"
set WEB_PASSWORD=1234
rem Optional, for web/YouTube search: set GEMINI_API_KEY=your_key
set PORT=10000
python -m pip install -r requirements.txt
echo Open http://localhost:10000  (password: 1234)
python bot.py
pause
