@echo off
chcp 65001 >nul
setlocal

cd /d "%~dp0"

echo 正在安装打包依赖...
python -m pip install pyinstaller windnd Pillow -q
if errorlevel 1 (
    echo 依赖安装失败
    pause
    exit /b 1
)

echo 正在打包 exe...
python -m PyInstaller ^
  --onefile ^
  --windowed ^
  --name "图片快速替换" ^
  --clean ^
  --icon "assets\app_icon.ico" ^
  --add-data "assets\app_icon.ico;assets" ^
  --add-data "assets\app_icon.png;assets" ^
  --hidden-import=PIL._tkinter_finder ^
  --collect-submodules=PIL ^
  rename_gui.py

if errorlevel 1 (
    echo 打包失败
    pause
    exit /b 1
)

echo.
echo 打包完成: %~dp0dist\图片快速替换.exe
echo 可将 exe 固定到任务栏，或拖到桌面使用。
pause
