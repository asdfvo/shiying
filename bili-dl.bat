@echo off
chcp 936 >nul
title 拾影 - 命令行版
cd /d "%~dp0"

set "PY="
if defined BILI_PYTHON if exist "%BILI_PYTHON%" set "PY=%BILI_PYTHON%"
if not defined PY (
    for %%N in (python.exe py.exe) do (
        if not defined PY (
            for /f "delims=" %%P in ('where %%N 2^>nul') do (
                if not defined PY (
                    "%%P" -c "import yt_dlp" >nul 2>nul
                    if not errorlevel 1 set "PY=%%P"
                )
            )
        )
    )
)
if not defined PY (
    echo [ERROR] 没有找到可用的 Python（需要已安装 yt-dlp）。
    echo         请先执行: pip install yt-dlp
    echo         或设置环境变量 BILI_PYTHON 指向 python.exe 的完整路径。
    pause
    exit /b 1
)

"%PY%" "%~dp0bili_dl.py" %*
echo.
pause
