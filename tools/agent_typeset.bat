@echo off
chcp 65001 >nul
setlocal
set "ROOT=%~dp0.."
set "PY=%~dp0..\ballontrans_pylibs_win\python.exe"
if not exist "%PY%" (
    >&2 echo [ERROR] Missing runtime environment: ballontrans_pylibs_win\python.exe
    >&2 echo [ERROR] 请先下载并解压与当前版本匹配的完整环境包到项目根目录（ballontrans_pylibs_win\），然后再试。
    >&2 echo [ERROR] Download and extract the matching complete environment package into the project root first.
    exit /b 1
)
set "PYTHONPATH="
set "PYTHONHOME="
set "PYTHONNOUSERSITE=1"
set "PYTHONIOENCODING=utf-8"
"%PY%" "%~dp0agent_typeset.py" %*
exit /b %ERRORLEVEL%
