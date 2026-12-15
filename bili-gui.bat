@echo off
chcp 936 >nul
title 拾影 - B站视频下载
cd /d "%~dp0"

REM 找一个装了 yt-dlp 的 Python 解释器：
REM   1. 环境变量 BILI_PYTHON 指定（完整路径，优先）
REM   2. 依次扫描 PATH 里的 pythonw / pyw / python，选第一个能 import yt_dlp 的
set "PYW="
if defined BILI_PYTHON if exist "%BILI_PYTHON%" set "PYW=%BILI_PYTHON%"

if not defined PYW (
    for %%N in (pythonw.exe pyw.exe python.exe) do (
        if not defined PYW (
            for /f "delims=" %%P in ('where %%N 2^>nul') do (
                if not defined PYW (
                    "%%P" -c "import yt_dlp" >nul 2>nul
                    if not errorlevel 1 set "PYW=%%P"
                )
            )
        )
    )
)

if not defined PYW (
    echo [ERROR] 没有找到可用的 Python（需要已安装 yt-dlp）。
    echo         请先执行: pip install yt-dlp
    echo         或设置环境变量 BILI_PYTHON 指向 pythonw.exe 的完整路径。
    pause
    exit /b 1
)

REM 启动本地服务（pythonw 无黑窗）：
REM   1. 成功绑定 127.0.0.1:8737 -> 自动弹出应用窗口
REM   2. 端口已被占用（已在运行）-> 只再开一个窗口指向现有服务，然后退出
start "" "%PYW%" "%~dp0server.py"
exit /b 0
