@echo off
chcp 65001 >nul
cd /d "%~dp0"
setlocal

rem ---- QML spike launcher: main shell (double-click) ----
rem Override the window with: launch_qml.bat --window settings --lang zh_CN

set "PYTHON=%~dp0..\BallonsTranslator-lite-qml-env\Scripts\python.exe"
if not exist "%PYTHON%" set "PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
    echo [ERROR] Missing QML venv Python: ..\BallonsTranslator-lite-qml-env\Scripts\python.exe
    echo [ERROR] Create the external venv or pass the interpreter path beside this script.
    pause
    exit /b 1
)
if not exist "%~dp0ballontrans_pylibs_win\python.exe" (
    echo [ERROR] Missing dependency link: ballontrans_pylibs_win
    echo [ERROR] Link or extract the matching complete package beside launch_qml.bat.
    pause
    exit /b 1
)

set "PYTHONPATH="
set "PYTHONHOME="
set "PYTHONNOUSERSITE=1"
set "QT_QPA_PLATFORM=windows"

"%PYTHON%" -m ui_qml --window main --lang zh_CN %*
if errorlevel 1 (
    echo.
    echo [ERROR] QML spike exited with code %errorlevel%.
    pause
)
