@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "PYEXE=%~dp0.venv\Scripts\python.exe"
set "DIST=%~dp0..\dist_v643"
set "WORK=%~dp0..\build_v643"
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
echo EXITCODE=%errorlevel%

robocopy "%~dp0vendor\chrome-win64" "%DIST%\IndexChecker\_internal\vendor\chrome-win64" /E /NFL /NDL /NJH /NJS /NP >nul
if not exist "%DIST%\IndexChecker\_internal\vendor\chrome-win64\chrome.exe" (
    echo [ERROR] vendor\chrome-win64 没复制进包，渲染抓取会失效
    exit /b 1
)
echo CHROME_OK


