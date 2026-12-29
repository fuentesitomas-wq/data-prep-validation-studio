@echo off
setlocal enabledelayedexpansion

title Data Prep Studio - Launcher
cd /d "%~dp0"

echo ========================================================
echo   DATA PREP STUDIO - Fase 1 (Dark Tech Noir MVP)
echo ========================================================
echo.

REM 1. Verificar o crear entorno virtual Python en backend\.venv
if not exist "backend\.venv\Scripts\python.exe" (
    echo [1/4] Creando entorno virtual Python en backend\.venv...
    python -m venv backend\.venv
    if errorlevel 1 (
        echo [ERROR] No se pudo crear backend\.venv. Verifica que Python 3.10+ este en el PATH.
        pause
        exit /b 1
    )
    echo [1/4] Instalando dependencias de backend\requirements.txt...
    "backend\.venv\Scripts\python.exe" -m pip install --upgrade pip
    "backend\.venv\Scripts\pip.exe" install -r backend\requirements.txt
    if errorlevel 1 (
        echo [ERROR] Fallo la instalacion de dependencias Python.
        pause
        exit /b 1
    )
) else (
    echo [1/4] Entorno virtual backend\.venv detectado.
)

REM 2. Verificar o instalar node_modules en frontend
if not exist "frontend\node_modules" (
    echo [2/4] Instalando dependencias Node en frontend...
    pushd frontend
    call npm install
    if errorlevel 1 (
        popd
        echo [ERROR] Fallo npm install en frontend. Verifica que Node.js y npm esten instalados.
        pause
        exit /b 1
    )
    popd
) else (
    echo [2/4] Dependencias frontend\node_modules detectadas.
)

REM 3. Lanzar Backend FastAPI en ventana separada
echo [3/4] Iniciando Backend API en http://127.0.0.1:8010 ...
start "Data Prep Studio - Backend (FastAPI)" cmd /k "cd /d ""%~dp0backend"" && call .venv\Scripts\activate.bat && uvicorn main:app --host 127.0.0.1 --port 8010"

REM 4. Lanzar Frontend Vite en ventana separada
echo [4/4] Iniciando Frontend Studio en http://localhost:5175 ...
start "Data Prep Studio - Frontend (Vite)" cmd /k "cd /d ""%~dp0frontend"" && npm run dev -- --port 5175"

REM 5. Esperar 3 segundos y abrir navegador predeterminado
echo.
echo Abriendo http://localhost:5175 en 3 segundos...
timeout /t 3 /nobreak >nul
start "" "http://localhost:5175"

echo.
echo Data Prep Studio lanzado correctamente.
endlocal

