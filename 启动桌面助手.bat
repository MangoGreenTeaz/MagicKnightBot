@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem 优先跑打包好的 exe；没有就用系统 Python 3.14 的 pythonw（无控制台黑框）跑源码
if exist "魔法骑士自动挂机\魔法骑士挂机助手.exe" (
    start "" "%~dp0魔法骑士自动挂机\魔法骑士挂机助手.exe"
    exit /b
)

set PYW=C:\Python314\pythonw.exe
if not exist "%PYW%" set PYW=%LOCALAPPDATA%\Programs\Python\Python314\pythonw.exe
if not exist "%PYW%" set PYW=C:\Users\Administrator\AppData\Local\Programs\Python\Python314\pythonw.exe
if exist "%PYW%" (
    start "" "%PYW%" knight_gui.py
    exit /b
)

set PY=C:\Python314\python.exe
if not exist "%PY%" set PY=python
"%PY%" knight_gui.py
if errorlevel 1 pause
