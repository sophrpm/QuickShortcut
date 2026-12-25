@echo off
setlocal EnableExtensions

cd /d "%~dp0"

set "PYTHON_EXE=python"
if exist ".venv\Scripts\python.exe" (
    set "PYTHON_EXE=.venv\Scripts\python.exe"
)

echo ========================================================
echo  QuickShortcut v1.2.0 (PySide6 Qt6) - Compilacion (.exe)
echo ========================================================
echo Usando interprete: %PYTHON_EXE%
echo.

"%PYTHON_EXE%" -m PyInstaller --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] PyInstaller no esta instalado en %PYTHON_EXE%.
    echo Ejecuta primero: pip install -r requirements.txt
    exit /b 1
)

set "WORK_DIR=%TEMP%\QuickShortcut_pyi_build"
if exist "%WORK_DIR%" rmdir /s /q "%WORK_DIR%"
if exist "build" rmdir /s /q "build"
if exist "dist\QuickShortcut.exe" (
    del /f /q "dist\QuickShortcut.exe" 2>nul
    if exist "dist\QuickShortcut.exe" (
        echo [ERROR] dist\QuickShortcut.exe esta en uso.
        echo Cierra QuickShortcut desde la bandeja del sistema ^(Salir^) y vuelve a intentar.
        exit /b 1
    )
)

"%PYTHON_EXE%" -m PyInstaller ^
    --noconfirm ^
    --clean ^
    --onefile ^
    --windowed ^
    --name "QuickShortcut" ^
    --workpath "%WORK_DIR%" ^
    --icon "assets\icon.ico" ^
    --version-file "version_info.txt" ^
    --paths "." ^
    --add-data "assets\icon.ico;assets" ^
    --add-data "LICENSE.txt;." ^
    --add-data "THIRD_PARTY_LICENSES.md;." ^
    --add-data "PRIVACY_POLICY.md;." ^
    --add-data "DISCLAIMER.md;." ^
    --hidden-import "win32com.shell.shell" ^
    --hidden-import "win32clipboard" ^
    --hidden-import "win32con" ^
    --hidden-import "win32process" ^
    --hidden-import "win32timezone" ^
    --exclude-module "tkinter" ^
    --exclude-module "sv_ttk" ^
    --exclude-module "pystray" ^
    --exclude-module "PIL" ^
    --exclude-module "PySide6.QtWebEngineCore" ^
    --exclude-module "PySide6.QtWebEngineWidgets" ^
    --exclude-module "PySide6.QtWebEngineQuick" ^
    --exclude-module "PySide6.QtWebChannel" ^
    --exclude-module "PySide6.QtPdf" ^
    --exclude-module "PySide6.QtPdfWidgets" ^
    --exclude-module "PySide6.QtQuick" ^
    --exclude-module "PySide6.QtQuickWidgets" ^
    --exclude-module "PySide6.QtQml" ^
    --exclude-module "PySide6.Qt3DCore" ^
    --exclude-module "PySide6.Qt3DRender" ^
    --exclude-module "PySide6.Qt3DInput" ^
    --exclude-module "PySide6.Qt3DLogic" ^
    --exclude-module "PySide6.Qt3DExtras" ^
    --exclude-module "PySide6.QtMultimedia" ^
    --exclude-module "PySide6.QtMultimediaWidgets" ^
    --exclude-module "PySide6.QtCharts" ^
    --exclude-module "PySide6.QtGraphs" ^
    --exclude-module "PySide6.QtSql" ^
    --exclude-module "PySide6.QtNetwork" ^
    --exclude-module "PySide6.QtBluetooth" ^
    --exclude-module "PySide6.QtNfc" ^
    --exclude-module "PySide6.QtPositioning" ^
    --exclude-module "PySide6.QtSensors" ^
    --exclude-module "PySide6.QtSerialPort" ^
    --exclude-module "PySide6.QtTest" ^
    --exclude-module "PySide6.QtDesigner" ^
    --exclude-module "PySide6.QtHelp" ^
    --exclude-module "PySide6.QtOpenGL" ^
    --exclude-module "PySide6.QtOpenGLWidgets" ^
    --exclude-module "PySide6.QtSvg" ^
    --exclude-module "PySide6.QtSvgWidgets" ^
    --exclude-module "matplotlib" ^
    --exclude-module "numpy" ^
    --exclude-module "pandas" ^
    --exclude-module "scipy" ^
    --exclude-module "pytest" ^
    --exclude-module "unittest" ^
    --exclude-module "pydoc" ^
    --exclude-module "doctest" ^
    --exclude-module "sqlite3" ^
    --exclude-module "xmlrpc" ^
    --exclude-module "asyncio" ^
    --exclude-module "multiprocessing" ^
    "src\main.py"

if errorlevel 1 (
    echo.
    echo [ERROR] La compilacion con PyInstaller fallo.
    echo Si QuickShortcut.exe esta abierto en la bandeja del sistema, cierralo primero.
    exit /b 1
)

echo.
echo [OK] Ejecutable generado en: %cd%\dist\QuickShortcut.exe
certutil -hashfile "dist\QuickShortcut.exe" SHA256 > "dist\SHA256SUMS.txt" 2>nul
if not errorlevel 1 (
    echo [OK] Huella SHA-256 guardada en: %cd%\dist\SHA256SUMS.txt
)
exit /b 0
