@echo off
setlocal enabledelayedexpansion

cd /d "%~dp0"

REM 1. Compilar el frontend React si aun no existe frontend\dist\index.html
if not exist "frontend\dist\index.html" (
    echo [1/2] Compilando frontend de produccion en frontend\dist...
    pushd frontend
    call npm run build
    if errorlevel 1 (
        popd
        echo [ERROR] Fallo 'npm run build' en frontend. Verifica Node.js y npm.
        pause
        exit /b 1
    )
    popd
)

REM 2. Verificar entorno virtual Python
if not exist "backend\.venv\Scripts\pythonw.exe" (
    echo [ERROR] No se encontro backend\.venv\Scripts\pythonw.exe. Ejecuta primero launch_studio.bat para crear el entorno.
    pause
    exit /b 1
)

REM 3. Lanzar aplicacion nativa de escritorio sin ventana negra de consola
start "" /B "backend\.venv\Scripts\pythonw.exe" "backend\desktop.py"

endlocal

