@echo off
setlocal
py -3 -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
if not exist .env copy .env.example .env
python manage.py makemigrations core
python manage.py migrate
python manage.py bootstrap_upay
echo.
echo Setup complete. Run run_windows.bat to start the server.
pause
