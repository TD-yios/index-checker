# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files
from PyInstaller.utils.hooks import collect_submodules

datas = [('assets/app.ico', 'assets'), ('assets/check.png', 'assets'), ('assets/chevron-up.png', 'assets'), ('assets/chevron-down.png', 'assets'), ('assets/axe.min.js', 'assets'), ('assets/nltk_data', 'assets/nltk_data')]
hiddenimports = ['core.checker', 'core.report', 'core.browser', 'core.library', 'core.proxy', 'core.audit', 'core.audit.crawler', 'core.audit.fetcher', 'core.audit.parser', 'core.audit.report', 'core.audit.rules', 'core.audit.store', 'core.audit.renderer', 'core.audit.compare', 'core.audit.search', 'core.audit.sitemap', 'core.audit.extract', 'core.audit.pdf', 'core.audit.segments', 'core.audit.content', 'core.audit.dupgroup', 'core.audit.sitemapcov', 'core.audit.textsuggest', 'core.audit.robots', 'core.audit.hreflangmx', 'core.audit.pagination', 'core.audit.anchors', 'core.audit.graph', 'core.audit.fixqueue', 'core.audit.trend', 'core.audit.acceptance', 'core.audit.dashboard', 'core.audit.gsc', 'googleapiclient.discovery', 'googleapiclient.http', 'google.oauth2.credentials', 'google.auth.transport.requests', 'google_auth_oauthlib.flow', 'google_auth_httplib2', 'httplib2', 'requests_oauthlib', 'oauthlib', 'core.audit.graph', 'openpyxl.chart', 'openpyxl.chart.reference', 'jieba', 'datasketch', 'networkx', 'numpy', 'core.audit.readability', 'core.audit.structured', 'core.audit.fulltext', 'core.audit.a11y', 'extruct', 'rdflib', 'w3lib', 'html5lib', 'textstat', 'spellchecker', 'langdetect', 'pyphen', 'lxml.html', 'cssselect', 'docx', 'runner']
datas += collect_data_files('googleapiclient')
datas += collect_data_files('jieba')
datas += collect_data_files('spellchecker')
datas += collect_data_files('pyphen')
datas += collect_data_files('docx')
hiddenimports += collect_submodules('google_auth_oauthlib')
hiddenimports += collect_submodules('requests_oauthlib')
hiddenimports += collect_submodules('oauthlib')
hiddenimports += collect_submodules('docx')


a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='IndexChecker',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['assets/app.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='IndexChecker',
)
