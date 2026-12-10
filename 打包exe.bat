@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

if not exist "%~dp0.venv\Scripts\python.exe" (
    echo Python virtual environment not found. Run 安装依赖.bat first.
    pause
    exit /b 1
)
set "PYEXE=%~dp0.venv\Scripts\python.exe"

if not exist "vendor\chrome-win64\chrome.exe" (
    echo Bundled Chrome not found. Downloading Chrome for Testing ...
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0准备内置浏览器.ps1"
    if errorlevel 1 (
        echo Bundled Chrome download failed. Check network and retry.
        pause
        exit /b 1
    )
)

if not exist "assets\app.ico" (
    echo App icon not found: assets\app.ico
    pause
    exit /b 1
)

echo Installing PyInstaller ...
"%PYEXE%" -m pip install pyinstaller

echo Building IndexChecker ...
"%PYEXE%" -m PyInstaller --noconfirm --clean --noconsole --name IndexChecker ^
    --icon "assets\app.ico" ^
    --add-data "assets\app.ico;assets" ^
    --add-data "assets\check.png;assets" ^
    --add-data "assets\chevron-up.png;assets" ^
    --add-data "assets\chevron-down.png;assets" ^
    --add-data "assets\axe.min.js;assets" ^
    --hidden-import core.checker ^
    --hidden-import core.report ^
    --hidden-import core.browser ^
    --hidden-import core.library ^
    --hidden-import core.proxy ^
    --hidden-import core.audit ^
    --hidden-import core.audit.crawler ^
    --hidden-import core.audit.fetcher ^
    --hidden-import core.audit.parser ^
    --hidden-import core.audit.report ^
    --hidden-import core.audit.rules ^
    --hidden-import core.audit.store ^
    --hidden-import core.audit.renderer ^
    --hidden-import core.audit.compare ^
    --hidden-import core.audit.search ^
    --hidden-import core.audit.sitemap ^
    --hidden-import core.audit.extract ^
    --hidden-import core.audit.pdf ^
    --hidden-import core.audit.segments ^
    --hidden-import core.audit.content ^
    --hidden-import core.audit.dashboard ^
    --hidden-import core.audit.graph ^
    --hidden-import openpyxl.chart ^
    --hidden-import openpyxl.chart.reference ^
    --hidden-import jieba ^
    --hidden-import datasketch ^
    --hidden-import networkx ^
    --hidden-import numpy ^
    --hidden-import core.audit.readability ^
    --hidden-import core.audit.structured ^
    --hidden-import core.audit.fulltext ^
    --hidden-import core.audit.a11y ^
    --hidden-import extruct ^
    --hidden-import rdflib ^
    --hidden-import w3lib ^
    --hidden-import html5lib ^
    --hidden-import textstat ^
    --hidden-import spellchecker ^
    --hidden-import langdetect ^
    --hidden-import pyphen ^
    --collect-data jieba ^
    --collect-data spellchecker ^
    --collect-data pyphen ^
    --add-data "assets\nltk_data;assets\nltk_data" ^
    --hidden-import lxml.html ^
    --hidden-import cssselect ^
    --hidden-import runner ^
    app.py

if errorlevel 1 (
    echo Build failed. See the log above.
    pause
    exit /b 1
)

echo Copying bundled Chrome ...
if exist "dist\IndexChecker\browser" rmdir /s /q "dist\IndexChecker\browser"
xcopy "vendor\chrome-win64" "dist\IndexChecker\browser\chrome-win64\" /E /I /Y /Q >nul
if errorlevel 1 (
    echo Failed to copy bundled Chrome.
    pause
    exit /b 1
)

echo.
echo Build complete: dist\IndexChecker\IndexChecker.exe
echo Copy the whole IndexChecker folder, not only the exe.
pause
