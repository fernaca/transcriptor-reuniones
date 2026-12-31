@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe python -m venv .venv
if errorlevel 1 goto error
.venv\Scripts\python.exe -c "import fastapi, uvicorn, faster_whisper" 2>nul
if errorlevel 1 .venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto error
.venv\Scripts\python.exe app.py
pause
exit /b
:error
echo No se pudo preparar el entorno. Revisa que Python este instalado y copia el error de arriba.
pause
