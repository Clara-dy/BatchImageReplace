@echo off
chcp 65001 >nul
setlocal

if "%~2"=="" (
    echo 用法: rename.bat ^<原图片^> ^<新图片^> [其他参数]
    echo.
    echo 示例:
    echo   rename.bat old.webp new.webp
    echo   结果: old.webp 内容被 new.webp 覆盖，new.webp 仍保留原位置
    echo.
    echo   rename.bat ssc.webp 图组1.webp -y
    exit /b 1
)

python "%~dp0rename_from_image.py" %*
set EXIT_CODE=%ERRORLEVEL%

if %EXIT_CODE% neq 0 pause
exit /b %EXIT_CODE%
