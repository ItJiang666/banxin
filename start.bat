@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"
title 公众号排版编辑器

echo ============================================
echo    公众号排版编辑器
echo ============================================
echo.

rem ---------- 0. 已在运行就直接开页面 ----------
netstat -ano | findstr ":8770" | findstr "LISTENING" >nul 2>nul
if not errorlevel 1 (
  echo 服务已经在运行，直接打开页面。
  start "" http://127.0.0.1:8770
  exit /b 0
)

rem ---------- 1. 找 Python ----------
set "PY="
python -c "import sys;sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul
if not errorlevel 1 set "PY=python"

if not defined PY (
  py -3 -c "import sys;sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul
  if not errorlevel 1 set "PY=py -3"
)

if not defined PY (
  echo [错误] 没找到 Python 3.10 或更高版本。
  echo.
  echo   系统当前 python 指向：
  where python 2>nul
  echo.
  echo   安装地址 https://www.python.org/downloads/
  echo   安装时务必勾选 "Add python.exe to PATH"，装完重开窗口再试。
  echo.
  pause
  exit /b 1
)

echo [1/3] 解释器 %PY%
%PY% -c "import sys;print('      版本 ' + sys.version.split()[0])"

rem ---------- 2. 依赖 ----------
echo [2/3] 检查依赖（首次需要联网，约半分钟）...
%PY% -c "import fastapi, uvicorn, jinja2, httpx, markdown, bs4, PIL, requests, docx" >nul 2>nul
if errorlevel 1 (
  echo       正在安装...
  %PY% -m pip install -r requirements.txt --disable-pip-version-check -q
  if errorlevel 1 (
    echo.
    echo [错误] 依赖安装失败，多半是网络问题。换国内源重试：
    echo   %PY% -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
    echo.
    pause
    exit /b 1
  )
)
echo       依赖就绪

rem ---------- 3. 启动 ----------
echo.
echo [3/3] 启动服务 http://127.0.0.1:8770
echo       浏览器会自动打开；关闭本窗口即停止服务。
echo.
start "" http://127.0.0.1:8770
%PY% -m uvicorn app.main:app --host 127.0.0.1 --port 8770

echo.
echo [服务已退出]
echo 如果上面有报错信息，请把本窗口内容截图发出来。
pause
