@echo off
cd /d "%~dp0"
call "..\..\.venv\Scripts\activate.bat"
set FLASK_APP=run.py
flask seed --reset
python run.py
pause
