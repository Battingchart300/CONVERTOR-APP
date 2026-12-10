# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build for CONVERTOR-APP (v0.8.2) — macOS.

One CONVERTOR-APP.app bundle, no console window: double-click and
the GUI opens. Run on a Mac with:
    pip install -r requirements.txt
    pip install pyinstaller
    pyinstaller --clean --noconfirm CONVERTOR-APP-macos.spec
The GitHub Actions workflow (.github/workflows/build-macos.yml)
runs exactly this file on macos-latest, so the Release .zip
matches a local build.

Differences from the Windows spec (CONVERTOR-APP.spec):
- onedir build (EXE with exclude_binaries + COLLECT) wrapped in
  a BUNDLE, because macOS users expect a .app, not a bare binary.
- no icon file: the icon is drawn in code, so the bundle ships
  without one (macOS shows the generic app icon).
- unsigned, not notarized: macOS Gatekeeper blocks the first
  launch with a warning; the user allows it once in
  System Settings -> Privacy & Security -> Open Anyway
  (Sequoia and later) or Control-click -> Open (Sonoma and
  earlier). No Apple Developer account is needed for this.

No data files are bundled: settings live in the user's home
folder (~/.convertor-app), and there are no .ui/.qrc/image
files. The hidden imports below are the third-party packages
imported lazily inside functions (markdown, python-docx,
PyMuPDF, reportlab) — listed explicitly so the frozen app
never misses one.
"""

block_cipher = None

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=[
        "markdown",
        "docx",
        "pymupdf",
        "fitz",
        "reportlab",
        "reportlab.lib.pagesizes",
        "reportlab.lib.styles",
        "reportlab.lib.units",
        "reportlab.platypus",
        "PIL",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="CONVERTOR-APP",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="CONVERTOR-APP",
)

app = BUNDLE(
    coll,
    name="CONVERTOR-APP.app",
    icon=None,
    bundle_identifier="com.pts6845.convertor-app",
    info_plist={
        "CFBundleShortVersionString": "0.8.1",
        "CFBundleVersion": "0.8.1",
        "NSHighResolutionCapable": True,
    },
)
