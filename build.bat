@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

set "PYEXE=%~dp0.venv\Scripts\python.exe"
if not exist "%PYEXE%" (
    echo [ERROR] 找不到 .venv\Scripts\python.exe，请先在仓库根目录建好虚拟环境
    exit /b 1
)

rem ---- 版本号直接从 ui_shared.py 的 APP_VERSION 读，不再手改 ----
set "VER="
for /f "tokens=2 delims==" %%v in ('findstr /r /c:"^APP_VERSION" "ui_shared.py"') do set "VER=%%v"
set "VER=%VER: =%"
set "VER=%VER:"=%"
if "%VER%"=="" (
    echo [ERROR] 没能从 ui_shared.py 读到 APP_VERSION
    exit /b 1
)
echo BUILD_VERSION=%VER%

set "DIST=%~dp0dist\v%VER%"
set "WORK=%~dp0build\v%VER%"
echo DIST=%DIST%
echo WORK=%WORK%

"%PYEXE%" -m PyInstaller --noconfirm --clean --noconsole --name IndexChecker ^
    --distpath "%DIST%" --workpath "%WORK%" ^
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
    --hidden-import core.audit.dupgroup ^
    --hidden-import core.audit.sitemapcov ^
    --hidden-import core.audit.textsuggest --hidden-import core.audit.robots --hidden-import core.audit.hreflangmx --hidden-import core.audit.pagination --hidden-import core.audit.anchors --hidden-import core.audit.graph --hidden-import core.audit.fixqueue --hidden-import core.audit.trend --hidden-import core.audit.acceptance ^
    --hidden-import core.audit.dashboard ^
    --hidden-import core.audit.gsc ^
    --hidden-import core.submit ^
    --hidden-import core.backlinks ^
    --hidden-import core.seolink ^
    --hidden-import core.backlink_submit ^
    --hidden-import core.urlindex ^
    --collect-submodules core.submit ^
    --hidden-import socks ^
    --hidden-import googleapiclient.discovery ^
    --hidden-import googleapiclient.http ^
    --hidden-import google.oauth2.credentials ^
    --hidden-import google.auth.transport.requests ^
    --hidden-import google_auth_oauthlib.flow ^
    --hidden-import google_auth_httplib2 ^
    --hidden-import httplib2 ^
    --collect-data googleapiclient ^
    --collect-submodules google_auth_oauthlib ^
    --hidden-import requests_oauthlib ^
    --collect-submodules requests_oauthlib ^
    --hidden-import oauthlib ^
    --collect-submodules oauthlib ^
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
    --hidden-import docx --collect-data docx --collect-submodules docx --hidden-import runner ^
    app.py
set "RC=%errorlevel%"
echo PYINSTALLER_EXITCODE=%RC%
if not "%RC%"=="0" exit /b %RC%

rem ---- 复制内置 Chrome：杀软扫描新产物时目录会被锁，失败重试 3 次 ----
set "CHROME_SRC=%~dp0vendor\chrome-win64"
set "CHROME_DST=%DIST%\IndexChecker\_internal\vendor\chrome-win64"
set "TRY=0"
:copy_chrome
set /a TRY+=1
robocopy "%CHROME_SRC%" "%CHROME_DST%" /E /NFL /NDL /NJH /NJS /NP >nul
set "ROBO=%errorlevel%"
echo ROBOCOPY_EXITCODE=%ROBO% TRY=%TRY%
if exist "%CHROME_DST%\chrome.exe" goto chrome_ok
if %TRY% GEQ 3 goto chrome_fail
echo 复制 Chrome 失败，3 秒后重试...
timeout /t 3 /nobreak >nul
goto copy_chrome

:chrome_ok
echo CHROME_OK
echo DONE: %DIST%\IndexChecker
exit /b 0

:chrome_fail
echo [ERROR] vendor\chrome-win64 没复制进包，渲染抓取会失效
echo [ERROR] 目标：%CHROME_DST%
exit /b 1

